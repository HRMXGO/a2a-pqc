from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence

from market.contract_review import CONTRACT_COMPANIES, CONTRACT_SELLERS, CONTRACT_SERVICE
from market.contract_review import TIERS as REVIEW_TIERS
from market.groceries import (
    GROCERY_SELLERS,
    GROCERY_SERVICE,
    ITEMS as GROCERY_ITEMS,
    LINE_LABELS,
    STORES,
    USUAL_LIST,
    WEEKS as GROCERY_WEEKS,
    canonical_items as canonical_grocery_items,
    quote as grocery_quote,
    week_of as grocery_week_of,
)

OFFERS_DATASET = "caption_offers_v1"
RULES_DATASET = "harbor_rules_v1"
CONTRACT_OFFERS_DATASET = "contract_offers_v1"
CONTRACT_RULES_DATASET = "contract_rules_v1"
GROCERY_OFFERS_DATASET = "grocery_offers_v1"
GROCERY_RULES_DATASET = "grocery_rules_v1"
BUILD_DATASET = "caption_build_v1"

BUYER_ID = "harbor"


@dataclass(frozen=True)
class Tier:
    label: str
    mode: str
    credits: int | None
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
# The third product: weekly grocery selling agents. Appended after willow so caption and
# contract sellers keep their loopback port offsets.
SELLER_REGISTRY.update({
    sid: Seller(STORES[sid].company, GROCERY_SERVICE, "grocery_basket", {
        offer_id: Tier(LINE_LABELS[line], line, None, description, ("groceries", "produce", line))
        for offer_id, (line, description) in tiers.items()
    })
    for sid, tiers in GROCERY_SELLERS.items()
})
KIND_PRODUCTS: dict[str, str] = {
    "webvtt": "captions",
    "contract_review": "contract_review",
    "grocery_basket": "groceries",
}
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
# Corrections are versioned (README "Rule history"): each new rule is the next version of F1
# (captions) or F2 (contract review). It names the version it replaces and when it was saved, and the
# latest version is the rule Harbor follows. The brief stays the base and its cap the ceiling. The
# pre-versioning form "F1 Harbor requires speakers ..." (no version, no time) still reads as v1.
# A version taught in the chat ends with ", from note <id>": the Cognee note it came from. The
# record carries only that id; the buyer's own words are kept beside it in Cognee session memory
# (README "Why each rule changed"), so no free text ever enters the rules dataset.
MAX_CORRECTION_VERSIONS = 20
_SAVED_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
NOTE_ID_PATTERN = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
NOTE_ID_RE = re.compile(NOTE_ID_PATTERN)
_VERSIONED = (
    r"(?:, replacing v([1-9][0-9]?))?, saved (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)"
    r"(?:, from note (" + NOTE_ID_PATTERN + r"))?\.$"
)
_FEEDBACK_RE = re.compile(
    r"^F1 Harbor requires (speakers) WebVTT within ([1-9][0-9]?) credits for B1\.$"
)
_FEEDBACK_V_RE = re.compile(
    r"^F1 v([1-9][0-9]?) Harbor requires (basic|speakers) WebVTT within ([1-9][0-9]?) credits for B1" + _VERSIONED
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
_CONTRACT_FEEDBACK_V_RE = re.compile(
    r"^F2 v([1-9][0-9]?) Harbor requires a (quick|full) contract review within ([1-9][0-9]?) credits for B2"
    + _VERSIONED
)
_MODE_TO_REVIEW_WORD = {mode: word for word, mode in _REVIEW_WORD_TO_MODE.items()}

# Grocery records: static store/line traits + weekly dollar brief and versioned F3 rules.
_GROCERY_ID_TO_SELLER = {
    offer_id: (sid, STORES[sid].company.split()[0])
    for sid, tiers in GROCERY_SELLERS.items()
    for offer_id in tiers
}
_GROCERY_WORD_TO_MODE = {"conventional or organic": "any", "organic": "organic"}
_MODE_TO_GROCERY_WORD = {mode: word for word, mode in _GROCERY_WORD_TO_MODE.items()}
_GROCERY_OFFER_RE = re.compile(
    r"^(G[1-5]) (Corner|Greenleaf|Harvest|Valley) offers (conventional|organic) groceries, "
    r"([0-9]+)\.([0-9]) miles away, delivery ([1-9][0-9]?) dollars\.$"
)
_GROCERY_BRIEF_RE = re.compile(
    r"^B3 Harbor needs (conventional or organic|organic) groceries within ([1-9][0-9]?) "
    r"dollars a week, delivery included\.$"
)
_GROCERY_FEEDBACK_V_RE = re.compile(
    r"^F3 v([1-9][0-9]?) Harbor requires (organic|conventional or organic) groceries within "
    r"([1-9][0-9]?) dollars for B3"
    + _VERSIONED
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
class GroceryOfferRecord:
    record_id: str
    seller_id: str
    seller_name: str
    mode: str
    distance_tenths: int
    delivery: int
    text: str


@dataclass(frozen=True)
class RuleRecord:
    record_id: str
    kind: str
    mode: str
    cap: int
    target_id: str | None
    text: str
    # Corrections only: version 1, 2, ...; the version this one replaces; when it was saved (UTC);
    # the Cognee note it was taught from in the chat (None when saved another way).
    version: int = 0
    saved_at: str | None = None
    replaces: int | None = None
    note: str | None = None


def _valid_saved_at(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.strptime(value, _SAVED_AT_FORMAT)
    except ValueError:
        return False
    return True


def _versioned_correction(
    record_id: str, target_id: str, mode: str, cap: str, groups: Sequence[str | None], text: str
) -> RuleRecord:
    """Build a versioned correction, checking it names the previous version and a real time."""
    version_str, replaces_str, saved_at, note = groups
    version = int(str(version_str))
    replaces = int(replaces_str) if replaces_str else None
    expected = version - 1 if version > 1 else None
    if version > MAX_CORRECTION_VERSIONS or replaces != expected or not _valid_saved_at(saved_at):
        raise EvidenceError(
            "malformed_evidence",
            f"Correction {record_id} v{version} must replace the version before it and carry a valid time.",
        )
    return RuleRecord(record_id, "feedback", mode, int(cap), target_id, text, version, saved_at, replaces, note)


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
            version=1,
        )
    versioned = _FEEDBACK_V_RE.fullmatch(text)
    if versioned:
        version, mode, cap_str, replaces, saved_at, note = versioned.groups()
        return _versioned_correction("F1", "B1", mode, cap_str, (version, replaces, saved_at, note), text)
    raise EvidenceError(
        "malformed_evidence",
        "Rule record does not match the expected workshop brief or correction format.",
    )


def _correction_suffix(cap: int, max_cap: int, version: int, saved_at: str, note: str | None = None) -> str:
    if isinstance(cap, bool) or not isinstance(cap, int):
        raise ValueError("Budget cap must be an integer.")
    if isinstance(max_cap, bool) or not isinstance(max_cap, int) or max_cap < 1 or max_cap > 99:
        raise ValueError("Maximum cap must be between 1 and 99.")
    if cap < 1 or cap > 99 or cap > max_cap:
        raise ValueError(f"Budget cap must be between 1 and {max_cap}.")
    if isinstance(version, bool) or not isinstance(version, int) or not 1 <= version <= MAX_CORRECTION_VERSIONS:
        raise ValueError(f"Correction version must be between 1 and {MAX_CORRECTION_VERSIONS}.")
    if not _valid_saved_at(saved_at):
        raise ValueError("Saved time must be UTC, as YYYY-MM-DDTHH:MM:SSZ.")
    if note is not None and not (isinstance(note, str) and NOTE_ID_RE.fullmatch(note)):
        raise ValueError("A rule taught in the chat names its Cognee note by id.")
    replacing = f", replacing v{version - 1}" if version > 1 else ""
    taught = f", from note {note}" if note else ""
    return f"{replacing}, saved {saved_at}{taught}."


def format_feedback_sentence(
    mode: str, cap: int, *, max_cap: int = 99, version: int, saved_at: str, note: str | None = None
) -> str:
    if mode not in ("basic", "speakers"):
        raise ValueError("Caption corrections are 'basic' or 'speakers'.")
    suffix = _correction_suffix(cap, max_cap, version, saved_at, note)
    return f"F1 v{version} Harbor requires {mode} WebVTT within {cap} credits for B1{suffix}"


def _check_rule_count(expected_rule_count: int) -> None:
    """Readiness counts the brief plus every correction version, so 1..MAX_CORRECTION_VERSIONS + 1."""
    if (
        isinstance(expected_rule_count, bool)
        or not isinstance(expected_rule_count, int)
        or not 1 <= expected_rule_count <= MAX_CORRECTION_VERSIONS + 1
    ):
        raise EvidenceError(
            "invalid_readiness",
            f"Expected rule count must be between 1 and {MAX_CORRECTION_VERSIONS + 1}.",
        )


def _validate_rule_history(
    rules: Sequence[RuleRecord],
    *,
    brief_id: str,
    correction_id: str,
    expected_rule_count: int,
) -> list[RuleRecord]:
    """The brief plus exactly versions 1..N of its correction (N = expected count - 1), in time order."""
    brief: RuleRecord | None = None
    versions: dict[int, RuleRecord] = {}
    for rec in rules:
        key = f"{rec.record_id} v{rec.version}" if rec.kind == "feedback" else rec.record_id
        existing = brief if rec.kind == "brief" else versions.get(rec.version)
        if existing is not None and existing != rec:
            raise EvidenceError("conflicting_evidence", f"Conflicting rule records found for {key}.")
        if rec.kind == "brief":
            brief = rec
        else:
            versions[rec.version] = rec
    if brief is None:
        raise EvidenceError("incomplete_evidence", f"Missing brief record {brief_id}.")
    count = expected_rule_count - 1
    missing = [v for v in range(1, count + 1) if v not in versions]
    if missing:
        raise EvidenceError(
            "incomplete_evidence",
            f"Expected correction {correction_id} v{missing[0]} is missing from memory.",
        )
    extra = sorted(v for v in versions if v > count)
    if extra:
        raise EvidenceError(
            "unexpected_evidence",
            f"Found unexpected correction {correction_id} v{extra[0]}; readiness expects {count} version(s).",
        )
    history = [versions[v] for v in range(1, count + 1)]
    last_saved: str | None = None
    for rec in history:
        if rec.cap > brief.cap:
            raise EvidenceError(
                "invalid_rule_cap",
                f"Correction cap ({rec.cap}) exceeds the brief cap ({brief.cap}).",
            )
        if rec.saved_at is not None:
            if last_saved is not None and rec.saved_at < last_saved:
                raise EvidenceError(
                    "conflicting_evidence",
                    f"Correction {correction_id} v{rec.version} was saved before the version it replaces.",
                )
            last_saved = rec.saved_at
    return [brief, *history]


def _latest_rule(rules: Sequence[RuleRecord]) -> RuleRecord:
    """The rule Harbor follows: the latest correction version, else the brief."""
    corrections = [r for r in rules if r.kind == "feedback"]
    if corrections:
        return max(corrections, key=lambda r: r.version)
    return next(r for r in rules if r.kind == "brief")


def validate_evidence_set(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> tuple[list[OfferRecord], list[RuleRecord]]:
    _check_rule_count(expected_rule_count)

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

    ordered_rules = _validate_rule_history(
        [parse_rule_record(raw) for raw in rule_texts],
        brief_id="B1",
        correction_id="F1",
        expected_rule_count=expected_rule_count,
    )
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
    latest = _latest_rule(rules)
    effective_mode, effective_cap = latest.mode, latest.cap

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
            "rules": _rule_rows(rules),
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
        "rules": _rule_rows(rules),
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
        return RuleRecord("F2", "feedback", _REVIEW_WORD_TO_MODE[word], int(cap_str), "B2", text, 1)
    versioned = _CONTRACT_FEEDBACK_V_RE.fullmatch(text)
    if versioned:
        version, word, cap_str, replaces, saved_at, note = versioned.groups()
        return _versioned_correction(
            "F2", "B2", _REVIEW_WORD_TO_MODE[word], cap_str, (version, replaces, saved_at, note), text
        )
    raise EvidenceError(
        "malformed_evidence", "Rule record does not match the expected contract brief or correction format."
    )


def format_contract_feedback_sentence(
    mode: str, cap: int, *, max_cap: int = 99, version: int, saved_at: str, note: str | None = None
) -> str:
    if mode not in _MODE_TO_REVIEW_WORD:
        raise ValueError("Contract review corrections are 'scan' or 'full'.")
    suffix = _correction_suffix(cap, max_cap, version, saved_at, note)
    word = _MODE_TO_REVIEW_WORD[mode]
    return f"F2 v{version} Harbor requires a {word} contract review within {cap} credits for B2{suffix}"


def validate_contract_evidence_set(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> tuple[list[OfferRecord], list[RuleRecord]]:
    _check_rule_count(expected_rule_count)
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
    rules = _validate_rule_history(
        [parse_contract_rule_record(raw) for raw in rule_texts],
        brief_id="B2",
        correction_id="F2",
        expected_rule_count=expected_rule_count,
    )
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
        {
            "record_id": r.record_id,
            "kind": r.kind,
            "mode": r.mode,
            "cap": r.cap,
            "target_id": r.target_id,
            "text": r.text,
            "version": r.version,
            "saved_at": r.saved_at,
            "replaces": r.replaces,
            "note": r.note,
            # The buyer's own words for a version taught in the chat, when memory still holds
            # them beside the rule (filled in by the memory adapter; never written here).
            "reason": None,
        }
        for r in rules
    ]


def evaluate_contract_offers(offers: Sequence[OfferRecord], rules: Sequence[RuleRecord]) -> dict[str, Any]:
    latest = _latest_rule(rules)
    effective_mode, effective_cap = latest.mode, latest.cap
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


# --- grocery memory ---------------------------------------------------------------------

def parse_grocery_offer_record(raw: str) -> GroceryOfferRecord:
    text = normalize_record_text(raw)
    match = _GROCERY_OFFER_RE.fullmatch(text)
    if not match:
        raise EvidenceError(
            "malformed_evidence", "Offer record does not match the expected grocery offer format."
        )
    record_id, seller_name, mode, miles_int, miles_tenth, delivery_str = match.groups()
    seller_id, expected_name = _GROCERY_ID_TO_SELLER[record_id]
    expected_line, _ = GROCERY_SELLERS[seller_id][record_id]
    store = STORES[seller_id]
    distance_tenths = int(miles_int) * 10 + int(miles_tenth)
    delivery = int(delivery_str)
    if (
        seller_name != expected_name
        or mode != expected_line
        or distance_tenths != store.distance_tenths
        or delivery != store.delivery
    ):
        raise EvidenceError(
            "malformed_evidence", f"Offer ID {record_id} does not match the grocery catalog."
        )
    return GroceryOfferRecord(
        record_id=record_id,
        seller_id=seller_id,
        seller_name=seller_name,
        mode=mode,
        distance_tenths=distance_tenths,
        delivery=delivery,
        text=text,
    )


def parse_grocery_rule_record(raw: str) -> RuleRecord:
    text = normalize_record_text(raw)
    brief = _GROCERY_BRIEF_RE.fullmatch(text)
    if brief:
        word, cap_str = brief.groups()
        return RuleRecord("B3", "brief", _GROCERY_WORD_TO_MODE[word], int(cap_str), None, text)
    versioned = _GROCERY_FEEDBACK_V_RE.fullmatch(text)
    if versioned:
        version, word, cap_str, replaces, saved_at, note = versioned.groups()
        return _versioned_correction(
            "F3", "B3", _GROCERY_WORD_TO_MODE[word], cap_str, (version, replaces, saved_at, note), text
        )
    raise EvidenceError(
        "malformed_evidence", "Rule record does not match the expected grocery brief or correction format."
    )


def format_grocery_feedback_sentence(
    mode: str, cap: int, *, max_cap: int = 99, version: int, saved_at: str, note: str | None = None
) -> str:
    if mode not in _MODE_TO_GROCERY_WORD:
        raise ValueError("Grocery corrections are 'organic' or 'any'.")
    suffix = _correction_suffix(cap, max_cap, version, saved_at, note)
    word = _MODE_TO_GROCERY_WORD[mode]
    return f"F3 v{version} Harbor requires {word} groceries within {cap} dollars for B3{suffix}"


def validate_grocery_evidence_set(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> tuple[list[GroceryOfferRecord], list[RuleRecord]]:
    _check_rule_count(expected_rule_count)
    offers_by_id: dict[str, GroceryOfferRecord] = {}
    for raw in offer_texts:
        rec = parse_grocery_offer_record(raw)
        if offers_by_id.get(rec.record_id, rec) != rec:
            raise EvidenceError("conflicting_evidence", f"Conflicting offer records found for {rec.record_id}.")
        offers_by_id[rec.record_id] = rec
    required = set(_GROCERY_ID_TO_SELLER)
    if set(offers_by_id) != required:
        missing = sorted(required - set(offers_by_id))
        raise EvidenceError("incomplete_evidence", f"Missing required offer record(s): {', '.join(missing)}.")
    rules = _validate_rule_history(
        [parse_grocery_rule_record(raw) for raw in rule_texts],
        brief_id="B3",
        correction_id="F3",
        expected_rule_count=expected_rule_count,
    )
    return [offers_by_id[i] for i in sorted(offers_by_id)], rules


def decide_grocery_from_records(
    offer_texts: Sequence[str],
    rule_texts: Sequence[str],
    *,
    expected_rule_count: int = 1,
) -> dict[str, Any]:
    """Recalled grocery rule and static store bulletin; live prices come from the cards."""
    offers, rules = validate_grocery_evidence_set(
        offer_texts, rule_texts, expected_rule_count=expected_rule_count
    )
    latest = _latest_rule(rules)
    effective_mode, effective_cap = latest.mode, latest.cap
    need = "organic groceries" if effective_mode == "organic" else "conventional or organic groceries"
    return {
        "status": "recalled",
        "reason_code": None,
        "product": "groceries",
        "effective_rule": {"mode": effective_mode, "cap": effective_cap},
        "rules": _rule_rows(rules),
        "offers": [
            {
                "record_id": o.record_id,
                "seller_id": o.seller_id,
                "seller_name": o.seller_name,
                "mode": o.mode,
                "distance_tenths": o.distance_tenths,
                "delivery": o.delivery,
                "text": o.text,
            }
            for o in offers
        ],
        "selected": None,
        "excluded": [],
        "summary": f"Recalled grocery rule: {need} within ${effective_cap} a week, delivery included.",
    }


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


_REGISTRY_TIER_TERMS: tuple[tuple[str, str, frozenset[str]], ...] = tuple(
    (
        sid,
        tier.mode,
        frozenset(
            _search_terms(" ".join([seller.company, seller.service, tier.label, tier.description, *tier.tags]))
        ),
    )
    for sid, seller in SELLER_REGISTRY.items()
    for tier in seller.tiers.values()
)


def _registry_candidate_sellers(terms: set[str]) -> list[str]:
    """Static sellers whose published card can match ``terms`` (exact by Agent Card equality)."""
    if not terms:
        return []
    style_gated = "speakers" in terms or "basic" in terms
    seen: list[str] = []
    seen_set: set[str] = set()
    for sid, mode, tier_terms in _REGISTRY_TIER_TERMS:
        if sid in seen_set:
            continue
        if style_gated and mode not in terms:
            continue
        if terms <= tier_terms:
            seen.append(sid)
            seen_set.add(sid)
    return seen


def _kind(tier: dict[str, Any]) -> str:
    return str(tier.get("deliverable_kind", "webvtt"))


def _product_of(matches: Sequence[dict[str, Any]]) -> str:
    if not matches:
        return "captions"
    kinds = {_kind(t) for t in matches}
    if len(kinds) == 1:
        return KIND_PRODUCTS[next(iter(kinds))]
    if "grocery_basket" in kinds:
        raise EvidenceError("bad_request", "Search for groceries on their own.")
    return "captions"


def validate_budget(budget: Any) -> int | None:
    """A buyer-stated budget: a whole number of credits from 1 to 99, or None."""
    if budget is None:
        return None
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= 99:
        raise EvidenceError("bad_request", "A budget must be a whole number of credits from 1 to 99.")
    return budget


def validate_items(items: Any) -> tuple[str, ...] | None:
    """Buyer-requested grocery items: 1 to 12 unique known produce items, returned canonical."""
    if items is None:
        return None
    if not isinstance(items, list) or not (1 <= len(items) <= len(GROCERY_ITEMS)):
        raise EvidenceError("bad_request", "Grocery items must be a list of 1 to 12 known items.")
    if len(set(items)) != len(items):
        raise EvidenceError("bad_request", "Grocery items must not repeat.")
    try:
        return canonical_grocery_items(items)
    except ValueError as exc:
        raise EvidenceError("bad_request", str(exc)) from exc


def validate_line(line: Any) -> str | None:
    """Session-level grocery produce line filter: 'organic' or None."""
    if line is None:
        return None
    if line != "organic":
        raise EvidenceError("bad_request", "Grocery line filter must be 'organic' or omitted.")
    return "organic"


def validate_shown_price(week: Any, total: Any) -> tuple[int, int]:
    """Shown week (1..4) and delivered total ($1..$99) required on every grocery purchase."""
    if (
        isinstance(week, bool)
        or not isinstance(week, int)
        or not (1 <= week <= GROCERY_WEEKS)
        or isinstance(total, bool)
        or not isinstance(total, int)
        or not (1 <= total <= 99)
    ):
        raise EvidenceError(
            "bad_request",
            "A grocery purchase must include the shown week (1 to 4) and total ($1 to $99).",
        )
    return week, total


def validate_expect(expect: Any) -> tuple[str, str, str, int] | None:
    """The seller, tier and price a voice confirmation named; accepts credits or grocery total."""
    if expect is None:
        return None
    if not isinstance(expect, Mapping):
        raise EvidenceError("bad_request", "A confirmed offer needs its seller, tier and price.")
    keys = set(expect)
    if keys == {"seller_id", "mode", "credits"}:
        price_key = "credits"
    elif keys == {"seller_id", "mode", "total"}:
        price_key = "total"
    else:
        raise EvidenceError("bad_request", "A confirmed offer needs its seller, tier and price.")
    amount = expect[price_key]
    if (
        not isinstance(expect["seller_id"], str)
        or not isinstance(expect["mode"], str)
        or isinstance(amount, bool)
        or not isinstance(amount, int)
    ):
        raise EvidenceError("bad_request", "A confirmed offer needs its seller, tier and price.")
    return price_key, expect["seller_id"], expect["mode"], amount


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


def _rank_groceries(
    memory: Mapping[str, Any],
    matches: list[dict[str, Any]],
    *,
    offer_id: str | None = None,
    budget: int | None = None,
    exclude: Sequence[str] = (),
    week: int = 1,
    wanted: Sequence[str] = USUAL_LIST,
    line: str | None = None,
) -> dict[str, Any]:
    """Rank live grocery tiers by rules (organic, budget) -> items supplied -> delivered total -> distance."""
    rule = memory["effective_rule"]
    applied_cap = rule["cap"] if budget is None else min(rule["cap"], budget)
    require_organic = rule["mode"] == "organic" or line == "organic"
    excluded_sellers = frozenset(exclude)
    wanted_canon = canonical_grocery_items(wanted)
    bulletin = {row["record_id"]: row for row in memory["offers"]}

    offers: list[dict[str, Any]] = []
    for tier in matches:
        prior = bulletin.get(tier["record_id"])
        store = tier.get("store") or {}
        if (
            prior is None
            or tier["seller_id"] != prior["seller_id"]
            or tier["mode"] != prior["mode"]
            or store.get("delivery") != prior["delivery"]
            or store.get("distance_tenths") != prior["distance_tenths"]
        ):
            raise EvidenceError(
                "conflicting_evidence",
                "Live grocery offer conflicts with the recalled seller bulletin.",
            )
        q = grocery_quote(tier["flyer"], store["delivery"], week, wanted_canon)
        q_dict = q.to_dict()
        if require_organic and tier["mode"] != "organic":
            eligible = False
            status_label = "Not organic"
            exclusion_reason: str | None = "Conventional produce; your grocery rule requires organic."
        elif q.total > applied_cap:
            eligible = False
            status_label = f"Over budget: ${q.total} > ${applied_cap}"
            exclusion_reason = f"Delivered total is ${q.total}, above the ${applied_cap} budget."
        elif not q.items:
            eligible = False
            status_label = "None of your items in stock"
            exclusion_reason = "None of your requested items are in stock this week."
        elif tier["seller_id"] in excluded_sellers:
            eligible = False
            status_label = "Excluded by you"
            exclusion_reason = f"You asked Harbor not to hire {tier['seller_name']}."
        else:
            eligible = True
            if q.missing:
                status_label = f"{len(q.items)}/{len(wanted_canon)} items: no {', '.join(q.missing)}"
            else:
                status_label = f"{len(q.items)}/{len(wanted_canon)} items"
            exclusion_reason = None

        offers.append({
            **tier,
            "quote": q_dict,
            "eligible": eligible,
            "selected": False,
            "status_label": status_label,
            "exclusion_reason": exclusion_reason,
            "text": prior["text"],
        })

    offers.sort(
        key=lambda o: (
            not o["eligible"],
            -len(o["quote"]["items"]),
            o["quote"]["total"],
            o["store"]["distance_tenths"],
            o["seller_id"],
            o["record_id"],
        )
    )
    selected = next(
        (
            o for o in offers
            if o["eligible"] and (offer_id is None or o["record_id"] == offer_id)
        ),
        None,
    )
    if selected is not None:
        selected["selected"] = True
        sel_n = len(selected["quote"]["items"])
        sel_total = selected["quote"]["total"]
        sel_dist = selected["store"]["distance_tenths"]
        for o in offers:
            if o is selected or not o["eligible"]:
                continue
            o_n = len(o["quote"]["items"])
            o_total = o["quote"]["total"]
            if o_n < sel_n:
                o["exclusion_reason"] = f"Fewer of your items than {selected['seller_name']} ({o_n} vs {sel_n})."
            elif o_total > sel_total:
                o["exclusion_reason"] = (
                    f"Costs ${o_total} delivered, more than {selected['seller_name']}'s ${sel_total}."
                )
            elif o["store"]["distance_tenths"] > sel_dist:
                o["exclusion_reason"] = (
                    f"Further away than {selected['seller_name']} "
                    f"({o['store']['distance_tenths'] / 10:.1f} mi vs {sel_dist / 10:.1f} mi)."
                )
            else:
                o["exclusion_reason"] = f"Tied with {selected['seller_name']}."
        summary = (
            f"Selected {selected['company']} ({LINE_LABELS[selected['mode']]}) at "
            f"${sel_total} delivered ({sel_n}/{len(wanted_canon)} items, week {week})."
        )
    elif offer_id is not None:
        summary = "The chosen grocery offer is unavailable or outside your grocery rules. No order placed."
    else:
        summary = f"No grocery store meets your rules within ${applied_cap}."

    extra: dict[str, Any] = {}
    if excluded_sellers:
        extra["excluded_sellers"] = sorted(excluded_sellers)
    if budget is not None:
        extra["budget"] = {
            "requested": budget,
            "rule_cap": rule["cap"],
            "applied": applied_cap,
        }
    return {
        **extra,
        "status": "selected" if selected else "refused",
        "reason_code": None if selected else "no_eligible_seller",
        "summary": summary,
        "effective_rule": dict(rule),
        "product": "groceries",
        "grocery": {
            "week": week,
            "items": list(wanted_canon),
            "line": "organic" if line == "organic" else "not_mentioned",
        },
        "offers": offers,
        "rules": memory["rules"],
        "selected": dict(selected) if selected else None,
        "excluded": [dict(o) for o in offers if o is not selected],
    }


def _rank_matches(
    memories: dict[str, dict[str, Any]],
    matches: list[dict[str, Any]],
    *,
    offer_id: str | None = None,
    product: str | None = None,
    budget: int | None = None,
    exclude: Sequence[str] = (),
    week: int = 1,
    wanted: Sequence[str] = USUAL_LIST,
    line: str | None = None,
) -> dict[str, Any]:
    """Rank verified live tiers under each product's freshly recalled policy.

    memories maps "captions", "contract_review" and/or "groceries" to that product's recalled decision.
    A buyer-stated ``budget`` can only tighten each product's cap (the lower of it and the
    rule wins), and ``exclude`` (seller ids) only removes sellers: the score each tier gets is
    unchanged, an excluded tier is just not eligible.
    """
    product = product or _product_of(matches)
    if product == "groceries":
        return _rank_groceries(
            memories["groceries"],
            matches,
            offer_id=offer_id,
            budget=budget,
            exclude=exclude,
            week=week,
            wanted=wanted,
            line=line,
        )
    excluded_sellers = frozenset(exclude)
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
    # Chat conversations and their notes.
    "invalid_session": 400,
    "invalid_note": 400,
    "note_not_found": 404,
    "pin_not_found": 404,
    "reason_not_saved": 503,
    "note_not_usable": 409,
    "offer_changed": 409,
    "session_unavailable": 503,
    "session_write_failed": 503,
    "note_failed": 503,
    "rating_failed": 503,
    "too_many_corrections": 409,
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
    product = decision.get("product")
    contract = product == "contract_review"
    groceries = product == "groceries"
    versions = [r for r in decision.get("rules") or [] if r.get("kind") == "feedback"]
    if groceries:
        need = "organic" if rule["mode"] == "organic" else "conventional or organic"
        if versions:
            rule_detail = f"Your grocery rule: {need}, ${rule['cap']} a week."
        else:
            rule_detail = f"Grocery brief: {need}, ${rule['cap']} a week, delivery included."
    elif contract:
        need = "Full review required" if rule["mode"] == "full" else "Quick review allowed"
        rule_detail = f"{need}, budget cap {rule['cap']} credits."
    elif rule["mode"] == "speakers":
        rule_detail = f"Speaker names needed, budget cap {rule['cap']} credits."
    else:
        rule_detail = f"Basic captions allowed, budget cap {rule['cap']} credits."
    asked = decision.get("budget")
    if asked:
        if groceries:
            if asked["requested"] <= asked["rule_cap"]:
                rule_detail += f" You asked to spend at most ${asked['requested']}."
            else:
                rule_detail += (
                    f" You offered up to ${asked['requested']}, but the rule caps orders at "
                    f"${asked['rule_cap']}, so Harbor kept ${asked['rule_cap']}."
                )
        elif asked["requested"] <= asked["rule_cap"]:
            rule_detail += f" You asked to spend at most {asked['requested']} credits."
        else:
            rule_detail += (
                f" You offered up to {asked['requested']} credits, but the rule caps orders at "
                f"{asked['rule_cap']}, so Harbor kept {asked['rule_cap']}."
            )
    grocery_info = decision.get("grocery")
    if groceries and grocery_info:
        rule_detail += f" Week {grocery_info['week']} list: {len(grocery_info['items'])} items."
    left_out = [
        SELLER_REGISTRY[sid].company.split()[0] for sid in decision.get("excluded_sellers", ()) if sid in SELLER_REGISTRY
    ]
    if left_out:
        rule_detail += f" You asked Harbor not to hire {_join_names(left_out)}."
    if versions:
        rule_detail += f" Your correction {versions[-1]['record_id']} v{versions[-1].get('version') or 1} is the latest of {len(versions)}."
    recall_ms = float(timing_ms.get("recall_ms", 0.0))
    total_ms = float(timing_ms.get("total_ms", recall_ms))

    if groceries:
        memory_detail = "Recalled grocery store offers and Harbor's grocery brief live from Cognee."
    elif contract:
        memory_detail = "Recalled contract offers and Harbor's contract brief live from Cognee."
    else:
        memory_detail = "Recalled seller offers and workshop rules live from Cognee."

    steps: list[dict[str, Any]] = [
        {
            "step": "Checked memory",
            "detail": memory_detail,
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
    if decision.get("product") == "groceries":
        grocery_info = decision.get("grocery") or {}
        week = grocery_info.get("week")
        item_count = len(grocery_info.get("items") or ())
        return {
            "title": "Harbor weekly groceries",
            "format": "Grocery delivery",
            "week": week,
            "item_count": item_count,
            "list_label": f"Week {week} list: {item_count} items" if week else "Weekly grocery list",
            "required_mode": rule["mode"],
            "required_label": "Organic required" if rule["mode"] == "organic" else "Conventional or organic",
            "budget_cap": rule["cap"],
        }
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

    async def load_groceries(self, groceries_path: Any) -> dict[str, Any]:
        return await self.adapter.load_groceries(groceries_path)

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
        terms = _search_terms(query)
        candidates = _registry_candidate_sellers(terms)
        if not candidates:
            return []
        live = await self.client.discover(sellers=candidates)
        self._check_connected()
        return [tier for tier in live if _matches_query(tier, terms)]

    _RECALLS: dict[str, str] = {
        "captions": "recall_evidence",
        "contract_review": "recall_contract_evidence",
        "groceries": "recall_grocery_evidence",
    }

    async def _recall_product(self, product: str, *, include_graph: bool = True) -> dict[str, Any]:
        self._check_connected()
        recalled = await getattr(self.adapter, self._RECALLS[product])(include_graph=include_graph)
        self._check_connected()
        return recalled

    async def _recall_for(self, kinds: set[str]) -> dict[str, dict[str, Any]]:
        """Recall each product's memory that the live tiers need."""
        recalled: dict[str, dict[str, Any]] = {}
        needed = {KIND_PRODUCTS.get(kind, "captions") for kind in kinds}
        for product in self._RECALLS:
            if product in needed:
                recalled[product] = await self._recall_product(product, include_graph=True)
        return recalled

    async def search(
        self,
        query: str,
        *,
        budget: int | None = None,
        exclude: list[str] | None = None,
        items: list[str] | None = None,
        line: str | None = None,
    ) -> dict[str, Any]:
        # Import here because the memory adapter itself uses the buyer's parser.
        from market.memory import MemoryError as MarketMemoryError, read_grocery_orders

        query = self._validate_query(query)
        budget = validate_budget(budget)
        excluded = validate_exclude(exclude)
        wanted_arg = validate_items(items)
        line_arg = validate_line(line)
        matches = await self._discover_matches(query)
        if not matches:
            return {"status": "empty", "query": query, "offers": []}
        product = _product_of(matches)
        if product != "groceries" and (wanted_arg is not None or line_arg is not None):
            raise EvidenceError("bad_request", "Grocery item and organic filters apply only to grocery searches.")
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
        week = 1
        wanted: Sequence[str] = USUAL_LIST
        if product == "groceries":
            order_state = read_grocery_orders(self.adapter.paths)
            week = grocery_week_of(order_state["delivered"])
            wanted = wanted_arg if wanted_arg is not None else (order_state["last_items"] or USUAL_LIST)
        decision = _rank_matches(
            {k: r["decision"] for k, r in recalled.items()},
            matches,
            budget=budget,
            exclude=excluded,
            week=week,
            wanted=wanted,
            line=line_arg,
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
        items: list[str] | None = None,
        line: str | None = None,
        week: int | None = None,
        total: int | None = None,
    ) -> dict[str, Any]:
        from market.memory import read_grocery_orders, record_grocery_delivery

        query = self._validate_query(query)
        budget = validate_budget(budget)
        excluded = validate_exclude(exclude)
        expected = validate_expect(expect)
        wanted_arg = validate_items(items)
        line_arg = validate_line(line)
        if not isinstance(offer_id, str) or not offer_id.strip():
            raise EvidenceError("bad_request", "Choose a specific offer to purchase.")
        # A previous search grants no authority to buy. Recheck the rules
        # before contacting any seller, then verify the exact tier is still live.
        # The offer ID fixes the product, so its own memory is recalled first.
        kind = OFFER_KINDS.get(offer_id, "webvtt")
        product = KIND_PRODUCTS[kind]
        if expected is not None and (product == "groceries") != (expected[0] == "total"):
            raise EvidenceError("bad_request", "Voice confirmation price unit does not match the product.")
        shown_total: int | None = None
        current_week = 1
        wanted: Sequence[str] = USUAL_LIST
        if product == "groceries":
            shown_week, shown_total = validate_shown_price(week, total)
            order_state = read_grocery_orders(self.adapter.paths)
            current_week = grocery_week_of(order_state["delivered"])
            if shown_week != current_week:
                raise EvidenceError("bad_request", "The prices changed since your search. Search again.")
            wanted = wanted_arg if wanted_arg is not None else (order_state["last_items"] or USUAL_LIST)
        elif week is not None or total is not None or wanted_arg is not None or line_arg is not None:
            raise EvidenceError("bad_request", "Grocery purchase fields apply only to grocery offers.")

        memory = await self._recall_product(product, include_graph=True)
        matches = [t for t in await self._discover_matches(query) if _kind(t) == kind]
        decision = _rank_matches(
            {product: memory["decision"]},
            matches,
            offer_id=offer_id,
            product=product,
            budget=budget,
            exclude=excluded,
            week=current_week,
            wanted=wanted,
            line=line_arg,
        )
        recalled = {**memory, "decision": decision}
        selected = decision["selected"]
        if selected is None:
            return {**format_decision_response(recalled, action="purchase"), "query": query}
        if expected is not None:
            _, exp_seller, exp_mode, exp_amount = expected
            actual_amount = selected["quote"]["total"] if product == "groceries" else selected["credits"]
            if (selected["seller_id"], selected["mode"], actual_amount) != (exp_seller, exp_mode, exp_amount):
                # A voice confirmation names one seller, tier and price: never buy anything else.
                raise EvidenceError(
                    "offer_changed", "The offer changed after Harbor read it back, so nothing was bought."
                )
        if product == "groceries" and selected["quote"]["total"] != shown_total:
            raise EvidenceError("bad_request", "The prices changed since your search. Search again.")
        self._check_connected()
        order = await self.client.execute_order(selected, required_mode=selected["mode"])
        if product == "groceries":
            record_grocery_delivery(self.adapter.paths, selected["quote"]["items"])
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

    async def feedback(
        self, mode: str, cap: int, product: str = "captions", *, taught: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Store the next version of a rule. ``taught`` (chat only, never the HTTP API) links it to its note."""
        linked = {"taught": taught} if taught is not None else {}
        if product == "contract_review":
            updated = await self.adapter.record_contract_feedback(mode, cap, **linked)
        elif product == "groceries":
            updated = await self.adapter.record_grocery_feedback(mode, cap, **linked)
        elif product == "captions":
            updated = await self.adapter.record_feedback(mode, cap, **linked)
        else:
            raise EvidenceError(
                "invalid_feedback", "Correction product must be 'captions', 'contract_review', or 'groceries'."
            )
        response = format_decision_response(updated, action="feedback")
        response["mutated"] = updated.get("mutated", True)
        response["feedback_text"] = updated.get("feedback_text")
        response["version"] = updated.get("version")
        if updated.get("reason_error"):
            response["reason_error"] = updated["reason_error"]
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
        2. A note that names a caption style or a review depth also becomes the next version
           of the correction the deterministic ranking reads (F1 captions, F2 contracts). The
           latest version replaces the earlier one, whose history stays in Cognee. It can
           never raise the brief's budget (B1 or B2).
        3. Cognee ``improve(dataset, session_ids=[that session])`` distills it into long-term
           memory (dataset ``harbor_chat_v1``, never the offers or rules datasets).
        Each step reports its own result; a later failure never hides an earlier success.
        """
        from market.chat_session import rule_correction
        from market.memory import MemoryError as MarketMemoryError

        promoted = await self.adapter.note_promote(session_id, entry_id)
        note = promoted["note"]
        said = promoted.get("said")
        outcome: dict[str, Any] = {"note": note, "rule": None, "distill": None, "session": None, "said": said}
        correction = rule_correction(note["content"])
        if correction is not None:
            # The rule version names this note; the buyer's words are kept beside it in Cognee.
            taught = None
            if said and NOTE_ID_RE.fullmatch(entry_id):
                taught = {"note": entry_id, "words": said["words"], "said_at": said["at"], "content": note["content"]}
            try:
                state = await self.adapter.rule_state(correction.product)
                brief_cap = state["brief"]["cap"]
                cap = brief_cap if correction.cap is None else min(correction.cap, brief_cap)
                updated = await self.feedback(correction.mode, cap, correction.product, taught=taught)
                mutated = bool(updated.get("mutated"))
                follows = next(
                    (r for r in updated["decision"]["rules"]
                     if r["kind"] == "feedback" and r.get("version") == updated.get("version")),
                    None,
                )
                outcome["rule"] = {
                    "ok": True,
                    "product": correction.product,
                    "mode": correction.mode,
                    "cap": cap,
                    "requested": correction.cap,
                    "brief": state["brief"],
                    "brief_cap": brief_cap,
                    "mutated": mutated,
                    "version": updated.get("version"),
                    # The latest version replaces the one before; the history stays in Cognee.
                    "replaced": state["latest"] if mutated else None,
                    "text": updated.get("feedback_text"),
                    # The words kept with the version Harbor follows now (an earlier note's when
                    # this rule was already the latest).
                    "reason": (follows or {}).get("reason"),
                    "reason_error": updated.get("reason_error"),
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
        for product, method_name in self._RECALLS.items():
            recall = getattr(self.adapter, method_name)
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
            versions = [r for r in decision["rules"] if r["kind"] == "feedback"]
            reason = versions[-1].get("reason") if versions else None
            rules[product] = {
                "brief": {"mode": brief["mode"], "cap": int(brief["cap"])},
                "effective": {"mode": effective["mode"], "cap": int(effective["cap"])},
                # The buyer's words for the latest version, so a rebuilt pin shows them too.
                "said": None if not reason else {"words": reason["words"], "at": reason["said_at"]},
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
