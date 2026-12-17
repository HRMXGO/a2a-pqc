"""Read a buyer's chat message into a fixed intent, and plan Harbor's next step.

Harbor asks the same fixed questions of every message:

* product: captions, contract review, or not offered here;
* caption style: basic, speaker names, or not mentioned;
* contract depth: quick scan, full review, or not mentioned;
* lasting: a standing preference or rule, just this time, or not stated;
* note kind: a rule (a hard requirement) or a preference (a liking).

Gemini Decision 2 (the Gemini Decisions API) answers them when the repo ``.env`` holds a
``GEMINI_API_KEY``. Otherwise, or whenever that call fails, deterministic keyword rules
answer them, so the chat works offline. The budget is always read by a deterministic number
parser, never by a model. Below ``CONFIDENCE_THRESHOLD`` Harbor asks a clarifying question
instead of guessing.

Excluded sellers ("not Oak") are read by a deterministic name matcher. Within one conversation a
message refines the filters Harbor recalled from Cognee session memory, so "under 3 credits"
keeps the product and style asked for earlier.

The intent only chooses a canonical directory search, an optional budget and excluded sellers.
The model never scores offers, never buys and never writes long-term memory: the existing
deterministic ranking scores the offers, and purchases and permanent rules still need the
buyer's click and go through the existing API and validation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from market.chat_session import (
    CANONICAL_QUERIES,
    NOTE_GATE,
    SELLER_NAMES,
    FilterState,
    NoteCandidate,
    compose_note,
    credits as _credits,
    join_names,
)
from market.groceries import ITEM_WORDS, USUAL_LIST, ItemEdit, canonical_items, parse_line

_LOG = logging.getLogger(__name__)

GEMINI_KEY_NAME = "GEMINI_API_KEY"
GEMINI_MODEL = "gemini-decision-2"
GEMINI_API_VERSION = "v1beta"
# Pinned so no environment variable (GOOGLE_GEMINI_BASE_URL, Vertex or replay settings)
# can send the key anywhere but Google's Gemini Developer API.
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/"
GEMINI_TIMEOUT_MS = 4000
GEMINI_LABEL = "Gemini Decision 2"
KEYWORD_LABEL = "Keyword rules"

CONFIDENCE_THRESHOLD = 0.7
MAX_CHAT_CHARS = 600
MAX_REPLIES = 3
MIN_BUDGET = 1
MAX_BUDGET = 99

PRODUCTS = ("captions", "contract_review", "groceries", "not_offered")
CAPTION_STYLES = ("basic", "speakers", "not_mentioned")
CONTRACT_DEPTHS = ("quick_scan", "full_review", "not_mentioned")
LASTING = ("lasting", "just_this_time", "not_stated")
NOTE_KINDS = ("rule", "preference")
SLOT_VALUES: dict[str, tuple[str, ...]] = {
    "product": PRODUCTS,
    "caption_style": CAPTION_STYLES,
    "contract_depth": CONTRACT_DEPTHS,
    "lasting": LASTING,
    "note_kind": NOTE_KINDS,
}

# The only questions ever sent with a message. They classify; they never score or act.
DECISION_QUESTIONS: dict[str, dict[str, Any]] = {
    "product": {
        "type": "choice",
        "instructions": "Which service is the buyer asking Harbor to buy?",
        "criteria": {
            "captions": (
                "Captions or subtitles for a recording, talk, video or workshop, including "
                "WebVTT files and captions that name the speakers."
            ),
            "contract_review": "A review of a contract, NDA or agreement: its clauses, risks or terms.",
            "groceries": (
                "Groceries for the week: fruit, vegetables or a shopping list delivered from a store, "
                "organic or not."
            ),
            "not_offered": "Another product or service, a general question or a greeting.",
            "not_mentioned": (
                "The message names no product or service: it only changes a spending limit, a seller to "
                "avoid, a style, or whether it should last."
            ),
        },
    },
    "caption_style": {
        "type": "choice",
        "instructions": "Which caption style does the buyer ask for?",
        "criteria": {
            "basic": "Plain captions with only the spoken words, or captions explicitly without speaker names.",
            "speakers": "Captions that name or label who is speaking.",
            "not_mentioned": (
                "The message does not say whether speaker names are wanted, or it is not about captions."
            ),
        },
    },
    "contract_depth": {
        "type": "choice",
        "instructions": "How deep a contract review does the buyer ask for?",
        "criteria": {
            "quick_scan": "A quick, fast or high-level risk scan.",
            "full_review": "A full, thorough or clause-by-clause review.",
            "not_mentioned": (
                "The message does not say how deep the review should be, or it is not about a contract."
            ),
        },
    },
    "lasting": {
        "type": "choice",
        "instructions": (
            "Is this a lasting preference Harbor should keep for future orders, or only for this order?"
        ),
        "criteria": {
            "lasting": (
                "A standing preference or rule: the buyer says always, from now on, every time, by "
                "default, never, or asks Harbor to remember it."
            ),
            "just_this_time": "The buyer limits it to this order: just this once, only this time, for today.",
            "not_stated": "The message does not say whether it applies beyond this order.",
        },
    },
    "note_kind": {
        "type": "choice",
        "instructions": "If the buyer states what they want from Harbor, is it a hard requirement or a liking?",
        "criteria": {
            "rule": (
                "A requirement or limit Harbor must enforce: must, need, required, only, never, a "
                "spending limit, or a seller to avoid."
            ),
            "preference": (
                "A liking Harbor should favour when it can: prefer, would rather, ideally, if possible."
            ),
        },
    },
}

_INPUT_PREFIX = (
    "A buyer wrote this message to Harbor, an AI buying agent in a marketplace whose seller "
    "agents offer workshop captions, contract reviews and grocery delivery.\n\nBuyer message:\n"
)


_CLARIFY: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "product": (
        "Harbor’s sellers offer workshop captions, contract reviews and groceries. Which do you need?",
        (
            ("captions", "Workshop captions"),
            ("contract_review", "Contract review"),
            ("groceries", "Groceries"),
            ("not_offered", "Something else"),
        ),
    ),
    "caption_style": (
        "Should the captions include speaker names?",
        (("speakers", "With speaker names"), ("basic", "Basic captions"), ("not_mentioned", "Either is fine")),
    ),
    "contract_depth": (
        "Do you want a quick risk scan or a full clause review?",
        (("quick_scan", "Quick risk scan"), ("full_review", "Full clause review"), ("not_mentioned", "Show both")),
    ),
    "lasting": (
        "Should Harbor keep this for your future orders, or only for this one?",
        (("lasting", "Keep it for future orders"), ("just_this_time", "Just this order")),
    ),
}


class ChatRequestError(ValueError):
    """The chat request is malformed. Mapped to the existing ``bad_request`` code."""

    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Slot:
    value: str
    confidence: float
    source: str  # "gemini", "keywords" or "you" (a quick reply the buyer clicked)


@dataclass(frozen=True)
class Budget:
    value: int | None
    status: str  # "ok", "none", "conflict" or "out_of_range"
    text: str | None = None
    candidates: tuple[int, ...] = ()


@dataclass(frozen=True)
class Intent:
    slots: dict[str, Slot]
    budget: Budget
    parser: str  # "gemini-decision-2" or "keywords"
    latency_ms: float
    notice: str | None = None
    dollars: Budget = Budget(None, "none")
    line: str | None = None

    def value(self, name: str) -> str:
        return self.slots[name].value

    def to_dict(self) -> dict[str, Any]:
        return {
            "slots": {
                name: {"value": slot.value, "confidence": round(slot.confidence, 3), "source": slot.source}
                for name, slot in self.slots.items()
            },
            "budget": {
                "value": self.budget.value,
                "status": self.budget.status,
                "text": self.budget.text,
                "candidates": list(self.budget.candidates),
                "source": "number parser",
            },
            "dollars": {
                "value": self.dollars.value,
                "status": self.dollars.status,
                "text": self.dollars.text,
                "candidates": list(self.dollars.candidates),
                "source": "number parser",
            },
            "line": self.line,
            "parser": {
                "name": self.parser,
                "label": GEMINI_LABEL if self.parser == GEMINI_MODEL else KEYWORD_LABEL,
                "latency_ms": self.latency_ms,
                "notice": self.notice,
            },
            "threshold": CONFIDENCE_THRESHOLD,
        }


# --- Deterministic budget parser ----------------------------------------------------------

_WORD_NUMBERS = {
    word: index
    for index, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
}
_NUM = r"(?<![\d.,])(?P<num>\d{1,6}|" + "|".join(sorted(_WORD_NUMBERS, key=len, reverse=True)) + r")(?![\d]|\.\d)"
_UNIT = r"(?:credits?|cr)\b"
# A bare number after "max" counts only when "credits" follows or the clause ends,
# so "max 5 speakers" or "within 2 days" are never read as budgets.
_END = r"(?:[\s-]*" + _UNIT + r"|(?=\s*(?:$|[.,;:!?)\n]|and\b|but\b|for\b|please\b)))"
_MAX_WORDS = (
    r"max(?:imum)?|at\s+most|up\s+to|no\s+more\s+than|not\s+more\s+than|within|"
    r"budget(?:\s+(?:of|is|at))?|cap(?:ped)?(?:\s+(?:of|at))?|limit(?:\s+(?:of|is))?|"
    r"spend(?:\s+(?:up\s+to|at\s+most))?|pay(?:\s+(?:up\s+to|at\s+most))?"
)
_BUDGET_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    # (pattern, offset): "under 5 credits" means at most 4 whole credits.
    (re.compile(r"(?:<=|≤)\s*" + _NUM + _END), 0),
    (re.compile(r"\b(?:" + _MAX_WORDS + r")\s*:?\s*" + _NUM + _END), 0),
    (re.compile(r"\b(?:under|below|less\s+than|fewer\s+than)\s*" + _NUM + _END), -1),
    (re.compile(r"<\s*" + _NUM + _END), -1),
    (re.compile(r"\b" + _NUM + r"[\s-]*(?:" + _UNIT + r")?\s*(?:max(?:imum)?|tops|at\s+most|or\s+(?:less|fewer|under))\b"), 0),
)
_BARE_BUDGET = re.compile(r"\b" + _NUM + r"[\s-]*" + _UNIT)
# Credits are whole numbers: a fractional amount is asked about, never rounded.
_FRACTION_BUDGET = re.compile(r"(?<![\d.,])\d+[.,]\d+[\s-]*" + _UNIT)


def _number(raw: str) -> int:
    return _WORD_NUMBERS[raw] if raw in _WORD_NUMBERS else int(raw)


def _budget_mentions(text: str) -> list[tuple[int, str]]:
    lowered = text.casefold()
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, int, str]] = []

    def _collect(pattern: re.Pattern[str], offset: int) -> None:
        for match in pattern.finditer(lowered):
            start, end = match.span()
            if any(start < t_end and t_start < end for t_start, t_end in taken):
                continue
            taken.append((start, end))
            found.append((start, _number(match.group("num")) + offset, text[start:end].strip()))

    for pattern, offset in _BUDGET_PATTERNS:
        _collect(pattern, offset)
    _collect(_BARE_BUDGET, 0)
    return [(value, snippet) for _, value, snippet in sorted(found)]


def parse_budget(turns: Sequence[str]) -> Budget:
    """Read a credit budget. The latest turn that names one wins, so a reply can correct it."""
    for turn in reversed(turns):
        fraction = _FRACTION_BUDGET.search(turn.casefold())
        if fraction:
            return Budget(None, "out_of_range", turn[fraction.start():fraction.end()].strip())
        mentions = _budget_mentions(turn)
        if not mentions:
            continue
        values = sorted({value for value, _ in mentions})
        if len(values) > 1:
            in_range = tuple(v for v in values if MIN_BUDGET <= v <= MAX_BUDGET)
            return Budget(None, "conflict", None, in_range)
        value, snippet = mentions[-1]
        if not MIN_BUDGET <= value <= MAX_BUDGET:
            return Budget(None, "out_of_range", snippet)
        return Budget(value, "ok", snippet)
    return Budget(None, "none")


_DOLLAR_UNIT = r"(?:dollars?|bucks?|usd)\b"
_DOLLAR_END = r"(?:[\s-]*" + _DOLLAR_UNIT + r"|(?=\s*(?:$|[.,;:!?)\n]|and\b|but\b|for\b|please\b|a\s+week\b|per\s+week\b)))"
_DOLLAR_NUM = (
    r"(?P<num>\d{1,6}(?:\.00)?|"
    + "|".join(sorted(_WORD_NUMBERS, key=len, reverse=True))
    + r")(?![\d]|\.\d)"
)
_SIGN_NUM = r"\$\s*(?P<num>\d{1,6}(?:\.00)?)(?![\d]|\.\d)"
_DOLLAR_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "under/below/less than" is inclusive for USD (D3).
    re.compile(
        r"(?:(?:<=|≤|<)\s*|\b(?:" + _MAX_WORDS + r"|under|below|less\s+than|fewer\s+than)\s*:?\s*)?"
        + _SIGN_NUM
    ),
    re.compile(r"(?:<=|≤|<)\s*(?<![\d.,])" + _DOLLAR_NUM + _DOLLAR_END),
    re.compile(
        r"\b(?:" + _MAX_WORDS + r"|under|below|less\s+than|fewer\s+than)\s*:?\s*(?<![\d.,])"
        + _DOLLAR_NUM + _DOLLAR_END
    ),
    re.compile(
        r"\b" + _DOLLAR_NUM
        + r"[\s-]*(?:" + _DOLLAR_UNIT + r")?\s*(?:max(?:imum)?|tops|at\s+most|or\s+(?:less|fewer|under))\b"
    ),
)
_BARE_DOLLAR = re.compile(r"\b" + _DOLLAR_NUM + r"[\s-]*" + _DOLLAR_UNIT)
_NONZERO_DOLLAR_FRACTION = re.compile(
    r"(?:\$\s*\d+[.,](?!00(?![\d]))\d+|\b\d+[.,](?!00(?![\d]))\d+[\s-]*" + _DOLLAR_UNIT + r")"
)


def _dollar_number(raw: str) -> int:
    if raw in _WORD_NUMBERS:
        return _WORD_NUMBERS[raw]
    return int(raw.split(".", 1)[0])


def _dollar_mentions(text: str) -> list[tuple[int, str]]:
    lowered = text.casefold()
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, int, str]] = []

    def _collect(pattern: re.Pattern[str]) -> None:
        for match in pattern.finditer(lowered):
            start, end = match.span()
            if any(start < t_end and t_start < end for t_start, t_end in taken):
                continue
            taken.append((start, end))
            found.append((start, _dollar_number(match.group("num")), text[start:end].strip()))

    for pattern in _DOLLAR_PATTERNS:
        _collect(pattern)
    _collect(_BARE_DOLLAR)
    return [(value, snippet) for _, value, snippet in sorted(found)]


def parse_dollars(turns: Sequence[str]) -> Budget:
    """Read a whole-dollar grocery budget (1..99, inclusive on 'under')."""
    for turn in reversed(turns):
        fraction = _NONZERO_DOLLAR_FRACTION.search(turn.casefold())
        if fraction:
            return Budget(None, "out_of_range", turn[fraction.start():fraction.end()].strip())
        mentions = _dollar_mentions(turn)
        if not mentions:
            continue
        values = sorted({value for value, _ in mentions})
        if len(values) > 1:
            in_range = tuple(v for v in values if MIN_BUDGET <= v <= MAX_BUDGET)
            return Budget(None, "conflict", None, in_range)
        value, snippet = mentions[-1]
        if not MIN_BUDGET <= value <= MAX_BUDGET:
            return Budget(None, "out_of_range", snippet)
        return Budget(value, "ok", snippet)
    return Budget(None, "none")


# --- Deterministic seller-exclusion parser --------------------------------------------------

# Seller names come from the provisioning registry ("Oak Captions" -> "oak"), never from a model.
_SELLER_ALT = "|".join(sorted(SELLER_NAMES, key=len, reverse=True))
_SELLER_SUFFIX = r"(?:captions|contract\s+review|legal\s+review|legal|fresh|market|co-?op|organics)"
_SELLER_LIST = (
    r"(?P<names>(?:" + _SELLER_ALT + r")(?:'s)?(?:\s+" + _SELLER_SUFFIX + r")?"
    r"(?:\s*(?:,|and|or|nor|&|/)\s*(?:(?:not|no)\s+)?(?:" + _SELLER_ALT + r")(?:'s)?"
    r"(?:\s+" + _SELLER_SUFFIX + r")?)*)\b"
)
_EXCLUDE_RE = re.compile(
    r"\b(?:not|no|exclud(?:e|ing)|except(?:\s+for)?|skip|avoid|without|minus|drop|remove|ban|block"
    r"|other\s+than|any(?:one|thing|body)\s+but|but\s+not|never(?:\s+(?:use|hire|pick|buy\s+from))?"
    r"|(?:don't|do\s+not|dont)\s+(?:use|hire|pick|choose|want|buy\s+from|go\s+with))"
    r"\s+(?:from\s+|with\s+)?(?:the\s+)?" + _SELLER_LIST
)
_INCLUDE_RE = re.compile(
    r"\b(?:include|re-?include|allow|bring\s+back|consider|add\s+back|unblock|un-?exclude)\s+(?:the\s+)?"
    + _SELLER_LIST + r"(?:\s+(?:again|back|too))?"
    r"|\b(?P<ok>(?:" + _SELLER_ALT + r")(?:\s+" + _SELLER_SUFFIX + r")?)(?:'s|\s+is)\s+(?:fine|ok(?:ay)?|back\s+in|allowed)\b"
)
_NAME_RE = re.compile(r"\b(" + _SELLER_ALT + r")\b")


@dataclass(frozen=True)
class SellerFilter:
    """Sellers this message asks Harbor to leave out (``exclude``) or allow again (``include``)."""

    exclude: tuple[str, ...] = ()
    include: tuple[str, ...] = ()
    text: str | None = None


def parse_seller_filter(text: str) -> SellerFilter:
    """Read "not Oak", "exclude Pine and Willow", "Oak is fine again" with fixed patterns."""
    norm = _normalize(text)
    include: set[str] = set()
    snippets: list[str] = []
    for match in _INCLUDE_RE.finditer(norm):
        names = match.group("names") or match.group("ok") or ""
        include.update(_NAME_RE.findall(names))
        snippets.append(match.group(0).strip())
    without_include = _INCLUDE_RE.sub(" ", norm)
    exclude: set[str] = set()
    for match in _EXCLUDE_RE.finditer(without_include):
        exclude.update(_NAME_RE.findall(match.group("names")))
        snippets.append(match.group(0).strip())
    include -= exclude
    return SellerFilter(tuple(sorted(exclude)), tuple(sorted(include)), "; ".join(snippets) or None)


# --- Deterministic keyword parser ---------------------------------------------------------

_CAPTION_RE = re.compile(
    r"\b(?:closed[\s-]?captions?|captions?|captioning|captioned|subtitles?|subtitling|subtitled|web[\s-]?vtt|vtt)\b"
)
_CONTRACT_RE = re.compile(
    r"\b(?:contracts?|ndas?|non[\s-]?disclosure|agreements?|clauses?|legal\s+review|terms\s+and\s+conditions"
    # Contract risks, and the review tiers by name: no caption is a "full review" or a "risk scan".
    r"|liabilit(?:y|ies)|indemnit(?:y|ies)|indemnification|warrant(?:y|ies)|governing\s+law|non[\s-]?competes?"
    r"|(?:full|thorough|complete|detailed|in[\s-]depth|quick|risk)\s+(?:clause\s+|legal\s+)?(?:review|scan))\b"
)
_GROCERY_ITEMS_ALT = "|".join(sorted(ITEM_WORDS, key=len, reverse=True))
_GROCERY_RE = re.compile(
    rf"\b(?:grocer(?:y|ies)|produce|veggies?|vegetables?|fruits?|shopping\s+list|{_GROCERY_ITEMS_ALT})\b"
)
_SPEAKER_NEG_RE = re.compile(
    r"\b(?:without|no|not|skip|don't\s+need|do\s+not\s+need|dont\s+need)\s+(?:any\s+|the\s+)?"
    r"(?:speaker(?:s|'s)?(?:\s+(?:names?|labels?|ids?|identification))?|names)\b"
)
_SPEAKER_POS_RE = re.compile(
    r"\b(?:speaker(?:s|'s)?[\s-]+(?:names?|labels?|labell?ed|ids?|identification|attribution)"
    r"|who(?:'s|\s+is)\s+(?:speaking|talking)"
    r"|names?\s+(?:of\s+)?(?:the\s+|each\s+)?(?:speakers?|presenters?|people)"
    r"|label(?:s|l?ed|l?ing)?\s+(?:each\s+|the\s+)?speakers?"
    r"|with\s+(?:the\s+)?(?:speakers?|names)"
    r"|diari[sz]\w*)\b"
)
_BASIC_RE = re.compile(r"\b(?:basic|plain|simple|just\s+the\s+(?:text|words)|text\s+only)\b")
_QUICK_RE = re.compile(r"\b(?:quick(?:ly)?|fast|skim|scan|high[\s-]level|rapid|overview)\b")
_FULL_RE = re.compile(
    r"\b(?:full|thorough(?:ly)?|detailed|complete|comprehensive|in[\s-]depth|deep|every\s+clause"
    r"|clause[\s-]by[\s-]clause|line[\s-]by[\s-]line|careful(?:ly)?)\b"
)
_REMEMBER_NEG_RE = re.compile(
    r"\b(?:don't|do\s+not|dont|never)\s+(?:remember|save|store|keep)\b[^.!?\n]*"
    r"|\b(?:just|only)\s+(?:for\s+)?this\s+(?:once|time|order|one|purchase|request|search|job)\b"
    r"|\bone[\s-]off\b|\bthis\s+time\s+only\b"
)
_REMEMBER_POS_RE = re.compile(
    r"\b(?:remember|memori[sz]e|save\s+(?:it|this|that)|(?:as|make\s+(?:it|this|that))\s+(?:a\s+|my\s+)?"
    r"(?:rule|default|preference)|from\s+now\s+on|going\s+forward|always|every\s+time"
    r"|for\s+(?:all\s+)?future\s+(?:orders|workshops|jobs|recordings)|by\s+default)\b"
)
_PREFERENCE_RE = re.compile(
    r"\b(?:prefer(?:ably|red|ence|s)?|i'?d\s+rather|would\s+rather|rather\s+have|ideally"
    r"|i'?d\s+like|would\s+like|if\s+possible|nice\s+to\s+have|where\s+possible)\b"
)
_RULE_RE = re.compile(
    r"\b(?:must|need(?:s|ed)?|require[sd]?|required|have\s+to|only|never|always|don't\s+(?:use|hire)"
    r"|do\s+not\s+(?:use|hire)|no\s+more\s+than|at\s+most|max(?:imum)?)\b"
)
_UNSURE = 0.5
# Inside a conversation a refining message keeps its product unless Gemini is this sure the
# buyer asked for something Harbor doesn't sell ("boba tea under 4 credits").
DECLINE_IN_CONVERSATION = 0.9
# No product word at all: below the threshold, so Harbor asks rather than assuming "not offered".
_NO_PRODUCT_SIGNAL = 0.6


def _normalize(text: str) -> str:
    return " ".join(text.replace("’", "'").replace("‘", "'").casefold().split())


def keyword_slots(text: str) -> dict[str, Slot]:
    """Answer the fixed questions with keyword rules. Conflicting cues are reported as unsure."""
    norm = _normalize(text)

    speaker_neg = bool(_SPEAKER_NEG_RE.search(norm))
    without_neg = _SPEAKER_NEG_RE.sub(" ", norm)
    speaker_pos = bool(_SPEAKER_POS_RE.search(without_neg))
    basic = speaker_neg or bool(_BASIC_RE.search(without_neg))

    caption_cue = bool(_CAPTION_RE.search(norm)) or speaker_pos
    contract_cue = bool(_CONTRACT_RE.search(norm))
    grocery_cue = bool(_GROCERY_RE.search(norm))
    if sum((caption_cue, contract_cue, grocery_cue)) > 1:
        product = Slot("not_offered", _UNSURE, "keywords")
    elif caption_cue:
        product = Slot("captions", 1.0, "keywords")
    elif contract_cue:
        product = Slot("contract_review", 1.0, "keywords")
    elif grocery_cue:
        product = Slot("groceries", 1.0, "keywords")
    else:
        product = Slot("not_mentioned", _NO_PRODUCT_SIGNAL, "keywords")

    if speaker_pos and basic:
        style = Slot("not_mentioned", _UNSURE, "keywords")
    elif speaker_pos:
        style = Slot("speakers", 1.0, "keywords")
    elif basic:
        style = Slot("basic", 1.0, "keywords")
    else:
        style = Slot("not_mentioned", 1.0, "keywords")

    quick, full = bool(_QUICK_RE.search(norm)), bool(_FULL_RE.search(norm))
    if quick and full:
        depth = Slot("not_mentioned", _UNSURE, "keywords")
    elif quick:
        depth = Slot("quick_scan", 1.0, "keywords")
    elif full:
        depth = Slot("full_review", 1.0, "keywords")
    else:
        depth = Slot("not_mentioned", 1.0, "keywords")

    one_off = bool(_REMEMBER_NEG_RE.search(norm))
    standing = bool(_REMEMBER_POS_RE.search(_REMEMBER_NEG_RE.sub(" ", norm)))
    if one_off and standing:
        lasting = Slot("not_stated", _UNSURE, "keywords")
    elif standing:
        lasting = Slot("lasting", 1.0, "keywords")
    elif one_off:
        lasting = Slot("just_this_time", 1.0, "keywords")
    else:
        lasting = Slot("not_stated", 1.0, "keywords")

    likes = bool(_PREFERENCE_RE.search(norm))
    needs = bool(_RULE_RE.search(norm))
    if likes and not needs:
        kind = Slot("preference", 1.0, "keywords")
    elif needs and not likes:
        kind = Slot("rule", 1.0, "keywords")
    else:  # neither or both: a stated limit is enforced, so it is a rule unless they say "prefer"
        kind = Slot("rule", 0.8, "keywords")

    return {
        "product": product,
        "caption_style": style,
        "contract_depth": depth,
        "lasting": lasting,
        "note_kind": kind,
    }


# --- Gemini Decision 2 ---------------------------------------------------------------------


class GeminiUnavailable(RuntimeError):
    """Gemini could not answer. ``notice`` is one line for the buyer; ``sticky`` stops retries."""

    def __init__(self, code: str, notice: str, *, sticky: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.notice = notice
        self.sticky = sticky


def read_gemini_key(dotenv_path: Path | None) -> str | None:
    """Read GEMINI_API_KEY from the repo .env only: never from the process environment."""
    if dotenv_path is None or not dotenv_path.is_file():
        return None
    from dotenv import dotenv_values

    value = (dotenv_values(dotenv_path).get(GEMINI_KEY_NAME) or "").strip()
    return value or None


def build_gemini_client(api_key: str) -> Any:
    """A Gemini Developer API client whose key can only reach Google's endpoint."""
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        vertexai=False,
        # Explicit, so GOOGLE_GENAI_CLIENT_MODE and friends cannot turn on request recording.
        debug_config=genai.client.DebugConfig(client_mode=None, replays_directory=None, replay_id=None),
        http_options=types.HttpOptions(
            api_version=GEMINI_API_VERSION,
            base_url=GEMINI_BASE_URL,
            timeout=GEMINI_TIMEOUT_MS,
            # One attempt: a slow answer falls back to keyword rules instead of retrying.
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def _field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)


