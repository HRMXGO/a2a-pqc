"""Pinned notes: a fast copy of every permanent note, read first by each new conversation.

Making a note permanent writes long-term memory: the correction the ranking reads (F1 for
captions, F2 for contract review) and Cognee ``improve()`` distillation into
``harbor_chat_v1``. Reading those back needs a Cognee search, so a new conversation reads
this small local record instead: one JSON file, no LLM call, no graph search.

Long-term memory stays the source of truth:

* a note is pinned only after its long-term write was confirmed;
* a rule pin mirrors the latest correction for its product, so there is at most one per
  product, and it can only be replaced by a newer rule (never by a preference);
* a newer note that decides the same filter (style or depth, budget) replaces the older pin,
  and the older one moves to the pin history; exclusions add up;
* unpinning, a harmful rating, or a mismatch found at startup also moves a pin to history;
* at startup (and after any rule change), pins are checked against long-term memory and
  rebuilt from it on any mismatch. Until that check passes, no pin is applied.

Each pin also keeps what the buyer said that made the note, and when: the same words a rule
version keeps beside it in Cognee (README "Why each rule changed").

Stored in ``<run>/pinned_notes.json``, mode 0600, written atomically, refused when group- or
world-readable. The web process is the only writer.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

from market.chat_session import (
    PRODUCTS,
    SELLER_NAMES,
    ChatSessionError,
    FilterState,
    NoteFilters,
    check_session_id_shape,
    credits,
    join_names,
    parse_note,
)

PINS_FILE = "pinned_notes.json"
PINS_VERSION = 1
MAX_PINS = 12
MAX_SAID_CHARS = 600
_PIN_KEYS = {"id", "content", "rule", "source", "pinned_at"}
MAX_HISTORY = 50
REMOVAL_REASONS = ("replaced", "unpinned", "harmful", "not_in_long_term_memory")
_MAX_FILE_BYTES = 64 * 1024
# The filter a correction's mode decides, per product (F1: basic or speakers; F2: scan or full).
MODE_KEYS: dict[str, dict[str, str]] = {
    "captions": {"basic": "basic", "speakers": "speakers"},
    "contract_review": {"scan": "quick_scan", "full": "full_review"},
    "groceries": {"organic": "organic", "any": "not_mentioned"},
}


class PinError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PinConflict(PinError):
    """A preference would override a rule pin, which mirrors a correction in long-term memory."""

    def __init__(self, rule: "Pin") -> None:
        super().__init__(
            "pin_conflict",
            f"Your permanent rule “{rule.content}” decides that for new conversations. "
            "Make a new rule to change it.",
        )
        self.rule = rule


def _now(clock: Callable[[], float]) -> str:
    return datetime.fromtimestamp(clock(), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def pin_id(product: str, content: str) -> str:
    return "pin-" + hashlib.sha256(f"{product}\n{content}".encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Pin:
    id: str
    product: str
    kind: str
    content: str
    filters: NoteFilters
    rule: tuple[str, int] | None  # the correction it mirrors: (mode, cap)
    source: tuple[str, str] | None  # (conversation id, note id); None when rebuilt from a rule
    pinned_at: str
    said: tuple[str, str | None] | None = None  # the buyer's own words and when they were said

    @classmethod
    def make(
        cls,
        content: str,
        *,
        pinned_at: str,
        rule: tuple[str, int] | None = None,
        source: tuple[str, str] | None = None,
        said: Mapping[str, Any] | None = None,
    ) -> "Pin":
        parsed = parse_note(content)
        if parsed is None:
            raise PinError("pin_unreadable", "Harbor pins only notes in its own wording.")
        if rule is not None:
            mode, cap = rule
            if MODE_KEYS[parsed.product].get(mode) != parsed.key or not isinstance(cap, int) or isinstance(cap, bool):
                raise PinError("pin_invalid", "A rule pin must say the rule it mirrors.")
            if parsed.cap is not None and parsed.cap != cap:
                raise PinError("pin_invalid", "A rule pin must name the budget its rule applies.")
        if source is not None:
            check_session_id_shape(source[0])
            if not isinstance(source[1], str) or not 0 < len(source[1]) <= 100:
                raise PinError("pin_invalid", "A pin must name the note it came from.")
        words: tuple[str, str | None] | None = None
        if said is not None:
            if (
                not isinstance(said, Mapping) or set(said) != {"words", "at"}
                or not isinstance(said["words"], str) or not 0 < len(said["words"].strip()) <= MAX_SAID_CHARS
                or not (said["at"] is None or (isinstance(said["at"], str) and 0 < len(said["at"]) <= 40))
            ):
                raise PinError("pin_invalid", "A pin keeps the buyer's words and when they were said.")
            words = (said["words"].strip(), said["at"])
        return cls(
            pin_id(parsed.product, content), parsed.product, parsed.kind, content, parsed, rule, source, pinned_at, words
        )

    def said_view(self) -> dict[str, Any] | None:
        return None if self.said is None else {"words": self.said[0], "at": self.said[1]}

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "content": self.content,
            "rule": None if self.rule is None else {"mode": self.rule[0], "cap": self.rule[1]},
            "source": None if self.source is None else {"session_id": self.source[0], "entry_id": self.source[1]},
            "pinned_at": self.pinned_at,
            "said": self.said_view(),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "Pin":
        # Pins written before the words were kept have no "said".
        if not isinstance(raw, Mapping) or set(raw) not in (_PIN_KEYS, _PIN_KEYS | {"said"}):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        rule = raw["rule"]
        source = raw["source"]
        if rule is not None and (not isinstance(rule, Mapping) or set(rule) != {"mode", "cap"}):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        if source is not None and (not isinstance(source, Mapping) or set(source) != {"session_id", "entry_id"}):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        if not isinstance(raw["pinned_at"], str) or len(raw["pinned_at"]) > 40:
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        try:
            pin = cls.make(
                raw["content"],
                pinned_at=raw["pinned_at"],
                rule=None if rule is None else (rule["mode"], rule["cap"]),
                source=None if source is None else (source["session_id"], source["entry_id"]),
                said=raw.get("said"),
            )
        except (PinError, ChatSessionError, KeyError, TypeError, AttributeError) as exc:
            raise PinError("pins_invalid", "The pinned notes file is not valid.") from exc
        if pin.id != raw["id"]:
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        return pin

    def view(self) -> dict[str, Any]:
        """What the page shows under What Harbor noted, as Pinned."""
        return {
            "id": self.id,
            "product": self.product,
            "kind": self.kind,
            "content": self.content,
            "rule": self.rule is not None,
            "pinned_at": self.pinned_at,
            "said": self.said_view(),
        }


@dataclass(frozen=True)
class Removed:
    pin: Pin
    reason: str
    removed_at: str
    replaced_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pin": self.pin.to_dict(),
            "reason": self.reason,
            "removed_at": self.removed_at,
            "replaced_by": self.replaced_by,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "Removed":
        if (
            not isinstance(raw, Mapping)
            or set(raw) != {"pin", "reason", "removed_at", "replaced_by"}
            or raw["reason"] not in REMOVAL_REASONS
            or not isinstance(raw["removed_at"], str)
            or not (raw["replaced_by"] is None or isinstance(raw["replaced_by"], str))
        ):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        return cls(Pin.from_dict(raw["pin"]), raw["reason"], raw["removed_at"], raw["replaced_by"])

    def view(self) -> dict[str, Any]:
        return {**self.pin.view(), "reason": self.reason, "removed_at": self.removed_at, "replaced_by": self.replaced_by}


@dataclass(frozen=True)
class Board:
    pins: tuple[Pin, ...] = ()
    history: tuple[Removed, ...] = ()

    def find(self, pid: str) -> Pin | None:
        return next((p for p in self.pins if p.id == pid), None)

    def rule_pin(self, product: str) -> Pin | None:
        return next((p for p in self.pins if p.product == product and p.rule is not None), None)

    def baselines(self) -> dict[str, FilterState]:
        """Each product's pinned filters, as a starting point for a new conversation."""
        out: dict[str, FilterState] = {}
        for product in PRODUCTS:
            mine = [p for p in self.pins if p.product == product]
            if not mine:
                continue
            key = next((p.filters.key for p in mine if p.filters.key != "not_mentioned"), "not_mentioned")
            cap = next((p.filters.cap for p in mine if p.filters.cap is not None), None)
            if product == "groceries" and cap is None:
                rule_pin = self.rule_pin("groceries")
                if rule_pin is not None and rule_pin.rule is not None:
                    cap = rule_pin.rule[1]
            exclude = tuple(sorted({sid for p in mine for sid in p.filters.exclude}))
            out[product] = NoteFilters(product, "rule", key, cap, exclude).state()
        return out


