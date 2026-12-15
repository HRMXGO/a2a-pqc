"""Contract review: a second product on the same marketplace.

The review is deterministic and offline (no model calls), so it gives the same
findings every time it runs on stage.
"""

from __future__ import annotations

import copy
import hashlib

import pytest

from market import contract_review as cr
from market.contract_review import (
    CONTRACT_COMPANIES,
    CONTRACT_SELLERS,
    CONTRACT_SERVICE,
    RISK_LEVELS,
    TIERS,
    ReviewError,
    contract_offers,
    load_sample_contract,
    render_review_text,
    review_contract,
    validate_review,
)

SCAN_CHECKS = {"auto_renewal", "uncapped_liability", "one_sided_termination", "governing_law"}
FULL_ONLY = {"overbroad_definition", "missing_exclusions", "perpetual_survival", "one_sided_assignment"}


@pytest.fixture(scope="module")
def sample() -> str:
    return load_sample_contract()


def _by_check(review: dict) -> dict[str, dict]:
    return {f["check"]: f for f in review["findings"]}


def test_sample_contract_is_marked_fictional_sample_data(sample: str) -> None:
    assert sample.startswith("SAMPLE DATA ONLY.")
    assert "not legal advice" in sample
    assert "MUTUAL NON-DISCLOSURE AGREEMENT" in sample
    assert "Quillmoor Analytics, Inc." in sample and "Fernhollow Robotics Ltd." in sample


def test_quick_scan_finds_the_four_headline_risks(sample: str) -> None:
    review = review_contract(sample, "scan")
    found = _by_check(review)
    assert set(found) == SCAN_CHECKS
    assert review["tier"] == "scan"
    assert review["tier_name"] == "Quick risk scan"
    assert review["summary"] is None
    assert review["checks_run"] == 4
    assert review["contract"] == "Mutual Non-Disclosure Agreement"
    assert review["contract_sha256"] == hashlib.sha256(sample.encode("utf-8")).hexdigest()

    renewal = found["auto_renewal"]
    assert renewal["clause"] == "4. Term and Renewal"
    assert renewal["risk"] == "high"
    assert "3 years" in renewal["why"] and "180 days" in renewal["why"]
    assert "renews automatically" in renewal["quote"]

    liability = found["uncapped_liability"]
    assert liability["clause"] == "7. Liability"
    assert liability["risk"] == "high"
    assert "Fernhollow" in liability["why"] and "Quillmoor" in liability["why"]

    termination = found["one_sided_termination"]
    assert termination["clause"] == "5. Termination"
    assert termination["risk"] == "high"
    assert "10 days" in termination["why"] and "90 days" in termination["why"]

    law = found["governing_law"]
    assert law["clause"] == "9. Governing Law"
    assert law["risk"] == "medium"
    assert "Delaware" in law["why"]

    for finding in review["findings"]:
        assert finding["fix"] and finding["why"] and finding["quote"]


def test_full_review_runs_more_checks_and_adds_summary(sample: str) -> None:
    review = review_contract(sample, "full")
    found = _by_check(review)
    assert set(found) == SCAN_CHECKS | FULL_ONLY
    assert review["tier_name"] == "Full clause review"
    assert review["checks_run"] == 8
    assert review["counts"] == {"high": 3, "medium": 4, "low": 1}

    assert found["overbroad_definition"]["clause"] == "2. Confidential Information"
    assert found["missing_exclusions"]["clause"] == "Missing clause"
    assert found["missing_exclusions"]["quote"] == "(no exclusions clause found)"
    assert found["perpetual_survival"]["clause"] == "6. Survival"
    assert found["one_sided_assignment"]["clause"] == "8. Assignment"
    assert found["one_sided_assignment"]["risk"] == "low"

    summary = review["summary"]
    assert isinstance(summary, str)
    assert "8 issues" in summary and "3 high" in summary
    assert "Do not sign as written" in summary
    assert "4. Term and Renewal" in summary


