"""One chat conversation's state: its signed session id, its search filters and its notes.

Everything here is deterministic and free of Cognee imports, so the web process and the
Cognee-owning buyer worker share the same validation:

* ``ChatSessionIds`` issues random conversation ids signed with a per-run key, so the server
  only accepts ids it issued. The page keeps the id for its tab only (``sessionStorage``).
* ``FilterState`` is what the conversation has asked for so far: product, style or depth,
  budget cap, excluded sellers, and whether the latest request was lasting or one-off. It is
  stored in Cognee session memory as one strict JSON line per turn, and recalled after a page
  refresh or a buyer restart.
* ``compose_note`` words a lasting statement as a short session note (a Cognee session context
  entry of the ``rules`` or ``preferences`` section). The words come from fixed templates; the
  model only classified the message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from market.buyer import SELLER_REGISTRY
from market.groceries import ITEMS as GROCERY_ITEMS, canonical_items as canonical_grocery_items

CHAT_DATASET = "harbor_chat_v1"
SESSION_KEY_FILE = "chat_session.key"
SESSION_ID_RE = re.compile(r"^chat-([0-9a-f]{32})-([0-9a-f]{32})$")
# A promoted note gets its own small session, so improve() distills exactly that note.
PERMANENT_SUFFIX = "-permanent-"
FILTERS_PREFIX = "harbor-chat-filters v1 "
# Mirrors cognee.infrastructure.session.session_context_models (GATE_CONFIDENCE and
# MAX_CONTEXT_CONTENT_CHARS). The worker re-checks both with Cognee's own models.
NOTE_GATE = 0.75
NOTE_MAX_CHARS = 280
NOTE_SECTIONS = {"rule": "rules", "preference": "preferences"}
NOTE_KINDS = {section: kind for kind, section in NOTE_SECTIONS.items()}

PRODUCTS = ("captions", "contract_review", "groceries")
CAPTION_STYLES = ("basic", "speakers", "not_mentioned")
CONTRACT_DEPTHS = ("quick_scan", "full_review", "not_mentioned")
GROCERY_LINES = ("organic", "not_mentioned")
KEY_FIELD: dict[str, str] = {"captions": "style", "contract_review": "depth", "groceries": "line"}
MIN_BUDGET, MAX_BUDGET = 1, 99
SELLER_NAMES: dict[str, str] = {sid: seller.company.split()[0] for sid, seller in SELLER_REGISTRY.items()}

# Canonical directory searches: the existing matcher filters tiers by these terms.
CANONICAL_QUERIES: dict[tuple[str, str], str] = {
    ("captions", "speakers"): "captions with speaker names",
    ("captions", "basic"): "basic captions",
    ("captions", "not_mentioned"): "captions",
    ("contract_review", "quick_scan"): "quick risk scan contract review",
    ("contract_review", "full_review"): "full clause review",
    ("contract_review", "not_mentioned"): "contract review",
    ("groceries", "organic"): "groceries",
    ("groceries", "not_mentioned"): "groceries",
}


class ChatSessionError(ValueError):
    """A conversation id or stored state is invalid. Mapped to ``bad_request``."""

    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def credits(amount: int) -> str:
    return f"{amount} credit{'' if amount == 1 else 's'}"


def money(product: str, amount: int) -> str:
    return f"${amount}" if product == "groceries" else credits(amount)


def join_names(names: Sequence[str], last: str = "or") -> str:
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" {last} " + names[-1]


# --- Conversation ids ----------------------------------------------------------------------


class ChatSessionIds:
    """Random conversation ids, signed with a private per-run key kept under the run dir."""

    def __init__(self, key_path: Path) -> None:
        self._key_path = Path(key_path)
        self._key: bytes | None = None

    @classmethod
    def for_run(cls, run_dir: Path) -> "ChatSessionIds":
        return cls(Path(run_dir) / SESSION_KEY_FILE)

    def _load_key(self) -> bytes:
        if self._key is not None:
            return self._key
        path = self._key_path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as handle:
                handle.write(secrets.token_bytes(32))
        st = os.lstat(path)
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid()
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_size != 32
        ):
            raise ChatSessionError("The chat session key must be a private 32-byte file owned by this user.")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            self._key = handle.read()
        return self._key

    def _tag(self, token: str) -> str:
        return hmac.new(self._load_key(), token.encode("ascii"), hashlib.sha256).hexdigest()[:32]

    def issue(self) -> str:
        token = secrets.token_hex(16)
        return f"chat-{token}-{self._tag(token)}"

    def validate(self, value: Any) -> str:
        match = SESSION_ID_RE.fullmatch(value) if isinstance(value, str) else None
        if not match or not hmac.compare_digest(match.group(2), self._tag(match.group(1))):
            raise ChatSessionError("This conversation isn’t one Harbor started. Start a new conversation.")
        return value


def check_session_id_shape(value: Any) -> str:
    """The worker's check: the id is well formed (the web process already verified the tag)."""
    if not isinstance(value, str) or not SESSION_ID_RE.fullmatch(value):
        raise ChatSessionError("Invalid conversation id.")
    return value