def describe_pins(baselines: Mapping[str, FilterState]) -> str | None:
    """“I remember: speaker names, max 4 credits; a full clause review for contracts.”"""
    parts = []
    for product in PRODUCTS:
        state = baselines.get(product)
        if state is None:
            continue
        if product == "groceries":
            head = "organic produce" if state.line == "organic" else "groceries"
            words = [head]
            if state.cap is not None:
                words.append(f"${state.cap} budget")
            if state.exclude:
                words.append("not " + join_names([SELLER_NAMES[sid] for sid in state.exclude]))
            parts.append(", ".join(words))
            continue
        if product == "captions":
            head = {"speakers": "speaker names", "basic": "basic captions"}.get(state.style, "workshop captions")
        else:
            head = {
                "full_review": "a full clause review for contracts",
                "quick_scan": "a quick risk scan for contracts",
            }.get(state.depth, "contract reviews")
        words = [head]
        if state.cap is not None:
            words.append(f"max {credits(state.cap)}")
        if state.exclude:
            words.append("not " + join_names([SELLER_NAMES[sid] for sid in state.exclude]))
        parts.append(", ".join(words))
    return f"I remember: {'; '.join(parts)}." if parts else None


def rule_content(product: str, mode: str, cap: int) -> str:
    """Harbor's wording for a correction, for a pin rebuilt from long-term memory."""
    return NoteFilters(product, "rule", MODE_KEYS[product][mode], cap).content()


