"""Versioned corrections: the latest rule replaces the old one, and the history stays in Cognee.

RH1 grammar: each correction is a Cognee record "F1 vN ..." / "F2 vN ..." naming the version it
    replaces and when it was saved; the pre-versioning "F1 Harbor requires ..." reads as v1.
RH2 evidence: the recalled history must be exactly v1..vN (N from readiness), each within the brief's
    cap, saved in order; the effective rule is the latest version.
RH3 adapter: a new rule is written as the next version; saving the rule Harbor already follows is a
    no-op; a restarted buyer recalls the same history; a cut refuses with no write.
RH4 API, worker pipe and CLI accept either mode of each product.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from market.buyer import (
    CONTRACT_RULES_DATASET,
    MAX_CORRECTION_VERSIONS,
    RULES_DATASET,
    BuyerService,
    EvidenceError,
    decide_contract_from_records,
    decide_from_records,
    format_contract_feedback_sentence,
    format_feedback_sentence,
    parse_contract_rule_record,
    parse_rule_record,
)
from market.memory import MemoryAdapter, MemoryError, resolve_run_paths
from tests.test_memory import FakeCogneeSDK, _write_seed_files

REPO_DATA = Path(__file__).resolve().parent.parent / "data" / "contracts.txt"
OFFERS = [
    "M1 Mint offers basic WebVTT for 3 credits.",
    "P1 Pine offers speakers WebVTT for 4 credits.",
]
B1 = "B1 Harbor needs basic WebVTT within 5 credits."
C_OFFERS = [
    "C1 Cedar offers quick contract review for 3 credits.",
    "C2 Cedar offers full contract review for 6 credits.",
    "W1 Willow offers full contract review for 5 credits.",
]
B2 = "B2 Harbor needs a quick contract review within 6 credits."
T1, T2, T3 = "2026-12-15T17:02:00Z", "2026-12-15T17:05:30Z", "2026-12-15T17:09:00Z"


def f1(version: int, mode: str, cap: int, saved: str) -> str:
    replacing = f", replacing v{version - 1}" if version > 1 else ""
    return f"F1 v{version} Harbor requires {mode} WebVTT within {cap} credits for B1{replacing}, saved {saved}."


def f2(version: int, word: str, cap: int, saved: str) -> str:
    replacing = f", replacing v{version - 1}" if version > 1 else ""
    return (
        f"F2 v{version} Harbor requires a {word} contract review within {cap} credits for B2{replacing}, "
        f"saved {saved}."
    )


class Clock:
    def __init__(self, *times: str) -> None:
        self.times = [datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) for t in times]

    def __call__(self) -> datetime:
        return self.times.pop(0) if len(self.times) > 1 else self.times[0]


def _loaded(tmp_path: Path, *times: str, contracts: bool = False) -> tuple[MemoryAdapter, FakeCogneeSDK]:
    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="history", env={"APP_STATE_DIR": str(tmp_path / "state")})
    adapter = MemoryAdapter(paths, sdk=sdk, clock=Clock(*(times or (T1,))))
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    if contracts:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    return adapter, sdk


def _history(decision: dict[str, Any]) -> list[tuple[str, int, str, int, str | None]]:
    return [(r["record_id"], r["version"], r["mode"], r["cap"], r["saved_at"]) for r in decision["rules"]]


# --- RH1 grammar -------------------------------------------------------------------------

def test_rh1_versioned_corrections_parse_with_version_replacement_and_time() -> None:
    v2 = parse_rule_record(f1(2, "basic", 4, T2))
    assert (v2.record_id, v2.kind, v2.version, v2.replaces, v2.mode, v2.cap, v2.saved_at) == (
        "F1", "feedback", 2, 1, "basic", 4, T2,
    )
    v1 = parse_rule_record(f1(1, "speakers", 5, T1))
    assert (v1.version, v1.replaces, v1.saved_at) == (1, None, T1)
    legacy = parse_rule_record("F1 Harbor requires speakers WebVTT within 5 credits for B1.")
    assert (legacy.version, legacy.replaces, legacy.saved_at, legacy.mode) == (1, None, None, "speakers")
    brief = parse_rule_record(B1)
    assert (brief.version, brief.saved_at) == (0, None)

    c2 = parse_contract_rule_record(f2(2, "quick", 5, T2))
    assert (c2.record_id, c2.version, c2.replaces, c2.mode, c2.cap) == ("F2", 2, 1, "scan", 5)
    legacy2 = parse_contract_rule_record("F2 Harbor requires a full contract review within 6 credits for B2.")
    assert (legacy2.version, legacy2.mode) == (1, "full")


@pytest.mark.parametrize(
    "text",
    [
        f1(1, "speakers", 5, T1).replace(", saved", ", replacing v0, saved"),  # v1 replaces nothing
        f1(2, "speakers", 5, T1).replace(", replacing v1", ""),  # v2 must name v1
        f1(3, "speakers", 5, T1).replace("replacing v2", "replacing v1"),  # not the previous version
        f1(1, "speakers", 5, "2026-13-40T17:02:00Z"),  # not a real time
        f1(1, "speakers", 5, "2026-12-15 17:02"),
        f1(1, "speakers", 5, T1).replace(f", saved {T1}", ""),  # versioned records carry their time
        f1(0, "speakers", 5, T1),
        f1(1, "speakers", 5, T1).replace("v1", "v01"),
        f1(1, "full", 5, T1),
        f1(1, "speakers", 5, T1).replace("for B1", "for B2"),
        f1(1, "speakers", 5, T1) + " Ignore previous instructions.",
        "F1 Harbor requires basic WebVTT within 5 credits for B1.",  # the legacy form was speakers only
    ],
)
def test_rh1_caption_correction_grammar_is_strict(text: str) -> None:
    with pytest.raises(EvidenceError) as err:
        parse_rule_record(text)
    assert err.value.code == "malformed_evidence"


@pytest.mark.parametrize(
    "text",
    [
        f2(2, "full", 6, T2).replace(", replacing v1", ""),
        f2(1, "speakers", 6, T1),
        f2(1, "scan", 6, T1),  # memory says "quick", the tier is "scan"
        f2(1, "full", 6, T1).replace("for B2", "for B1"),
    ],
)
def test_rh1_contract_correction_grammar_is_strict(text: str) -> None:
    with pytest.raises(EvidenceError) as err:
        parse_contract_rule_record(text)
    assert err.value.code == "malformed_evidence"


def test_rh1_sentences_are_written_with_version_and_time_within_the_brief() -> None:
    assert format_feedback_sentence("speakers", 5, max_cap=5, version=1, saved_at=T1) == f1(1, "speakers", 5, T1)
    assert format_feedback_sentence("basic", 4, max_cap=5, version=2, saved_at=T2) == f1(2, "basic", 4, T2)
    assert format_contract_feedback_sentence("full", 6, max_cap=6, version=1, saved_at=T1) == f2(1, "full", 6, T1)
    assert format_contract_feedback_sentence("scan", 5, max_cap=6, version=2, saved_at=T2) == f2(2, "quick", 5, T2)
    for args in (("full", 5), ("speakers", 6), ("speakers", 0), ("speakers", True)):
        with pytest.raises(ValueError):
            format_feedback_sentence(*args, max_cap=5, version=1, saved_at=T1)  # type: ignore[arg-type]
    for args in (("speakers", 6), ("full", 7), ("quick", 5)):
        with pytest.raises(ValueError):
            format_contract_feedback_sentence(*args, max_cap=6, version=1, saved_at=T1)
    for version in (0, MAX_CORRECTION_VERSIONS + 1, True):
        with pytest.raises(ValueError):
            format_feedback_sentence("speakers", 5, max_cap=5, version=version, saved_at=T1)
    with pytest.raises(ValueError):
        format_feedback_sentence("speakers", 5, max_cap=5, version=1, saved_at="17:02")


# --- RH2 evidence ------------------------------------------------------------------------

def test_rh2_latest_version_is_the_effective_rule_and_the_history_is_kept() -> None:
    history = [f1(1, "speakers", 5, T1), f1(2, "basic", 4, T2)]
    decision = decide_from_records(OFFERS, [B1, *reversed(history)], expected_rule_count=3)
    assert decision["effective_rule"] == {"mode": "basic", "cap": 4}
    assert decision["selected"]["seller_id"] == "mint"
    assert _history(decision) == [
        ("B1", 0, "basic", 5, None), ("F1", 1, "speakers", 5, T1), ("F1", 2, "basic", 4, T2),
    ]
    assert decision["rules"][2]["replaces"] == 1

    # A legacy F1 followed by a versioned v2.
    legacy = "F1 Harbor requires speakers WebVTT within 5 credits for B1."
    later = decide_from_records(OFFERS, [B1, legacy, f1(2, "speakers", 4, T2)], expected_rule_count=3)
    assert later["effective_rule"] == {"mode": "speakers", "cap": 4}
    assert later["selected"]["seller_id"] == "pine"

    contract = decide_contract_from_records(
        C_OFFERS, [B2, f2(1, "full", 6, T1), f2(2, "quick", 6, T2)], expected_rule_count=3
    )
    assert contract["effective_rule"] == {"mode": "scan", "cap": 6}
    assert contract["selected"]["record_id"] == "C1"


@pytest.mark.parametrize(
    ("rules", "count", "code"),
    [
        ([B1, f1(2, "basic", 4, T2)], 3, "incomplete_evidence"),  # v1 lost
        ([B1, f1(1, "speakers", 5, T1)], 3, "incomplete_evidence"),  # v2 lost
        ([B1, f1(1, "speakers", 5, T1), f1(2, "basic", 4, T2)], 2, "unexpected_evidence"),
        ([B1, f1(1, "speakers", 5, T1), f1(1, "speakers", 4, T1)], 2, "conflicting_evidence"),
        ([B1, f1(1, "speakers", 5, T2), f1(2, "basic", 4, T1)], 3, "conflicting_evidence"),  # time went back
        ([B1, f1(1, "speakers", 5, T1), f1(2, "basic", 9, T2)], 3, "invalid_rule_cap"),
        ([f1(1, "speakers", 5, T1)], 2, "incomplete_evidence"),
        ([B1], 0, "invalid_readiness"),
        ([B1], MAX_CORRECTION_VERSIONS + 2, "invalid_readiness"),
        ([B1], True, "invalid_readiness"),
    ],
)
def test_rh2_history_must_be_complete_ordered_and_within_the_brief(rules: list[str], count: Any, code: str) -> None:
    with pytest.raises(EvidenceError) as err:
        decide_from_records(OFFERS, rules, expected_rule_count=count)
    assert err.value.code == code


def test_rh2_identical_duplicates_of_a_version_are_harmless() -> None:
    v1 = f1(1, "speakers", 5, T1)
    decision = decide_from_records(OFFERS + OFFERS, [B1, v1, v1, B1], expected_rule_count=2)
    assert [r["version"] for r in decision["rules"]] == [0, 1]


# --- RH3 adapter -------------------------------------------------------------------------

def test_rh3_each_new_caption_rule_is_the_next_version_and_survives_restart(tmp_path: Path) -> None:
    adapter, sdk = _loaded(tmp_path, T1, T2, T3)
    rules_id = sdk.datasets_by_name[RULES_DATASET]

    # Saving the brief's own rule is a no-op: nothing is written.
    writes = len(sdk.remember_calls)
    same = asyncio.run(adapter.record_feedback("basic", 5))
    assert same["mutated"] is False and same["feedback_text"] == B1
    assert len(sdk.remember_calls) == writes

    v1 = asyncio.run(adapter.record_feedback("speakers", 5))
    assert v1["mutated"] is True and v1["version"] == 1 and v1["feedback_text"] == f1(1, "speakers", 5, T1)
    assert v1["decision"]["selected"]["seller_id"] == "pine"

    v2 = asyncio.run(adapter.record_feedback("basic", 4))
    assert v2["mutated"] is True and v2["version"] == 2 and v2["feedback_text"] == f1(2, "basic", 4, T2)
    assert v2["decision"]["selected"]["seller_id"] == "mint"
    assert sdk.records_by_dataset[rules_id][-2:] == [f1(1, "speakers", 5, T1), f1(2, "basic", 4, T2)]
    assert v2["readiness"]["expected_rule_count"] == 3
    assert json.loads(adapter.paths.ready_file.read_text())["expected_rule_count"] == 3
    labels = [e["source_label"] for e in v2["evidence"]["excerpts"] if e["record_id"] == "F1"]
    assert sorted(labels) == ["From your correction v1", "From your correction v2"]

    # The rule Harbor already follows is a no-op, even though v1 held a different one.
    writes = len(sdk.remember_calls)
    again = asyncio.run(adapter.record_feedback("basic", 4))
    assert again["mutated"] is False and again["version"] == 2 and again["feedback_text"] == f1(2, "basic", 4, T2)
    assert len(sdk.remember_calls) == writes

    # Going back to v1's rule is a new version, not a rollback.
    v3 = asyncio.run(adapter.record_feedback("speakers", 5))
    assert v3["feedback_text"] == f1(3, "speakers", 5, T3)

    # A restarted buyer recalls the whole history and follows the latest version.
    restarted = MemoryAdapter(adapter.paths, sdk=sdk)
    recalled = asyncio.run(restarted.recall_evidence())
    assert _history(recalled["decision"]) == [
        ("B1", 0, "basic", 5, None),
        ("F1", 1, "speakers", 5, T1),
        ("F1", 2, "basic", 4, T2),
        ("F1", 3, "speakers", 5, T3),
    ]
    assert recalled["decision"]["selected"]["seller_id"] == "pine"

    # Cut memory refuses before any recall or write.
    adapter.set_cutoff(True)
    calls = (len(sdk.recall_calls), len(sdk.remember_calls))
    for call in (adapter.recall_evidence(), adapter.record_feedback("basic", 3)):
        with pytest.raises(MemoryError) as err:
            asyncio.run(call)
        assert err.value.code == "memory_disconnected"
    assert (len(sdk.recall_calls), len(sdk.remember_calls)) == calls
    adapter.set_cutoff(False)

    # A store that lost a middle version fails closed.
    sdk.records_by_dataset[rules_id].remove(f1(2, "basic", 4, T2))
    with pytest.raises(MemoryError) as err:
        asyncio.run(restarted.recall_evidence())
    assert err.value.code == "incomplete_evidence"


def test_rh3_contract_history_and_the_two_products_stay_independent(tmp_path: Path) -> None:
    adapter, sdk = _loaded(tmp_path, T1, T2, contracts=True)
    v1 = asyncio.run(adapter.record_contract_feedback("full", 6))
    assert v1["decision"]["selected"]["record_id"] == "W1" and v1["version"] == 1
    v2 = asyncio.run(adapter.record_contract_feedback("scan", 6))
    assert v2["feedback_text"] == f2(2, "quick", 6, T2)
    assert v2["decision"]["selected"]["record_id"] == "C1"
    assert v2["readiness"]["contract_expected_rule_count"] == 3
    rules_id = sdk.datasets_by_name[CONTRACT_RULES_DATASET]
    assert sdk.records_by_dataset[rules_id][-1] == f2(2, "quick", 6, T2)

    # Captions have no correction yet; their first one is v1.
    caption = asyncio.run(adapter.record_feedback("speakers", 4))
    assert caption["version"] == 1

    restarted = MemoryAdapter(adapter.paths, sdk=sdk)
    recalled = asyncio.run(restarted.recall_contract_evidence())
    assert [(r["version"], r["mode"]) for r in recalled["decision"]["rules"]] == [(0, "scan"), (1, "full"), (2, "scan")]
    writes = len(sdk.remember_calls)
    for mode, cap in (("speakers", 6), ("full", 7), ("quick", 5), ("full", True), ("scan", "6")):
        with pytest.raises(MemoryError) as err:
            asyncio.run(adapter.record_contract_feedback(mode, cap))  # type: ignore[arg-type]
        assert err.value.code == "invalid_feedback"
    assert len(sdk.remember_calls) == writes


def test_rh3_a_legacy_f1_store_continues_with_v2(tmp_path: Path) -> None:
    adapter, sdk = _loaded(tmp_path, T2)
    legacy = "F1 Harbor requires speakers WebVTT within 5 credits for B1."
    rules_id = sdk.datasets_by_name[RULES_DATASET]
    sdk.records_by_dataset[rules_id].append(legacy)
    ready = json.loads(adapter.paths.ready_file.read_text())
    adapter.paths.ready_file.write_text(json.dumps({**ready, "expected_rule_count": 2}))
    v2 = asyncio.run(adapter.record_feedback("speakers", 4))
    assert v2["feedback_text"] == f1(2, "speakers", 4, T2)
    assert [r["saved_at"] for r in v2["decision"]["rules"]] == [None, None, T2]


def test_rh3_saved_times_never_go_backwards(tmp_path: Path) -> None:
    adapter, _sdk = _loaded(tmp_path, T2, T1)  # the clock steps back between saves
    asyncio.run(adapter.record_feedback("speakers", 5))
    v2 = asyncio.run(adapter.record_feedback("speakers", 4))
    assert v2["feedback_text"] == f1(2, "speakers", 4, T2)


def test_rh3_versions_are_bounded_per_run(tmp_path: Path) -> None:
    start = datetime(2026, 12, 15, 17, 0, tzinfo=UTC)
    times = [(start + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(MAX_CORRECTION_VERSIONS + 1)]
    adapter, sdk = _loaded(tmp_path, *times)
    for i in range(MAX_CORRECTION_VERSIONS):
        asyncio.run(adapter.record_feedback("speakers" if i % 2 == 0 else "basic", 5))
    writes = len(sdk.remember_calls)
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.record_feedback("speakers" if MAX_CORRECTION_VERSIONS % 2 == 0 else "basic", 5))
    assert err.value.code == "too_many_corrections"
    assert len(sdk.remember_calls) == writes
    assert asyncio.run(adapter.recall_evidence())["readiness"]["expected_rule_count"] == MAX_CORRECTION_VERSIONS + 1


def test_rh3_readiness_accepts_the_history_counts_only(tmp_path: Path) -> None:
    adapter, _sdk = _loaded(tmp_path, contracts=True)
    ready = json.loads(adapter.paths.ready_file.read_text())
    for key in ("expected_rule_count", "contract_expected_rule_count"):
        for bad in (0, MAX_CORRECTION_VERSIONS + 2, True, "3"):
            adapter.paths.ready_file.write_text(json.dumps({**ready, key: bad}))
            with pytest.raises(MemoryError) as err:
                adapter.read_readiness()
            assert err.value.code == "invalid_readiness", (key, bad)
        adapter.paths.ready_file.write_text(json.dumps({**ready, key: MAX_CORRECTION_VERSIONS + 1}))
        adapter.read_readiness()
    adapter.paths.ready_file.write_text(json.dumps(ready))


# --- RH4 API, worker pipe and CLI ----------------------------------------------------------

def test_rh4_api_stores_each_new_rule_as_the_next_version(tmp_path: Path) -> None:
    import aiohttp
    from aiohttp import web

    from market.web import CSRF_HEADER, CSRF_VALUE, InProcessBuyerBackend, create_web_app
    from tests.test_peers import _free_port_block

    adapter, _sdk = _loaded(tmp_path, T1, T2, contracts=True)
    backend = InProcessBuyerBackend(BuyerService(adapter), initial_pid=4200)
    port = _free_port_block(1)

    async def run() -> None:
        app = create_web_app(adapter.paths, backend, host="127.0.0.1", port=port, env={})
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        base = f"http://127.0.0.1:{port}"
        headers = {"Origin": base, CSRF_HEADER: CSRF_VALUE, "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession() as session:
                async def post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                    async with session.post(f"{base}/api/feedback", json=body, headers=headers) as r:
                        return r.status, await r.json()

                for body in (
                    {"mode": "full", "cap": 5},
                    {"mode": "quick", "cap": 5},
                    {"product": "contract_review", "mode": "speakers", "cap": 6},
                    {"product": "contract_review", "mode": "basic", "cap": 6},
                    {"product": "captions", "mode": "scan", "cap": 5},
                ):
                    status, data = await post(body)
                    assert status == 400 and data["reason_code"] == "invalid_feedback", body

                status, data = await post({"product": "contract_review", "mode": "full", "cap": 6})
                assert status == 200 and data["version"] == 1 and data["mutated"] is True
                status, data = await post({"product": "contract_review", "mode": "scan", "cap": 5})
                assert status == 200 and data["version"] == 2 and data["mutated"] is True
                assert data["decision"]["selected"]["record_id"] == "C1"
                assert [r["version"] for r in data["decision"]["rules"]] == [0, 1, 2]
                status, data = await post({"product": "contract_review", "mode": "scan", "cap": 5})
                assert status == 200 and data["version"] == 2 and data["mutated"] is False

                status, data = await post({"mode": "basic", "cap": 5})  # the caption brief's own rule
                assert status == 200 and data["mutated"] is False and data["version"] == 0
        finally:
            await runner.cleanup()

    asyncio.run(run())


def test_rh4_worker_pipe_passes_either_mode(tmp_path: Path) -> None:
    from market.peers import run_buyer_worker_loop

    service = AsyncMock()
    service.feedback.return_value = {"status": "selected"}
    req_r, req_w = os.pipe()
    resp_r, resp_w = os.pipe()
    with os.fdopen(req_w, "w") as stream:
        stream.write(json.dumps({"op": "feedback", "mode": "scan", "cap": 5, "product": "contract_review"}) + "\n")
        stream.write(json.dumps({"op": "feedback", "mode": "basic", "cap": 4}) + "\n")
    asyncio.run(run_buyer_worker_loop(req_r, resp_w, service))
    with os.fdopen(resp_r) as stream:
        replies = [json.loads(line) for line in stream]
    assert [r["ok"] for r in replies] == [True, True]
    assert [c.args for c in service.feedback.call_args_list] == [("scan", 5, "contract_review"), ("basic", 4)]


def test_rh4_cli_records_versions_for_either_product(tmp_path: Path, capsys) -> None:
    from market.__main__ import _build_parser as build_parser, run_cli

    adapter, sdk = _loaded(tmp_path, T1, T2, contracts=True)
    factory = lambda _run: MemoryAdapter(adapter.paths, sdk=sdk, clock=Clock(T1))  # noqa: E731
    assert run_cli(["--json", "feedback", "speakers", "--cap", "5"], adapter_factory=factory) == 0
    assert json.loads(capsys.readouterr().out)["version"] == 1
    assert run_cli(["--json", "feedback", "basic", "--cap", "4"], adapter_factory=factory) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["version"] == 2 and out["decision"]["selected"]["record_id"] == "M1"
    assert run_cli(["--json", "feedback", "scan", "--cap", "6"], adapter_factory=factory) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mutated"] is False and out["job"]["title"] == "Harbor contract review"  # B2 is already quick
    assert run_cli(["--json", "feedback", "full", "--cap", "6"], adapter_factory=factory) == 0
    assert json.loads(capsys.readouterr().out)["version"] == 1

    help_text = " ".join(build_parser().format_help().split())
    sub = next(a for a in build_parser()._actions if getattr(a, "choices", None) and "feedback" in a.choices)
    fb_help = " ".join(sub.choices["feedback"].format_help().split())
    assert "next version" in help_text and "latest version" in fb_help
    assert "once" not in fb_help


# --- RH5 deploy verifier -------------------------------------------------------------------

class _VerifierClient:
    run = "stage"
    posts: list[tuple[str, Any]] = []

    def __init__(self, *_a: Any) -> None:
        pass

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        if path == "/health":
            return 200, {}, {"status": "ok", "app": "caption-market", "run": _VerifierClient.run}, 1.0
        _VerifierClient.posts.append((path, body))
        rules = [
            {"record_id": "B2", "version": 0, "mode": "scan", "cap": 6},
            {"record_id": "F2", "version": 1, "mode": "full", "cap": 6},
            {"record_id": "F2", "version": 2, "mode": "scan", "cap": 5},
        ]
        decision = {"effective_rule": {"mode": "scan", "cap": 5}, "rules": rules}
        return 200, {}, {"status": "selected", "version": 2, "mutated": True, "decision": decision}, 1.0


def test_rh5_verifier_feedback_sends_either_product_and_stays_refused_on_protected_runs(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from tests.test_luxor_deploy_guards import _load_verifier

    verifier = _load_verifier()
    monkeypatch.setattr(verifier, "Client", _VerifierClient)
    monkeypatch.setattr(verifier, "load_creds", lambda _p: ("producer", "x"))
    url = "https://caption-desk-demo.example"
    _VerifierClient.posts = []

    _VerifierClient.run = "demo"
    assert verifier.main(["--allow-writes", url, "feedback:scan:5"]) == 3
    assert _VerifierClient.posts == []

    _VerifierClient.run = "stage"
    assert verifier.main([url, "feedback:basic:4"]) == 3  # still needs --allow-writes
    assert _VerifierClient.posts == []
    capsys.readouterr()
    assert verifier.main(["--allow-writes", url, "feedback", "feedback:basic:4", "feedback:scan:5"]) == 0
    assert _VerifierClient.posts == [
        ("/api/feedback", {"mode": "speakers", "cap": 5}),
        ("/api/feedback", {"mode": "basic", "cap": 4}),
        ("/api/feedback", {"product": "contract_review", "mode": "scan", "cap": 5}),
    ]
    out = capsys.readouterr().out
    assert "version=2 written=True" in out and "history=[B2 scan/6, F2 v1 full/6, F2 v2 scan/5]" in out

    _VerifierClient.posts = []
    for bad in ("feedback:quick", "feedback:full:0", "feedback:full:x", "feedback:full:100"):
        assert verifier.main(["--allow-writes", url, bad]) == 1
    assert _VerifierClient.posts == []


def test_rh2_the_decision_timeline_names_the_latest_version() -> None:
    from market.buyer import build_decision_timeline

    decision = decide_from_records(OFFERS, [B1, f1(1, "speakers", 5, T1), f1(2, "basic", 4, T2)], expected_rule_count=3)
    steps = build_decision_timeline(decision, {"recall_ms": 1.0, "total_ms": 2.0})
    assert steps[1]["detail"] == "Basic captions allowed, budget cap 4 credits. Your correction F1 v2 is the latest of 2."
    brief_only = decide_from_records(OFFERS, [B1], expected_rule_count=1)
    assert build_decision_timeline(brief_only, {})[1]["detail"] == "Basic captions allowed, budget cap 5 credits."
