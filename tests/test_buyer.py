from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from market.buyer import (
    OFFERS_DATASET,
    RULES_DATASET,
    EvidenceError,
    OfferRecord,
    RuleRecord,
    decide_from_records,
    evaluate_offers,
    format_feedback_sentence,
    parse_offer_record,
    parse_rule_record,
    validate_evidence_set,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _sample_offer_lines() -> list[str]:
    return [
        line.strip()
        for line in (REPO_ROOT / "data" / "offers.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _sample_brief_lines() -> list[str]:
    return [
        line.strip()
        for line in (REPO_ROOT / "data" / "brief.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_sample_seed_files_parse_cleanly() -> None:
    offers = [parse_offer_record(line) for line in _sample_offer_lines()]
    rules = [parse_rule_record(line) for line in _sample_brief_lines()]

    assert offers == [
        OfferRecord(
            record_id="M1",
            seller_id="mint",
            seller_name="Mint",
            mode="basic",
            credits=2,
            text="M1 Mint offers basic WebVTT for 2 credits.",
        ),
        OfferRecord(
            record_id="P1",
            seller_id="pine",
            seller_name="Pine",
            mode="speakers",
            credits=4,
            text="P1 Pine offers speakers WebVTT for 4 credits.",
        ),
    ]
    assert rules == [
        RuleRecord(
            record_id="B1",
            kind="brief",
            mode="basic",
            cap=5,
            target_id=None,
            text="B1 Harbor needs basic WebVTT within 5 credits.",
        )
    ]


def test_parse_normalizes_whitespace_and_rejects_malformed() -> None:
    parsed = parse_offer_record("  M1   Mint\toffers  basic   WebVTT for 2 credits. \n")
    assert parsed.credits == 2
    assert parsed.text == "M1 Mint offers basic WebVTT for 2 credits."

    bad_offers = [
        "",
        "M1 Pine offers basic WebVTT for 2 credits.",
        "P1 Mint offers speakers WebVTT for 4 credits.",
        "X1 Mint offers basic WebVTT for 2 credits.",
        "M1 Mint offers basic WebVTT for 0 credits.",
        "M1 Mint offers basic WebVTT for 100 credits.",
        "M1 Mint offers basic WebVTT for 02 credits.",
        "M1 Mint offers deluxe WebVTT for 2 credits.",
        "M1 Mint offers basic SRT for 2 credits.",
        "__node_content_start__ M1 Mint offers basic WebVTT for 2 credits.",
        "M1 Mint offers basic WebVTT for 2 credits. extra",
    ]
    for raw in bad_offers:
        with pytest.raises(EvidenceError):
            parse_offer_record(raw)

    bad_rules = [
        "",
        "B1 Harbor needs basic WebVTT within 0 credits.",
        "B1 Harbor needs basic WebVTT within 100 credits.",
        "F1 Harbor requires basic WebVTT within 5 credits for B1.",
        "F1 Harbor requires speakers WebVTT within 5 credits for B2.",
        "F2 Harbor requires speakers WebVTT within 5 credits for B1.",
        "__node_content_start__ B1 Harbor needs basic WebVTT within 5 credits.",
    ]
    for raw in bad_rules:
        with pytest.raises(EvidenceError):
            parse_rule_record(raw)


def test_format_feedback_sentence_bounds() -> None:
    assert (
        format_feedback_sentence("speakers", 5, max_cap=5)
        == "F1 Harbor requires speakers WebVTT within 5 credits for B1."
    )
    assert (
        format_feedback_sentence("speakers", 3, max_cap=5)
        == "F1 Harbor requires speakers WebVTT within 3 credits for B1."
    )
    for bad_mode in ("basic", "", "SPEAKERS"):
        with pytest.raises(ValueError):
            format_feedback_sentence(bad_mode, 5, max_cap=5)
    for bad_cap in (0, -1, 6, 100, True, False):
        with pytest.raises(ValueError):
            format_feedback_sentence("speakers", bad_cap, max_cap=5)  # type: ignore[arg-type]


def test_baseline_harbor_cap_5_chooses_mint_at_2() -> None:
    decision = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=_sample_brief_lines(),
        expected_rule_count=1,
    )
    assert decision["status"] == "selected"
    assert decision["selected"]["seller_id"] == "mint"
    assert decision["selected"]["credits"] == 2
    assert decision["selected"]["mode"] == "basic"
    assert decision["effective_rule"] == {"mode": "basic", "cap": 5}
    by_seller = {o["seller_id"]: o for o in decision["offers"]}
    assert by_seller["mint"]["eligible"] is True
    assert by_seller["mint"]["status_label"] == "Available"
    assert by_seller["pine"]["eligible"] is True
    assert by_seller["pine"]["status_label"] == "Available"


def test_speaker_correction_cap_5_chooses_pine_at_4() -> None:
    f1 = format_feedback_sentence("speakers", 5, max_cap=5)
    decision = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=_sample_brief_lines() + [f1],
        expected_rule_count=2,
    )
    assert decision["status"] == "selected"
    assert decision["selected"]["seller_id"] == "pine"
    assert decision["selected"]["credits"] == 4
    assert decision["selected"]["mode"] == "speakers"
    assert decision["effective_rule"] == {"mode": "speakers", "cap": 5}
    by_seller = {o["seller_id"]: o for o in decision["offers"]}
    assert by_seller["mint"]["eligible"] is False
    assert by_seller["mint"]["status_label"] == "Missing speaker names"
    assert by_seller["pine"]["eligible"] is True
    assert by_seller["pine"]["status_label"] == "Available"


def test_speaker_correction_cap_3_refuses_no_eligible_seller() -> None:
    f1 = format_feedback_sentence("speakers", 3, max_cap=5)
    decision = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=_sample_brief_lines() + [f1],
        expected_rule_count=2,
    )
    assert decision["status"] == "refused"
    assert decision["reason_code"] == "no_eligible_seller"
    assert decision["selected"] is None
    by_seller = {o["seller_id"]: o for o in decision["offers"]}
    assert by_seller["mint"]["eligible"] is False
    assert by_seller["mint"]["status_label"] == "Missing speaker names"
    assert by_seller["pine"]["eligible"] is False
    assert by_seller["pine"]["status_label"] == "Over budget"


def test_missing_f1_when_two_rules_expected_fails_closed() -> None:
    with pytest.raises(EvidenceError) as exc:
        decide_from_records(
            offer_texts=_sample_offer_lines(),
            rule_texts=_sample_brief_lines(),
            expected_rule_count=2,
        )
    assert exc.value.code == "incomplete_evidence"


def test_completeness_rejects_omissions_wrong_domain_conflicts_and_unexpected_f1() -> None:
    offers = _sample_offer_lines()
    brief = _sample_brief_lines()
    f1 = format_feedback_sentence("speakers", 5, max_cap=5)

    # Missing M1 or P1
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set([offers[0]], brief, expected_rule_count=1)
    assert exc.value.code == "incomplete_evidence"

    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set([offers[1]], brief, expected_rule_count=1)
    assert exc.value.code == "incomplete_evidence"

    # Missing B1
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set(offers, [], expected_rule_count=1)
    assert exc.value.code == "incomplete_evidence"

    # Wrong domain (B1 placed in offers)
    with pytest.raises(EvidenceError):
        validate_evidence_set(offers + brief, brief, expected_rule_count=1)

    # Wrong domain (M1 placed in rules)
    with pytest.raises(EvidenceError):
        validate_evidence_set(offers, brief + [offers[0]], expected_rule_count=1)

    # Unexpected F1 when expected_rule_count == 1
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set(offers, brief + [f1], expected_rule_count=1)
    assert exc.value.code == "unexpected_evidence"

    # Conflicting duplicate M1
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set(
            offers + ["M1 Mint offers basic WebVTT for 3 credits."],
            brief,
            expected_rule_count=1,
        )
    assert exc.value.code == "conflicting_evidence"

    # Conflicting duplicate F1
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set(
            offers,
            brief + [f1, format_feedback_sentence("speakers", 3, max_cap=5)],
            expected_rule_count=2,
        )
    assert exc.value.code == "conflicting_evidence"

    # F1 cap higher than B1 cap fails closed
    with pytest.raises(EvidenceError) as exc:
        validate_evidence_set(
            offers,
            brief + ["F1 Harbor requires speakers WebVTT within 9 credits for B1."],
            expected_rule_count=2,
        )
    assert exc.value.code == "invalid_rule_cap"

    # Identical repeats collapse cleanly
    parsed_offers, parsed_rules = validate_evidence_set(
        offers + offers, brief + brief + [f1, f1], expected_rule_count=2
    )
    assert len(parsed_offers) == 2
    assert len(parsed_rules) == 2


def test_modified_prices_and_tie_break_and_exhaustive_eligibility() -> None:
    # Pine cheaper than Mint on basic -> Pine wins
    d1 = decide_from_records(
        offer_texts=[
            "M1 Mint offers basic WebVTT for 5 credits.",
            "P1 Pine offers speakers WebVTT for 3 credits.",
        ],
        rule_texts=["B1 Harbor needs basic WebVTT within 5 credits."],
        expected_rule_count=1,
    )
    assert d1["selected"]["seller_id"] == "pine"

    # Tie at 4 credits on basic -> mint wins lexicographically ("mint" < "pine")
    d2 = decide_from_records(
        offer_texts=[
            "P1 Pine offers speakers WebVTT for 4 credits.",
            "M1 Mint offers basic WebVTT for 4 credits.",
        ],
        rule_texts=["B1 Harbor needs basic WebVTT within 5 credits."],
        expected_rule_count=1,
    )
    assert d2["selected"]["seller_id"] == "mint"

    # Finite-domain enumeration of the 4 eligibility subsets
    b = RuleRecord("B1", "brief", "basic", 5, None, "B1 Harbor needs basic WebVTT within 5 credits.")
    m_cheap = OfferRecord("M1", "mint", "Mint", "basic", 2, "M1 Mint offers basic WebVTT for 2 credits.")
    m_dear = OfferRecord("M1", "mint", "Mint", "basic", 9, "M1 Mint offers basic WebVTT for 9 credits.")
    p_cheap = OfferRecord("P1", "pine", "Pine", "speakers", 4, "P1 Pine offers speakers WebVTT for 4 credits.")
    p_dear = OfferRecord("P1", "pine", "Pine", "speakers", 9, "P1 Pine offers speakers WebVTT for 9 credits.")

    # Neither eligible
    r_none = evaluate_offers([m_dear, p_dear], [b])
    assert r_none["status"] == "refused" and r_none["selected"] is None
    # Mint only
    r_m = evaluate_offers([m_cheap, p_dear], [b])
    assert r_m["selected"]["seller_id"] == "mint"
    # Pine only
    r_p = evaluate_offers([m_dear, p_cheap], [b])
    assert r_p["selected"]["seller_id"] == "pine"
    # Both
    r_both = evaluate_offers([m_cheap, p_cheap], [b])
    assert r_both["selected"]["seller_id"] == "mint"

    # Mint fails both capability AND budget
    f_low = RuleRecord(
        "F1", "feedback", "speakers", 3, "B1", "F1 Harbor requires speakers WebVTT within 3 credits for B1."
    )
    r_both_fail = evaluate_offers([m_dear, p_dear], [b, f_low])
    by_seller = {o["seller_id"]: o for o in r_both_fail["offers"]}
    assert by_seller["mint"]["status_label"] == "Missing speaker names and over budget"
    assert by_seller["pine"]["status_label"] == "Over budget"


def _by_seller(decision: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {o["seller_id"]: o for o in decision["offers"]}


def test_price_exactly_at_cap_is_eligible_and_one_over_is_not_on_b1() -> None:
    brief = ["B1 Harbor needs basic WebVTT within 5 credits."]
    at_cap = decide_from_records(
        [
            "M1 Mint offers basic WebVTT for 5 credits.",
            "P1 Pine offers speakers WebVTT for 9 credits.",
        ],
        brief,
        expected_rule_count=1,
    )
    assert at_cap["status"] == "selected"
    assert at_cap["selected"]["seller_id"] == "mint"
    assert at_cap["selected"]["credits"] == 5
    assert _by_seller(at_cap)["mint"]["eligible"] is True

    over_cap = decide_from_records(
        [
            "M1 Mint offers basic WebVTT for 6 credits.",
            "P1 Pine offers speakers WebVTT for 9 credits.",
        ],
        brief,
        expected_rule_count=1,
    )
    assert over_cap["status"] == "refused"
    assert over_cap["reason_code"] == "no_eligible_seller"
    assert _by_seller(over_cap)["mint"]["eligible"] is False
    assert _by_seller(over_cap)["mint"]["status_label"] == "Over budget"


def test_price_exactly_at_cap_is_eligible_and_one_over_is_not_on_f1() -> None:
    # F1 lowers the cap below B1; Pine priced exactly at the F1 cap must be hired.
    rules = [
        "B1 Harbor needs basic WebVTT within 5 credits.",
        format_feedback_sentence("speakers", 4, max_cap=5),
    ]
    at_cap = decide_from_records(
        [
            "M1 Mint offers basic WebVTT for 2 credits.",
            "P1 Pine offers speakers WebVTT for 4 credits.",
        ],
        rules,
        expected_rule_count=2,
    )
    assert at_cap["effective_rule"] == {"mode": "speakers", "cap": 4}
    assert at_cap["status"] == "selected"
    assert at_cap["selected"]["seller_id"] == "pine"
    assert at_cap["selected"]["credits"] == 4
    assert _by_seller(at_cap)["pine"]["eligible"] is True

    over_cap = decide_from_records(
        [
            "M1 Mint offers basic WebVTT for 2 credits.",
            "P1 Pine offers speakers WebVTT for 5 credits.",
        ],
        rules,
        expected_rule_count=2,
    )
    assert over_cap["status"] == "refused"
    assert over_cap["reason_code"] == "no_eligible_seller"
    assert _by_seller(over_cap)["pine"]["eligible"] is False
    assert _by_seller(over_cap)["pine"]["status_label"] == "Over budget"


def test_speaker_required_brief_without_f1_hires_pine_and_excludes_mint() -> None:
    decision = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=["B1 Harbor needs speakers WebVTT within 5 credits."],
        expected_rule_count=1,
    )
    assert decision["effective_rule"] == {"mode": "speakers", "cap": 5}
    assert decision["status"] == "selected"
    assert decision["selected"]["seller_id"] == "pine"
    assert decision["selected"]["credits"] == 4
    by_seller = _by_seller(decision)
    assert by_seller["mint"]["eligible"] is False
    assert by_seller["mint"]["status_label"] == "Missing speaker names"
    assert by_seller["pine"]["eligible"] is True


def test_speaker_required_brief_with_f1_hires_pine_and_excludes_mint() -> None:
    decision = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=[
            "B1 Harbor needs speakers WebVTT within 5 credits.",
            format_feedback_sentence("speakers", 5, max_cap=5),
        ],
        expected_rule_count=2,
    )
    assert decision["effective_rule"] == {"mode": "speakers", "cap": 5}
    assert decision["status"] == "selected"
    assert decision["selected"]["seller_id"] == "pine"
    assert _by_seller(decision)["mint"]["status_label"] == "Missing speaker names"


def test_speaker_required_brief_refuses_when_pine_is_over_the_cap() -> None:
    # On B1 alone.
    b1_only = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=["B1 Harbor needs speakers WebVTT within 3 credits."],
        expected_rule_count=1,
    )
    # On B1 tightened by F1.
    with_f1 = decide_from_records(
        offer_texts=_sample_offer_lines(),
        rule_texts=[
            "B1 Harbor needs speakers WebVTT within 5 credits.",
            format_feedback_sentence("speakers", 3, max_cap=5),
        ],
        expected_rule_count=2,
    )
    for decision in (b1_only, with_f1):
        assert decision["effective_rule"] == {"mode": "speakers", "cap": 3}
        assert decision["status"] == "refused"
        assert decision["reason_code"] == "no_eligible_seller"
        assert decision["selected"] is None
        by_seller = _by_seller(decision)
        assert by_seller["mint"]["eligible"] is False
        assert by_seller["mint"]["status_label"] == "Missing speaker names"
        assert by_seller["pine"]["eligible"] is False
        assert by_seller["pine"]["status_label"] == "Over budget"


