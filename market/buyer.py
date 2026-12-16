from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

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
# Corrections are versioned (README "Rule history"): each new rule is the next version of F1
# (captions) or F2 (contract review). It names the version it replaces and when it was saved, and the
# latest version is the rule Harbor follows. The brief stays the base and its cap the ceiling. The
# pre-versioning form "F1 Harbor requires speakers ..." (no version, no time) still reads as v1.
MAX_CORRECTION_VERSIONS = 20
_SAVED_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_VERSIONED = r"(?:, replacing v([1-9][0-9]?))?, saved (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\.$"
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
    # Corrections only: version 1, 2, ...; the version this one replaces; when it was saved (UTC).
    version: int = 0
    saved_at: str | None = None
    replaces: int | None = None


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
    version_str, replaces_str, saved_at = groups
    version = int(str(version_str))
    replaces = int(replaces_str) if replaces_str else None
    expected = version - 1 if version > 1 else None
    if version > MAX_CORRECTION_VERSIONS or replaces != expected or not _valid_saved_at(saved_at):
        raise EvidenceError(
            "malformed_evidence",
            f"Correction {record_id} v{version} must replace the version before it and carry a valid time.",
        )
    return RuleRecord(record_id, "feedback", mode, int(cap), target_id, text, version, saved_at, replaces)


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
        version, mode, cap_str, replaces, saved_at = versioned.groups()
        return _versioned_correction("F1", "B1", mode, cap_str, (version, replaces, saved_at), text)
    raise EvidenceError(
        "malformed_evidence",
        "Rule record does not match the expected workshop brief or correction format.",
    )


def _correction_suffix(cap: int, max_cap: int, version: int, saved_at: str) -> str:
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
    replacing = f", replacing v{version - 1}" if version > 1 else ""
    return f"{replacing}, saved {saved_at}."


def format_feedback_sentence(mode: str, cap: int, *, max_cap: int = 99, version: int, saved_at: str) -> str:
    if mode not in ("basic", "speakers"):
        raise ValueError("Caption corrections are 'basic' or 'speakers'.")
    suffix = _correction_suffix(cap, max_cap, version, saved_at)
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
        version, word, cap_str, replaces, saved_at = versioned.groups()
        return _versioned_correction(
            "F2", "B2", _REVIEW_WORD_TO_MODE[word], cap_str, (version, replaces, saved_at), text
        )
    raise EvidenceError(
        "malformed_evidence", "Rule record does not match the expected contract brief or correction format."
    )


def format_contract_feedback_sentence(
    mode: str, cap: int, *, max_cap: int = 99, version: int, saved_at: str
) -> str:
    if mode not in _MODE_TO_REVIEW_WORD:
        raise ValueError("Contract review corrections are 'scan' or 'full'.")
    suffix = _correction_suffix(cap, max_cap, version, saved_at)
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


def _rank_matches(
    memories: dict[str, dict[str, Any]],
    matches: list[dict[str, Any]],
    *,
    offer_id: str | None = None,
    product: str | None = None,
) -> dict[str, Any]:
    """Rank verified live tiers under each product's freshly recalled policy.

    memories maps "captions" and/or "contract_review" to that product's recalled decision.
    """
    product = product or _product_of(matches)
    memory = memories[product]
    bulletin = {
        row["record_id"]: row for recalled in memories.values() for row in recalled["offers"]
    }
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
                tier["mode"], tier["credits"], rule["mode"], rule["cap"], lowest_price=lowest["contract_review"]
            )
        else:
            rule = memories["captions"]["effective_rule"]
            assessment = _assess_offer(
                tier["mode"], tier["credits"], rule["mode"], rule["cap"], lowest_price=lowest[_kind(tier)]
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
        summary = "No contract review meets Harbor's contract rules."
    elif offer_id is not None:
        summary = "The chosen offer is unavailable or outside the workshop rules. No order placed."
    else:
        summary = "No matching offer meets the workshop rules."

    return {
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
    versions = [r for r in decision.get("rules") or [] if r.get("kind") == "feedback"]
    if versions:
        rule_detail += f" Your correction {versions[-1]['record_id']} v{versions[-1].get('version') or 1} is the latest of {len(versions)}."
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

    async def search(self, query: str) -> dict[str, Any]:
        # Import here because the memory adapter itself uses the buyer's parser.
        from market.memory import MemoryError as MarketMemoryError

        query = self._validate_query(query)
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
        decision = _rank_matches({k: r["decision"] for k, r in recalled.items()}, matches)
        primary = recalled[decision["product"]]
        response = format_decision_response({**primary, "decision": decision}, action="search")
        return {**response, "query": query}

    async def purchase(self, query: str, offer_id: str) -> dict[str, Any]:
        query = self._validate_query(query)
        if not isinstance(offer_id, str) or not offer_id.strip():
            raise EvidenceError("bad_request", "Choose a specific offer to purchase.")
        # A previous search grants no authority to buy. Recheck the rules
        # before contacting any seller, then verify the exact tier is still live.
        # The offer ID fixes the product, so its own memory is recalled first.
        kind = OFFER_KINDS.get(offer_id, "webvtt")
        product = "contract_review" if kind == "contract_review" else "captions"
        memory = await (self._recall_contracts() if product == "contract_review" else self._recall_market())
        matches = [t for t in await self._discover_matches(query) if _kind(t) == kind]
        decision = _rank_matches({product: memory["decision"]}, matches, offer_id=offer_id, product=product)
        recalled = {**memory, "decision": decision}
        selected = decision["selected"]
        if selected is None:
            return {**format_decision_response(recalled, action="purchase"), "query": query}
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
        response["version"] = updated.get("version")
        return response

    async def load_build(self) -> dict[str, Any]:
        return await self.adapter.load_build_decision()

    async def ask_build(self) -> dict[str, Any]:
        return await self.adapter.ask_build_decision()

    @property
    def cutoff(self) -> bool:
        return bool(getattr(self.adapter, "cutoff", False))

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        return self.adapter.set_cutoff(enabled)