def permanent_session_id(session_id: str, entry_id: str) -> str:
    """A separate session per promoted note, so distillation sees only that confirmed note."""
    digest = hashlib.sha256(entry_id.encode("utf-8")).hexdigest()[:16]
    return f"{check_session_id_shape(session_id)}{PERMANENT_SUFFIX}{digest}"


# --- Filters --------------------------------------------------------------------------------


@dataclass(frozen=True)
class FilterState:
    product: str
    style: str = "not_mentioned"
    depth: str = "not_mentioned"
    cap: int | None = None
    exclude: tuple[str, ...] = ()
    lasting: bool = False
    line: str = "not_mentioned"
    items: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.product not in PRODUCTS:
            raise ChatSessionError("Unknown product in the conversation filters.")
        if (
            self.style not in CAPTION_STYLES
            or self.depth not in CONTRACT_DEPTHS
            or self.line not in GROCERY_LINES
        ):
            raise ChatSessionError("Unknown style in the conversation filters.")
        if self.product != "groceries" and (self.line != "not_mentioned" or self.items):
            raise ChatSessionError("Grocery filters apply only to groceries.")
        if not isinstance(self.items, tuple) or any(
            not isinstance(item, str) or item not in GROCERY_ITEMS for item in self.items
        ):
            raise ChatSessionError("Unknown item in the conversation filters.")
        if self.items and canonical_grocery_items(self.items) != self.items:
            raise ChatSessionError("Grocery items in conversation filters must be unique and canonical.")
        if self.cap is not None and (
            isinstance(self.cap, bool) or not isinstance(self.cap, int) or not MIN_BUDGET <= self.cap <= MAX_BUDGET
        ):
            raise ChatSessionError("The conversation budget must be 1 to 99 credits.")
        if (
            not isinstance(self.exclude, tuple)
            or any(sid not in SELLER_NAMES for sid in self.exclude)
            or list(self.exclude) != sorted(set(self.exclude))
        ):
            raise ChatSessionError("Unknown seller in the conversation filters.")
        if not isinstance(self.lasting, bool):
            raise ChatSessionError("Invalid lasting flag in the conversation filters.")

    @property
    def style_key(self) -> str:
        return str(getattr(self, KEY_FIELD[self.product]))

    @property
    def query(self) -> str:
        return CANONICAL_QUERIES[(self.product, self.style_key)]

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "product": self.product,
            "style": self.style,
            "depth": self.depth,
            "cap": self.cap,
            "exclude": list(self.exclude),
            "lasting": self.lasting,
        }
        if self.product == "groceries":
            out["line"] = self.line
            out["items"] = list(self.items)
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> "FilterState":
        base_keys = {"product", "style", "depth", "cap", "exclude", "lasting"}
        if not isinstance(raw, Mapping):
            raise ChatSessionError("Invalid conversation filters.")
        product = raw.get("product")
        expected = base_keys | {"line", "items"} if product == "groceries" else base_keys
        if set(raw) != expected or not isinstance(raw["exclude"], list):
            raise ChatSessionError("Invalid conversation filters.")
        if product == "groceries":
            if not isinstance(raw["items"], list):
                raise ChatSessionError("Invalid conversation filters.")
            return cls(
                product=product,
                style=raw["style"],
                depth=raw["depth"],
                cap=raw["cap"],
                exclude=tuple(raw["exclude"]),
                lasting=raw["lasting"],
                line=raw["line"],
                items=tuple(raw["items"]),
            )
        return cls(
            product=raw["product"],
            style=raw["style"],
            depth=raw["depth"],
            cap=raw["cap"],
            exclude=tuple(raw["exclude"]),
            lasting=raw["lasting"],
        )

    def to_context(self) -> str:
        return FILTERS_PREFIX + json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_context(cls, context: Any) -> "FilterState | None":
        """The filters stored with one session turn, or None for anything else."""
        if not isinstance(context, str) or not context.startswith(FILTERS_PREFIX) or len(context) > 400:
            return None
        try:
            return cls.from_dict(json.loads(context[len(FILTERS_PREFIX):]))
        except (ValueError, ChatSessionError):
            return None

    def describe(self) -> str:
        """Short words for confirmations: "speaker names, max 4 credits, not Oak"."""
        if self.product == "captions":
            parts = [{"speakers": "speaker names", "basic": "basic captions"}.get(self.style, "workshop captions")]
        elif self.product == "contract_review":
            parts = [{"quick_scan": "quick risk scan", "full_review": "full clause review"}.get(self.depth, "contract review")]
        else:
            parts = ["organic groceries" if self.line == "organic" else "groceries"]
            if self.items:
                parts.append(f"{len(self.items)} item{'' if len(self.items) == 1 else 's'}")
        if self.cap is not None:
            parts.append(f"max {money(self.product, self.cap)}")
        if self.exclude:
            parts.append("not " + join_names([SELLER_NAMES[sid] for sid in self.exclude]))
        return ", ".join(parts)