def _probability(raw: Any) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise GeminiUnavailable("invalid_answer", "Gemini Decision 2 returned an unreadable answer, so Harbor used keyword rules.")
    value = float(raw)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise GeminiUnavailable("invalid_answer", "Gemini Decision 2 returned an unreadable answer, so Harbor used keyword rules.")
    return value


def slots_from_decision(result: Any) -> dict[str, Slot]:
    """Validate a Decisions API result against the fixed questions. Anything else is rejected."""
    feedback = _field(result, "prompt_feedback")
    if feedback is not None and _field(feedback, "block_reason"):
        raise GeminiUnavailable("blocked", "Gemini declined to read this message, so Harbor used keyword rules.")
    answers = _field(result, "answers")
    if not isinstance(answers, Mapping) or set(answers) != set(DECISION_QUESTIONS):
        raise GeminiUnavailable("invalid_answer", "Gemini Decision 2 returned an unreadable answer, so Harbor used keyword rules.")
    slots: dict[str, Slot] = {}
    for name, spec in DECISION_QUESTIONS.items():
        answer = answers[name]
        confidence = _probability(_field(answer, "confidence"))
        choice = _field(answer, "choice")  # every question is a choice among its fixed criteria
        if spec["type"] != "choice" or choice not in spec["criteria"]:
            raise GeminiUnavailable(
                "invalid_answer", "Gemini Decision 2 returned an unreadable answer, so Harbor used keyword rules."
            )
        slots[name] = Slot(str(choice), confidence, "gemini")
    return slots