@dataclass(frozen=True)
class Placed:
    pin: Pin
    replaced: tuple[Pin, ...] = ()
    already: bool = False


def place(
    board: Board, new: Pin, now: str, *, limit: bool = True, retire_rule: bool = False
) -> tuple[Board, Placed]:
    """Add a pin; a newer pin replaces the ones that decide the same filter (latest wins).

    ``retire_rule``: the newest correction for this product equals its brief, so the product
    has no rule beyond the brief any more and its rule pin goes too.
    """
    if board.find(new.id) is not None and not (retire_rule and board.rule_pin(new.product)):
        return board, Placed(board.find(new.id), already=True)
    replaced = tuple(
        p for p in board.pins
        if p.product == new.product and p.id != new.id and (
            p.filters.slots & new.filters.slots
            or (p.rule and new.rule)
            or (p.rule and retire_rule)
        )
    )
    if board.find(new.id) is not None:  # already pinned: only the retired rule pin goes
        history = board.history + tuple(Removed(p, "replaced", now, new.id) for p in replaced)
        return Board(tuple(p for p in board.pins if p not in replaced), history[-MAX_HISTORY:]), Placed(
            board.find(new.id), replaced, already=True
        )
    blocking = None if retire_rule else next((p for p in replaced if p.rule is not None and new.rule is None), None)
    if blocking is not None:
        raise PinConflict(blocking)
    kept = tuple(p for p in board.pins if p not in replaced)
    if limit and len(kept) >= MAX_PINS:
        raise PinError("too_many_pins", f"Harbor keeps at most {MAX_PINS} pinned notes. Unpin one first.")
    history = board.history + tuple(Removed(p, "replaced", now, new.id) for p in replaced)
    return Board(kept + (new,), history[-MAX_HISTORY:]), Placed(new, replaced)


