"""Grocery memory in Cognee: grammars, load-groceries, isolation (I26), F3 reasons (I6), CLI."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from market.__main__ import run_cli
from market.buyer import (
    BUILD_DATASET,
    CONTRACT_OFFERS_DATASET,
    CONTRACT_RULES_DATASET,
    GROCERY_OFFERS_DATASET,
    GROCERY_RULES_DATASET,
    OFFERS_DATASET,
    RULES_DATASET,
    BuyerService,
    EvidenceError,
    decide_grocery_from_records,
    format_grocery_feedback_sentence,
    parse_grocery_offer_record,
    parse_grocery_rule_record,
)
from market.memory import (
    GROCERY_LOADING_MARKER_NAME,
    RULE_REASONS_SESSION,
    MemoryAdapter,
    MemoryError,
    resolve_run_paths,
)
from market.session_memory import CogneeSessionStore
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_session_memory import FakeSessionCognee

REPO_ROOT = Path(__file__).resolve().parent.parent
GROCERIES_FILE = REPO_ROOT / "data" / "groceries.txt"
CONTRACTS_FILE = REPO_ROOT / "data" / "contracts.txt"
SAVED = "2026-12-16T17:00:00Z"
SAVED2 = "2026-12-16T17:05:00Z"
NOTE_ID = "0b7c4a1e-2f3d-4e5f-8a9b-0c1d2e3f4a5b"
F3_V1 = f"F3 v1 Harbor requires organic groceries within 60 dollars for B3, saved {SAVED}, from note {NOTE_ID}."
F3_V2 = (
    f"F3 v2 Harbor requires conventional or organic groceries within 60 dollars for B3, "
    f"replacing v1, saved {SAVED2}."
)


def _clock() -> datetime:
    return datetime(2026, 12, 16, 17, 0, tzinfo=UTC)


def _adapter(
    tmp_path: Path,
    sdk: FakeCogneeSDK,
    *,
    run: str = "grocmem",
    session_store: CogneeSessionStore | None = None,
) -> MemoryAdapter:
    paths = resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "state")})
    return MemoryAdapter(paths, sdk=sdk, clock=_clock, session_store=session_store)


def _loaded(tmp_path: Path, *, with_session: bool = False) -> tuple[MemoryAdapter, FakeCogneeSDK, FakeSessionCognee | None]:
    sdk = FakeCogneeSDK()
    sess_cognee = FakeSessionCognee() if with_session else None
    store = CogneeSessionStore(sdk=sess_cognee) if sess_cognee is not None else None
    adapter = _adapter(tmp_path, sdk, session_store=store)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    asyncio.run(adapter.load_groceries(GROCERIES_FILE))
    return adapter, sdk, sess_cognee


def test_grocery_grammars_and_i4_cap_bound() -> None:
    lines = GROCERIES_FILE.read_text(encoding="utf-8").splitlines()
    offers = [parse_grocery_offer_record(line) for line in lines[:5]]
    assert [(o.record_id, o.seller_id, o.mode, o.distance_tenths, o.delivery) for o in offers] == [
        ("G1", "corner", "conventional", 42, 7),
        ("G2", "greenleaf", "conventional", 11, 3),
        ("G3", "greenleaf", "organic", 11, 3),
        ("G4", "harvest", "organic", 25, 5),
        ("G5", "valley", "organic", 98, 14),
    ]
    brief = parse_grocery_rule_record(lines[5])
    assert (brief.record_id, brief.kind, brief.mode, brief.cap, brief.target_id) == ("B3", "brief", "any", 60, None)

    assert format_grocery_feedback_sentence("organic", 60, max_cap=60, version=1, saved_at=SAVED, note=NOTE_ID) == F3_V1
    assert format_grocery_feedback_sentence("any", 60, max_cap=60, version=2, saved_at=SAVED2) == F3_V2

    r1 = parse_grocery_rule_record(F3_V1)
    assert (r1.record_id, r1.kind, r1.mode, r1.cap, r1.version, r1.note) == ("F3", "feedback", "organic", 60, 1, NOTE_ID)
    r2 = parse_grocery_rule_record(F3_V2)
    assert (r2.record_id, r2.mode, r2.cap, r2.version, r2.replaces) == ("F3", "any", 60, 2, 1)

    # I4: cap exceeding brief cap (61) rejected in formatter and in recall validation.
    with pytest.raises(ValueError):
        format_grocery_feedback_sentence("organic", 61, max_cap=60, version=1, saved_at=SAVED)
    with pytest.raises(ValueError):
        format_grocery_feedback_sentence("speakers", 60, max_cap=60, version=1, saved_at=SAVED)

    bad_cap_f3 = f"F3 v1 Harbor requires organic groceries within 70 dollars for B3, saved {SAVED}."
    with pytest.raises(EvidenceError) as exc_cap:
        decide_grocery_from_records(lines[:5], [lines[5], bad_cap_f3], expected_rule_count=2)
    assert exc_cap.value.code == "invalid_rule_cap"

    # Malformed offer/rule records rejected.
    for bad_offer in (
        "G1 Harvest offers conventional groceries, 4.2 miles away, delivery 7 dollars.",
        "G1 Corner offers organic groceries, 4.2 miles away, delivery 7 dollars.",
        "G1 Corner offers conventional groceries, 9.9 miles away, delivery 7 dollars.",
        "G1 Corner offers conventional groceries, 4.2 miles away, delivery 9 dollars.",
        "M1 Mint offers basic WebVTT for 2 credits.",
    ):
        with pytest.raises(EvidenceError):
            parse_grocery_offer_record(bad_offer)
    for bad_rule in (
        "B1 Harbor needs basic WebVTT within 5 credits.",
        "F3 Harbor requires organic groceries within 60 dollars for B3.",
    ):
        with pytest.raises(EvidenceError):
            parse_grocery_rule_record(bad_rule)

    # Valid decision from records (recalled shape, no credits).
    dec = decide_grocery_from_records(lines[:5], [lines[5], F3_V1], expected_rule_count=2)
    assert dec["status"] == "recalled"
    assert dec["product"] == "groceries"
    assert dec["effective_rule"] == {"mode": "organic", "cap": 60}
    assert dec["selected"] is None and dec["excluded"] == []
    assert len(dec["offers"]) == 5
    assert "credit" not in json.dumps(dec).casefold()


def test_load_groceries_once_guards_and_readiness(tmp_path: Path) -> None:
    # Cannot load groceries before captions.
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk, run="nocap")
    with pytest.raises(MemoryError) as exc_unloaded:
        asyncio.run(adapter.load_groceries(GROCERIES_FILE))
    assert exc_unloaded.value.code == "not_loaded"

    # Normal load once.
    adapter, sdk, _ = _loaded(tmp_path)
    by_name = sdk.datasets_by_name
    assert len({by_name[n] for n in (OFFERS_DATASET, RULES_DATASET, GROCERY_OFFERS_DATASET, GROCERY_RULES_DATASET)}) == 4

    # Second load fails with already_loaded.
    with pytest.raises(MemoryError) as exc_dup:
        asyncio.run(adapter.load_groceries(GROCERIES_FILE))
    assert exc_dup.value.code == "already_loaded"

    # Dirty marker without readiness keys fails with store_not_clean.
    sdk2 = FakeCogneeSDK()
    adapter2 = _adapter(tmp_path, sdk2, run="dirty")
    asyncio.run(adapter2.load_seeds(*_write_seed_files(tmp_path)))
    (adapter2.paths.run_dir / GROCERY_LOADING_MARKER_NAME).write_text("{}", encoding="utf-8")
    with pytest.raises(MemoryError) as exc_dirty:
        asyncio.run(adapter2.load_groceries(GROCERIES_FILE))
    assert exc_dirty.value.code == "store_not_clean"

    # Missing/corrupt seed file fails with invalid_seed_files.
    sdk3 = FakeCogneeSDK()
    adapter3 = _adapter(tmp_path, sdk3, run="badfile")
    asyncio.run(adapter3.load_seeds(*_write_seed_files(tmp_path)))
    with pytest.raises(MemoryError) as exc_missing:
        asyncio.run(adapter3.load_groceries(tmp_path / "missing.txt"))
    assert exc_missing.value.code == "invalid_seed_files"
    incomplete = tmp_path / "incomplete.txt"
    incomplete.write_text("G1 Corner offers conventional groceries, 4.2 miles away, delivery 7 dollars.\n", encoding="utf-8")
    with pytest.raises(MemoryError) as exc_inc:
        asyncio.run(adapter3.load_groceries(incomplete))
    assert exc_inc.value.code == "invalid_seed_files"

    # Readiness all-or-nothing check.
    ready = json.loads(adapter.paths.ready_file.read_text(encoding="utf-8"))
    partial = dict(ready)
    del partial["grocery_expected_rule_count"]
    adapter.paths.ready_file.write_text(json.dumps(partial), encoding="utf-8")
    with pytest.raises(MemoryError) as exc_partial:
        adapter.read_readiness()
    assert exc_partial.value.code == "invalid_readiness"


def test_i26_sd5_dataset_isolation_across_all_products_including_load_build(tmp_path: Path) -> None:
    # Build dataset UUID colliding with contract or grocery dataset UUID is refused at load_build (SD5).
    for idx, colliding_dataset in enumerate(
        (CONTRACT_OFFERS_DATASET, GROCERY_OFFERS_DATASET, GROCERY_RULES_DATASET)
    ):
        sdk = FakeCogneeSDK()
        adapter = _adapter(tmp_path, sdk, run=f"iso{idx}")
        asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
        asyncio.run(adapter.load_contracts(CONTRACTS_FILE))
        asyncio.run(adapter.load_groceries(GROCERIES_FILE))
        # Force BUILD_DATASET to reuse the colliding dataset's UUID.
        sdk.datasets_by_name[BUILD_DATASET] = sdk.datasets_by_name[colliding_dataset]
        with pytest.raises(MemoryError) as exc_iso:
            asyncio.run(adapter.load_build_decision())
        assert exc_iso.value.code == "dataset_isolation_error"

    # Readiness rejects duplicate UUID between contract and grocery datasets.
    sdk_r = FakeCogneeSDK()
    adapter_r = _adapter(tmp_path, sdk_r, run="isoread")
    asyncio.run(adapter_r.load_seeds(*_write_seed_files(tmp_path)))
    asyncio.run(adapter_r.load_contracts(CONTRACTS_FILE))
    asyncio.run(adapter_r.load_groceries(GROCERIES_FILE))
    ready = json.loads(adapter_r.paths.ready_file.read_text(encoding="utf-8"))
    ready["grocery_offers_dataset_id"] = ready["contract_offers_dataset_id"]
    adapter_r.paths.ready_file.write_text(json.dumps(ready), encoding="utf-8")
    with pytest.raises(MemoryError) as exc_dup:
        adapter_r.read_readiness()
    assert exc_dup.value.code == "dataset_isolation_error"


def test_i6_f3_reasons_rule_state_and_pins_truth(tmp_path: Path) -> None:
    adapter, _sdk, sess_cognee = _loaded(tmp_path, with_session=True)
    assert sess_cognee is not None
    service = BuyerService(adapter)

    # Initially B3 (any, 60) with no F3 versions.
    st0 = asyncio.run(adapter.rule_state("groceries"))
    assert st0 == {"brief": {"mode": "any", "cap": 60}, "latest": None}

    taught = {
        "note": NOTE_ID,
        "words": "From now on, my groceries need to be organic.",
        "said_at": "2026-12-16T17:01:00Z",
        "content": "Groceries must be organic.",
    }
    saved = asyncio.run(service.feedback("organic", 60, "groceries", taught=taught))
    assert saved["mutated"] is True
    assert saved["version"] == 1
    assert saved["decision"]["effective_rule"] == {"mode": "organic", "cap": 60}
    f3_rows = [r for r in saved["decision"]["rules"] if r["kind"] == "feedback"]
    assert len(f3_rows) == 1
    assert f3_rows[0]["record_id"] == "F3"
    assert f3_rows[0]["reason"] == {
        "words": "From now on, my groceries need to be organic.",
        "said_at": "2026-12-16T17:01:00Z",
        "note": NOTE_ID,
    }
    (turn,) = sess_cognee.turns[RULE_REASONS_SESSION]
    assert json.loads(turn.context)["rule"] == "F3"

    # Re-recall preserves the F3 reason (I6).
    recalled = asyncio.run(adapter.recall_grocery_evidence(include_graph=False))
    assert recalled["decision"]["rules"][1]["reason"]["words"] == taught["words"]

    st1 = asyncio.run(adapter.rule_state("groceries"))
    assert st1 == {"brief": {"mode": "any", "cap": 60}, "latest": {"mode": "organic", "cap": 60, "version": 1}}

    # pins_truth covers all three products (contract_review not_loaded -> None, groceries loaded with said).
    truth = asyncio.run(service.pins_truth())
    assert set(truth["rules"]) == {"captions", "contract_review", "groceries"}
    assert truth["rules"]["contract_review"] == {"brief": None, "effective": None}
    assert truth["rules"]["groceries"] == {
        "brief": {"mode": "any", "cap": 60},
        "effective": {"mode": "organic", "cap": 60},
        "said": {"words": taught["words"], "at": taught["said_at"]},
    }

    # Unpin / revert back to brief (F3 v2 any within 60).
    reverted = asyncio.run(service.feedback("any", 60, "groceries"))
    assert reverted["mutated"] is True and reverted["version"] == 2
    assert reverted["decision"]["effective_rule"] == {"mode": "any", "cap": 60}


def test_cli_load_groceries_and_feedback_print(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk, run="cligroc")
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))

    rc_load = run_cli(
        ["load-groceries", "--groceries", str(GROCERIES_FILE)],
        adapter_factory=lambda _r: adapter,
    )
    assert rc_load == 0
    out_load = capsys.readouterr().out
    assert "Corner" in out_load and "credit" not in out_load.casefold()

    rc_fb = run_cli(
        ["feedback", "organic", "--cap", "60"],
        adapter_factory=lambda _r: adapter,
    )
    assert rc_fb == 0
    out_fb = capsys.readouterr().out
    assert "organic" in out_fb.casefold() and "credit" not in out_fb.casefold()