def test_dataset_constants_and_invalid_expected_count() -> None:
    assert OFFERS_DATASET == "caption_offers_v1"
    assert RULES_DATASET == "harbor_rules_v1"
    with pytest.raises(EvidenceError):
        validate_evidence_set(_sample_offer_lines(), _sample_brief_lines(), expected_rule_count=0)
    with pytest.raises(EvidenceError):
        validate_evidence_set(_sample_offer_lines(), _sample_brief_lines(), expected_rule_count=3)


@settings(max_examples=120)
@given(
    data=st.data(),
    m_mode=st.sampled_from(["basic", "speakers"]),
    p_mode=st.sampled_from(["basic", "speakers"]),
    b_mode=st.sampled_from(["basic", "speakers"]),
    b_cap=st.integers(min_value=1, max_value=99),
    use_f1=st.booleans(),
    f_cap_delta=st.integers(min_value=0, max_value=98),
)
def test_property_order_invariance_and_optimality(
    data: st.DataObject,
    m_mode: str,
    p_mode: str,
    b_mode: str,
    b_cap: int,
    use_f1: bool,
    f_cap_delta: int,
) -> None:
    b_text = f"B1 Harbor needs {b_mode} WebVTT within {b_cap} credits."
    rules = [b_text]
    expected_count = 1
    req_mode = b_mode
    eff_cap = b_cap
    if use_f1:
        f_cap = max(1, b_cap - (f_cap_delta % b_cap))
        rules.append(f"F1 Harbor requires speakers WebVTT within {f_cap} credits for B1.")
        expected_count = 2
        req_mode = "speakers"
        eff_cap = min(b_cap, f_cap)

    # Bias prices onto the cap boundary so every run probes cap-1, cap and cap+1.
    near_cap = sorted({max(1, eff_cap - 1), eff_cap, min(99, eff_cap + 1)})
    price = st.one_of(st.sampled_from(near_cap), st.integers(min_value=1, max_value=99))
    m_price = data.draw(price, label="m_price")
    p_price = data.draw(price, label="p_price")
    m_text = f"M1 Mint offers {m_mode} WebVTT for {m_price} credits."
    p_text = f"P1 Pine offers {p_mode} WebVTT for {p_price} credits."

    d_forward = decide_from_records([m_text, p_text], rules, expected_rule_count=expected_count)
    d_reverse = decide_from_records([p_text, m_text], list(reversed(rules)), expected_rule_count=expected_count)

    assert d_forward["status"] == d_reverse["status"]
    assert d_forward["selected"] == d_reverse["selected"]
    assert d_forward["offers"] == d_reverse["offers"]

    # Independent oracle: eligibility computed from the generated inputs, never
    # from the implementation's own flags.
    assert d_forward["effective_rule"] == {"mode": req_mode, "cap": eff_cap}
    inputs = {"mint": (m_mode, m_price), "pine": (p_mode, p_price)}
    expected_eligible = {
        seller_id
        for seller_id, (mode, credits) in inputs.items()
        if (mode == "speakers" or req_mode == "basic") and credits <= eff_cap
    }
    by_seller = _by_seller(d_forward)
    for seller_id in inputs:
        assert by_seller[seller_id]["eligible"] is (seller_id in expected_eligible)

    selected: dict[str, Any] | None = d_forward["selected"]
    if not expected_eligible:
        assert d_forward["status"] == "refused"
        assert d_forward["reason_code"] == "no_eligible_seller"
        assert selected is None
    else:
        expected_winner = min(expected_eligible, key=lambda s: (inputs[s][1], s))
        assert d_forward["status"] == "selected"
        assert selected is not None
        assert selected["seller_id"] == expected_winner
        assert selected["credits"] == inputs[expected_winner][1]


