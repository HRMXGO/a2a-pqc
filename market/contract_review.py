"""Contract review: the marketplace's second product.

Same marketplace, same buyer (Harbor), broker, A2A, TLS 1.3 and sealed AES-256-GCM
orders as the caption demo. Only the sellers and what they deliver are new.

The review is deterministic and offline: fixed rules over the contract text, no
model calls, so a live demo gives the same findings every run. It is a demo, not
legal advice.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Callable

CONTRACT_SERVICE = "Contract review"
SAMPLE_CONTRACT_PATH = Path(__file__).resolve().parent / "samples" / "sample_mutual_nda.txt"
SAMPLE_NOTICE = "SAMPLE DATA ONLY. Automated demo review, not legal advice."

TIERS: dict[str, str] = {"scan": "Quick risk scan", "full": "Full clause review"}
RISK_LEVELS: tuple[str, ...] = ("high", "medium", "low")

MAX_CONTRACT_CHARS = 20_000
MAX_FIELD_CHARS = 600
MAX_FINDINGS = 20
MISSING_CLAUSE = "Missing clause"

# seller id -> {offer id: (tier, credits, description)}; same shape as the caption tiers.
CONTRACT_SELLERS: dict[str, dict[str, tuple[str, int, str]]] = {
    "hazel": {
        "H1": ("scan", 2, "Quick risk scan of the four clauses that most often hurt a small company."),
    },
    "cedar": {
        "C1": ("scan", 3, "Quick risk scan with a suggested fix for each risky clause."),
        "C2": ("full", 6, "Full clause review: every check, plus a sign-or-negotiate summary."),
    },
    "willow": {
        "W1": ("full", 5, "Full clause review with plain-English reasons and fixes."),
    },
}
CONTRACT_COMPANIES: dict[str, str] = {
    "hazel": "Hazel Clause Check",
    "cedar": "Cedar Contract Review",
    "willow": "Willow Legal Review",
}


class ReviewError(ValueError):
    """The contract, tier or a delivered review is not acceptable."""


def contract_offers() -> list[dict[str, Any]]:
    """Every contract-review tier on sale, cheapest first (ties by offer id)."""
    offers = [
        {
            "seller": sid,
            "company": CONTRACT_COMPANIES[sid],
            "offer_id": offer_id,
            "tier": tier,
            "tier_name": TIERS[tier],
            "credits": credits,
            "description": description,
        }
        for sid, tiers in CONTRACT_SELLERS.items()
        for offer_id, (tier, credits, description) in tiers.items()
    ]
    return sorted(offers, key=lambda o: (o["credits"], o["offer_id"]))


def load_sample_contract() -> str:
    return SAMPLE_CONTRACT_PATH.read_text(encoding="utf-8")


# --- parsing --------------------------------------------------------------------------

_CLAUSE_RE = re.compile(r"^(\d{1,2})\.\s+([A-Z][^.]{0,60})\.\s+(.+)$")
_TITLE_RE = re.compile(r"^[A-Z][A-Z \-]{5,80}$")
_SENTENCE_RE = re.compile(r"[^.]+(?:\.|$)")
_NUM_RE = re.compile(r"\((\d{1,4})\)\s*(year|month|day)s?", re.IGNORECASE)


class _Clause:
    __slots__ = ("number", "heading", "body")

    def __init__(self, number: int, heading: str, body: str) -> None:
        self.number = number
        self.heading = heading
        self.body = body

    @property
    def label(self) -> str:
        return f"{self.number}. {self.heading}"

    def sentence(self, pattern: re.Pattern[str]) -> str:
        for sentence in _SENTENCE_RE.findall(self.body):
            if pattern.search(sentence):
                return _clip(sentence.strip())
        return _clip(self.body)


def _clip(text: str, limit: int = 260) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _parse(text: str) -> tuple[str, list[_Clause]]:
    title = "Untitled contract"
    clauses: list[_Clause] = []
    for raw in text.splitlines():
        line = raw.strip()
        match = _CLAUSE_RE.match(line)
        if match:
            clauses.append(_Clause(int(match.group(1)), match.group(2).strip(), match.group(3).strip()))
        elif title == "Untitled contract" and _TITLE_RE.fullmatch(line):
            title = line.title()
    return title, clauses


def _find(clauses: list[_Clause], pattern: re.Pattern[str]) -> _Clause | None:
    for clause in clauses:
        if pattern.search(clause.body):
            return clause
    return None


def _amounts(text: str, unit: str) -> list[int]:
    return [int(n) for n, u in _NUM_RE.findall(text) if u.lower() == unit]


def _plural(n: int, unit: str) -> str:
    return f"{n} {unit}" + ("" if n == 1 else "s")


# --- checks ---------------------------------------------------------------------------
# Each check returns (clause label, quote, why) or None. Risk and fix are fixed per check.

Hit = tuple[str, str, str]

_RENEW_RE = re.compile(r"renews? automatically|automatically renew", re.IGNORECASE)
_CONVENIENCE_RE = re.compile(r"(\b[A-Z][a-z]+) may terminate[^.]*for convenience[^.]*", re.IGNORECASE)
_TERMINATE_ONLY_RE = re.compile(r"(\b[A-Z][a-z]+) may terminate[^.]*\bonly\b[^.]*", re.IGNORECASE)
_UNLIMITED_RE = re.compile(r"\bunlimited\b|without limit|no limit", re.IGNORECASE)
_INDEMNITY_RE = re.compile(r"(\b[A-Z][a-z]+) shall indemnify (\b[A-Z][a-z]+)")
_LAW_RE = re.compile(r"governed by the laws of (?:the )?(?:State of )?([A-Z][A-Za-z ]+?)[.,]")
_EXCLUSIVE_RE = re.compile(r"exclusive jurisdiction|waives any objection", re.IGNORECASE)
_WAIVER_RE = re.compile(r"(\b[A-Z][a-z]+) waives any objection")
_UNMARKED_RE = re.compile(r"whether or not[^.]*(marked|identified)", re.IGNORECASE)
_EXCLUSION_RE = re.compile(r"publicly available|public domain|independently developed", re.IGNORECASE)
_FOREVER_RE = re.compile(r"\bindefinitely\b|\bperpetual|\bin perpetuity\b", re.IGNORECASE)
_ASSIGN_FREE_RE = re.compile(r"(\b[A-Z][a-z]+) may assign[^.]*without consent", re.IGNORECASE)
_ASSIGN_BLOCK_RE = re.compile(r"(\b[A-Z][a-z]+) may not assign", re.IGNORECASE)


def _auto_renewal(clauses: list[_Clause]) -> Hit | None:
    clause = _find(clauses, _RENEW_RE)
    if clause is None:
        return None
    years = _amounts(clause.body, "year")
    days = _amounts(clause.body, "day")
    term = max(years) if years else None
    notice = max(days) if days else None
    if term is not None and notice is not None:
        if term <= 1 and notice <= 60:
            return None
        why = (
            f"The agreement renews automatically for another {_plural(term, 'year')} unless you cancel "
            f"at least {_plural(notice, 'day')} before the end. Miss that window once and you are "
            f"locked in for {_plural(term, 'more year')}."
        )
    else:
        why = "The agreement renews automatically, so it can roll over without anyone deciding to keep it."
    return clause.label, clause.sentence(_RENEW_RE), why


def _one_sided_termination(clauses: list[_Clause]) -> Hit | None:
    for clause in clauses:
        free = _CONVENIENCE_RE.search(clause.body)
        stuck = _TERMINATE_ONLY_RE.search(clause.body)
        if not (free and stuck) or free.group(1) == stuck.group(1):
            continue
        free_days = _amounts(free.group(0), "day")
        stuck_days = _amounts(stuck.group(0), "day")
        free_part = f" on {_plural(free_days[0], 'day')}' notice" if free_days else ""
        stuck_part = f" after a breach left uncured for {_plural(stuck_days[0], 'day')}" if stuck_days else ""
        why = (
            f"{free.group(1)} can walk away for any reason{free_part}. "
            f"{stuck.group(1)} can leave only{stuck_part or ' for cause'}. Exit rights are not mutual."
        )
        return clause.label, _clip(free.group(0).strip() + "."), why
    return None


def _uncapped_liability(clauses: list[_Clause]) -> Hit | None:
    clause = _find(clauses, _UNLIMITED_RE)
    if clause is None:
        return None
    indemnity = _INDEMNITY_RE.search(clause.body)
    if indemnity:
        why = (
            f"{indemnity.group(1)}'s liability has no cap and only {indemnity.group(1)} indemnifies "
            f"{indemnity.group(2)}. One breach could cost more than the whole deal is worth."
        )
    else:
        why = "Liability has no cap, so one breach could cost more than the whole deal is worth."
    return clause.label, clause.sentence(_UNLIMITED_RE), why


def _governing_law(clauses: list[_Clause]) -> Hit | None:
    for clause in clauses:
        law = _LAW_RE.search(clause.body)
        if not law or not _EXCLUSIVE_RE.search(clause.body):
            continue
        place = law.group(1).strip()
        waiver = _WAIVER_RE.search(clause.body)
        why = f"Disputes go only to {place} courts under {place} law"
        why += f", and {waiver.group(1)} gives up the right to object." if waiver else "."
        why += " A party based elsewhere pays to fight there."
        return clause.label, clause.sentence(_EXCLUSIVE_RE), why
    return None


def _overbroad_definition(clauses: list[_Clause]) -> Hit | None:
    clause = _find(clauses, _UNMARKED_RE)
    if clause is None:
        return None
    why = "Everything shared counts as confidential, even if nobody marked it. Nobody can tell what is covered."
    return clause.label, clause.sentence(_UNMARKED_RE), why


def _missing_exclusions(clauses: list[_Clause]) -> Hit | None:
    if any(_EXCLUSION_RE.search(c.body) for c in clauses):
        return None
    why = "There are no standard carve-outs, so even public information or things you already knew are confidential."
    return MISSING_CLAUSE, "(no exclusions clause found)", why


def _perpetual_survival(clauses: list[_Clause]) -> Hit | None:
    clause = _find(clauses, _FOREVER_RE)
    if clause is None:
        return None
    why = "The secrecy duty never ends, even for information that is years out of date."
    return clause.label, clause.sentence(_FOREVER_RE), why


def _one_sided_assignment(clauses: list[_Clause]) -> Hit | None:
    for clause in clauses:
        free = _ASSIGN_FREE_RE.search(clause.body)
        blocked = _ASSIGN_BLOCK_RE.search(clause.body)
        if free and blocked and free.group(1) != blocked.group(1):
            why = (
                f"{free.group(1)} can hand the agreement to anyone, even a competitor of "
                f"{blocked.group(1)}; {blocked.group(1)} cannot."
            )
            return clause.label, _clip(free.group(0).strip() + "."), why
    return None


_Check = tuple[str, str, frozenset[str], Callable[[list[_Clause]], Hit | None], str]

_CHECKS: tuple[_Check, ...] = (
    ("auto_renewal", "high", frozenset({"scan", "full"}), _auto_renewal,
     "Remove auto-renewal, or renew one year at a time with 30 days' notice to cancel."),
    ("one_sided_termination", "high", frozenset({"scan", "full"}), _one_sided_termination,
     "Give both parties the same right to terminate for convenience on the same notice."),
    ("uncapped_liability", "high", frozenset({"scan", "full"}), _uncapped_liability,
     "Make the indemnity mutual and cap liability, for example at fees paid in the last 12 months."),
    ("governing_law", "medium", frozenset({"scan", "full"}), _governing_law,
     "Pick a neutral law and forum, or let each party be sued at home, and delete the venue waiver."),
    ("overbroad_definition", "medium", frozenset({"full"}), _overbroad_definition,
     "Cover information marked confidential, or that a reasonable person would see as confidential."),
    ("missing_exclusions", "medium", frozenset({"full"}), _missing_exclusions,
     "Add exclusions for information that is public, already known, received lawfully "
     "from a third party, or independently developed."),
    ("perpetual_survival", "medium", frozenset({"full"}), _perpetual_survival,
     "Limit survival to 2 to 5 years after termination; keep indefinite protection only for trade secrets."),
    ("one_sided_assignment", "low", frozenset({"full"}), _one_sided_assignment,
     "Make assignment mutual: neither party assigns without consent, except to a successor in a merger."),
)
_CHECK_IDS = frozenset(c[0] for c in _CHECKS)


def _clause_order(label: str) -> int:
    head = label.split(".", 1)[0]
    return int(head) if head.isdigit() else 999


def _summary(findings: list[dict[str, str]], counts: dict[str, int]) -> str:
    if not findings:
        return "No issues found by these checks. Fine to sign, subject to your own reading."
    total = len(findings)
    parts = ", ".join(f"{counts[r]} {r}" for r in RISK_LEVELS if counts[r])
    if counts["high"]:
        first = [f["clause"] for f in findings if f["risk"] == "high"][:3]
        verdict = "Do not sign as written. Negotiate first: " + "; ".join(first) + "."
    else:
        verdict = "Can be signed after the suggested fixes are agreed."
    noun = "issue" if total == 1 else "issues"
    return f"{total} {noun}: {parts}. {verdict}"


def review_contract(text: Any, tier: Any) -> dict[str, Any]:
    """Review contract text at a tier ('scan' or 'full'). Pure and deterministic."""
    if not isinstance(tier, str) or tier not in TIERS:
        raise ReviewError("Unknown review tier.")
    if not isinstance(text, str) or not text.strip():
        raise ReviewError("Contract text is empty.")
    if len(text) > MAX_CONTRACT_CHARS:
        raise ReviewError("Contract text is too long.")
    title, clauses = _parse(text)
    findings: list[dict[str, str]] = []
    checks_run = 0
    for check_id, risk, tiers, detect, fix in _CHECKS:
        if tier not in tiers:
            continue
        checks_run += 1
        hit = detect(clauses)
        if hit is None:
            continue
        clause, quote, why = hit
        findings.append({"check": check_id, "clause": clause, "risk": risk, "why": why, "fix": fix, "quote": quote})
    findings.sort(key=lambda f: (RISK_LEVELS.index(f["risk"]), _clause_order(f["clause"]), f["check"]))
    counts = {r: sum(1 for f in findings if f["risk"] == r) for r in RISK_LEVELS}
    return {
        "tier": tier,
        "tier_name": TIERS[tier],
        "contract": title,
        "contract_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "checks_run": checks_run,
        "findings": findings,
        "counts": counts,
        "summary": _summary(findings, counts) if tier == "full" else None,
    }


_REVIEW_KEYS = frozenset(
    {"tier", "tier_name", "contract", "contract_sha256", "checks_run", "findings", "counts", "summary"}
)
_FINDING_KEYS = frozenset({"check", "clause", "risk", "why", "fix", "quote"})
_SHA_RE = re.compile(r"[0-9a-f]{64}")


def _text_ok(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= MAX_FIELD_CHARS


def validate_review(review: Any) -> dict[str, Any]:
    """Strictly check a delivered review (exact keys, types, sizes), as a buyer does on receipt."""
    if not isinstance(review, dict) or set(review) != _REVIEW_KEYS:
        raise ReviewError("Review has missing or unknown fields.")
    tier = review["tier"]
    if not isinstance(tier, str) or tier not in TIERS or review["tier_name"] != TIERS[tier]:
        raise ReviewError("Review tier is invalid.")
    if not _text_ok(review["contract"]):
        raise ReviewError("Review contract title is invalid.")
    if not isinstance(review["contract_sha256"], str) or not _SHA_RE.fullmatch(review["contract_sha256"]):
        raise ReviewError("Review contract hash is invalid.")
    checks_run = review["checks_run"]
    if type(checks_run) is not int or not 1 <= checks_run <= len(_CHECKS):
        raise ReviewError("Review check count is invalid.")
    findings = review["findings"]
    if not isinstance(findings, list) or len(findings) > min(MAX_FINDINGS, checks_run):
        raise ReviewError("Review findings are invalid.")
    for finding in findings:
        if not isinstance(finding, dict) or set(finding) != _FINDING_KEYS:
            raise ReviewError("Finding has missing or unknown fields.")
        if finding["check"] not in _CHECK_IDS or finding["risk"] not in RISK_LEVELS:
            raise ReviewError("Finding check or risk is invalid.")
        if not all(_text_ok(finding[k]) for k in ("clause", "why", "fix", "quote")):
            raise ReviewError("Finding text is empty or too long.")
    counts = review["counts"]
    expected = {r: sum(1 for f in findings if f["risk"] == r) for r in RISK_LEVELS}
    if counts != expected or any(type(v) is not int for v in counts.values()):
        raise ReviewError("Review counts do not match its findings.")
    summary = review["summary"]
    if tier == "full" and not _text_ok(summary):
        raise ReviewError("A full review needs a summary.")
    if tier == "scan" and summary is not None:
        raise ReviewError("A quick scan has no summary.")
    return review


def render_review_text(review: dict[str, Any], *, seller: str | None = None) -> str:
    """Plain-text findings table, for download next to the on-page table."""
    lines = [f"{review['tier_name']}: {review['contract']}"]
    if seller:
        lines.append(f"Reviewed by {seller}")
    lines += [SAMPLE_NOTICE, ""]
    counts = review["counts"]
    lines.append("Risks: " + ", ".join(f"{counts[r]} {r}" for r in RISK_LEVELS))
    lines.append("")
    for n, finding in enumerate(review["findings"], 1):
        lines.append(f"{n}. [{finding['risk'].upper()}] {finding['clause']}")
        lines.append(f"   Clause: {finding['quote']}")
        lines.append(f"   Why: {finding['why']}")
        lines.append(f"   Fix: {finding['fix']}")
        lines.append("")
    if review["summary"]:
        lines.append(f"Summary: {review['summary']}")
    return "\n".join(lines).rstrip() + "\n"
