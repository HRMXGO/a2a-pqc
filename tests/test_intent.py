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
    parse_budget,
    parse_chat_request,
    parse_seller_filter,
    plan_chat,
    read_gemini_key,
)
from market.chat_session import FilterState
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


@pytest.mark.parametrize("text, product, style, depth, lasting", [
    ("I need captions with speaker names for my workshop", "captions", "speakers", "not_mentioned", "not_stated"),
    ("Subtitles for my talk, no speaker names", "captions", "basic", "not_mentioned", "not_stated"),
    ("LightHouse, find captions with speaker names", "captions", "speakers", "not_mentioned", "not_stated"),
    ("basic WebVTT please", "captions", "basic", "not_mentioned", "not_stated"),
    ("label each speaker in the recording", "captions", "speakers", "not_mentioned", "not_stated"),
    ("Please review our NDA, quick scan", "contract_review", "not_mentioned", "quick_scan", "not_stated"),
    ("Clause-by-clause review of this contract", "contract_review", "not_mentioned", "full_review", "not_stated"),
    ("captions with speaker names, always do this from now on", "captions", "speakers", "not_mentioned", "lasting"),
    ("Don't remember this: captions with speaker names", "captions", "speakers", "not_mentioned", "just_this_time"),
])
def test_keyword_parser_answers_the_fixed_questions(
    text: str, product: str, style: str, depth: str, lasting: str
) -> None:
    got = _values(text)
    kind = got.pop("note_kind")
    assert {name: value for name, (value, _) in got.items()} == {
        "product": product, "caption_style": style, "contract_depth": depth, "lasting": lasting,
    }
    assert all(conf == 1.0 for _, conf in got.values())
    assert kind[0] in ("rule", "preference") and kind[1] >= CONFIDENCE_THRESHOLD
    assert all(slot.source == "keywords" for slot in keyword_slots(text).values())


@pytest.mark.parametrize("text, kind, confidence", [
    ("I'd prefer speaker names from now on", "preference", 1.0),
    ("ideally basic captions", "preference", 1.0),
    ("speaker names must always be included", "rule", 1.0),
    ("never hire Oak again", "rule", 1.0),
    ("captions with speaker names", "rule", 0.8),
    ("I'd prefer captions but they must have names", "rule", 0.8),
])
def test_keyword_parser_tells_a_rule_from_a_preference(text: str, kind: str, confidence: float) -> None:
    assert keyword_slots(text)["note_kind"] == Slot(kind, confidence, "keywords")


@pytest.mark.parametrize("text, slot", [
    ("captions and a contract review", "product"),
    ("boba tea nearby", "product"),
    ("basic captions with speaker names", "caption_style"),
    ("a quick but thorough contract review", "contract_depth"),
    ("always remember this, just this once", "lasting"),
])
def test_keyword_parser_reports_conflicts_and_silence_as_unsure(text: str, slot: str) -> None:
    assert keyword_slots(text)[slot].confidence < CONFIDENCE_THRESHOLD


# --- Planner ------------------------------------------------------------------------------


def _intent(budget: Budget | None = None, **slots: Any) -> Intent:
    base = {
        "product": ("captions", 1.0), "caption_style": ("not_mentioned", 1.0),
        "contract_depth": ("not_mentioned", 1.0), "lasting": ("not_stated", 1.0), "note_kind": ("rule", 1.0),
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
    ({"lasting": ("lasting", 0.52)}, "lasting"),
])
def test_below_the_threshold_harbor_asks_instead_of_guessing(slots: dict, question_slot: str) -> None:
    plan = plan_chat(_intent(**slots))
    assert plan["status"] == "clarify" and plan["query"] is None
    assert plan["clarify"]["slot"] == question_slot
    assert plan["clarify"]["options"] and plan["reply"] == plan["clarify"]["question"]


def test_irrelevant_uncertainty_does_not_block_a_search() -> None:
    # Unsure contract depth does not matter for captions, nor caption style for contracts.
    assert plan_chat(_intent(contract_depth=("quick_scan", 0.4)))["status"] == "search"
    contract = _intent(product=("contract_review", 0.9), caption_style=("basic", 0.3), note_kind=("preference", 0.3))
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


def _plan(text: str, prior: FilterState | None = None, **slots: Any) -> dict[str, Any]:
    intent = asyncio.run(IntentReader().read([text]))
    if slots:
        intent = Intent(
            slots={**intent.slots, **{n: Slot(v, c, "gemini") for n, (v, c) in slots.items()}},
            budget=intent.budget, parser=intent.parser, latency_ms=intent.latency_ms,
        )
    return plan_chat(intent, prior=prior, sellers=parse_seller_filter(text))


