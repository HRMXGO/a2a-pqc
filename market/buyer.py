from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from market.contract_review import CONTRACT_COMPANIES, CONTRACT_SELLERS, CONTRACT_SERVICE
from market.contract_review import TIERS as REVIEW_TIERS

OFFERS_DATASET = "caption_offers_v1"
RULES_DATASET = "harbor_rules_v1"
CONTRACT_OFFERS_DATASET = "contract_offers_v1"
CONTRACT_RULES_DATASET = "contract_rules_v1"
BUILD_DATASET = "caption_build_v1"

BUYER_ID = "harbor"


@dataclass(frozen=True)
class Tier:
    label: str
    mode: str
    credits: int
    description: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class Seller:
    company: str
    service: str
    deliverable_kind: str
    tiers: dict[str, Tier]


# One provisioning registry. Order determines the default loopback port offset.
# Presence in the registry alone does not make an agent discoverable.
SELLER_REGISTRY = {
    "mint": Seller("Mint Captions", "Workshop captions", "webvtt", {
        "M1": Tier("Basic captions", "basic", 2, "Basic WebVTT captions for workshops.", ("webvtt", "basic")),
    }),
    "pine": Seller("Pine Captions", "Workshop captions", "webvtt", {
        "P2": Tier("Basic captions", "basic", 3, "Plain workshop dialogue in WebVTT.", ("webvtt", "basic")),
        "P1": Tier(
            "With speaker names", "speakers", 4, "Workshop WebVTT captions with speaker labels.",
            ("webvtt", "speakers"),
        ),
    }),
    "oak": Seller("Oak Captions", "Workshop captions", "webvtt", {
        "O1": Tier(
            "With speaker names", "speakers", 5, "WebVTT captions identifying the speaker on each cue.",
            ("webvtt", "speakers"),
        ),
    }),
}
# The second product: contract review sellers on the same marketplace. Appended after the
# caption sellers so the caption sellers keep their loopback port offsets.
SELLER_REGISTRY.update({
    sid: Seller(CONTRACT_COMPANIES[sid], CONTRACT_SERVICE, "contract_review", {
        offer_id: Tier(REVIEW_TIERS[mode], mode, credits, description, ("contract", "review", "nda", mode))
        for offer_id, (mode, credits, description) in tiers.items()
    })
    for sid, tiers in CONTRACT_SELLERS.items()
})
VALID_SELLERS = tuple(SELLER_REGISTRY)
OFFER_KINDS = {
    offer_id: seller.deliverable_kind for seller in SELLER_REGISTRY.values() for offer_id in seller.tiers
}
VALID_OFFER_IDS = tuple(offer_id for seller in SELLER_REGISTRY.values() for offer_id in seller.tiers)
if len(set(VALID_OFFER_IDS)) != len(VALID_OFFER_IDS):
    raise ValueError("Tier IDs must be unique across sellers.")

# These two records are the original Cognee bulletin, independent of live listings.
_ID_TO_SELLER = {
    "M1": ("mint", "Mint"),
    "P1": ("pine", "Pine"),
}

SAMPLE_CUES: tuple[dict[str, Any], ...] = (
    {"start_ms": 0, "end_ms": 2000, "speaker": "Ana", "text": "Doors open."},
    {"start_ms": 2000, "end_ms": 4000, "speaker": "Bo", "text": "Welcome."},
)

_FORBIDDEN_MARKERS = ("__node_content_start__", "__node_content_end__", "<|", "|>")
_OFFER_RE = re.compile(
    r"^(M1|P1) (Mint|Pine) offers (basic|speakers) WebVTT for ([1-9][0-9]?) credits\.$"
)
_BRIEF_RE = re.compile(
    r"^B1 Harbor needs (basic|speakers) WebVTT within ([1-9][0-9]?) credits\.$"
)
_FEEDBACK_RE = re.compile(
    r"^F1 Harbor requires (speakers) WebVTT within ([1-9][0-9]?) credits for B1\.$"
)

# Contract review records: the same shape as the caption records, in their own datasets.
# "quick" in memory is the "scan" tier on the Agent Cards.
_CONTRACT_ID_TO_SELLER = {"C1": ("cedar", "Cedar"), "C2": ("cedar", "Cedar"), "W1": ("willow", "Willow")}
_REVIEW_WORD_TO_MODE = {"quick": "scan", "full": "full"}
_CONTRACT_OFFER_RE = re.compile(
    r"^(C1|C2|W1) (Cedar|Willow) offers (quick|full) contract review for ([1-9][0-9]?) credits\.$"
)
_CONTRACT_BRIEF_RE = re.compile(
    r"^B2 Harbor needs a (quick|full) contract review within ([1-9][0-9]?) credits\.$"
)
_CONTRACT_FEEDBACK_RE = re.compile(
    r"^F2 Harbor requires a (full) contract review within ([1-9][0-9]?) credits for B2\.$"
)