_SAFETY_CODES = ("safety", "prohibited_content", "blocklist", "image_safety", "content_blocked")


def classify_gemini_error(exc: BaseException) -> GeminiUnavailable:
    """Map an SDK or transport error to a one-line notice. The error text is never shown or logged."""
    if isinstance(exc, GeminiUnavailable):
        return exc
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(exc, "code", None) if isinstance(getattr(exc, "code", None), int) else None
    name = type(exc).__name__
    body = getattr(exc, "body", None)
    detail = (json.dumps(body) if isinstance(body, (dict, list)) else str(body or "")).casefold()
    if status in (401, 403, 404):
        return GeminiUnavailable(
            "not_enabled",
            "Gemini Decision 2 isn’t available for this API key, so Harbor used keyword rules.",
            sticky=True,
        )
    if status == 400 and ("api_key_invalid" in detail or "api key not valid" in detail):
        return GeminiUnavailable(
            "invalid_key", "Google rejected the GEMINI_API_KEY, so Harbor used keyword rules.", sticky=True
        )
    if status == 400 and any(code in detail for code in _SAFETY_CODES):
        return GeminiUnavailable("blocked", "Gemini declined to read this message, so Harbor used keyword rules.")
    if status == 429:
        return GeminiUnavailable("rate_limited", "Gemini Decision 2 is rate limited right now, so Harbor used keyword rules.")
    if isinstance(status, int) and status >= 500:
        return GeminiUnavailable("unavailable", "Gemini Decision 2 is unavailable right now, so Harbor used keyword rules.")
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "Timeout" in name:
        return GeminiUnavailable(
            "timeout",
            f"Gemini Decision 2 didn’t answer within {GEMINI_TIMEOUT_MS // 1000} s, so Harbor used keyword rules.",
        )
    if "Connection" in name or isinstance(exc, OSError):
        return GeminiUnavailable("unreachable", "Harbor couldn’t reach Gemini Decision 2, so it used keyword rules.")
    if status == 400:
        return GeminiUnavailable("bad_request", "Gemini Decision 2 couldn’t read this message, so Harbor used keyword rules.")
    return GeminiUnavailable("error", "Gemini Decision 2 failed, so Harbor used keyword rules.")