def test_webvtt_rendering_and_strict_validation() -> None:
    from market.buyer import render_webvtt, validate_webvtt

    basic_vtt = render_webvtt("basic")
    assert basic_vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nDoors open.")
    assert "Ana:" not in basic_vtt
    cues_basic = validate_webvtt(basic_vtt, "basic")
    assert len(cues_basic) == 2 and cues_basic[0]["text"] == "Doors open."

    speaker_vtt = render_webvtt("speakers")
    assert "Ana: Doors open." in speaker_vtt and "Bo: Welcome." in speaker_vtt
    cues_sp = validate_webvtt(speaker_vtt, "speakers")
    assert cues_sp[0]["text"] == "Ana: Doors open."

    # Basic output rejected when speaker mode required
    with pytest.raises(EvidenceError) as exc:
        validate_webvtt(basic_vtt, "speakers")
    assert exc.value.code == "invalid_vtt"

    # Extra cue or altered text rejected
    with pytest.raises(EvidenceError):
        validate_webvtt(speaker_vtt + "\n00:00:04.000 --> 00:00:06.000\nExtra.\n", "speakers")
    with pytest.raises(EvidenceError):
        validate_webvtt(123, "basic")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        render_webvtt("deluxe")


def test_cli_end_to_end_offline_and_refusal_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from market.__main__ import run_cli
    from market.buyer import error_http_status
    from market.memory import MemoryAdapter, resolve_run_paths
    from tests.test_memory import FakeCogneeSDK

    assert error_http_status("invalid_feedback") == 400
    assert error_http_status("no_eligible_seller") == 409
    assert error_http_status("invalid_receipt") == 502
    assert error_http_status("memory_disconnected") == 503
    assert error_http_status("memory_timeout") == 504

    offers_file = tmp_path / "offers.txt"
    brief_file = tmp_path / "brief.txt"
    build_file = tmp_path / "build_decision.txt"
    offers_file.write_text(
        "M1 Mint offers basic WebVTT for 2 credits.\n"
        "P1 Pine offers speakers WebVTT for 4 credits.\n",
        encoding="utf-8",
    )
    brief_file.write_text("B1 Harbor needs basic WebVTT within 5 credits.\n", encoding="utf-8")
    build_file.write_text(
        "CHECKPOINT 01M9XPYBVCY5ZFYDPGT8AR18EP: Fail-closed F1 completeness prevents regressing to Mint.\n",
        encoding="utf-8",
    )

    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="clitest", env={"APP_STATE_DIR": str(tmp_path / "st")})
    adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=build_file)

    def _factory(_run: str | None) -> MemoryAdapter:
        return adapter

    # check-config works offline and never exposes secrets
    rc = run_cli(["--json", "check-config"], adapter_factory=_factory)
    assert rc == 0
    cfg = json.loads(capsys.readouterr().out)
    assert cfg["llm_provider"] == "anthropic" and cfg["embedding_dimensions"] == 384

    # ask before load returns exit code 1 with safe error
    assert run_cli(["ask"], adapter_factory=_factory) == 1
    assert "not_loaded" in capsys.readouterr().out

    # load -> ask (Mint at 2)
    assert (
        run_cli(
            ["--json", "load", "--offers", str(offers_file), "--brief", str(brief_file)],
            adapter_factory=_factory,
        )
        == 0
    )
    capsys.readouterr()

    assert run_cli(["ask"], adapter_factory=_factory) == 0
    ask_human = capsys.readouterr().out
    assert "Mint" in ask_human and "memory:" in ask_human

    # feedback speakers --cap 5 -> Pine at 4
    assert run_cli(["--json", "feedback", "speakers", "--cap", "5"], adapter_factory=_factory) == 0
    fb_out = json.loads(capsys.readouterr().out)
    assert fb_out["decision"]["selected"]["seller_id"] == "pine"
    assert fb_out["timeline"][1]["step"] == "Found the rule"

    # load-build + ask-build
    assert (
        run_cli(["--json", "load-build"], adapter_factory=_factory)
        == 0
    )
    capsys.readouterr()
    assert run_cli(["ask-build"], adapter_factory=_factory) == 0
    build_out = capsys.readouterr().out
    assert "01M9XPYBVCY5ZFYDPGT8AR18EP" in build_out

    # Cap 3 in a fresh run -> refusal exit code 2
    sdk2 = FakeCogneeSDK()
    paths2 = resolve_run_paths(run="clirefuse", env={"APP_STATE_DIR": str(tmp_path / "st2")})
    adapter2 = MemoryAdapter(paths2, sdk=sdk2)
    assert (
        run_cli(
            ["load", "--offers", str(offers_file), "--brief", str(brief_file)],
            adapter_factory=lambda _r: adapter2,
        )
        == 0
    )
    capsys.readouterr()
    assert (
        run_cli(
            ["--json", "feedback", "speakers", "--cap", "3"],
            adapter_factory=lambda _r: adapter2,
        )
        == 2
    )
    ref_out = json.loads(capsys.readouterr().out)
    assert ref_out["status"] == "refused" and ref_out["reason_code"] == "no_eligible_seller"
    assert ref_out["timeline"][-1]["step"] == "No hire"

    # Verify committed data/build_decision.txt parses cleanly
    from market.memory import parse_build_excerpt

    raw_excerpt = (REPO_ROOT / "data" / "build_decision.txt").read_text(encoding="utf-8")
    cid, text = parse_build_excerpt(raw_excerpt)
    # Checkpoint of commit e19bd69, whose diff holds the withheld-F1 recall test and
    # the guards (entire checkpoint explain --commit e19bd69). 01M9XPZNB47866NTK3HW3EGTJF
    # is the docs-only P2 report commit aaa3e37 and must not be cited.
    assert cid == "01M9XPYBVCY5ZFYDPGT8AR18EP"
    assert "e19bd69" in text
    assert "COGNEE_ENV_FILE" in text
    assert "incomplete_evidence" in text
    assert "ready.json" in text
    # Only what was actually tried and observed: the .env override was a planned
    # precaution, and no live Cognee remember/recall had been run in Phase 2.
    assert "As the plan expected" in text
    assert "No live" in text
    assert "01M9XPZNB47866NTK3HW3EGTJF" not in raw_excerpt