def _state(plan: dict[str, Any]) -> FilterState:
    return FilterState.from_dict(plan["filters"])


def test_a_refinement_keeps_what_the_conversation_asked_for() -> None:
    first = _plan("I need captions with speaker names for my workshop, max 5 credits")
    assert first["refined"] is False and first["exclude"] == [] and first["note"] is None
    state = _state(first)
    assert state == FilterState("captions", "speakers", cap=5)
    # No product in the message: the conversation's product, style and budget carry over.
    cheaper = _plan("under 4 credits please, and not Oak", state)
    assert cheaper["status"] == "search" and cheaper["refined"] is True
    assert cheaper["query"] == "captions with speaker names" and cheaper["budget"] == 3
    assert cheaper["exclude"] == ["oak"] and "not from Oak" in cheaper["reply"]
    assert cheaper["reply"].startswith("Refining this conversation’s search.")
    # Exclusions accumulate until the buyer includes a seller again.
    more = _plan("skip Pine too", _state(cheaper))
    assert more["exclude"] == ["oak", "pine"] and more["budget"] == 3
    back = _plan("Oak is fine again", _state(more))
    assert back["exclude"] == ["pine"]
    # A different product starts its own filters; exclusions stay (they are about sellers).
    contract = _plan("a quick contract scan within 6 credits", _state(back))
    assert contract["query"] == "quick risk scan contract review" and contract["budget"] == 6
    assert contract["exclude"] == ["pine"] and _state(contract).style == "not_mentioned"


def test_in_a_conversation_only_a_confident_off_catalog_request_is_declined() -> None:
    state = FilterState("captions", "speakers", cap=5)
    # Measured live (2026-12-16): Gemini read "boba tea under 4 credits" as not offered (0.99),
    # "under 4 credits please, and not Oak" as no product named (0.99), "remember that" as not offered (0.72).
    boba = _plan("boba tea under 4 credits", state, product=("not_offered", 0.99))
    assert boba["status"] == "not_offered"
    refine = _plan("under 4 credits please, and not Oak", state, product=("not_mentioned", 0.99))
    assert refine["status"] == "search" and refine["refined"] is True
    remember = _plan("remember that", state, product=("not_offered", 0.72), lasting=("lasting", 0.93))
    assert remember["status"] == "search" and remember["note"] is not None
    # Without a conversation, a message that names no product gets a question, not a guess.
    assert _plan("not Oak", None, product=("not_mentioned", 0.97))["clarify"]["slot"] == "product"
    assert _plan("hello", state, product=("not_mentioned", 0.97))["clarify"]["slot"] == "product"


def test_without_a_conversation_a_bare_refinement_asks_for_the_product() -> None:
    assert _plan("under 4 credits please")["status"] == "clarify"
    assert _plan("not Oak")["clarify"]["slot"] == "product"


def test_only_lasting_statements_make_a_note_and_only_when_confident() -> None:
    state = FilterState("captions", "speakers", cap=5)
    rule = _plan("From now on always speaker names, up to 4 credits, never Oak", state)
    assert rule["note"] == {
        "kind": "rule", "section": "rules",
        "content": "Workshop captions must include speaker names, within 4 credits, never from Oak.",
        "confidence": 1.0,
    }
    assert _state(rule).lasting is True
    pref = _plan("I'd prefer basic captions from now on", state)
    assert pref["note"]["kind"] == "preference"
    assert pref["note"]["content"] == "You prefer basic workshop captions without speaker names."
    once = _plan("just this time, max 3 credits", state)
    assert once["note"] is None and once["once"] is True and _state(once).lasting is False
    assert once["reply"].endswith("Just for this order: Harbor won’t keep it in this conversation’s memory, a note or a rule.")
    assert pref["once"] is False and _plan("captions with speaker names", None)["once"] is False
    # Gemini fairly sure but below Cognee's 0.75 note gate: the search runs, no note, and Harbor says why.
    unsure = _plan("speaker names from now on", state, lasting=("lasting", 0.72))
    assert unsure["status"] == "search" and unsure["note"] is None
    assert "only 72% sure" in unsure["reply"]
    # Below the clarify threshold Harbor asks instead.
    assert _plan("speaker names", state, lasting=("lasting", 0.5))["clarify"]["slot"] == "lasting"