def remove(board: Board, pid: str, reason: str, now: str) -> tuple[Board, Pin | None]:
    pin = board.find(pid)
    if pin is None:
        return board, None
    history = board.history + (Removed(pin, reason, now),)
    return Board(tuple(p for p in board.pins if p.id != pid), history[-MAX_HISTORY:]), pin


def reconcile(board: Board, truth: Mapping[str, Any], now: str) -> tuple[Board, list[dict[str, Any]], bool]:
    """Make the pins agree with long-term memory (the source of truth).

    ``truth["rules"][product]`` is ``{"brief": {mode, cap}, "effective": {mode, cap}}`` (or
    ``{"error": code}``); ``truth["notes"][pin id]`` says whether a pinned note is still a
    confirmed, never-harmful note in the Cognee session improve() distilled it from.
    Returns the new board, what changed, and whether every pin could be checked.
    """
    changes: list[dict[str, Any]] = []
    complete = True
    rules = truth.get("rules") or {}
    for product in PRODUCTS:
        known = rules.get(product)
        if not isinstance(known, Mapping) or "error" in known:
            complete = False
            continue
        brief, effective = known.get("brief"), known.get("effective")
        expected = None
        if effective and brief and (effective["mode"], effective["cap"]) != (brief["mode"], brief["cap"]):
            expected = (effective["mode"], int(effective["cap"]))
        current = board.rule_pin(product)
        if expected is None:
            if current is not None:
                board, _ = remove(board, current.id, "not_in_long_term_memory", now)
                changes.append({"removed": current.view(), "reason": "not_in_long_term_memory"})
            continue
        if current is not None and current.rule == expected:
            continue
        # A newer rule in long-term memory (e.g. saved by an operator) replaces the pin, with the
        # words kept beside that version when it was taught in the chat.
        said = known.get("said")
        rebuilt = Pin.make(
            rule_content(product, *expected), pinned_at=now, rule=expected,
            said=said if isinstance(said, Mapping) else None,
        )
        board, placed = place(board, rebuilt, now, limit=False)
        changes.append({"rebuilt": rebuilt.view(), "replaced": [p.view() for p in placed.replaced]})
    notes = truth.get("notes") or {}
    for pin in [p for p in board.pins if p.rule is None and p.source is not None]:
        state = notes.get(pin.id)
        if state is None:
            complete = False
        elif state is False:
            board, _ = remove(board, pin.id, "not_in_long_term_memory", now)
            changes.append({"removed": pin.view(), "reason": "not_in_long_term_memory"})
    return board, changes, complete