def latest_filters(turns: Sequence[Mapping[str, Any]]) -> FilterState | None:
    """The newest valid filters among a session's stored turns (others are ignored)."""
    for turn in reversed(list(turns)):
        state = FilterState.from_context(turn.get("context"))
        if state is not None:
            return state
    return None


# --- Notes ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoteCandidate:
    kind: str  # "rule" or "preference"
    content: str
    confidence: float
    filters: FilterState = field(compare=False)

    @property
    def section(self) -> str:
        return NOTE_SECTIONS[self.kind]

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "section": self.section, "content": self.content, "confidence": round(self.confidence, 3)}


# Harbor's note wording, shared by compose_note and parse_note: (product, kind, style or depth).
NOTE_HEADS: dict[tuple[str, str, str], str] = {
    ("captions", "rule", "speakers"): "Workshop captions must include speaker names",
    ("captions", "rule", "basic"): "Workshop captions should be basic, without speaker names",
    ("captions", "rule", "not_mentioned"): "Workshop captions",
    ("captions", "preference", "speakers"): "You prefer workshop captions with speaker names",
    ("captions", "preference", "basic"): "You prefer basic workshop captions without speaker names",
    ("captions", "preference", "not_mentioned"): "You prefer workshop captions",
    ("contract_review", "rule", "full_review"): "Contract reviews must be a full clause review",
    ("contract_review", "rule", "quick_scan"): "Contract reviews should be a quick risk scan",
    ("contract_review", "rule", "not_mentioned"): "Contract reviews",
    ("contract_review", "preference", "full_review"): "You prefer full clause reviews for contracts",
    ("contract_review", "preference", "quick_scan"): "You prefer quick risk scans for contracts",
    ("contract_review", "preference", "not_mentioned"): "You prefer contract reviews",
    ("groceries", "rule", "organic"): "Groceries must be organic",
    ("groceries", "rule", "not_mentioned"): "Groceries",
    ("groceries", "preference", "organic"): "You prefer organic groceries",
    ("groceries", "preference", "not_mentioned"): "You prefer groceries",
}
NOTE_SUBJECTS = {
    "captions": "workshop captions",
    "contract_review": "contract reviews",
    "groceries": "groceries",
}


def compose_note(state: FilterState, mentioned: set[str], kind: str, confidence: float) -> NoteCandidate | None:
    """Word a lasting statement as one short sentence. Only what the message named goes in.

    ``mentioned`` holds the fields this message set ("style", "depth", "line", "cap", "exclude");
    a bare "remember that" uses the whole conversation's filters instead.
    """
    if kind not in NOTE_SECTIONS or not 0.0 <= confidence <= 1.0:
        return None
    fields = mentioned or {"style", "depth", "line", "cap", "exclude"}
    names = [SELLER_NAMES[sid] for sid in state.exclude] if "exclude" in fields else []
    limits: list[str] = []
    if "cap" in fields and state.cap is not None:
        limits.append(f"within {money(state.product, state.cap)}")
    if names:
        limits.append(("never from " if kind == "rule" else "not from ") + join_names(names))
    key_field = KEY_FIELD[state.product]
    key = str(getattr(state, key_field)) if key_field in fields else "not_mentioned"
    head = NOTE_HEADS[(state.product, kind, key)]
    bare = key == "not_mentioned"
    if bare and not limits:
        return None
    if bare and len(limits) == 1 and names:
        subject = NOTE_SUBJECTS[state.product]
        who = join_names(names)
        content = f"Never hire {who} for {subject}." if kind == "rule" else f"You’d rather not hire {who} for {subject}."
    elif bare:
        # "Workshop captions must stay within 4 credits." / "You prefer workshop captions within 4 credits."
        content = f"{head} {'must stay ' if kind == 'rule' else ''}{', '.join(limits)}."
    else:
        content = head + (", " + ", ".join(limits) if limits else "") + "."
    return NoteCandidate(kind, content[:NOTE_MAX_CHARS], confidence, state)


