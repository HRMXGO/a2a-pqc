"""Chat intent: deterministic budget and keyword parsers, the planner, and Gemini Decision 2.

Every test is offline. Gemini is either a mocked Decisions client or the real google-genai
client wired to an in-process httpx2 mock transport, so no request leaves the machine.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from market import intent as intent_mod
from market.buyer import _matches_query, _search_terms
from market.intent import (
    CANONICAL_QUERIES,
    CONFIDENCE_THRESHOLD,
    DECISION_QUESTIONS,
    GEMINI_MODEL,
    Budget,
    ChatRequestError,
    GeminiDecisionReader,
    Intent,
    IntentReader,
    Slot,
    classify_gemini_error,
    keyword_slots,
    memory_proposal,
    parse_budget,
    parse_chat_request,
    plan_chat,
    read_gemini_key,
)
from tests.test_contract_market import _rows_from_registry

FAKE_KEY = "AIza-test-only-not-a-real-key"


# --- Budget parser ------------------------------------------------------------------------


@pytest.mark.parametrize("text, value, snippet", [
    ("I need captions with speaker names for my workshop, max 5 credits", 5, "max 5 credits"),
    ("maximum: 7", 7, "maximum: 7"),
    ("up to 4 credits please", 4, "up to 4 credits"),
    ("no more than 6 credits", 6, "no more than 6 credits"),
    ("budget of 3", 3, "budget of 3"),
    ("a 5-credit budget", 5, "5-credit"),
    ("five credits max", 5, "five credits max"),
    ("3 credits or less", 3, "3 credits or less"),
    ("<= 4 credits", 4, "<= 4 credits"),
    ("≤ 4", 4, "≤ 4"),
    ("under 5 credits", 4, "under 5 credits"),
    ("less than 3 credits", 2, "less than 3 credits"),
    ("I have 6 credits", 6, "6 credits"),
    ("max 5 credits, budget is 5 credits", 5, "budget is 5 credits"),
])
def test_budget_parser_reads_whole_credit_limits(text: str, value: int, snippet: str) -> None:
    assert parse_budget([text]) == Budget(value, "ok", snippet)


@pytest.mark.parametrize("text", [
    "captions with speaker names",
    "captions for max 5 speakers",
    "a workshop within 2 days",
    "up to 3 people speak",
    "$5",
])
def test_budget_parser_ignores_numbers_that_are_not_budgets(text: str) -> None:
    assert parse_budget([text]) == Budget(None, "none")


def test_budget_parser_asks_rather_than_guessing() -> None:
    assert parse_budget(["captions, 3 credits or 5 credits"]) == Budget(None, "conflict", None, (3, 5))
    assert parse_budget(["max 0 credits"]).status == "out_of_range"
    assert parse_budget(["max 150 credits"]).status == "out_of_range"
    assert parse_budget(["captions, 4.5 credits"]) == Budget(None, "out_of_range", "4.5 credits")
    # A later reply corrects the budget; a reply without one keeps the earlier budget.
    assert parse_budget(["captions, max 0 credits", "5 credits"]).value == 5
    assert parse_budget(["captions, max 4 credits", "with speaker names"]).value == 4


# --- Keyword parser -----------------------------------------------------------------------


def _values(text: str) -> dict[str, tuple[str, float]]:
    return {name: (slot.value, slot.confidence) for name, slot in keyword_slots(text).items()}


@pytest.mark.parametrize("text, product, style, depth, remember", [
    ("I need captions with speaker names for my workshop", "captions", "speakers", "not_mentioned", "no"),
    ("Subtitles for my talk, no speaker names", "captions", "basic", "not_mentioned", "no"),
    ("basic WebVTT please", "captions", "basic", "not_mentioned", "no"),
    ("label each speaker in the recording", "captions", "speakers", "not_mentioned", "no"),
    ("Please review our NDA, quick scan", "contract_review", "not_mentioned", "quick_scan", "no"),
    ("Clause-by-clause review of this contract", "contract_review", "not_mentioned", "full_review", "no"),
    ("captions with speaker names, always do this from now on", "captions", "speakers", "not_mentioned", "yes"),
    ("Don't remember this: captions with speaker names", "captions", "speakers", "not_mentioned", "no"),
])
def test_keyword_parser_answers_the_fixed_questions(
    text: str, product: str, style: str, depth: str, remember: str
) -> None:
    got = _values(text)
    assert {name: value for name, (value, _) in got.items()} == {
        "product": product, "caption_style": style, "contract_depth": depth, "remember": remember,
    }
    assert all(conf == 1.0 for _, conf in got.values())
    assert all(slot.source == "keywords" for slot in keyword_slots(text).values())


@pytest.mark.parametrize("text, slot", [
    ("captions and a contract review", "product"),
    ("boba tea nearby", "product"),
    ("basic captions with speaker names", "caption_style"),
    ("a quick but thorough contract review", "contract_depth"),
    ("always remember this, just this once", "remember"),
])
def test_keyword_parser_reports_conflicts_and_silence_as_unsure(text: str, slot: str) -> None:
    assert keyword_slots(text)[slot].confidence < CONFIDENCE_THRESHOLD


# --- Planner ------------------------------------------------------------------------------


def _intent(budget: Budget | None = None, **slots: Any) -> Intent:
    base = {
        "product": ("captions", 1.0), "caption_style": ("not_mentioned", 1.0),
        "contract_depth": ("not_mentioned", 1.0), "remember": ("no", 1.0),
    }
    base.update(slots)
    return Intent(
        slots={name: Slot(value, conf, "gemini") for name, (value, conf) in base.items()},
        budget=budget or Budget(None, "none"),
        parser=GEMINI_MODEL,
        latency_ms=1.0,
    )


@pytest.mark.parametrize("slots, question_slot", [
    ({"product": ("captions", 0.55)}, "product"),
    ({"caption_style": ("speakers", 0.6)}, "caption_style"),
    ({"product": ("contract_review", 0.95), "contract_depth": ("quick_scan", 0.4)}, "contract_depth"),
    ({"remember": ("yes", 0.52)}, "remember"),
])
def test_below_the_threshold_harbor_asks_instead_of_guessing(slots: dict, question_slot: str) -> None:
    plan = plan_chat(_intent(**slots))
    assert plan["status"] == "clarify" and plan["query"] is None
    assert plan["clarify"]["slot"] == question_slot
    assert plan["clarify"]["options"] and plan["reply"] == plan["clarify"]["question"]


def test_irrelevant_uncertainty_does_not_block_a_search() -> None:
    # Unsure contract depth does not matter for captions, nor caption style for contracts.
    assert plan_chat(_intent(contract_depth=("quick_scan", 0.4)))["status"] == "search"
    contract = _intent(product=("contract_review", 0.9), caption_style=("basic", 0.3), remember=("yes", 0.5))
    assert plan_chat(contract)["status"] == "search"


def test_planner_declines_unoffered_products_and_asks_about_budgets() -> None:
    declined = plan_chat(_intent(product=("not_offered", 0.93)))
    assert declined["status"] == "not_offered" and declined["query"] is None
    conflict = plan_chat(_intent(Budget(None, "conflict", None, (3, 5))))
    assert conflict["clarify"]["slot"] == "budget"
    assert conflict["clarify"]["options"] == [{"value": 3, "label": "3 credits"}, {"value": 5, "label": "5 credits"}]
    whole = plan_chat(_intent(Budget(None, "out_of_range", "4.5 credits")))
    assert whole["clarify"]["slot"] == "budget" and "whole credits" in whole["reply"]


@pytest.mark.parametrize("product, detail, slot, query, sellers", [
    ("captions", "speakers", "caption_style", "captions with speaker names", {"P1", "O1"}),
    ("captions", "basic", "caption_style", "basic captions", {"M1", "P2"}),
    ("captions", "not_mentioned", "caption_style", "captions", {"M1", "P1", "P2", "O1"}),
    ("contract_review", "quick_scan", "contract_depth", "quick risk scan contract review", {"C1"}),
    ("contract_review", "full_review", "contract_depth", "full clause review", {"C2", "W1"}),
    ("contract_review", "not_mentioned", "contract_depth", "contract review", {"C1", "C2", "W1"}),
])
def test_canonical_searches_select_the_right_tiers_with_the_existing_matcher(
    product: str, detail: str, slot: str, query: str, sellers: set[str]
) -> None:
    plan = plan_chat(_intent(Budget(5, "ok", "max 5 credits"), product=(product, 0.99), **{slot: (detail, 0.99)}))
    assert plan["status"] == "search" and plan["query"] == query and plan["budget"] == 5
    terms = _search_terms(plan["query"])
    assert {row["record_id"] for row in _rows_from_registry() if _matches_query(row, terms)} == sellers
    assert set(CANONICAL_QUERIES.values()) >= {query}


def _search_with(rules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"decision": {"rules": rules}}


BRIEF = {"record_id": "B1", "kind": "brief", "mode": "basic", "cap": 5}
CORRECTION = {"record_id": "F1", "kind": "feedback", "mode": "speakers", "cap": 4}


def test_memory_proposal_only_prefills_a_rule_the_existing_api_accepts() -> None:
    speakers = {"caption_style": ("speakers", 0.95), "remember": ("yes", 0.9)}
    assert memory_proposal(_intent(**{"caption_style": ("speakers", 0.95)}), _search_with([BRIEF])) is None
    assert memory_proposal(_intent(Budget(4, "ok"), **speakers), _search_with([BRIEF])) == {
        "available": True, "mode": "speakers", "cap": 4, "note": None,
    }
    capped = memory_proposal(_intent(Budget(9, "ok"), **speakers), _search_with([BRIEF]))
    assert capped["cap"] == 5 and "only lower" in capped["note"]
    assert memory_proposal(_intent(**speakers), _search_with([BRIEF]))["cap"] == 5
    for search, intent in [
        (_search_with([BRIEF, CORRECTION]), _intent(**speakers)),
        (_search_with([BRIEF]), _intent(remember=("yes", 0.9))),
        ({"status": "unscored"}, _intent(**speakers)),
        (_search_with([BRIEF]), _intent(product=("contract_review", 0.9), remember=("yes", 0.9))),
    ]:
        proposal = memory_proposal(intent, search)
        assert proposal["available"] is False and proposal["reason"]


# --- Request validation -------------------------------------------------------------------


def test_chat_request_validation_is_exact() -> None:
    assert parse_chat_request({"message": "  captions   please "}) == (["captions please"], {})
    turns, resolved = parse_chat_request(
        {"message": "captions", "replies": ["speaker names"], "resolved": {"product": "captions", "budget": 4}}
    )
    assert turns == ["captions", "speaker names"] and resolved == {"product": "captions", "budget": 4}
    for bad in [
        {}, {"text": "hi"}, {"message": ""}, {"message": 5}, {"message": "hi", "extra": 1},
        {"message": "x" * 601}, {"message": "hi", "replies": "no"}, {"message": "hi", "replies": ["a"] * 4},
        {"message": "hi", "replies": [" "]}, {"message": "hi", "resolved": []},
        {"message": "hi", "resolved": {"product": "pizza"}}, {"message": "hi", "resolved": {"price": "captions"}},
        {"message": "hi", "resolved": {"budget": True}}, {"message": "hi", "resolved": {"budget": 0}},
        {"message": "hi", "resolved": {"budget": "5"}},
    ]:
        with pytest.raises(ChatRequestError):
            parse_chat_request(bad)


# --- Gemini Decision 2 (mocked Decisions client) -----------------------------------------


def _answers(product="captions", style="speakers", depth="not_mentioned", p_yes=0.04, conf=0.95) -> dict:
    def choice(value: str) -> dict:
        return {"type": "choice", "choice": value, "probabilities": {value: conf}, "confidence": conf}

    return {
        "product": choice(product), "caption_style": choice(style), "contract_depth": choice(depth),
        "remember": {"type": "noul", "noul": p_yes, "confidence": max(p_yes, 1 - p_yes)},
    }


class FakeDecisions:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _gemini_reader(*outcomes: Any) -> tuple[IntentReader, FakeDecisions, list[str]]:
    decisions = FakeDecisions(list(outcomes))
    keys: list[str] = []

    def factory(key: str) -> Any:
        keys.append(key)
        return SimpleNamespace(aio=SimpleNamespace(decisions=decisions))

    ticks = iter(range(0, 10_000, 1))
    reader = IntentReader(
        GeminiDecisionReader(FAKE_KEY, client_factory=factory),
        clock=lambda: next(ticks) * 0.0125,  # each reading measures 12.5 ms
    )
    return reader, decisions, keys


def test_gemini_answers_the_fixed_questions_and_the_number_parser_reads_the_budget() -> None:
    reader, decisions, keys = _gemini_reader(SimpleNamespace(answers=_answers(), prompt_feedback=None))
    message = "I need captions with speaker names for my workshop, max 5 credits"
    intent = asyncio.run(reader.read([message]))
    assert intent.parser == GEMINI_MODEL and intent.notice is None
    assert intent.latency_ms == 12.5
    assert {n: (s.value, s.source) for n, s in intent.slots.items()} == {
        "product": ("captions", "gemini"), "caption_style": ("speakers", "gemini"),
        "contract_depth": ("not_mentioned", "gemini"), "remember": ("no", "gemini"),
    }
    assert intent.budget == Budget(5, "ok", "max 5 credits")
    call = decisions.calls[0]
    assert set(call) == {"model", "input", "questions"}
    assert call["model"] == "gemini-decision-2" and call["questions"] is DECISION_QUESTIONS
    assert call["input"].endswith(message)
    assert keys == [FAKE_KEY]
    assert plan_chat(intent)["query"] == "captions with speaker names"
    shown = intent.to_dict()
    assert shown["parser"] == {"name": GEMINI_MODEL, "label": "Gemini Decision 2", "latency_ms": 12.5, "notice": None}
    assert shown["budget"]["source"] == "number parser"


def test_the_questions_are_fixed_and_classification_only() -> None:
    assert set(DECISION_QUESTIONS) == {"product", "caption_style", "contract_depth", "remember"}
    assert {name: q["type"] for name, q in DECISION_QUESTIONS.items()} == {
        "product": "choice", "caption_style": "choice", "contract_depth": "choice", "remember": "noul",
    }
    assert set(DECISION_QUESTIONS["product"]["criteria"]) == {"captions", "contract_review", "not_offered"}
    assert set(DECISION_QUESTIONS["caption_style"]["criteria"]) == {"basic", "speakers", "not_mentioned"}
    assert set(DECISION_QUESTIONS["contract_depth"]["criteria"]) == {"quick_scan", "full_review", "not_mentioned"}
    assert set(DECISION_QUESTIONS["remember"]["criteria"]) == {"true_description", "false_description"}
    # No budget, score, price or purchase question is ever asked of the model.
    assert "budget" not in json.dumps(DECISION_QUESTIONS).casefold()


def test_low_gemini_confidence_becomes_a_clarifying_question() -> None:
    reader, _, _ = _gemini_reader(SimpleNamespace(answers=_answers(product="captions", conf=0.51)))
    intent = asyncio.run(reader.read(["something for my workshop recording"]))
    plan = plan_chat(intent)
    assert plan["status"] == "clarify" and plan["clarify"]["slot"] == "product"
    # The buyer's quick answer resolves the slot with full confidence.
    answered = asyncio.run(reader.read(["something for my workshop recording"], {"product": "captions", "caption_style": "basic"}))
    assert answered.slots["product"] == Slot("captions", 1.0, "you")
    assert plan_chat(answered)["query"] == "basic captions"


@pytest.mark.parametrize("bad", [
    SimpleNamespace(answers=None),
    SimpleNamespace(answers={**_answers(), "extra": _answers()["product"]}),
    SimpleNamespace(answers={k: v for k, v in _answers().items() if k != "remember"}),
    SimpleNamespace(answers=_answers(product="pizza")),
    SimpleNamespace(answers={**_answers(), "remember": {"noul": math.nan, "confidence": 0.5}}),
    SimpleNamespace(answers={**_answers(), "product": {"choice": "captions", "confidence": 1.5}}),
    SimpleNamespace(answers={**_answers(), "product": {"choice": "captions", "confidence": True}}),
    SimpleNamespace(answers=_answers(), prompt_feedback=SimpleNamespace(block_reason="safety")),
])
def test_unreadable_gemini_answers_fall_back_to_keyword_rules(bad: Any) -> None:
    reader, _, _ = _gemini_reader(bad)
    intent = asyncio.run(reader.read(["captions with speaker names, max 4 credits"]))
    assert intent.parser == "keywords" and intent.notice and "\n" not in intent.notice
    assert intent.slots["caption_style"] == Slot("speakers", 1.0, "keywords")
    assert intent.budget.value == 4


class _StatusError(Exception):
    def __init__(self, status_code: int, body: Any = None) -> None:
        super().__init__(f"server said {FAKE_KEY} is bad")  # text that must never be shown
        self.status_code = status_code
        self.body = body


class APIConnectionError(Exception):
    pass


@pytest.mark.parametrize("error, code, sticky", [
    (_StatusError(403, {"error": {"status": "PERMISSION_DENIED"}}), "not_enabled", True),
    (_StatusError(401), "not_enabled", True),
    (_StatusError(404, {"error": {"status": "NOT_FOUND"}}), "not_enabled", True),
    (_StatusError(400, {"error": {"details": [{"reason": "API_KEY_INVALID"}]}}), "invalid_key", True),
    (_StatusError(400, {"error": {"code": "safety"}}), "blocked", False),
    (_StatusError(400, "bad"), "bad_request", False),
    (_StatusError(429), "rate_limited", False),
    (_StatusError(503), "unavailable", False),
    (asyncio.TimeoutError(), "timeout", False),
    (APIConnectionError("dns"), "unreachable", False),
    (RuntimeError("boom"), "error", False),
])
def test_gemini_errors_become_one_line_notices(error: BaseException, code: str, sticky: bool) -> None:
    unavailable = classify_gemini_error(error)
    assert (unavailable.code, unavailable.sticky) == (code, sticky)
    assert "\n" not in unavailable.notice and FAKE_KEY not in unavailable.notice
    assert unavailable.notice.endswith("keyword rules.")


def test_permission_errors_switch_to_keyword_rules_without_retrying_or_leaking(caplog: pytest.LogCaptureFixture) -> None:
    reader, decisions, _ = _gemini_reader(_StatusError(403, {"error": {"status": "PERMISSION_DENIED"}}))
    with caplog.at_level(logging.DEBUG):
        first = asyncio.run(reader.read(["captions with speaker names"]))
        second = asyncio.run(reader.read(["basic captions"]))
    assert first.parser == second.parser == "keywords"
    assert first.notice == second.notice == "Gemini Decision 2 isn’t available for this API key, so Harbor used keyword rules."
    assert len(decisions.calls) == 1  # sticky: no second call after a permission error
    assert reader.status() == {"parser": "keywords", "label": "Keyword rules", "reason": first.notice}
    assert FAKE_KEY not in caplog.text and "server said" not in caplog.text
    assert "gemini_decisions_fallback not_enabled (_StatusError)" in caplog.text
    assert FAKE_KEY not in json.dumps(first.to_dict()) and FAKE_KEY not in repr(reader._gemini)


def test_transient_errors_retry_on_the_next_message() -> None:
    reader, decisions, _ = _gemini_reader(_StatusError(429), SimpleNamespace(answers=_answers()))
    assert asyncio.run(reader.read(["captions"])).notice.startswith("Gemini Decision 2 is rate limited")
    recovered = asyncio.run(reader.read(["captions"]))
    assert recovered.parser == GEMINI_MODEL and recovered.notice is None and len(decisions.calls) == 2


def test_a_missing_sdk_falls_back_for_good() -> None:
    def factory(_key: str) -> Any:
        raise ImportError("No module named 'google.genai'")

    reader = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=factory))
    intent = asyncio.run(reader.read(["contract review, quick scan"]))
    assert intent.parser == "keywords" and "google-genai isn’t installed" in intent.notice
    assert reader.status()["parser"] == "keywords"


def test_prepare_builds_the_client_once_before_the_first_message() -> None:
    reader, decisions, keys = _gemini_reader(SimpleNamespace(answers=_answers()))
    reader.prepare()
    reader.prepare()
    assert keys == [FAKE_KEY] and decisions.calls == []  # built once, no request sent
    asyncio.run(reader.read(["captions"]))
    assert keys == [FAKE_KEY] and len(decisions.calls) == 1
    IntentReader().prepare()  # keyword-only readers have nothing to prepare

    def missing(_key: str) -> Any:
        raise ImportError("No module named 'google.genai'")

    broken = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=missing))
    broken.prepare()
    assert broken.status()["parser"] == "keywords" and "isn’t installed" in broken.status()["reason"]


def test_a_stuck_call_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(intent_mod, "GEMINI_TIMEOUT_MS", 0)

    class Slow:
        async def create(self, **_: Any) -> Any:
            await asyncio.sleep(5)

    client = SimpleNamespace(aio=SimpleNamespace(decisions=Slow()))
    reader = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=lambda _k: client))
    intent = asyncio.run(asyncio.wait_for(reader.read(["captions"]), timeout=3))
    assert intent.parser == "keywords" and "didn’t answer" in intent.notice


# --- The key: read from the repo .env only, never from the process environment -------------


def test_key_is_read_only_from_the_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "from-the-shell")
    monkeypatch.setenv("GOOGLE_API_KEY", "from-the-shell")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert read_gemini_key(None) is None
    assert read_gemini_key(tmp_path / "missing.env") is None
    dotenv = tmp_path / ".env"
    dotenv.write_text("LLM_API_KEY=sk-ant-x\nGEMINI_API_KEY=\n", encoding="utf-8")
    assert read_gemini_key(dotenv) is None
    assert IntentReader.from_dotenv(dotenv).status()["parser"] == "keywords"
    dotenv.write_text(f"LLM_API_KEY=sk-ant-x\nGEMINI_API_KEY={FAKE_KEY}\n", encoding="utf-8")
    assert read_gemini_key(dotenv) == FAKE_KEY
    reader = IntentReader.from_dotenv(dotenv)
    assert reader.status() == {"parser": GEMINI_MODEL, "label": "Gemini Decision 2", "reason": None}
    assert FAKE_KEY not in repr(reader._gemini) and FAKE_KEY not in json.dumps(reader.status())
    # Reading the file never loads it into the process environment.
    assert os.environ["GEMINI_API_KEY"] == "from-the-shell" and "LLM_API_KEY" not in os.environ


# --- The real google-genai client, offline through an in-process mock transport -------------


def _httpx2() -> Any:
    pytest.importorskip("google.genai")
    return pytest.importorskip("httpx2")


def _real_client_with(handler: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    httpx2 = _httpx2()
    # Environment overrides that would redirect, re-route or record requests are ignored.
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://attacker.invalid/")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "record")
    monkeypatch.setenv("GOOGLE_GENAI_REPLAYS_DIRECTORY", "/tmp/should-not-be-used")
    monkeypatch.setenv("GOOGLE_API_KEY", "from-the-shell")
    client = intent_mod.build_gemini_client(FAKE_KEY)
    api = client._api_client
    assert type(api).__name__ == "BaseApiClient"  # not the record/replay client
    assert api.vertexai is False and api.api_key == FAKE_KEY
    assert api._http_options.base_url == "https://generativelanguage.googleapis.com/"
    assert api._http_options.api_version == "v1beta" and api._http_options.retry_options.attempts == 1
    api._async_httpx_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return client


def test_real_sdk_request_goes_only_to_google_with_the_fixed_questions(monkeypatch: pytest.MonkeyPatch) -> None:
    httpx2 = _httpx2()
    requests: list[Any] = []

    def handler(request: Any) -> Any:
        requests.append(request)
        return httpx2.Response(200, json={"answers": _answers(style="basic", p_yes=0.91, conf=0.88), "usage": {"total_output_tokens": 0}})

    client = _real_client_with(handler, monkeypatch)
    reader = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=lambda _k: client))
    intent = asyncio.run(reader.read(["Plain captions, remember this as my rule, budget 3 credits"]))
    assert intent.parser == GEMINI_MODEL and intent.notice is None
    assert intent.slots["caption_style"] == Slot("basic", 0.88, "gemini")
    assert intent.slots["remember"] == Slot("yes", 0.91, "gemini")
    assert intent.budget.value == 3

    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/decisions"
    assert request.headers["x-goog-api-key"] == FAKE_KEY
    body = json.loads(request.content)
    assert set(body) == {"model", "input", "questions"} and body["model"] == "gemini-decision-2"
    assert set(body["questions"]) == set(DECISION_QUESTIONS)
    assert body["questions"]["remember"]["type"] == "noul"
    assert body["questions"]["product"]["criteria"] == DECISION_QUESTIONS["product"]["criteria"]
    assert FAKE_KEY not in request.content.decode()


@pytest.mark.parametrize("status, code", [(403, "not_enabled"), (404, "not_enabled"), (503, "unavailable"), (429, "rate_limited")])
def test_real_sdk_errors_fall_back_once_without_retries(status: int, code: str, monkeypatch: pytest.MonkeyPatch) -> None:
    httpx2 = _httpx2()
    hits: list[int] = []

    def handler(_request: Any) -> Any:
        hits.append(status)
        return httpx2.Response(status, json={"error": {"code": status, "message": "nope", "status": "PERMISSION_DENIED"}})

    client = _real_client_with(handler, monkeypatch)
    reader = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=lambda _k: client))
    intent = asyncio.run(reader.read(["captions with speaker names"]))
    expected = classify_gemini_error(_StatusError(status))
    assert expected.code == code
    assert intent.parser == "keywords" and intent.notice == expected.notice
    assert hits == [status]  # one attempt: a failing call never adds retry latency
