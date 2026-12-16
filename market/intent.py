"""Read a buyer's chat message into a fixed intent, and plan Harbor's next step.

Harbor asks the same fixed questions of every message:

* product: captions, contract review, or not offered here;
* caption style: basic, speaker names, or not mentioned;
* contract depth: quick scan, full review, or not mentioned;
* remember: whether to keep the request as a rule (yes or no).

Gemini Decision 2 (the Gemini Decisions API) answers them when the repo ``.env`` holds a
``GEMINI_API_KEY``. Otherwise, or whenever that call fails, deterministic keyword rules
answer them, so the chat works offline. The budget is always read by a deterministic number
parser, never by a model. Below ``CONFIDENCE_THRESHOLD`` Harbor asks a clarifying question
instead of guessing.

The intent only chooses a canonical directory search and an optional budget. The model never
scores offers, never buys and never writes memory: the existing deterministic ranking scores
the offers, and purchases and memory saves still need the buyer's click and go through the
existing API and validation.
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

PRODUCTS = ("captions", "contract_review", "not_offered")
CAPTION_STYLES = ("basic", "speakers", "not_mentioned")
CONTRACT_DEPTHS = ("quick_scan", "full_review", "not_mentioned")
YES_NO = ("yes", "no")
SLOT_VALUES: dict[str, tuple[str, ...]] = {
    "product": PRODUCTS,
    "caption_style": CAPTION_STYLES,
    "contract_depth": CONTRACT_DEPTHS,
    "remember": YES_NO,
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
            "not_offered": (
                "Anything else: another product or service, a general question, a greeting, "
                "or no clear request."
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
    "remember": {
        "type": "noul",
        "instructions": (
            "Does the buyer ask Harbor to remember this request as a standing rule for future orders?"
        ),
        "criteria": {
            "true_description": (
                "The buyer says to remember it, to always do it, to make it a rule or a default, "
                "or to apply it from now on."
            ),
            "false_description": "The buyer asks only about this order, or says nothing about future orders.",
        },
    },
}

_INPUT_PREFIX = (
    "A buyer wrote this message to Harbor, an AI buying agent in a marketplace whose seller "
    "agents offer workshop captions and contract reviews.\n\nBuyer message:\n"
)

# Canonical directory searches: the existing matcher filters tiers by these terms.
CANONICAL_QUERIES: dict[tuple[str, str], str] = {
    ("captions", "speakers"): "captions with speaker names",
    ("captions", "basic"): "basic captions",
    ("captions", "not_mentioned"): "captions",
    ("contract_review", "quick_scan"): "quick risk scan contract review",
    ("contract_review", "full_review"): "full clause review",
    ("contract_review", "not_mentioned"): "contract review",
}

_CLARIFY: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "product": (
        "Harbor’s sellers offer workshop captions and contract reviews. Which do you need?",
        (("captions", "Workshop captions"), ("contract_review", "Contract review"), ("not_offered", "Something else")),
    ),
    "caption_style": (
        "Should the captions include speaker names?",
        (("speakers", "With speaker names"), ("basic", "Basic captions"), ("not_mentioned", "Either is fine")),
    ),
    "contract_depth": (
        "Do you want a quick risk scan or a full clause review?",
        (("quick_scan", "Quick risk scan"), ("full_review", "Full clause review"), ("not_mentioned", "Show both")),
    ),
    "remember": (
        "Should Harbor remember this as a rule for future orders?",
        (("yes", "Yes, remember it"), ("no", "Just this order")),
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


# --- Deterministic keyword parser ---------------------------------------------------------

_CAPTION_RE = re.compile(
    r"\b(?:closed[\s-]?captions?|captions?|captioning|captioned|subtitles?|subtitling|subtitled|web[\s-]?vtt|vtt)\b"
)
_CONTRACT_RE = re.compile(
    r"\b(?:contracts?|ndas?|non[\s-]?disclosure|agreements?|clauses?|legal\s+review|terms\s+and\s+conditions)\b"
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
    r"|\b(?:just|only)\s+(?:for\s+)?this\s+(?:once|time|order|one)\b"
    r"|\bone[\s-]off\b|\bthis\s+time\s+only\b"
)
_REMEMBER_POS_RE = re.compile(
    r"\b(?:remember|memori[sz]e|save\s+(?:it|this|that)|(?:as|make\s+(?:it|this|that))\s+(?:a\s+|my\s+)?"
    r"(?:rule|default|preference)|from\s+now\s+on|going\s+forward|always|every\s+time"
    r"|for\s+(?:all\s+)?future\s+(?:orders|workshops|jobs|recordings)|by\s+default)\b"
)
_UNSURE = 0.5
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
    if caption_cue and contract_cue:
        product = Slot("not_offered", _UNSURE, "keywords")
    elif caption_cue:
        product = Slot("captions", 1.0, "keywords")
    elif contract_cue:
        product = Slot("contract_review", 1.0, "keywords")
    else:
        product = Slot("not_offered", _NO_PRODUCT_SIGNAL, "keywords")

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

    remember_neg = bool(_REMEMBER_NEG_RE.search(norm))
    remember_pos = bool(_REMEMBER_POS_RE.search(_REMEMBER_NEG_RE.sub(" ", norm)))
    if remember_neg and remember_pos:
        remember = Slot("no", _UNSURE, "keywords")
    elif remember_pos:
        remember = Slot("yes", 1.0, "keywords")
    else:
        remember = Slot("no", 1.0, "keywords")

    return {"product": product, "caption_style": style, "contract_depth": depth, "remember": remember}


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
        if spec["type"] == "noul":
            p_yes = _probability(_field(answer, "noul"))
            slots[name] = Slot("yes" if p_yes >= 0.5 else "no", confidence, "gemini")
        else:
            choice = _field(answer, "choice")
            if choice not in spec["criteria"]:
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
        latency_ms = round((self._clock() - start) * 1000, 2)
        for name, value in (resolved or {}).items():
            if name == "budget":
                budget = Budget(int(value), "ok", "your answer")
            else:
                slots[name] = Slot(str(value), 1.0, "you")
        return Intent(slots=slots, budget=budget, parser=parser, latency_ms=latency_ms, notice=notice)


# --- Request validation and planning -------------------------------------------------------


def parse_chat_request(body: Mapping[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Validate ``{"message", "replies"?, "resolved"?}`` exactly; return the turns and quick replies."""
    if not isinstance(body, Mapping) or "message" not in body or set(body) - {"message", "replies", "resolved"}:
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
    return turns, clean