@dataclass(frozen=True)
class NoteFilters:
    """What one of Harbor's own notes says, read back from its wording (see ``parse_note``)."""

    product: str
    kind: str
    key: str = "not_mentioned"  # the caption style, contract depth or grocery line the note names
    cap: int | None = None
    exclude: tuple[str, ...] = ()

    @property
    def slots(self) -> frozenset[str]:
        """The single-valued filters this note decides ("style"/"depth"/"line", "cap")."""
        named = set()
        if self.key != "not_mentioned":
            named.add(KEY_FIELD[self.product])
        if self.cap is not None:
            named.add("cap")
        return frozenset(named)

    def state(self, cap: int | None = None) -> FilterState:
        """These filters as conversation filters (``cap`` overrides the note's own budget)."""
        field_name = KEY_FIELD[self.product]
        return FilterState(
            self.product,
            **{field_name: self.key},
            cap=self.cap if cap is None else cap,
            exclude=self.exclude,
            lasting=True,
        )

    def content(self, cap: int | None = None) -> str:
        """Harbor's wording for these filters, e.g. with the budget a brief allowed."""
        mentioned = {KEY_FIELD[self.product]} if self.key != "not_mentioned" else set()
        state = self.state(cap)
        if state.cap is not None:
            mentioned.add("cap")
        if self.exclude:
            mentioned.add("exclude")
        note = compose_note(state, mentioned, self.kind, 1.0)
        if note is None:  # pragma: no cover - a parsed note always names something
            raise ChatSessionError("This note names nothing to keep.")
        return note.content


_SELLER_IDS = {name: sid for sid, name in SELLER_NAMES.items()}
_NAME = "(?:" + "|".join(re.escape(n) for n in sorted(_SELLER_IDS, key=len, reverse=True)) + ")"
_NAMES = rf"(?P<names>{_NAME}(?:(?:, | or ){_NAME})*)"
_CAP_BY_PRODUCT = {
    "captions": r"within (?P<cap>[1-9][0-9]?) credits?",
    "contract_review": r"within (?P<cap>[1-9][0-9]?) credits?",
    "groceries": r"within \$(?P<cap>[1-9][0-9]?)",
}


def _note_patterns() -> list[tuple[re.Pattern[str], str, str, str]]:
    patterns: list[tuple[re.Pattern[str], str, str, str]] = []
    for product, subject in NOTE_SUBJECTS.items():
        patterns.append((re.compile(rf"^Never hire {_NAMES} for {subject}\.$"), product, "rule", "not_mentioned"))
        patterns.append((
            re.compile(rf"^You’d rather not hire {_NAMES} for {subject}\.$"), product, "preference", "not_mentioned",
        ))
    for (product, kind, key), head in NOTE_HEADS.items():
        cap_pat = _CAP_BY_PRODUCT[product]
        sellers = ("never" if kind == "rule" else "not") + rf" from {_NAMES}"
        limits = [cap_pat, rf"{cap_pat}, {sellers}", sellers]
        if key == "not_mentioned":
            lead = re.escape(head) + (" must stay " if kind == "rule" else " ")
            forms = [lead + limit for limit in limits]
        else:
            forms = [re.escape(head)] + [f"{re.escape(head)}, {limit}" for limit in limits]
        patterns.extend((re.compile(rf"^{form}\.$"), product, kind, key) for form in forms)
    return patterns


_NOTE_PATTERNS = _note_patterns()