def test_findings_are_ordered_by_risk_then_clause(sample: str) -> None:
    review = review_contract(sample, "full")
    ranks = [RISK_LEVELS.index(f["risk"]) for f in review["findings"]]
    assert ranks == sorted(ranks)
    highs = [f["clause"] for f in review["findings"] if f["risk"] == "high"]
    assert highs == ["4. Term and Renewal", "5. Termination", "7. Liability"]


def test_review_is_deterministic(sample: str) -> None:
    assert review_contract(sample, "full") == review_contract(sample, "full")
    assert review_contract(sample, "scan") == review_contract(sample, "scan")


def test_clean_contract_yields_no_findings_and_a_sign_summary() -> None:
    clean = (
        "MUTUAL NON-DISCLOSURE AGREEMENT\n\n"
        "1. Purpose. The Parties share information to evaluate a project.\n\n"
        "2. Exclusions. Information that is publicly available, already known, or "
        "independently developed is not Confidential Information.\n\n"
        "3. Term. This Agreement lasts two (2) years.\n\n"
        "4. Liability. Each Party's liability is capped at the fees paid.\n"
    )
    review = review_contract(clean, "full")
    assert review["findings"] == []
    assert review["counts"] == {"high": 0, "medium": 0, "low": 0}
    assert "No issues found" in review["summary"]
    assert validate_review(review) == review


def test_mutual_termination_and_short_notice_renewal_are_not_flagged() -> None:
    text = (
        "AGREEMENT\n\n"
        "1. Term and Renewal. This Agreement renews automatically for one (1) year terms "
        "unless a Party gives thirty (30) days' notice.\n\n"
        "2. Termination. Either Party may terminate this Agreement on thirty (30) days' notice.\n"
    )
    review = review_contract(text, "scan")
    assert review["findings"] == []


def test_untitled_contract_and_unparsed_numbers() -> None:
    text = "1. Term and Renewal. This renews automatically each year unless cancelled.\n"
    review = review_contract(text, "scan")
    assert review["contract"] == "Untitled contract"
    renewal = _by_check(review)["auto_renewal"]
    assert renewal["risk"] == "high"
    assert "renews automatically" in renewal["why"]


@pytest.mark.parametrize("tier", ["", "deep", None, 1])
def test_unknown_tier_is_rejected(sample: str, tier) -> None:
    with pytest.raises(ReviewError):
        review_contract(sample, tier)


@pytest.mark.parametrize("text", ["", "   \n ", None, b"bytes", "x" * (cr.MAX_CONTRACT_CHARS + 1)])
def test_bad_contract_text_is_rejected(text) -> None:
    with pytest.raises(ReviewError):
        review_contract(text, "scan")


def test_render_review_text_is_a_readable_table(sample: str) -> None:
    review = review_contract(sample, "full")
    text = render_review_text(review, seller="Cedar Contract Review")
    lines = text.splitlines()
    assert lines[0] == "Full clause review: Mutual Non-Disclosure Agreement"
    assert "Reviewed by Cedar Contract Review" in text
    assert "SAMPLE DATA ONLY" in text
    assert "HIGH" in text and "4. Term and Renewal" in text
    assert "Fix:" in text
    assert "Summary:" in text
    scan_text = render_review_text(review_contract(sample, "scan"))
    assert "Summary:" not in scan_text
    assert "Reviewed by" not in scan_text


def test_validate_review_accepts_real_reviews(sample: str) -> None:
    for tier in TIERS:
        review = review_contract(sample, tier)
        assert validate_review(copy.deepcopy(review)) == review