class GeminiDecisionReader:
    """Answers the fixed questions with Gemini Decision 2 through the Decisions API."""

    def __init__(self, api_key: str, *, client_factory: Callable[[str], Any] = build_gemini_client) -> None:
        self.__api_key = api_key
        self._client_factory = client_factory
        self._client: Any = None

    def __repr__(self) -> str:  # never show the key
        return f"GeminiDecisionReader(model={GEMINI_MODEL!r})"

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                self._client = self._client_factory(self.__api_key)
            except ImportError as exc:
                raise GeminiUnavailable(
                    "not_installed", "google-genai isn’t installed, so Harbor used keyword rules.", sticky=True
                ) from exc
        return self._client

    def prepare(self) -> None:
        """Import the SDK and build the client ahead of the first message. No network call."""
        self._get_client()

    async def read(self, text: str) -> dict[str, Slot]:
        client = self._get_client()
        # A hard bound on top of the SDK timeout keeps a stuck call from blocking the chat.
        result = await asyncio.wait_for(
            client.aio.decisions.create(
                model=GEMINI_MODEL,
                input=_INPUT_PREFIX + text,
                questions=DECISION_QUESTIONS,
            ),
            timeout=GEMINI_TIMEOUT_MS / 1000 + 1.0,
        )
        return slots_from_decision(result)