class PinStore:
    """The pinned notes file of one run (see the module docstring)."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock
        self.lock = asyncio.Lock()

    @classmethod
    def for_run(cls, run_dir: Path, *, clock: Callable[[], float] = time.time) -> "PinStore":
        return cls(Path(run_dir) / PINS_FILE, clock=clock)

    def now(self) -> str:
        return _now(self._clock)

    def read(self) -> Board:
        """Read the pins: one small file, no LLM call and no graph search."""
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return Board()
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise PinError("pins_unsafe", "The pinned notes file must be readable by its owner only.")
            raw = handle.read(_MAX_FILE_BYTES + 1)
        if len(raw) > _MAX_FILE_BYTES:
            raise PinError("pins_invalid", "The pinned notes file is too large.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise PinError("pins_invalid", "The pinned notes file is not valid.") from exc
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "pins", "history"}
            or data["version"] != PINS_VERSION
            or not isinstance(data["pins"], list)
            or not isinstance(data["history"], list)
            or len(data["pins"]) > MAX_PINS
            or len(data["history"]) > MAX_HISTORY
        ):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        board = Board(tuple(Pin.from_dict(p) for p in data["pins"]), tuple(Removed.from_dict(h) for h in data["history"]))
        rule_products = [p.product for p in board.pins if p.rule is not None]
        if len({p.id for p in board.pins}) != len(board.pins) or len(rule_products) != len(set(rule_products)):
            raise PinError("pins_invalid", "The pinned notes file is not valid.")
        return board

    def write(self, board: Board) -> None:
        payload = json.dumps(
            {
                "version": PINS_VERSION,
                "pins": [p.to_dict() for p in board.pins],
                "history": [h.to_dict() for h in board.history],
            },
            ensure_ascii=False,
            indent=1,
        ).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".pins-", dir=self.path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


TruthFetch = Callable[[list[dict[str, str]]], Awaitable[Mapping[str, Any]]]


class PinKeeper:
    """Serves the pins once they agree with long-term memory, and keeps them agreeing."""

    def __init__(self, store: PinStore, fetch_truth: TruthFetch) -> None:
        self.store = store
        self._fetch = fetch_truth
        self.verified = False
        self.problem: str | None = None
        self.truth: Mapping[str, Any] | None = None
        self.last_changes: list[dict[str, Any]] = []

    def invalidate(self) -> None:
        """Long-term memory changed elsewhere (e.g. an operator saved a rule): check again before use."""
        self.verified = False

    async def check(self) -> bool:
        """Check every pin against long-term memory and rebuild on mismatch."""
        async with self.store.lock:
            board = self.store.read()
            notes = [
                {"pin_id": p.id, "session_id": p.source[0], "entry_id": p.source[1], "content": p.content}
                for p in board.pins if p.rule is None and p.source is not None
            ]
            truth = await self._fetch(notes)
            fixed, changes, complete = reconcile(board, truth, self.store.now())
            if fixed != board:
                self.store.write(fixed)
            self.truth = truth
            self.last_changes = changes
            self.verified = complete
            self.problem = None if complete else "Harbor couldn’t check every pinned note against long-term memory"
            return complete

    async def ensure(self) -> bool:
        """True once the pins agree with long-term memory. Never raises: no pins are served
        until the check passes, and ``problem`` says why."""
        if self.verified:
            return True
        try:
            return await self.check()
        except PinError as exc:
            self.problem = exc.message.rstrip(".")
        except Exception:
            # Memory busy, cut or failing: say so only when there are pins to miss.
            try:
                pending = bool(self.store.read().pins)
            except PinError as exc:
                self.problem = exc.message.rstrip(".")
                return False
            self.problem = "Harbor couldn’t check its pinned notes against long-term memory" if pending else None
        return False

    def read(self) -> tuple[Board, float]:
        started = time.perf_counter()
        board = self.store.read()
        return board, round((time.perf_counter() - started) * 1000, 3)

    async def load(self) -> tuple[Board | None, dict[str, Any]]:
        """The checked pins and the Pinned list for the page, with how long the read took."""
        if await self.ensure():
            try:
                board, read_ms = self.read()
            except PinError as exc:
                self.verified, self.problem = False, exc.message.rstrip(".")
            else:
                return board, {
                    "verified": True,
                    "pins": [p.view() for p in board.pins],
                    "history": [h.view() for h in reversed(board.history[-5:])],
                    "read_ms": read_ms,
                    "problem": None,
                }
        return None, {"verified": False, "pins": [], "history": [], "read_ms": None, "problem": self.problem}

    async def pin(self, pin: Pin, *, retire_rule: bool = False) -> Placed:
        """Pin a note whose long-term write was just confirmed."""
        async with self.store.lock:
            before = self.store.read()
            board, placed = place(before, pin, self.store.now(), retire_rule=retire_rule)
            if board != before:
                self.store.write(board)
            return placed

    async def unpin(self, pid: str, reason: str) -> Pin | None:
        if reason not in REMOVAL_REASONS:
            raise PinError("bad_request", "Unknown reason to unpin.")
        async with self.store.lock:
            board, removed = remove(self.store.read(), pid, reason, self.store.now())
            if removed is not None:
                self.store.write(board)
            return removed

    def pins_from(self, session_id: str, entry_id: str) -> list[Pin]:
        return [p for p in self.store.read().pins if p.source == (session_id, entry_id)]


def brief_for(truth: Mapping[str, Any] | None, product: str) -> tuple[str, int] | None:
    known = ((truth or {}).get("rules") or {}).get(product)
    if not isinstance(known, Mapping) or not isinstance(known.get("brief"), Mapping):
        return None
    return known["brief"]["mode"], int(known["brief"]["cap"])