def parse_note(content: Any) -> NoteFilters | None:
    """Read one of Harbor's own notes back into filters; anything else gives None.

    The inverse of ``compose_note``: a pinned note applies exactly what its words say.
    """
    if not isinstance(content, str) or len(content) > NOTE_MAX_CHARS:
        return None
    for pattern, product, kind, key in _NOTE_PATTERNS:
        match = pattern.fullmatch(content)
        if not match:
            continue
        found = match.groupdict()
        names = re.split(r", | or ", found["names"]) if found.get("names") else []
        exclude = tuple(sorted({_SELLER_IDS[name] for name in names}))
        return NoteFilters(product, kind, key, int(found["cap"]) if found.get("cap") else None, exclude)
    return None


def note_view(entry: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the page shows for one stored Cognee session context entry (or None to skip it)."""
    section = entry.get("section")
    entry_id = entry.get("id")
    content = entry.get("content")
    if section not in NOTE_KINDS or not isinstance(entry_id, str) or not isinstance(content, str):
        return None
    if entry.get("expired_at") or entry.get("context_profile", "qa") != "qa":
        return None
    helpful = int(entry.get("helpful_count") or 0)
    harmful = int(entry.get("harmful_count") or 0)
    confidence = float(entry.get("confidence") or 0.0)
    return {
        "id": entry_id,
        "kind": NOTE_KINDS[section],
        "content": content[:NOTE_MAX_CHARS],
        "confidence": round(confidence, 3),
        "helpful": helpful,
        "harmful": harmful,
        # Cognee's serving gate (is_context_entry_usable): never rated harmful, confident enough.
        "usable": harmful == 0 and confidence >= NOTE_GATE,
        "created_at": entry.get("created_at"),
    }


# --- Permanent notes ------------------------------------------------------------------------

PROMOTION_PREFIX = "harbor-chat-permanent v1 "
# The style each correction grammar can store (F1 for captions, F2 for contract review).
CORRECTION_MODES: dict[tuple[str, str], str] = {
    ("captions", "speakers"): "speakers",
    ("captions", "basic"): "basic",
    ("contract_review", "full_review"): "full",
    ("contract_review", "quick_scan"): "scan",
    ("groceries", "organic"): "organic",
}


@dataclass(frozen=True)
class Correction:
    """The correction a note maps onto: F1 (captions: basic or speakers) or F2 (contracts: scan or full)."""

    product: str
    mode: str
    cap: int | None  # None: the note names no budget, so the brief's cap applies


def rule_correction(content: str) -> Correction | None:
    """The correction one of Harbor's own notes stands for, if any.

    A note that names a caption style or a review depth maps onto the correction grammars
    the deterministic ranking reads (F1: basic or speakers within N credits; F2: a quick scan
    or a full review within N credits). Every other note (a budget alone, sellers to avoid)
    becomes long-term memory through Cognee distillation alone.
    """
    parsed = parse_note(content)
    if parsed is None:
        return None
    mode = CORRECTION_MODES.get((parsed.product, parsed.key))
    return None if mode is None else Correction(parsed.product, mode, parsed.cap)


def speaker_rule_cap(content: str) -> tuple[bool, int | None]:
    """Whether a note is one of Harbor's own speaker-names notes, and the cap it names."""
    found = rule_correction(content)
    if found is None or found.mode != "speakers":
        return False, None
    return True, found.cap


def promotion_context(entry_id: str, outcome: Mapping[str, Any]) -> str:
    record = {"entry_id": entry_id, "rule": bool(outcome.get("rule")), "distilled": bool(outcome.get("distilled"))}
    return PROMOTION_PREFIX + json.dumps(record, sort_keys=True, separators=(",", ":"))


def promoted_entries(turns: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, bool]]:
    """Notes this conversation made permanent, from the promotion turns stored in its session."""
    promoted: dict[str, dict[str, bool]] = {}
    for turn in turns:
        context = turn.get("context")
        if not isinstance(context, str) or not context.startswith(PROMOTION_PREFIX) or len(context) > 300:
            continue
        try:
            record = json.loads(context[len(PROMOTION_PREFIX):])
        except ValueError:
            continue
        if (
            isinstance(record, dict)
            and set(record) == {"entry_id", "rule", "distilled"}
            and isinstance(record["entry_id"], str)
            and isinstance(record["rule"], bool)
            and isinstance(record["distilled"], bool)
        ):
            promoted[record["entry_id"]] = {"rule": record["rule"], "distilled": record["distilled"]}
    return promoted