def test_a_bare_remember_that_notes_the_whole_conversation() -> None:
    state = FilterState("contract_review", depth="quick_scan", cap=3)
    plan = _plan("remember that", state)
    assert plan["query"] == "quick risk scan contract review" and plan["refined"] is True
    assert plan["note"]["content"] == "Contract reviews should be a quick risk scan, within 3 credits."


def test_describe_filters_is_plain_words() -> None:
    from market.intent import describe_filters

    assert describe_filters(FilterState("captions", "basic", cap=1, exclude=("mint", "oak"))) == (
        "You asked for basic workshop captions without speaker names for at most 1 credit, not from Mint or Oak."
    )
    assert describe_filters(FilterState("contract_review", depth="full_review")) == (
        "You asked for a full clause review of the sample contract."
    )


# --- Request validation -------------------------------------------------------------------


def test_chat_request_validation_is_exact() -> None:
    plain = parse_chat_request({"message": "  captions   please "})
    assert (plain.turns, plain.resolved, plain.session_id) == (["captions please"], {}, None)
    req = parse_chat_request({
        "message": "captions", "replies": ["speaker names"],
        "resolved": {"product": "captions", "budget": 4, "lasting": "just_this_time"}, "session_id": "chat-x",
    })
    assert req.turns == ["captions", "speaker names"]
    assert req.resolved == {"product": "captions", "budget": 4, "lasting": "just_this_time"}
    assert req.session_id == "chat-x"  # its signature is checked by the web layer
    for bad in [
        {}, {"text": "hi"}, {"message": ""}, {"message": 5}, {"message": "hi", "extra": 1},
        {"message": "x" * 601}, {"message": "hi", "replies": "no"}, {"message": "hi", "replies": ["a"] * 4},
        {"message": "hi", "replies": [" "]}, {"message": "hi", "resolved": []},
        {"message": "hi", "resolved": {"product": "pizza"}}, {"message": "hi", "resolved": {"price": "captions"}},
        {"message": "hi", "resolved": {"budget": True}}, {"message": "hi", "resolved": {"budget": 0}},
        {"message": "hi", "resolved": {"budget": "5"}}, {"message": "hi", "resolved": {"remember": "yes"}},
        {"message": "hi", "session_id": 5}, {"message": "hi", "session_id": "c" * 101},
    ]:
        with pytest.raises(ChatRequestError):
            parse_chat_request(bad)


# --- Gemini Decision 2 (mocked Decisions client) -----------------------------------------