class IntentReader:
    """Gemini Decision 2 when configured and working, deterministic keyword rules otherwise."""

    def __init__(
        self,
        gemini: GeminiDecisionReader | None = None,
        *,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._gemini = gemini
        self._clock = clock
        self._disabled_notice: str | None = None

    @classmethod
    def from_dotenv(cls, dotenv_path: Path | None) -> IntentReader:
        key = read_gemini_key(dotenv_path)
        return cls(GeminiDecisionReader(key) if key else None)

    def prepare(self) -> None:
        """Build the Gemini client at server start so the first message doesn't pay for it."""
        if self._gemini is None or self._disabled_notice is not None:
            return
        try:
            self._gemini.prepare()
        except Exception as exc:  # the chat still works with keyword rules
            unavailable = classify_gemini_error(exc)
            _LOG.warning("gemini_decisions_prepare %s (%s)", unavailable.code, type(exc).__name__)
            if unavailable.sticky:
                self._disabled_notice = unavailable.notice

    def status(self) -> dict[str, Any]:
        if self._gemini is None:
            return {
                "parser": "keywords",
                "label": KEYWORD_LABEL,
                "reason": f"No {GEMINI_KEY_NAME} in the repo .env, so Harbor reads messages with keyword rules.",
            }
        if self._disabled_notice:
            return {"parser": "keywords", "label": KEYWORD_LABEL, "reason": self._disabled_notice}
        return {"parser": GEMINI_MODEL, "label": GEMINI_LABEL, "reason": None}

    async def read(self, turns: Sequence[str], resolved: Mapping[str, Any] | None = None) -> Intent:
        text = "\n".join(turns)
        start = self._clock()
        parser, notice, slots = "keywords", None, None
        if self._gemini is not None and self._disabled_notice is None:
            try:
                slots = await self._gemini.read(text)
                parser = GEMINI_MODEL
            except Exception as exc:  # every failure falls back; nothing reaches the buyer but one line
                unavailable = classify_gemini_error(exc)
                _LOG.warning("gemini_decisions_fallback %s (%s)", unavailable.code, type(exc).__name__)
                notice = unavailable.notice
                if unavailable.sticky:
                    self._disabled_notice = unavailable.notice
        elif self._disabled_notice is not None:
            notice = self._disabled_notice
        if slots is None:
            slots = keyword_slots(text)
        budget = parse_budget(turns)
        dollars = parse_dollars(turns)
        line = parse_line(text)
        latency_ms = round((self._clock() - start) * 1000, 2)
        for name, value in (resolved or {}).items():
            if name == "budget":
                budget = Budget(int(value), "ok", "your answer")
                dollars = Budget(int(value), "ok", "your answer")
            else:
                slots[name] = Slot(str(value), 1.0, "you")
        return Intent(
            slots=slots,
            budget=budget,
            parser=parser,
            latency_ms=latency_ms,
            notice=notice,
            dollars=dollars,
            line=line,
        )


# --- Request validation and planning -------------------------------------------------------


@dataclass(frozen=True)
class ChatRequest:
    turns: list[str]
    resolved: dict[str, Any]
    session_id: str | None  # checked against the server's signature by the web layer


def parse_chat_request(body: Mapping[str, Any]) -> ChatRequest:
    """Validate ``{"message", "replies"?, "resolved"?, "session_id"?}`` exactly."""
    allowed = {"message", "replies", "resolved", "session_id"}
    if not isinstance(body, Mapping) or "message" not in body or set(body) - allowed:
        raise ChatRequestError("Send a message to Harbor.")
    replies = body.get("replies", [])
    if not isinstance(replies, list) or len(replies) > MAX_REPLIES:
        raise ChatRequestError(f"Send at most {MAX_REPLIES} replies.")
    turns: list[str] = []
    for raw in [body["message"], *replies]:
        if not isinstance(raw, str) or not raw.strip():
            raise ChatRequestError("Each message needs some text.")
        turns.append(" ".join(raw.split()))
    if sum(len(turn) for turn in turns) > MAX_CHAT_CHARS:
        raise ChatRequestError(f"Keep the conversation under {MAX_CHAT_CHARS} characters.")
    resolved = body.get("resolved", {})
    if not isinstance(resolved, Mapping):
        raise ChatRequestError("Quick answers must be an object.")
    clean: dict[str, Any] = {}
    for name, value in resolved.items():
        if name == "budget":
            if isinstance(value, bool) or not isinstance(value, int) or not MIN_BUDGET <= value <= MAX_BUDGET:
                raise ChatRequestError(f"A budget must be {MIN_BUDGET} to {MAX_BUDGET} credits.")
        elif name not in SLOT_VALUES or value not in SLOT_VALUES[name]:
            raise ChatRequestError("Choose one of Harbor’s answers.")
        clean[name] = value
    session_id = body.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or len(session_id) > 100):
        raise ChatRequestError("This conversation id isn’t valid. Start a new conversation.")
    return ChatRequest(turns, clean, session_id)