def _credits(amount: int) -> str:
    return f"{amount} credit{'' if amount == 1 else 's'}"


def _describe(intent: Intent) -> str:
    product = intent.value("product")
    if product == "captions":
        style = intent.value("caption_style")
        what = {
            "speakers": "workshop captions with speaker names",
            "basic": "basic workshop captions without speaker names",
        }.get(style, "workshop captions")
    else:
        depth = intent.value("contract_depth")
        what = {
            "quick_scan": "a quick risk scan of the sample contract",
            "full_review": "a full clause review of the sample contract",
        }.get(depth, "a contract review of the sample contract")
    budget = intent.budget
    limit = f" for at most {_credits(budget.value)}" if budget.value is not None else ""
    return f"You asked for {what}{limit}."


def plan_chat(intent: Intent, *, threshold: float = CONFIDENCE_THRESHOLD) -> dict[str, Any]:
    """Decide Harbor's next step from the intent: ask, decline, or run a canonical search."""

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
        }

    slots = intent.slots
    if slots["product"].confidence < threshold:
        return _clarify("product")
    product = slots["product"].value
    if product == "not_offered":
        return {
            "status": "not_offered",
            "reply": "No seller in this marketplace offers that. Harbor can buy workshop captions or a contract review.",
            "clarify": None,
            "query": None,
            "budget": None,
        }
    if product == "captions" and slots["caption_style"].confidence < threshold:
        return _clarify("caption_style")
    if product == "contract_review" and slots["contract_depth"].confidence < threshold:
        return _clarify("contract_depth")
    if intent.budget.status == "conflict":
        options = [(value, _credits(value)) for value in intent.budget.candidates]
        return _clarify("budget", "Your message names more than one budget. What’s the most you want to spend?", options)
    if intent.budget.status == "out_of_range":
        return _clarify(
            "budget",
            f"Budgets are whole credits from {MIN_BUDGET} to {MAX_BUDGET}. What’s the most you want to spend?",
            [],
        )
    if product == "captions" and slots["remember"].confidence < threshold:
        return _clarify("remember")

    style_key = slots["caption_style"].value if product == "captions" else slots["contract_depth"].value
    reply = _describe(intent)
    if slots["remember"].value == "yes":
        reply += " You asked Harbor to remember it."
    return {
        "status": "search",
        "reply": reply,
        "clarify": None,
        "query": CANONICAL_QUERIES[(product, style_key)],
        "budget": intent.budget.value,
    }


def memory_proposal(intent: Intent, search: Mapping[str, Any]) -> dict[str, Any] | None:
    """What Harbor may offer to save. It only pre-fills the form: the buyer must click Save."""
    if intent.value("remember") != "yes":
        return None
    if intent.value("product") != "captions":
        return {
            "available": False,
            "reason": "Harbor can only remember caption rules. Its contract budget is set in code.",
        }
    decision = search.get("decision")
    rules = decision.get("rules") if isinstance(decision, Mapping) else None
    if not rules:
        return {"available": False, "reason": "Harbor’s memory isn’t set up yet, so there is no brief to change."}
    if any(rule.get("kind") == "feedback" for rule in rules):
        return {
            "available": False,
            "reason": "Harbor already saved your one-time correction (F1), so it can’t save another rule.",
        }
    if intent.value("caption_style") != "speakers":
        return {
            "available": False,
            "reason": "Harbor can save one rule: speaker names within a budget. Say you need speaker names to save it.",
        }
    brief_cap = next(int(rule["cap"]) for rule in rules if rule.get("kind") == "brief")
    requested = intent.budget.value
    cap = brief_cap if requested is None else min(requested, brief_cap)
    note = None
    if requested is not None and requested > brief_cap:
        note = (
            f"Your brief allows at most {_credits(brief_cap)} and a saved rule can only lower it, "
            f"so Harbor filled in {_credits(brief_cap)}."
        )
    return {"available": True, "mode": "speakers", "cap": cap, "note": note}