def _answers(
    product="captions", style="speakers", depth="not_mentioned", lasting="not_stated", kind="rule", conf=0.95
) -> dict:
    def choice(value: str) -> dict:
        return {"type": "choice", "choice": value, "probabilities": {value: conf}, "confidence": conf}

    return {
        "product": choice(product), "caption_style": choice(style), "contract_depth": choice(depth),
        "lasting": choice(lasting), "note_kind": choice(kind),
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
        "contract_depth": ("not_mentioned", "gemini"), "lasting": ("not_stated", "gemini"),
        "note_kind": ("rule", "gemini"),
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
    assert set(DECISION_QUESTIONS) == {"product", "caption_style", "contract_depth", "lasting", "note_kind"}
    assert {q["type"] for q in DECISION_QUESTIONS.values()} == {"choice"}
    assert set(DECISION_QUESTIONS["product"]["criteria"]) == {
        "captions", "contract_review", "groceries", "not_offered", "not_mentioned",
    }
    assert set(DECISION_QUESTIONS["caption_style"]["criteria"]) == {"basic", "speakers", "not_mentioned"}
    assert set(DECISION_QUESTIONS["contract_depth"]["criteria"]) == {"quick_scan", "full_review", "not_mentioned"}
    assert set(DECISION_QUESTIONS["lasting"]["criteria"]) == {"lasting", "just_this_time", "not_stated"}
    assert set(DECISION_QUESTIONS["note_kind"]["criteria"]) == {"rule", "preference"}
    # The model classifies; the note's words come from Harbor's fixed templates, never from the model.
    assert not any("write" in q["instructions"].casefold() for q in DECISION_QUESTIONS.values())
    # No budget, score, price or purchase question is ever asked of the model.
    assert "budget" not in json.dumps(DECISION_QUESTIONS).casefold()


def test_low_gemini_confidence_becomes_a_clarifying_question() -> None:
    reader, _, _ = _gemini_reader(SimpleNamespace(answers=_answers(product="captions", conf=0.51)))
    intent = asyncio.run(reader.read(["something for my workshop recording"]))
    plan = plan_chat(intent)
    assert plan["status"] == "clarify" and plan["clarify"]["slot"] == "product"
    # The buyer's quick answer resolves the slot with full confidence.
    answers = {"product": "captions", "caption_style": "basic"}
    answered = asyncio.run(reader.read(["something for my workshop recording"], answers))
    assert answered.slots["product"] == Slot("captions", 1.0, "you")
    # Gemini was unsure about everything, so Harbor also asks whether this should last.
    assert plan_chat(answered)["clarify"]["slot"] == "lasting"
    answered = asyncio.run(reader.read(["something for my workshop recording"], {**answers, "lasting": "just_this_time"}))
    assert plan_chat(answered)["query"] == "basic captions"


@pytest.mark.parametrize("bad", [
    SimpleNamespace(answers=None),
    SimpleNamespace(answers={**_answers(), "extra": _answers()["product"]}),
    SimpleNamespace(answers={k: v for k, v in _answers().items() if k != "lasting"}),
    SimpleNamespace(answers=_answers(product="pizza")),
    SimpleNamespace(answers={**_answers(), "lasting": {"choice": "forever", "confidence": 0.9}}),
    SimpleNamespace(answers={**_answers(), "note_kind": {"choice": "rule", "confidence": math.nan}}),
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
        answers = _answers(style="basic", lasting="lasting", conf=0.88)
        return httpx2.Response(200, json={"answers": answers, "usage": {"total_output_tokens": 0}})

    client = _real_client_with(handler, monkeypatch)
    reader = IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=lambda _k: client))
    intent = asyncio.run(reader.read(["Plain captions, remember this as my rule, budget 3 credits"]))
    assert intent.parser == GEMINI_MODEL and intent.notice is None
    assert intent.slots["caption_style"] == Slot("basic", 0.88, "gemini")
    assert intent.slots["lasting"] == Slot("lasting", 0.88, "gemini")
    assert intent.budget.value == 3

    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/decisions"
    assert request.headers["x-goog-api-key"] == FAKE_KEY
    body = json.loads(request.content)
    assert set(body) == {"model", "input", "questions"} and body["model"] == "gemini-decision-2"
    assert set(body["questions"]) == set(DECISION_QUESTIONS)
    assert body["questions"]["lasting"]["type"] == "choice"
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


def test_contract_risks_and_review_tiers_by_name_point_to_a_contract_review() -> None:
    for text in [
        "uncapped liability is a deal-breaker, always get a full review",
        "check the indemnity terms",
        "a quick risk scan please",
        "I want a full clause review",
    ]:
        assert keyword_slots(text)["product"].value == "contract_review", text
    # "quick" or "full" alone is not a product: a caption conversation stays captions.
    for text in ["make it quick", "the full thing, max 4 credits", "full captions with speaker names"]:
        assert keyword_slots(text)["product"].value != "contract_review", text
    deal = keyword_slots("uncapped liability is a deal-breaker, always get a full review")
    assert (deal["contract_depth"].value, deal["lasting"].value, deal["note_kind"].value) == ("full_review", "lasting", "rule")
    once = keyword_slots("only for this purchase, go up to 6 credits")
    assert once["lasting"].value == "just_this_time"


def test_parse_dollars_f3_budget_helper_items_line_and_c7_sd8_stores() -> None:
    from market.groceries import USUAL_LIST, parse_items
    from market.intent import SellerFilter, parse_dollars

    # Inclusive dollar parsing (D3), $60.00, fractions, conflicts, bounds.
    assert parse_dollars(["Veggies and fruit for the week, under $60"]).value == 60
    assert parse_dollars(["Under 60."]).value == 60
    assert parse_dollars(["budget $60.00"]).value == 60
    assert parse_dollars(["60 dollars"]).value == 60
    assert parse_dollars(["55 bucks"]).value == 55
    assert parse_dollars(["50 usd"]).value == 50
    assert parse_dollars(["$54.50"]).status == "out_of_range"
    assert parse_dollars(["54.5 dollars"]).status == "out_of_range"
    assert parse_dollars(["$0"]).status == "out_of_range"
    assert parse_dollars(["$120"]).status == "out_of_range"
    assert parse_dollars(["$55 or $60"]) == Budget(None, "conflict", None, (55, 60))
    assert parse_dollars(["under 5 credits"]).status == "none"

    # C7 negatives and SD8 two-word store exclusions / re-inclusions.
    for benign in ("around the corner", "harvest season", "the valley"):
        assert parse_seller_filter(benign) == SellerFilter()
    assert parse_seller_filter("not Corner Fresh and Valley Organics").exclude == ("corner", "valley")
    assert parse_seller_filter("Valley Organics is fine again").include == ("valley",)
    assert parse_seller_filter("Harvest Co-op is fine").include == ("harvest",)

    # Grocery product cues and unsure mixed cues.
    assert keyword_slots("Veggies and fruit for the week, under $60")["product"].value == "groceries"
    assert keyword_slots("Same list, plus avocados. Under $60.")["product"].value == "groceries"
    assert keyword_slots("captions and avocados")["product"].confidence < 0.7

    # V1 + F3: IntentReader sets dollars and line, emitted in to_dict(); plan_chat uses intent.line.
    reader = IntentReader()
    i1 = asyncio.run(reader.read(["Veggies and fruit for the week, under $60"]))
    assert i1.dollars.value == 60 and i1.line == "not_mentioned"
    d1 = i1.to_dict()
    assert d1["dollars"]["value"] == 60 and d1["line"] == "not_mentioned"
    p1 = plan_chat(i1, items=parse_items("Veggies and fruit for the week, under $60"))
    assert p1["status"] == "search" and p1["query"] == "groceries" and p1["budget"] == 60
    assert p1["items"] == list(USUAL_LIST) and p1["line"] is None
    assert "credit" not in p1["reply"].casefold()

    # Budget-only follow-up ("Under 50.") carries grocery product over (F3).
    s1 = FilterState.from_dict(p1["filters"])
    i_follow = asyncio.run(reader.read(["Under 50."]))
    p_follow = plan_chat(i_follow, prior=s1, items=parse_items("Under 50."))
    assert p_follow["status"] == "search" and p_follow["budget"] == 50 and p_follow["refined"] is True

    # Under $60 in a caption conversation sets no credits budget (F3).
    cap_state = FilterState("captions", style="speakers", cap=4)
    i_usd = asyncio.run(reader.read(["Under $60"]))
    p_cap = plan_chat(i_usd, prior=cap_state)
    assert p_cap["status"] == "search" and p_cap["budget"] == 4

    # Both dollar clarify texts (conflict and out of range).
    i_conf = asyncio.run(reader.read(["groceries, $55 or $60"]))
    p_conf = plan_chat(i_conf, items=parse_items("groceries, $55 or $60"))
    assert p_conf["status"] == "clarify" and p_conf["clarify"]["slot"] == "budget"
    assert p_conf["reply"] == "Which budget did you mean: $55 or $60?"
    assert p_conf["clarify"]["options"] == [{"value": 55, "label": "$55"}, {"value": 60, "label": "$60"}]

    i_oor = asyncio.run(reader.read(["groceries under $54.50"]))
    p_oor = plan_chat(i_oor, items=parse_items("groceries under $54.50"))
    assert p_oor["status"] == "clarify" and "whole number of dollars from 1 to 99" in p_oor["reply"]

    # A3b: "Wait, none of this is organic." refines to organic with no note.
    i_a3b = asyncio.run(reader.read(["Wait, none of this is organic."]))
    assert i_a3b.line == "organic"
    p_a3b = plan_chat(i_a3b, prior=s1, items=parse_items("Wait, none of this is organic."))
    assert p_a3b["status"] == "search" and p_a3b["line"] == "organic" and p_a3b["note"] is None
    assert p_a3b["items"] == list(USUAL_LIST)

    # A4: "From now on, my groceries need to be organic." creates the exact note.
    s_a3b = FilterState.from_dict(p_a3b["filters"])
    i_a4 = asyncio.run(reader.read(["From now on, my groceries need to be organic."]))
    p_a4 = plan_chat(i_a4, prior=s_a3b, items=parse_items("From now on, my groceries need to be organic."))
    assert p_a4["note"] is not None and p_a4["note"]["content"] == "Groceries must be organic."

    # A7: "Same list, plus avocados. Under $60." starting from pinned organic rule + last delivered list.
    pinned = {"groceries": FilterState("groceries", line="organic", cap=60, lasting=True)}
    i_a7 = asyncio.run(reader.read(["Same list, plus avocados. Under $60."]))
    p_a7 = plan_chat(i_a7, pinned=pinned, items=parse_items("Same list, plus avocados. Under $60."), usual=USUAL_LIST)
    assert p_a7["items"] == list(USUAL_LIST) + ["avocados"]
    assert p_a7["line"] == "organic" and p_a7["budget"] == 60
    assert (
        "You asked for organic groceries: spinach, carrots, broccoli, tomatoes, apples, bananas, "
        "strawberries and avocados, for at most $60 a week, delivery included."
    ) in p_a7["reply"]