def describe_filters(state: FilterState) -> str:
    if state.product == "groceries":
        what = "organic groceries" if state.line == "organic" else "groceries"
        if state.items:
            what += ": " + join_names(state.items, last="and")
        sep = ", " if state.items else " "
        limit = f"{sep}for at most ${state.cap} a week, delivery included" if state.cap is not None else ""
        names = [SELLER_NAMES[sid] for sid in state.exclude]
        avoid = f", not from {join_names(names)}" if names else ""
        return f"You asked for {what}{limit}{avoid}."
    if state.product == "captions":
        what = {
            "speakers": "workshop captions with speaker names",
            "basic": "basic workshop captions without speaker names",
        }.get(state.style, "workshop captions")
    else:
        what = {
            "quick_scan": "a quick risk scan of the sample contract",
            "full_review": "a full clause review of the sample contract",
        }.get(state.depth, "a contract review of the sample contract")
    limit = f" for at most {_credits(state.cap)}" if state.cap is not None else ""
    names = [SELLER_NAMES[sid] for sid in state.exclude]
    avoid = f", not from {join_names(names)}" if names else ""
    return f"You asked for {what}{limit}{avoid}."


def _budget_of(product: str, intent: Intent) -> Budget:
    return intent.dollars if product == "groceries" else intent.budget