def _mutations() -> list:
    def drop_key(r):
        del r["summary"]

    def extra_key(r):
        r["extra"] = 1

    def bad_tier(r):
        r["tier"] = "deep"

    def wrong_tier_name(r):
        r["tier_name"] = "Quick risk scan"

    def bad_risk(r):
        r["findings"][0]["risk"] = "critical"

    def finding_extra(r):
        r["findings"][0]["extra"] = "x"

    def long_text(r):
        r["findings"][0]["why"] = "x" * (cr.MAX_FIELD_CHARS + 1)

    def empty_text(r):
        r["findings"][0]["fix"] = " "

    def bad_counts(r):
        r["counts"]["high"] = 99

    def bool_count(r):
        r["checks_run"] = True

    def bad_sha(r):
        r["contract_sha256"] = "zz"

    def full_without_summary(r):
        r["summary"] = None

    def too_many(r):
        r["findings"] = r["findings"] * 10

    def unknown_check(r):
        r["findings"][0]["check"] = "made_up"

    def not_list(r):
        r["findings"] = "none"

    def finding_not_dict(r):
        r["findings"][0] = "x"

    return [
        drop_key, extra_key, bad_tier, wrong_tier_name, bad_risk, finding_extra, long_text,
        empty_text, bad_counts, bool_count, bad_sha, full_without_summary, too_many,
        unknown_check, not_list, finding_not_dict,
    ]


@pytest.mark.parametrize("mutate", _mutations(), ids=lambda f: f.__name__)
def test_validate_review_rejects_tampered_reviews(sample: str, mutate) -> None:
    review = review_contract(sample, "full")
    mutate(review)
    with pytest.raises(ReviewError):
        validate_review(review)


def test_validate_review_rejects_scan_with_summary_and_non_dict(sample: str) -> None:
    review = review_contract(sample, "scan")
    review["summary"] = "Looks fine."
    with pytest.raises(ReviewError):
        validate_review(review)
    with pytest.raises(ReviewError):
        validate_review(["not", "a", "review"])


def test_sellers_offer_contract_review_tiers_with_prices() -> None:
    assert CONTRACT_SERVICE == "Contract review"
    assert set(CONTRACT_SELLERS) == set(CONTRACT_COMPANIES)
    assert 2 <= len(CONTRACT_SELLERS) <= 3
    # No clash with the caption sellers, their offers, or Harbor's memory record IDs.
    assert not set(CONTRACT_SELLERS) & {"mint", "pine", "oak", "broker", "buyer"}
    offer_ids = [oid for tiers in CONTRACT_SELLERS.values() for oid in tiers]
    assert len(offer_ids) == len(set(offer_ids))
    assert not set(offer_ids) & {"M1", "P1", "P2", "O1", "B1", "F1"}
    tiers_seen = set()
    for tiers in CONTRACT_SELLERS.values():
        for offer_id, (tier, credits, description) in tiers.items():
            assert tier in TIERS
            assert type(credits) is int and 1 <= credits <= 99
            assert description
            assert offer_id[0].isupper() and offer_id[1:].isdigit()
            tiers_seen.add(tier)
    assert tiers_seen == set(TIERS)


def test_contract_offers_lists_every_tier_cheapest_first() -> None:
    offers = contract_offers()
    assert [o["credits"] for o in offers] == sorted(o["credits"] for o in offers)
    assert {o["offer_id"] for o in offers} == {
        oid for tiers in CONTRACT_SELLERS.values() for oid in tiers
    }
    first = offers[0]
    assert set(first) == {"seller", "company", "offer_id", "tier", "tier_name", "credits", "description"}
    assert first["company"] == CONTRACT_COMPANIES[first["seller"]]
    assert first["tier_name"] == TIERS[first["tier"]]


def test_long_quotes_are_clipped_and_law_without_waiver_is_explained() -> None:
    long_clause = "x " * 200
    text = (
        "SERVICES AGREEMENT\n\n"
        f"1. Survival. These duties survive indefinitely and {long_clause}apply.\n\n"
        "2. Governing Law. This Agreement is governed by the laws of Ontario, "
        "and its courts have exclusive jurisdiction.\n"
    )
    review = review_contract(text, "full")
    found = _by_check(review)
    assert review["contract"] == "Services Agreement"
    assert found["perpetual_survival"]["quote"].endswith("…")
    assert len(found["perpetual_survival"]["quote"]) <= 260
    assert found["governing_law"]["why"].startswith("Disputes go only to Ontario courts under Ontario law.")
    assert "gives up the right" not in found["governing_law"]["why"]
    assert validate_review(review) == review