class EvidenceError(ValueError):
    """Raised when recalled memory evidence is missing, malformed, or inconsistent."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class OfferRecord:
    record_id: str
    seller_id: str
    seller_name: str
    mode: str
    credits: int
    text: str


@dataclass(frozen=True)
class RuleRecord:
    record_id: str
    kind: str
    mode: str
    cap: int
    target_id: str | None
    text: str


def normalize_record_text(raw: str) -> str:
    if not isinstance(raw, str):
        raise EvidenceError("malformed_evidence", "Memory record must be text.")
    normalized = " ".join(raw.strip().split())
    if not normalized:
        raise EvidenceError("malformed_evidence", "Memory record is empty.")
    for marker in _FORBIDDEN_MARKERS:
        if marker in normalized:
            raise EvidenceError(
                "forbidden_marker",
                "Memory record contains an unexpected system marker.",
            )
    return normalized


def parse_offer_record(raw: str) -> OfferRecord:
    text = normalize_record_text(raw)
    match = _OFFER_RE.fullmatch(text)
    if not match:
        raise EvidenceError(
            "malformed_evidence",
            "Offer record does not match the expected caption offer format.",
        )
    record_id, seller_name, mode, credits_str = match.groups()
    expected_seller_id, expected_name = _ID_TO_SELLER[record_id]
    if seller_name != expected_name:
        raise EvidenceError(
            "malformed_evidence",
            f"Offer ID {record_id} does not match seller {seller_name}.",
        )
    credits = int(credits_str)
    return OfferRecord(
        record_id=record_id,
        seller_id=expected_seller_id,
        seller_name=seller_name,
        mode=mode,
        credits=credits,
        text=text,
    )


def parse_rule_record(raw: str) -> RuleRecord:
    text = normalize_record_text(raw)
    brief_match = _BRIEF_RE.fullmatch(text)
    if brief_match:
        mode, cap_str = brief_match.groups()
        return RuleRecord(
            record_id="B1",
            kind="brief",
            mode=mode,
            cap=int(cap_str),
            target_id=None,
            text=text,
        )
    fb_match = _FEEDBACK_RE.fullmatch(text)
    if fb_match:
        mode, cap_str = fb_match.groups()
        return RuleRecord(
            record_id="F1",
            kind="feedback",
            mode=mode,
            cap=int(cap_str),
            target_id="B1",
            text=text,
        )
    raise EvidenceError(
        "malformed_evidence",
        "Rule record does not match the expected workshop brief or correction format.",
    )


def format_feedback_sentence(mode: str, cap: int, *, max_cap: int = 99) -> str:
    if mode != "speakers":
        raise ValueError("Only 'speakers' corrections are supported.")
    if isinstance(cap, bool) or not isinstance(cap, int):
        raise ValueError("Budget cap must be an integer.")
    if isinstance(max_cap, bool) or not isinstance(max_cap, int) or max_cap < 1 or max_cap > 99:
        raise ValueError("Maximum cap must be between 1 and 99.")
    if cap < 1 or cap > 99 or cap > max_cap:
        raise ValueError(f"Budget cap must be between 1 and {max_cap}.")
    return f"F1 Harbor requires speakers WebVTT within {cap} credits for B1."


def validate_evidence_set(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> tuple[list[OfferRecord], list[RuleRecord]]:
    if isinstance(expected_rule_count, bool) or expected_rule_count not in (1, 2):
        raise EvidenceError(
            "invalid_readiness",
            "Expected rule count must be 1 or 2.",
        )

    offers_by_id: dict[str, OfferRecord] = {}
    for raw in offer_texts:
        rec = parse_offer_record(raw)
        existing = offers_by_id.get(rec.record_id)
        if existing is not None and existing != rec:
            raise EvidenceError(
                "conflicting_evidence",
                f"Conflicting offer records found for {rec.record_id}.",
            )
        offers_by_id[rec.record_id] = rec

    if set(offers_by_id.keys()) != {"M1", "P1"}:
        missing = sorted({"M1", "P1"} - set(offers_by_id.keys()))
        raise EvidenceError(
            "incomplete_evidence",
            f"Missing required offer record(s): {', '.join(missing)}.",
        )

    rules_by_id: dict[str, RuleRecord] = {}
    for raw in rule_texts:
        rec = parse_rule_record(raw)
        existing = rules_by_id.get(rec.record_id)
        if existing is not None and existing != rec:
            raise EvidenceError(
                "conflicting_evidence",
                f"Conflicting rule records found for {rec.record_id}.",
            )
        rules_by_id[rec.record_id] = rec

    if "B1" not in rules_by_id:
        raise EvidenceError(
            "incomplete_evidence",
            "Missing workshop brief record B1.",
        )

    if expected_rule_count == 1 and "F1" in rules_by_id:
        raise EvidenceError(
            "unexpected_evidence",
            "Found unexpected correction F1 when only the base brief was expected.",
        )
    if expected_rule_count == 2 and "F1" not in rules_by_id:
        raise EvidenceError(
            "incomplete_evidence",
            "Expected producer correction F1 is missing from memory.",
        )

    brief = rules_by_id["B1"]
    ordered_rules = [brief]
    if "F1" in rules_by_id:
        feedback = rules_by_id["F1"]
        if feedback.cap > brief.cap:
            raise EvidenceError(
                "invalid_rule_cap",
                f"Correction cap ({feedback.cap}) exceeds workshop brief cap ({brief.cap}).",
            )
        ordered_rules.append(feedback)

    ordered_offers = [offers_by_id["M1"], offers_by_id["P1"]]
    return ordered_offers, ordered_rules


def _assess_offer(
    mode: str,
    credits: int,
    required_mode: str,
    cap: int,
    *,
    lowest_price: int | None = None,
) -> dict[str, Any]:
    """Apply the same policy to recalled offers and live Agent Card tiers."""
    supports_mode = mode == "speakers" or required_mode == "basic"
    within_budget = credits <= cap
    if supports_mode and within_budget:
        status_label = "Available"
        exclusion_reason = None
    elif not supports_mode and not within_budget:
        status_label = "Missing speaker names and over budget"
        exclusion_reason = (
            f"Does not include speaker names and costs {credits} credits (cap is {cap})."
        )
    elif not supports_mode:
        status_label = "Missing speaker names"
        exclusion_reason = "Provides basic captions only; speaker names are required."
    else:
        status_label = "Over budget"
        exclusion_reason = f"Costs {credits} credits, above the {cap}-credit budget."

    assessment: dict[str, Any] = {
        "eligible": supports_mode and within_budget,
        "selected": False,
        "status_label": status_label,
        "exclusion_reason": exclusion_reason,
    }
    if lowest_price is not None:
        breakdown = {
            "style": 40 if supports_mode else 0,
            "budget": 40 if within_budget else 0,
            "price": max(0, 20 - 2 * (credits - lowest_price)),
        }
        assessment.update(breakdown=breakdown, score=sum(breakdown.values()))
    return assessment


def evaluate_offers(
    offers: Sequence[OfferRecord],
    rules: Sequence[RuleRecord],
) -> dict[str, Any]:
    if not rules:
        raise EvidenceError("incomplete_evidence", "No workshop rules supplied.")
    effective_mode = "speakers" if any(r.mode == "speakers" for r in rules) else "basic"
    effective_cap = min(r.cap for r in rules)

    evaluated: list[dict[str, Any]] = []
    eligible_records: list[OfferRecord] = []

    for offer in sorted(offers, key=lambda o: o.seller_id):
        assessment = _assess_offer(offer.mode, offer.credits, effective_mode, effective_cap)
        if assessment["eligible"]:
            eligible_records.append(offer)

        evaluated.append(
            {
                "record_id": offer.record_id,
                "seller_id": offer.seller_id,
                "seller_name": offer.seller_name,
                "mode": offer.mode,
                "credits": offer.credits,
                **assessment,
                "text": offer.text,
            }
        )

    if not eligible_records:
        need_phrase = (
            "speaker-labeled captions" if effective_mode == "speakers" else "basic captions"
        )
        return {
            "status": "refused",
            "reason_code": "no_eligible_seller",
            "summary": (
                f"No hire: neither seller offers {need_phrase} within {effective_cap} credits."
            ),
            "effective_rule": {"mode": effective_mode, "cap": effective_cap},
            "offers": evaluated,
            "rules": [
                {
                    "record_id": r.record_id,
                    "kind": r.kind,
                    "mode": r.mode,
                    "cap": r.cap,
                    "target_id": r.target_id,
                    "text": r.text,
                }
                for r in rules
            ],
            "selected": None,
            "excluded": [dict(o) for o in evaluated],
        }

    winner = min(eligible_records, key=lambda o: (o.credits, o.seller_id))
    selected_entry: dict[str, Any] | None = None
    excluded: list[dict[str, Any]] = []
    for entry in evaluated:
        if entry["seller_id"] == winner.seller_id:
            entry["selected"] = True
            selected_entry = dict(entry)
        else:
            if entry["eligible"]:
                entry["exclusion_reason"] = (
                    f"More expensive than {winner.seller_name} "
                    f"({entry['credits']} vs {winner.credits} credits)."
                )
            excluded.append(dict(entry))

    other_notes = "; ".join(
        f"{e['seller_name']} excluded ({e['status_label'] if not e['eligible'] else 'higher price'})"
        for e in excluded
    )
    summary = (
        f"Selected {winner.seller_name} at {winner.credits} credits for {effective_mode} WebVTT."
    )
    if other_notes:
        summary = f"{summary} {other_notes}."

    return {
        "status": "selected",
        "reason_code": None,
        "summary": summary,
        "effective_rule": {"mode": effective_mode, "cap": effective_cap},
        "offers": evaluated,
        "rules": [
            {
                "record_id": r.record_id,
                "kind": r.kind,
                "mode": r.mode,
                "cap": r.cap,
                "target_id": r.target_id,
                "text": r.text,
            }
            for r in rules
        ],
        "selected": selected_entry,
        "excluded": excluded,
    }


def decide_from_records(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> dict[str, Any]:
    offers, rules = validate_evidence_set(
        offer_texts,
        rule_texts,
        expected_rule_count=expected_rule_count,
    )
    return evaluate_offers(offers, rules)


# --- contract review memory -------------------------------------------------------------

def parse_contract_offer_record(raw: str) -> OfferRecord:
    text = normalize_record_text(raw)
    match = _CONTRACT_OFFER_RE.fullmatch(text)
    if not match:
        raise EvidenceError(
            "malformed_evidence", "Offer record does not match the expected contract offer format."
        )
    record_id, seller_name, word, credits_str = match.groups()
    seller_id, expected_name = _CONTRACT_ID_TO_SELLER[record_id]
    if seller_name != expected_name:
        raise EvidenceError("malformed_evidence", f"Offer ID {record_id} does not match seller {seller_name}.")
    return OfferRecord(
        record_id=record_id,
        seller_id=seller_id,
        seller_name=seller_name,
        mode=_REVIEW_WORD_TO_MODE[word],
        credits=int(credits_str),
        text=text,
    )


def parse_contract_rule_record(raw: str) -> RuleRecord:
    text = normalize_record_text(raw)
    brief = _CONTRACT_BRIEF_RE.fullmatch(text)
    if brief:
        word, cap_str = brief.groups()
        return RuleRecord("B2", "brief", _REVIEW_WORD_TO_MODE[word], int(cap_str), None, text)
    feedback = _CONTRACT_FEEDBACK_RE.fullmatch(text)
    if feedback:
        word, cap_str = feedback.groups()
        return RuleRecord("F2", "feedback", _REVIEW_WORD_TO_MODE[word], int(cap_str), "B2", text)
    raise EvidenceError(
        "malformed_evidence", "Rule record does not match the expected contract brief or correction format."
    )


def format_contract_feedback_sentence(mode: str, cap: int, *, max_cap: int = 99) -> str:
    if mode != "full":
        raise ValueError("Only 'full' contract review corrections are supported.")
    if isinstance(cap, bool) or not isinstance(cap, int):
        raise ValueError("Budget cap must be an integer.")
    if isinstance(max_cap, bool) or not isinstance(max_cap, int) or not 1 <= max_cap <= 99:
        raise ValueError("Maximum cap must be between 1 and 99.")
    if not 1 <= cap <= max_cap:
        raise ValueError(f"Budget cap must be between 1 and {max_cap}.")
    return f"F2 Harbor requires a full contract review within {cap} credits for B2."


def validate_contract_evidence_set(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> tuple[list[OfferRecord], list[RuleRecord]]:
    if isinstance(expected_rule_count, bool) or expected_rule_count not in (1, 2):
        raise EvidenceError("invalid_readiness", "Expected rule count must be 1 or 2.")
    offers_by_id: dict[str, OfferRecord] = {}
    for raw in offer_texts:
        rec = parse_contract_offer_record(raw)
        if offers_by_id.get(rec.record_id, rec) != rec:
            raise EvidenceError("conflicting_evidence", f"Conflicting offer records found for {rec.record_id}.")
        offers_by_id[rec.record_id] = rec
    required = set(_CONTRACT_ID_TO_SELLER)
    if set(offers_by_id) != required:
        missing = sorted(required - set(offers_by_id))
        raise EvidenceError("incomplete_evidence", f"Missing required offer record(s): {', '.join(missing)}.")
    rules_by_id: dict[str, RuleRecord] = {}
    for raw in rule_texts:
        rec = parse_contract_rule_record(raw)
        if rules_by_id.get(rec.record_id, rec) != rec:
            raise EvidenceError("conflicting_evidence", f"Conflicting rule records found for {rec.record_id}.")
        rules_by_id[rec.record_id] = rec
    if "B2" not in rules_by_id:
        raise EvidenceError("incomplete_evidence", "Missing contract brief record B2.")
    if expected_rule_count == 1 and "F2" in rules_by_id:
        raise EvidenceError(
            "unexpected_evidence", "Found unexpected correction F2 when only the contract brief was expected."
        )
    if expected_rule_count == 2 and "F2" not in rules_by_id:
        raise EvidenceError("incomplete_evidence", "Expected contract correction F2 is missing from memory.")
    rules = [rules_by_id["B2"]]
    if "F2" in rules_by_id:
        if rules_by_id["F2"].cap > rules[0].cap:
            raise EvidenceError("invalid_rule_cap", "Correction cap exceeds the contract brief cap.")
        rules.append(rules_by_id["F2"])
    return [offers_by_id[i] for i in sorted(offers_by_id)], rules


def _assess_contract_offer(
    mode: str,
    credits: int,
    required_mode: str,
    cap: int,
    *,
    lowest_price: int | None = None,
) -> dict[str, Any]:
    """The contract rule: a full review covers a quick one; a quick scan cannot stand in for a full one."""
    supports_mode = mode == "full" or required_mode == "scan"
    within_budget = credits <= cap
    if supports_mode and within_budget:
        status_label, reason = "Available", None
    elif not supports_mode and not within_budget:
        status_label = "Quick scan only and over budget"
        reason = f"Quick scan only, and costs {credits} credits (cap is {cap})."
    elif not supports_mode:
        status_label = "Quick scan only"
        reason = "Quick scan only; Harbor now requires a full contract review."
    else:
        status_label, reason = "Over budget", f"Costs {credits} credits, above the {cap}-credit budget."
    assessment: dict[str, Any] = {
        "eligible": supports_mode and within_budget,
        "selected": False,
        "status_label": status_label,
        "exclusion_reason": reason,
    }
    if lowest_price is not None:
        breakdown = {
            "style": 40 if supports_mode else 0,
            "budget": 40 if within_budget else 0,
            "price": max(0, 20 - 2 * (credits - lowest_price)),
        }
        assessment.update(breakdown=breakdown, score=sum(breakdown.values()))
    return assessment


def _rule_rows(rules: Sequence[RuleRecord]) -> list[dict[str, Any]]:
    return [
        {"record_id": r.record_id, "kind": r.kind, "mode": r.mode, "cap": r.cap, "target_id": r.target_id, "text": r.text}
        for r in rules
    ]


def evaluate_contract_offers(offers: Sequence[OfferRecord], rules: Sequence[RuleRecord]) -> dict[str, Any]:
    effective_mode = "full" if any(r.mode == "full" for r in rules) else "scan"
    effective_cap = min(r.cap for r in rules)
    evaluated = [
        {
            "record_id": o.record_id,
            "seller_id": o.seller_id,
            "seller_name": o.seller_name,
            "mode": o.mode,
            "credits": o.credits,
            **_assess_contract_offer(o.mode, o.credits, effective_mode, effective_cap),
            "text": o.text,
        }
        for o in sorted(offers, key=lambda o: (o.credits, o.record_id))
    ]
    eligible = [e for e in evaluated if e["eligible"]]
    winner = eligible[0] if eligible else None
    if winner:
        winner["selected"] = True
        summary = f"Selected {winner['seller_name']} at {winner['credits']} credits for a {REVIEW_TIERS[winner['mode']]}."
    else:
        summary = f"No hire: no seller offers a {REVIEW_TIERS[effective_mode]} within {effective_cap} credits."
    return {
        "status": "selected" if winner else "refused",
        "reason_code": None if winner else "no_eligible_seller",
        "summary": summary,
        "effective_rule": {"mode": effective_mode, "cap": effective_cap},
        "product": "contract_review",
        "offers": evaluated,
        "rules": _rule_rows(rules),
        "selected": dict(winner) if winner else None,
        "excluded": [dict(e) for e in evaluated if e is not winner],
    }


def decide_contract_from_records(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> dict[str, Any]:
    offers, rules = validate_contract_evidence_set(offer_texts, rule_texts, expected_rule_count=expected_rule_count)
    return evaluate_contract_offers(offers, rules)


_SEARCH_FILLERS = frozenset(
    "a an the for in of on to at with my our this some i me please need want looking find "
    "get add create generate buy hire can you video recording recordings".split()
)
_SEARCH_ALIASES = {
    "captions": "caption", "captioning": "caption",
    "subtitle": "caption", "subtitles": "caption", "subtitling": "caption",
    "workshops": "workshop", "vtt": "webvtt", "speaker": "speakers",
    "contracts": "contract", "ndas": "nda", "reviews": "review", "clauses": "clause",
}


def _search_terms(text: str) -> set[str]:
    text = re.sub(r"\bclosed[- ]caption", "caption", text.casefold())
    text = re.sub(r"\bweb[- ]vtt\b", "webvtt", text)
    text = re.sub(r"\bspeaker[- ](?:names?|labels?|labelled|labeled)\b", "speakers", text)
    text = re.sub(r"\b(?:without|no) speakers?\b", "basic", text)
    words = set(re.findall(r"[^\W_]+", text)) - _SEARCH_FILLERS
    return {_SEARCH_ALIASES.get(word, word) for word in words}


def _matches_query(offer: dict[str, Any], terms: set[str]) -> bool:
    # Mentioning an unsupported style in the description cannot confer it.
    if ("speakers" in terms or "basic" in terms) and offer["mode"] not in terms:
        return False
    # Match every meaningful term against this tier's published Agent Card.
    fields = [offer["company"], offer["service"], offer.get("label", ""), offer["description"], *offer["tags"]]
    return bool(terms) and terms <= _search_terms(" ".join(fields))


def _kind(tier: dict[str, Any]) -> str:
    return str(tier.get("deliverable_kind", "webvtt"))


def _product_of(matches: Sequence[dict[str, Any]]) -> str:
    return "contract_review" if matches and all(_kind(t) == "contract_review" for t in matches) else "captions"


def validate_budget(budget: Any) -> int | None:
    """A buyer-stated budget: a whole number of credits from 1 to 99, or None."""
    if budget is None:
        return None
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= 99:
        raise EvidenceError("bad_request", "A budget must be a whole number of credits from 1 to 99.")
    return budget


def validate_expect(expect: Any) -> tuple[str, str, int] | None:
    """The seller, tier and price a voice confirmation named; the purchase must match all three."""
    if expect is None:
        return None
    if (
        not isinstance(expect, Mapping)
        or set(expect) != {"seller_id", "mode", "credits"}
        or not isinstance(expect["seller_id"], str)
        or not isinstance(expect["mode"], str)
        or isinstance(expect["credits"], bool)
        or not isinstance(expect["credits"], int)
    ):
        raise EvidenceError("bad_request", "A confirmed offer needs its seller, tier and price.")
    return expect["seller_id"], expect["mode"], expect["credits"]


def validate_exclude(exclude: Any) -> tuple[str, ...]:
    """Sellers the buyer asked Harbor to leave out: known seller ids, no repeats."""
    if exclude is None:
        return ()
    if (
        not isinstance(exclude, list)
        or len(exclude) > len(VALID_SELLERS)
        or any(not isinstance(sid, str) or sid not in VALID_SELLERS for sid in exclude)
        or len(set(exclude)) != len(exclude)
    ):
        raise EvidenceError("bad_request", "Excluded sellers must be known seller ids, each at most once.")
    return tuple(sorted(exclude))


def _rank_matches(
    memories: dict[str, dict[str, Any]],
    matches: list[dict[str, Any]],
    *,
    offer_id: str | None = None,
    product: str | None = None,
    budget: int | None = None,
    exclude: Sequence[str] = (),
) -> dict[str, Any]:
    """Rank verified live tiers under each product's freshly recalled policy.

    memories maps "captions" and/or "contract_review" to that product's recalled decision.
    A buyer-stated ``budget`` can only tighten each product's cap (the lower of it and the
    rule wins), and ``exclude`` (seller ids) only removes sellers: the score each tier gets is
    unchanged, an excluded tier is just not eligible.
    """
    excluded_sellers = frozenset(exclude)
    product = product or _product_of(matches)
    memory = memories[product]
    bulletin = {
        row["record_id"]: row for recalled in memories.values() for row in recalled["offers"]
    }

    def capped(rule: Mapping[str, Any]) -> int:
        return rule["cap"] if budget is None else min(rule["cap"], budget)

    applied_cap = capped(memory["effective_rule"])
    lowest: dict[str, int] = {}
    for tier in matches:
        kind = _kind(tier)
        lowest[kind] = min(lowest.get(kind, tier["credits"]), tier["credits"])
    offers: list[dict[str, Any]] = []
    for tier in matches:
        # Only M1 and P1 have original bulletin records. Other live tiers
        # remain card-sourced and must satisfy the same recalled policy.
        prior = bulletin.get(tier["record_id"])
        if prior and any(tier[key] != prior[key] for key in ("seller_id", "mode", "credits")):
            raise EvidenceError(
                "conflicting_evidence", "Live offer conflicts with the recalled seller bulletin."
            )
        if _kind(tier) == "contract_review":
            rule = memories["contract_review"]["effective_rule"]
            assessment = _assess_contract_offer(
                tier["mode"], tier["credits"], rule["mode"], capped(rule), lowest_price=lowest["contract_review"]
            )
        else:
            rule = memories["captions"]["effective_rule"]
            assessment = _assess_offer(
                tier["mode"], tier["credits"], rule["mode"], capped(rule), lowest_price=lowest[_kind(tier)]
            )
        if tier["seller_id"] in excluded_sellers:
            assessment.update(
                eligible=False,
                status_label="Excluded by you",
                exclusion_reason=f"You asked Harbor not to hire {tier['seller_name']}.",
            )
        offers.append({
            **tier,
            **assessment,
            "text": prior["text"] if prior else tier["description"],
        })

    offers.sort(key=lambda o: (-o["score"], o["credits"], o["seller_id"], o["record_id"]))
    selected = next(
        (
            o for o in offers
            if o["eligible"] and (offer_id is None or o["record_id"] == offer_id)
        ),
        None,
    )
    if selected:
        selected["selected"] = True
        if _kind(selected) == "contract_review":
            summary = (
                f"Selected {selected['seller_name']} at {selected['credits']} credits "
                f"for a {REVIEW_TIERS[selected['mode']]}."
            )
        else:
            summary = (
                f"Selected {selected['seller_name']} at {selected['credits']} credits "
                f"for {selected['mode']} WebVTT."
            )
    elif offer_id is not None and product == "contract_review":
        summary = "The chosen review is unavailable or outside Harbor's contract rules. No order placed."
    elif product == "contract_review":
        summary = (
            "No contract review meets Harbor's contract rules."
            if budget is None
            else f"No contract review meets Harbor's contract rules within {applied_cap} credits."
        )
    elif offer_id is not None:
        summary = "The chosen offer is unavailable or outside the workshop rules. No order placed."
    elif budget is None:
        summary = "No matching offer meets the workshop rules."
    else:
        summary = f"No matching offer meets the workshop rules within {applied_cap} credits."

    extra: dict[str, Any] = {}
    if excluded_sellers:
        extra["excluded_sellers"] = sorted(excluded_sellers)
    if budget is not None:
        extra["budget"] = {
            "requested": budget,
            "rule_cap": memory["effective_rule"]["cap"],
            "applied": applied_cap,
        }
    return {
        **extra,
        "status": "selected" if selected else "refused",
        "reason_code": None if selected else "no_eligible_seller",
        "summary": summary,
        "effective_rule": memory["effective_rule"],
        "product": product,
        "rules": memory["rules"],
        "offers": offers,
        "selected": selected,
        "excluded": [o for o in offers if not o["selected"]],
    }


# Every reason code the package raises is mapped explicitly (tests/test_errors.py
# enforces it): invalid input 400, busy or ineligible 409, invalid peer 502,
# memory or local service unavailable 503, timeout 504 (v2.1:150).
_ERROR_STATUS_MAP: dict[str, int] = {
    # Invalid client or operator input.
    "bad_request": 400,
    "invalid_feedback": 400,
    "invalid_run_name": 400,
    "invalid_build_excerpt": 400,
    "invalid_seed_files": 400,
    "missing_build_excerpt": 400,
    "auth_required": 400,
    "invalid_role": 400,
    "invalid_order_body": 400,
    "invalid_headers": 400,
    "unauthorized": 401,
    "forbidden_origin": 403,
    "missing_csrf_header": 403,
    # Busy, ineligible or conflicting state.
    "memory_busy": 409,
    "no_eligible_seller": 409,
    "already_loaded": 409,
    "conflicting_correction": 409,
    # Chat conversations and their notes.
    "invalid_session": 400,
    "invalid_note": 400,
    "note_not_found": 404,
    "note_not_usable": 409,
    "offer_changed": 409,
    "session_unavailable": 503,
    "session_write_failed": 503,
    "note_failed": 503,
    "rating_failed": 503,
    "already_initialized": 409,
    "store_not_clean": 409,
    # Invalid peer: seller, relay, A2A, envelope or receipt content.
    "peer_error": 502,
    "peer_exited": 502,
    "port_busy": 502,
    "invalid_receipt": 502,
    "seller_declined": 502,
    "invalid_vtt": 502,
    "invalid_card": 502,
    "tls_error": 502,
    "tls_probe_failed": 502,
    "invalid_json": 502,
    "duplicate_json_key": 502,
    "invalid_utf8": 502,
    "payload_too_large": 502,
    "invalid_rpc": 502,
    "invalid_envelope": 502,
    "invalid_header": 502,
    "invalid_base64": 502,
    "invalid_nonce": 502,
    "invalid_ciphertext": 502,
    "auth_failed": 502,
    "seller_mismatch": 502,
    "direction_mismatch": 502,
    "epoch_mismatch": 502,
    "order_mismatch": 502,
    "replayed_nonce": 502,
    # Memory or local buyer service unavailable (fail closed).
    "memory_unavailable": 503,
    "memory_disconnected": 503,
    "memory_write_failed": 503,
    "not_loaded": 503,
    "invalid_readiness": 503,
    "provider_drift": 503,
    "dataset_isolation_error": 503,
    "missing_api_key": 503,
    "unsafe_env": 503,
    "build_memory_unavailable": 503,
    "graph_unverified": 503,
    "unexpected_dataset": 503,
    "invalid_chunk_entry": 503,
    "malformed_evidence": 503,
    "forbidden_marker": 503,
    "incomplete_evidence": 503,
    "unexpected_evidence": 503,
    "conflicting_evidence": 503,
    "invalid_rule_cap": 503,
    "worker_unavailable": 503,
    "restart_failed": 503,
    "not_initialized": 503,
    "invalid_keys": 503,
    "invalid_key": 503,
    "invalid_certificate": 503,
    "tls_leaf_expired": 503,
    "tls_leaf_expiring": 503,
    # Timeouts.
    "memory_timeout": 504,
    "peer_timeout": 504,
    # Internal.
    "internal_error": 500,
    "not_implemented": 501,
}


def error_http_status(code: str) -> int:
    return _ERROR_STATUS_MAP.get(code, 503)


def error_payload(
    code: str,
    message: str,
    *,
    run: str | None = None,
    pid: int | None = None,
) -> dict[str, Any]:
    return {
        "status": "error",
        "reason_code": code,
        "message": message,
        "http_status": error_http_status(code),
        "run": run,
        "pid": pid,
    }


def _format_vtt_ts(ms: int) -> str:
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def expected_cue_lines(
    mode: str,
    cues: Sequence[dict[str, Any]] = SAMPLE_CUES,
) -> list[dict[str, str]]:
    if mode not in ("basic", "speakers"):
        raise EvidenceError("bad_request", "Caption mode must be 'basic' or 'speakers'.")
    formatted: list[dict[str, str]] = []
    for cue in cues:
        start_ts = _format_vtt_ts(int(cue["start_ms"]))
        end_ts = _format_vtt_ts(int(cue["end_ms"]))
        line = (
            f"{cue['speaker']}: {cue['text']}"
            if mode == "speakers"
            else str(cue["text"])
        )
        formatted.append(
            {
                "timing": f"{start_ts} --> {end_ts}",
                "text": line,
            }
        )
    return formatted


def render_webvtt(
    mode: str,
    cues: Sequence[dict[str, Any]] = SAMPLE_CUES,
) -> str:
    blocks = ["WEBVTT"]
    for item in expected_cue_lines(mode, cues):
        blocks.append(f"{item['timing']}\n{item['text']}")
    return "\n\n".join(blocks) + "\n"


def validate_webvtt(
    vtt_text: str,
    mode: str,
    cues: Sequence[dict[str, Any]] = SAMPLE_CUES,
) -> list[dict[str, str]]:
    if not isinstance(vtt_text, str):
        raise EvidenceError("invalid_vtt", "WebVTT payload must be text.")
    normalized = vtt_text.replace("\r\n", "\n")
    expected_items = expected_cue_lines(mode, cues)
    expected_text = render_webvtt(mode, cues)
    if normalized.strip() != expected_text.strip():
        raise EvidenceError(
            "invalid_vtt",
            "Returned WebVTT cues do not match the ordered workshop lines and caption mode.",
        )
    return expected_items


def _join_names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def build_decision_timeline(
    decision: dict[str, Any],
    timing_ms: dict[str, Any],
    *,
    action: str = "ask",
    order_elapsed_ms: float | None = None,
) -> list[dict[str, Any]]:
    rule = decision["effective_rule"]
    contract = decision.get("product") == "contract_review"
    if contract:
        need = "Full review required" if rule["mode"] == "full" else "Quick review allowed"
        rule_detail = f"{need}, budget cap {rule['cap']} credits."
    elif rule["mode"] == "speakers":
        rule_detail = f"Speaker names needed, budget cap {rule['cap']} credits."
    else:
        rule_detail = f"Basic captions allowed, budget cap {rule['cap']} credits."
    asked = decision.get("budget")
    if asked:
        if asked["requested"] <= asked["rule_cap"]:
            rule_detail += f" You asked to spend at most {asked['requested']} credits."
        else:
            rule_detail += (
                f" You offered up to {asked['requested']} credits, but the rule caps orders at "
                f"{asked['rule_cap']}, so Harbor kept {asked['rule_cap']}."
            )
    left_out = [
        SELLER_REGISTRY[sid].company.split()[0] for sid in decision.get("excluded_sellers", ()) if sid in SELLER_REGISTRY
    ]
    if left_out:
        rule_detail += f" You asked Harbor not to hire {_join_names(left_out)}."
    recall_ms = float(timing_ms.get("recall_ms", 0.0))
    total_ms = float(timing_ms.get("total_ms", recall_ms))

    steps: list[dict[str, Any]] = [
        {
            "step": "Checked memory",
            "detail": (
                "Recalled contract offers and Harbor's contract brief live from Cognee."
                if contract
                else "Recalled seller offers and workshop rules live from Cognee."
            ),
            "elapsed_ms": recall_ms,
            "status": "ok",
        },
        {
            "step": "Found the rule",
            "detail": rule_detail,
            "elapsed_ms": round(max(0.0, total_ms - recall_ms), 2),
            "status": "ok",
        },
    ]

    selected = decision.get("selected")
    if selected is None:
        steps.append(
            {
                "step": "No hire",
                "detail": decision["summary"],
                "elapsed_ms": 0.0,
                "status": "refused",
            }
        )
    elif action in ("buy", "purchase"):
        steps.append(
            {
                "step": f"Hired {selected['seller_name']}",
                "detail": decision["summary"],
                "elapsed_ms": round(float(order_elapsed_ms or 0.0), 2),
                "status": "ok",
            }
        )
    else:
        steps.append(
            {
                "step": f"Best match: {selected['seller_name']}",
                "detail": decision["summary"],
                "elapsed_ms": 0.0,
                "status": "ok",
            }
        )
    return steps


def _job(decision: dict[str, Any]) -> dict[str, Any]:
    job = _rule_job(decision)
    if decision.get("budget"):
        job["request_budget"] = decision["budget"]["requested"]
        job["applied_cap"] = decision["budget"]["applied"]
    if decision.get("excluded_sellers"):
        job["excluded_sellers"] = list(decision["excluded_sellers"])
    return job


def _rule_job(decision: dict[str, Any]) -> dict[str, Any]:
    rule = decision["effective_rule"]
    if decision.get("product") == "contract_review":
        return {
            "title": "Harbor contract review",
            "format": "Contract review",
            "document": "Sample mutual NDA (fictional)",
            "required_mode": rule["mode"],
            "required_label": "Full review required" if rule["mode"] == "full" else "Quick review allowed",
            "budget_cap": rule["cap"],
        }
    return {
        "title": "Harbor Workshop Captions",
        "format": "WebVTT",
        "cue_count": len(SAMPLE_CUES),
        "required_mode": rule["mode"],
        "required_label": "Speaker names needed" if rule["mode"] == "speakers" else "Basic captions",
        "budget_cap": rule["cap"],
    }


def format_decision_response(
    recalled: dict[str, Any],
    *,
    action: str = "ask",
    order_elapsed_ms: float | None = None,
) -> dict[str, Any]:
    decision = recalled["decision"]
    rule = decision["effective_rule"]
    timeline = build_decision_timeline(
        decision,
        recalled["timing_ms"],
        action=action,
        order_elapsed_ms=order_elapsed_ms,
    )
    return {
        "status": decision["status"],
        "reason_code": decision["reason_code"],
        "action": action,
        "run": recalled["run"],
        "pid": recalled["pid"],
        "job": _job(decision),
        "decision": decision,
        "timeline": timeline,
        "evidence": recalled["evidence"],
        "readiness": recalled["readiness"],
        "timing_ms": recalled["timing_ms"],
    }


class BuyerService:
    """Shared buyer controller used by both CLI commands and the web API."""

    def __init__(self, adapter: Any, *, client: Any | None = None) -> None:
        self.adapter = adapter
        self.client = client

    async def load(self, offers_path: Any, brief_path: Any) -> dict[str, Any]:
        return await self.adapter.load_seeds(offers_path, brief_path)

    async def load_contracts(self, contracts_path: Any) -> dict[str, Any]:
        return await self.adapter.load_contracts(contracts_path)

    async def ask(self) -> dict[str, Any]:
        recalled = await self.adapter.recall_evidence(include_graph=True)
        return format_decision_response(recalled, action="ask")

    def _check_connected(self) -> None:
        if self.cutoff:
            raise EvidenceError("memory_disconnected", "Memory disconnected")

    @staticmethod
    def _validate_query(query: str) -> str:
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 120:
            raise EvidenceError("bad_request", "Enter a search query of 1 to 120 characters.")
        return query.strip()

    async def _discover_matches(self, query: str) -> list[dict[str, Any]]:
        self._check_connected()
        if self.client is None:
            raise EvidenceError("peer_error", "Marketplace client is not configured for discovery.")
        live = await self.client.discover()
        self._check_connected()
        terms = _search_terms(query)
        return [tier for tier in live if _matches_query(tier, terms)]

    async def _recall_market(self) -> dict[str, Any]:
        self._check_connected()
        recalled = await self.adapter.recall_evidence(include_graph=True)
        self._check_connected()
        return recalled

    async def _recall_contracts(self) -> dict[str, Any]:
        self._check_connected()
        recalled = await self.adapter.recall_contract_evidence(include_graph=True)
        self._check_connected()
        return recalled

    async def _recall_for(self, kinds: set[str]) -> dict[str, dict[str, Any]]:
        """Recall each product's memory that the live tiers need, captions first."""
        recalled: dict[str, dict[str, Any]] = {}
        if kinds - {"contract_review"}:
            recalled["captions"] = await self._recall_market()
        if "contract_review" in kinds:
            recalled["contract_review"] = await self._recall_contracts()
        return recalled

    async def search(
        self, query: str, *, budget: int | None = None, exclude: list[str] | None = None
    ) -> dict[str, Any]:
        # Import here because the memory adapter itself uses the buyer's parser.
        from market.memory import MemoryError as MarketMemoryError

        query = self._validate_query(query)
        budget = validate_budget(budget)
        excluded = validate_exclude(exclude)
        matches = await self._discover_matches(query)
        if not matches:
            return {"status": "empty", "query": query, "offers": []}
        try:
            recalled = await self._recall_for({_kind(t) for t in matches})
        except MarketMemoryError as exc:
            if exc.code != "not_loaded":
                raise
            self._check_connected()
            return {
                "status": "unscored",
                "reason_code": exc.code,
                "query": query,
                "offers": matches,
            }
        decision = _rank_matches(
            {k: r["decision"] for k, r in recalled.items()}, matches, budget=budget, exclude=excluded
        )
        primary = recalled[decision["product"]]
        response = format_decision_response({**primary, "decision": decision}, action="search")
        return {**response, "query": query}

    async def purchase(
        self,
        query: str,
        offer_id: str,
        *,
        budget: int | None = None,
        exclude: list[str] | None = None,
        expect: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        query = self._validate_query(query)
        budget = validate_budget(budget)
        excluded = validate_exclude(exclude)
        expected = validate_expect(expect)
        if not isinstance(offer_id, str) or not offer_id.strip():
            raise EvidenceError("bad_request", "Choose a specific offer to purchase.")
        # A previous search grants no authority to buy. Recheck the rules
        # before contacting any seller, then verify the exact tier is still live.
        # The offer ID fixes the product, so its own memory is recalled first.
        kind = OFFER_KINDS.get(offer_id, "webvtt")
        product = "contract_review" if kind == "contract_review" else "captions"
        memory = await (self._recall_contracts() if product == "contract_review" else self._recall_market())
        matches = [t for t in await self._discover_matches(query) if _kind(t) == kind]
        decision = _rank_matches(
            {product: memory["decision"]}, matches, offer_id=offer_id, product=product,
            budget=budget, exclude=excluded,
        )
        recalled = {**memory, "decision": decision}
        selected = decision["selected"]
        if selected is None:
            return {**format_decision_response(recalled, action="purchase"), "query": query}
        if expected is not None and (selected["seller_id"], selected["mode"], selected["credits"]) != expected:
            # A voice confirmation names one seller, tier and price: never buy anything else.
            raise EvidenceError(
                "offer_changed", "The offer changed after Harbor read it back, so nothing was bought."
            )
        self._check_connected()
        order = await self.client.execute_order(selected, required_mode=selected["mode"])
        response = format_decision_response(
            recalled, action="purchase", order_elapsed_ms=order["order_elapsed_ms"]
        )
        return {**response, "query": query, "order": order}

    async def buy(self, *, client: Any | None = None) -> dict[str, Any]:
        recalled = await self.adapter.recall_evidence(include_graph=True)
        decision = recalled["decision"]
        if decision["status"] != "selected" or decision["selected"] is None:
            return format_decision_response(recalled, action="buy")
        active_client = client if client is not None else self.client
        if active_client is None:
            raise EvidenceError(
                "peer_error",
                "Marketplace client is not configured for order dispatch.",
            )
        # Recheck the persisted cutoff immediately before any seller contact.
        if self.cutoff:
            raise EvidenceError("memory_disconnected", "Memory disconnected")
        order = await active_client.execute_order(
            decision["selected"],
            required_mode=decision["effective_rule"]["mode"],
        )
        response = format_decision_response(
            recalled,
            action="buy",
            order_elapsed_ms=order["order_elapsed_ms"],
        )
        response["order"] = order
        return response

    async def feedback(self, mode: str, cap: int, product: str = "captions") -> dict[str, Any]:
        if product == "contract_review":
            updated = await self.adapter.record_contract_feedback(mode, cap)
        elif product == "captions":
            updated = await self.adapter.record_feedback(mode, cap)
        else:
            raise EvidenceError("invalid_feedback", "Correction product must be 'captions' or 'contract_review'.")
        response = format_decision_response(updated, action="feedback")
        response["mutated"] = updated.get("mutated", True)
        response["feedback_text"] = updated.get("feedback_text")
        return response

    async def load_build(self) -> dict[str, Any]:
        return await self.adapter.load_build_decision()

    # --- Chat session memory -----------------------------------------------------------

    async def session_read(self, session_id: str) -> dict[str, Any]:
        return await self.adapter.session_read(session_id)

    async def session_write(
        self,
        session_id: str,
        *,
        message: str,
        reply: str,
        filters: dict[str, Any],
        note: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self.adapter.session_write(session_id, message=message, reply=reply, filters=filters, note=note)

    async def note_rate(self, session_id: str, entry_id: str, rating: str) -> dict[str, Any]:
        return await self.adapter.note_rate(session_id, entry_id, rating)

    async def note_permanent(self, session_id: str, entry_id: str) -> dict[str, Any]:
        """Make one confirmed note long-term memory. Runs only on the buyer's click.

        1. The note is confirmed (rated helpful) and copied into its own session.
        2. A speaker-names note also goes through the existing caption correction path (F1),
           and a full-review note through the contract correction path (F2). The deterministic
           ranking reads both. Neither can raise the brief's budget (B1 or B2).
        3. Cognee ``improve(dataset, session_ids=[that session])`` distills it into long-term
           memory (dataset ``harbor_chat_v1``, never the offers or rules datasets).
        Each step reports its own result; a later failure never hides an earlier success.
        """
        from market.chat_session import rule_correction
        from market.memory import MemoryError as MarketMemoryError

        promoted = await self.adapter.note_promote(session_id, entry_id)
        note = promoted["note"]
        outcome: dict[str, Any] = {"note": note, "rule": None, "distill": None, "session": None}
        correction = rule_correction(note["content"])
        if correction is not None:
            try:
                brief_cap = await self.adapter.brief_cap(correction.product)
                cap = brief_cap if correction.cap is None else min(correction.cap, brief_cap)
                updated = await self.feedback(correction.mode, cap, correction.product)
                outcome["rule"] = {
                    "ok": True,
                    "product": correction.product,
                    "mode": correction.mode,
                    "cap": cap,
                    "requested": correction.cap,
                    "brief_cap": brief_cap,
                    "mutated": bool(updated.get("mutated")),
                    "text": updated.get("feedback_text"),
                }
            except (MarketMemoryError, EvidenceError) as exc:
                outcome["rule"] = {
                    "ok": False, "product": correction.product, "code": exc.code, "message": exc.message,
                }
        already = promoted.get("already") or {}
        if already.get("distilled"):
            outcome["distill"] = {"ok": True, "status": "already"}
            outcome["session"] = await self.adapter.session_read(session_id)
            return outcome
        try:
            improved = await self.adapter.session_distill(session_id, entry_id)
            stages = {stage["stage"]: stage for stage in improved["stages"]}
            persisted = stages.get("persist_session_qa", {})
            distilled = stages.get("distill_sessions", {})
            outcome["distill"] = {
                "ok": improved["status"] == "completed" and persisted.get("status") == "completed",
                "status": improved["status"],
                "persisted": persisted.get("status"),
                "distilled": distilled.get("status"),
                "distill_reason": distilled.get("reason"),
                "counts": distilled.get("counts", {}),
            }
        except MarketMemoryError as exc:
            outcome["distill"] = {"ok": False, "code": exc.code, "message": exc.message}
        rule_ok = bool(outcome["rule"] and outcome["rule"]["ok"])
        distill_ok = bool(outcome["distill"]["ok"])
        if rule_ok or distill_ok:
            summary = f"Made permanent: {note['content']}"
            try:
                outcome["session"] = await self.adapter.record_promotion(
                    session_id, entry_id, rule=rule_ok, distilled=distill_ok, summary=summary
                )
            except MarketMemoryError as exc:
                outcome["session_error"] = {"code": exc.code, "message": exc.message}
        return outcome

    async def pins_truth(self, notes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """What pinned notes are checked against: long-term memory, read without the graph.

        For each product, the brief and the rule Harbor follows now (the latest correction, or
        the brief when there is none); for each pinned note, whether it is still confirmed in
        the Cognee session improve() distilled it from.
        """
        from market.memory import MemoryError as MarketMemoryError

        rules: dict[str, Any] = {}
        for product, recall in (
            ("captions", self.adapter.recall_evidence),
            ("contract_review", self.adapter.recall_contract_evidence),
        ):
            try:
                decision = (await recall(include_graph=False))["decision"]
            except (MarketMemoryError, EvidenceError) as exc:
                if exc.code == "not_loaded":
                    # No contract memory in this run: no contract rule can exist.
                    rules[product] = {"brief": None, "effective": None}
                else:
                    rules[product] = {"error": exc.code}
                continue
            brief = next(r for r in decision["rules"] if r["kind"] == "brief")
            effective = decision["effective_rule"]
            rules[product] = {
                "brief": {"mode": brief["mode"], "cap": int(brief["cap"])},
                "effective": {"mode": effective["mode"], "cap": int(effective["cap"])},
            }
        checked = await self.adapter.permanent_notes(notes) if notes else {}
        return {"rules": rules, "notes": checked}

    async def ask_build(self) -> dict[str, Any]:
        return await self.adapter.ask_build_decision()

    @property
    def cutoff(self) -> bool:
        return bool(getattr(self.adapter, "cutoff", False))

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        return self.adapter.set_cutoff(enabled)