def test_cli_human_ask_and_feedback_show_returned_source_ids(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from market.__main__ import run_cli
    from market.memory import MemoryAdapter, resolve_run_paths
    from tests.test_memory import FakeCogneeSDK, _write_seed_files

    offers_file, brief_file = _write_seed_files(tmp_path)
    paths = resolve_run_paths(run="clisrc", env={"APP_STATE_DIR": str(tmp_path / "st")})
    adapter = MemoryAdapter(paths, sdk=FakeCogneeSDK())

    def _factory(_run: str | None) -> MemoryAdapter:
        return adapter

    assert run_cli(["load", "--offers", str(offers_file), "--brief", str(brief_file)], adapter_factory=_factory) == 0
    capsys.readouterr()
    ready = json.loads(paths.ready_file.read_text(encoding="utf-8"))
    offers_short = ready["offers_dataset_id"][:8]
    rules_short = ready["rules_dataset_id"][:8]

    def _source_lines(out: str) -> dict[str, str]:
        lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("source ")]
        return {ln.split()[1]: ln for ln in lines}

    # M2: plain `python -m market ask` shows every returned source ID and recall time.
    assert run_cli(["ask"], adapter_factory=_factory) == 0
    ask_out = capsys.readouterr().out
    sources = _source_lines(ask_out)
    assert set(sources) == {"M1", "P1", "B1"}
    assert sources["M1"] == (
        f"source M1 caption_offers_v1 dataset={offers_short} "
        "data=data-caption_offers_v1-0 chunk=chunk-caption_offers_v1-0"
    )
    assert f"caption_offers_v1 dataset={offers_short}" in sources["P1"]
    assert f"harbor_rules_v1 dataset={rules_short}" in sources["B1"]
    assert "elapsed=" in ask_out and " ms" in ask_out

    # The correction is a returned source too.
    assert run_cli(["feedback", "speakers", "--cap", "5"], adapter_factory=_factory) == 0
    fb_sources = _source_lines(capsys.readouterr().out)
    assert set(fb_sources) == {"M1", "P1", "B1", "F1"}
    assert f"harbor_rules_v1 dataset={rules_short}" in fb_sources["F1"]