def plan_chat(
    intent: Intent,
    *,
    prior: FilterState | None = None,
    sellers: SellerFilter | None = None,
    threshold: float = CONFIDENCE_THRESHOLD,
    pinned: Mapping[str, FilterState] | None = None,
    items: ItemEdit | None = None,
    usual: Sequence[str] = USUAL_LIST,
) -> dict[str, Any]:
    """Decide Harbor's next step: ask, decline, or run a canonical search with merged filters.

    ``prior`` is what this conversation asked for before (recalled from Cognee session
    memory). A message that only refines ("under 3 credits", "not Oak") keeps its product,
    style and budget; anything the message names replaces the earlier value. A one-off
    ("just this time", "only for this purchase") applies to this search alone: the plan says
    ``once`` and it is never stored, as the conversation's filters, a note or a rule.

    ``pinned`` holds each product's pinned filters (permanent notes, see market.pins). A
    conversation that has not asked for this product yet starts from them; what the message
    says still wins, and the plan says ``pinned`` when any of them applied.
    """
    sellers = sellers or SellerFilter()

    def _clarify(slot: str, question: str | None = None, options: Sequence[tuple[Any, str]] | None = None) -> dict[str, Any]:
        default_question, default_options = _CLARIFY.get(slot, ("", ()))
        chosen = options if options is not None else default_options
        return {
            "status": "clarify",
            "reply": question or default_question,
            "clarify": {
                "slot": slot,
                "question": question or default_question,
                "options": [{"value": value, "label": label} for value, label in chosen],
            },
            "query": None,
            "budget": None,
            "exclude": [],
            "items": None,
            "line": None,
            "filters": None,
            "note": None,
            "refined": False,
            "once": False,
            "pinned": False,
        }

    slots = intent.slots
    style_slot, depth_slot, lasting_slot = slots["caption_style"], slots["contract_depth"], slots["lasting"]
    has_item_edit = items is not None and (items.base or bool(items.named) or bool(items.add) or bool(items.remove))
    refines = (
        intent.budget.status != "none"
        or intent.dollars.status != "none"
        or intent.line == "organic"
        or has_item_edit
        or bool(sellers.exclude or sellers.include)
        or (style_slot.value != "not_mentioned" and style_slot.confidence >= threshold)
        or (depth_slot.value != "not_mentioned" and depth_slot.confidence >= threshold)
        or (lasting_slot.value == "lasting" and lasting_slot.confidence >= threshold)
    )
    product_slot = slots["product"]
    inherited = False
    off_catalog = product_slot.value == "not_offered" and product_slot.confidence >= DECLINE_IN_CONVERSATION
    if product_slot.value in ("captions", "contract_review", "groceries") and product_slot.confidence >= threshold:
        product = product_slot.value
    elif prior is not None and refines and not off_catalog:
        # "under 4 credits", "not Oak", "remember that": the conversation's product carries over.
        product, inherited = prior.product, True
    elif product_slot.value == "not_mentioned" or product_slot.confidence < threshold:
        return _clarify("product")
    else:
        return {
            "status": "not_offered",
            "reply": "No seller in this marketplace offers that. Harbor can buy workshop captions, a contract review or groceries.",
            "clarify": None,
            "query": None,
            "budget": None,
            "exclude": [],
            "items": None,
            "line": None,
            "filters": None,
            "note": None,
            "refined": False,
            "once": False,
            "pinned": False,
        }
    same = prior is not None and prior.product == product
    # This conversation's own filters for the product, or else the pinned ones.
    base = prior if same else (pinned or {}).get(product)
    if product == "captions" and style_slot.confidence < threshold:
        return _clarify("caption_style")
    if product == "contract_review" and depth_slot.confidence < threshold:
        return _clarify("contract_depth")
    active_budget = _budget_of(product, intent)
    if active_budget.status == "conflict":
        if product == "groceries":
            options = [(value, f"${value}") for value in active_budget.candidates]
            if len(active_budget.candidates) == 2:
                question = f"Which budget did you mean: ${active_budget.candidates[0]} or ${active_budget.candidates[1]}?"
            else:
                question = "Your message names more than one budget. What’s the most you want to spend?"
            return _clarify("budget", question, options)
        options = [(value, _credits(value)) for value in active_budget.candidates]
        return _clarify("budget", "Your message names more than one budget. What’s the most you want to spend?", options)
    if active_budget.status == "out_of_range":
        if product == "groceries":
            return _clarify(
                "budget",
                "A grocery budget is a whole number of dollars from 1 to 99. What's the most you want to spend?",
                [],
            )
        return _clarify(
            "budget",
            f"Budgets are whole credits from {MIN_BUDGET} to {MAX_BUDGET}. What’s the most you want to spend?",
            [],
        )
    if lasting_slot.confidence < threshold:
        return _clarify("lasting")

    mentioned: set[str] = set()
    style = depth = line = "not_mentioned"
    items_tuple: tuple[str, ...] = ()
    if product == "captions":
        if style_slot.value != "not_mentioned":
            style = style_slot.value
            mentioned.add("style")
        elif base is not None:
            style = base.style
    elif product == "contract_review":
        if depth_slot.value != "not_mentioned":
            depth = depth_slot.value
            mentioned.add("depth")
        elif base is not None:
            depth = base.depth
    else:
        if intent.line == "organic":
            line = "organic"
            mentioned.add("line")
        elif base is not None:
            line = base.line
        base_items = canonical_items(usual)
        prior_items = base.items if base is not None and base.items else ()
        if items is None:
            items_tuple = prior_items or base_items
        else:
            if items.base or (not items.named and not prior_items):
                start = base_items
            elif items.named:
                start = items.named
            else:
                start = prior_items
            remove_set = set(items.remove)
            items_tuple = canonical_items(tuple(i for i in (*start, *items.add) if i not in remove_set))
    if active_budget.status == "ok":
        cap = active_budget.value
        mentioned.add("cap")
    else:
        cap = base.cap if base is not None else None
    excluded = set(prior.exclude) if prior is not None else set()
    if base is not None and not same:
        excluded |= set(base.exclude)
    excluded = (excluded | set(sellers.exclude)) - set(sellers.include)
    if sellers.exclude:
        mentioned.add("exclude")
    lasting = lasting_slot.value == "lasting"
    state = FilterState(product, style, depth, cap, tuple(sorted(excluded)), lasting, line=line, items=items_tuple)

    note: NoteCandidate | None = None
    note_skipped = None
    if lasting and lasting_slot.confidence >= NOTE_GATE:
        note = compose_note(state, mentioned, slots["note_kind"].value, lasting_slot.confidence)
        if note is None:
            note_skipped = (
                "Tell Harbor what should last, such as a caption style, a budget or a seller to avoid, "
                "and it will note it."
            )
    elif lasting:
        note_skipped = (
            f"Harbor is only {round(lasting_slot.confidence * 100)}% sure this is lasting, "
            "so it didn’t add a note."
        )

    kept = same and (
        (product == "captions" and "style" not in mentioned and prior.style != "not_mentioned")
        or (product == "contract_review" and "depth" not in mentioned and prior.depth != "not_mentioned")
        or (product == "groceries" and "line" not in mentioned and prior.line != "not_mentioned")
        or (product == "groceries" and bool(prior.items) and not (items and (items.base or items.named)))
        or ("cap" not in mentioned and prior.cap is not None)
        or bool(prior.exclude)
    )
    from_pins = base is not None and not same and (
        (product == "captions" and "style" not in mentioned and base.style != "not_mentioned")
        or (product == "contract_review" and "depth" not in mentioned and base.depth != "not_mentioned")
        or (product == "groceries" and "line" not in mentioned and base.line != "not_mentioned")
        or ("cap" not in mentioned and base.cap is not None)
        or bool(set(base.exclude) & set(state.exclude))
    )
    reply = describe_filters(state)
    if inherited or kept:
        reply = "Refining this conversation’s search. " + reply
    elif from_pins:
        reply = "Starting from your pinned notes. " + reply
    once = lasting_slot.value == "just_this_time"
    if once:
        reply += " Just for this order: Harbor won’t keep it in this conversation’s memory, a note or a rule."
    if note_skipped:
        reply += " " + note_skipped
    return {
        "status": "search",
        "reply": reply,
        "clarify": None,
        "query": state.query,
        "budget": state.cap,
        "exclude": list(state.exclude),
        "items": list(state.items) if product == "groceries" and state.items else None,
        "line": state.line if product == "groceries" and state.line != "not_mentioned" else None,
        "filters": state.to_dict(),
        "note": note.to_dict() if note else None,
        "refined": inherited or kept,
        "once": once,
        "pinned": from_pins,
    }
