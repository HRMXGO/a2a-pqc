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


def test_dataset_constants_and_invalid_expected_count() -> None:
    assert OFFERS_DATASET == "caption_offers_v1"
    assert RULES_DATASET == "harbor_rules_v1"
    with pytest.raises(EvidenceError):
        validate_evidence_set(_sample_offer_lines(), _sample_brief_lines(), expected_rule_count=0)
    with pytest.raises(EvidenceError):
        validate_evidence_set(_sample_offer_lines(), _sample_brief_lines(), expected_rule_count=3)


@settings(max_examples=120)
@given(
    m_price=st.integers(min_value=1, max_value=99),
    p_price=st.integers(min_value=1, max_value=99),
    m_mode=st.sampled_from(["basic", "speakers"]),
    p_mode=st.sampled_from(["basic", "speakers"]),
    b_cap=st.integers(min_value=1, max_value=99),
    use_f1=st.booleans(),
    f_cap_delta=st.integers(min_value=0, max_value=98),
)
def test_property_order_invariance_and_optimality(
    m_price: int,
    p_price: int,
    m_mode: str,
    p_mode: str,
    b_cap: int,
    use_f1: bool,
    f_cap_delta: int,
) -> None:
    m_text = f"M1 Mint offers {m_mode} WebVTT for {m_price} credits."
    p_text = f"P1 Pine offers {p_mode} WebVTT for {p_price} credits."
    b_text = f"B1 Harbor needs basic WebVTT within {b_cap} credits."
    rules = [b_text]
    expected_count = 1
    req_mode = "basic"
    eff_cap = b_cap
    if use_f1:
        f_cap = max(1, b_cap - (f_cap_delta % b_cap))
        rules.append(f"F1 Harbor requires speakers WebVTT within {f_cap} credits for B1.")
        expected_count = 2
        req_mode = "speakers"
        eff_cap = min(b_cap, f_cap)

    d_forward = decide_from_records([m_text, p_text], rules, expected_rule_count=expected_count)
    d_reverse = decide_from_records([p_text, m_text], list(reversed(rules)), expected_rule_count=expected_count)

    assert d_forward["status"] == d_reverse["status"]
    assert d_forward["selected"] == d_reverse["selected"]
    assert d_forward["offers"] == d_reverse["offers"]

    # Check optimality & soundness invariant
    selected: dict[str, Any] | None = d_forward["selected"]
    eligible = [o for o in d_forward["offers"] if o["eligible"]]
    if not eligible:
        assert d_forward["status"] == "refused"
        assert selected is None
    else:
        assert d_forward["status"] == "selected"
        assert selected is not None
        assert selected["credits"] <= eff_cap
        if req_mode == "speakers":
            assert selected["mode"] == "speakers"
        for other in eligible:
            assert (selected["credits"], selected["seller_id"]) <= (
                other["credits"],
                other["seller_id"],
            )
