"""Talk to Harbor: spoken replies, and the server-side guards for buying by voice.

The browser does speech-to-text and text-to-speech with its own Web Speech APIs; this module
never sees audio. It composes the short sentences Harbor speaks, and it enforces every rule for
confirming a purchase by voice. The page only relays what it heard:

1. **Exact read-back.** Harbor says "To confirm, say: buy Pine, speaker names, four credits."
   The server issues a one-time challenge bound to the conversation, the offer, its seller,
   tier and price, all taken from the server's own ranking. The transcript must name the same
   seller, tier and price (digits or words) and nothing that contradicts them. A bare "yes"
   is rejected.
2. **Harbor cannot confirm itself.** The page mutes the microphone while Harbor speaks and for
   a short tail after; the server also rejects a transcript that repeats Harbor's prompt.
3. **Ten seconds, once.** A challenge expires 10 seconds after it was issued and is consumed by
   the first attempt, whatever its outcome. Issuing a new one cancels the previous one.
4. **A voice spending cap** of 10 credits per conversation, kept in a private file under the
   run directory. Above it, Harbor asks for a tap on Buy.
5. **A receipt**, spoken and written: "Bought Pine, 4 credits."

The purchase itself is the existing one (Cognee memory rules, budget, sealed A2A order, seller
price check): a voice confirmation only replaces the tap that starts it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import stat
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

VOICE_CAP_CREDITS = 10
CHALLENGE_TTL_S = 10.0
LEDGER_FILE = "voice_spend.json"
CHALLENGE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
MAX_TRANSCRIPT_CHARS = 300

# How Harbor says each tier, and the words that count as naming it.
TIER_SPOKEN = {
    "speakers": "speaker names",
    "basic": "basic captions",
    "scan": "quick scan",
    "full": "full review",
    "organic": "organic",
    "conventional": "conventional",
}
TIER_WORDS: dict[str, tuple[str, ...]] = {
    "speakers": ("speaker names", "speaker name", "speakers", "speaker labels", "with names"),
    "basic": ("basic",),
    "scan": ("quick scan", "quick risk scan", "risk scan", "quick"),
    "full": ("full review", "full clause review", "full clause", "full"),
    "organic": ("organic",),
    "conventional": ("conventional",),
}

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORD_VALUES = {word: value for value, word in enumerate(_ONES)} | _TENS

# Words that only Harbor's own prompts contain: hearing them means the mic picked up Harbor.
_ECHO_RE = re.compile(r"\b(?:to confirm|say|should i buy|fits best)\b")
_NEGATION_RE = re.compile(r"\b(?:no|not|don't|dont|do not|never|cancel|stop|wait|wrong)\b")


def say_number(value: int) -> str:
    """Words for 0 to 99, as Harbor speaks prices ("four", "twenty one")."""
    if value < 20:
        return _ONES[value]
    tens, ones = divmod(value, 10)
    word = next(w for w, v in _TENS.items() if v == tens * 10)
    return word if ones == 0 else f"{word} {_ONES[ones]}"


def say_credits(value: int) -> str:
    return f"{say_number(value)} credit{'' if value == 1 else 's'}"


def say_dollars(value: int) -> str:
    return f"{say_number(value)} dollar{'' if value == 1 else 's'}"


def _normalize(text: str) -> str:
    text = text.casefold().replace("’", "'").replace("-", " ")
    return " ".join(re.findall(r"[a-z0-9']+", text))


def numbers_in(text: str) -> list[int]:
    """Every number in a transcript, spoken as digits or as words ("4", "four", "twenty one")."""
    tokens = _normalize(text).split()
    found: list[int] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.isdigit():
            found.append(int(token))
        elif token in _TENS and i + 1 < len(tokens) and tokens[i + 1] in _WORD_VALUES and _WORD_VALUES[tokens[i + 1]] < 10:
            found.append(_TENS[token] + _WORD_VALUES[tokens[i + 1]])
            i += 1
        elif token in _WORD_VALUES:
            found.append(_WORD_VALUES[token])
        i += 1
    return found


def _has(phrase: str, norm: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", norm) is not None


# --- What Harbor says ---------------------------------------------------------------------------


def spoken_reply(chat: Mapping[str, Any], data: Mapping[str, Any] | None = None) -> str:
    """One or two sentences for Harbor to speak after a chat turn, then short memory notes."""
    status = chat.get("status")
    if status in ("clarify", "not_offered"):
        parts = [str(chat.get("reply") or "").replace("Harbor", "LightHouse").replace("💡House", "LightHouse")]
    elif data is None or data.get("status") == "empty":
        parts = ["No seller offers that right now."]
    elif not isinstance(data.get("decision"), Mapping):
        parts = ["The sellers are online, but LightHouse's memory isn't ready to compare them yet."]
    else:
        offers = data["decision"].get("offers") or []
        sellers = sorted({o.get("seller_id") for o in offers if o.get("seller_id")})
        count = f"I found {say_number(len(sellers))} seller{'' if len(sellers) == 1 else 's'}."
        pick = data["decision"].get("selected")
        if not sellers:
            parts = ["No seller offers that right now."]
        elif pick and (pick.get("deliverable_kind") == "grocery_basket" or "quote" in pick):
            q = pick["quote"]
            n = len(q["items"])
            m = n + len(q.get("missing") or ())
            company = pick.get("company") or pick["seller_name"]
            parts = [
                count,
                f"{company} fits best: {n} of {m} items, {say_dollars(int(q['total']))} delivered. Should I buy it?",
            ]
        elif pick:
            parts = [count, f"{pick['seller_name']} fits best at {say_credits(int(pick['credits']))}. Should I buy it?"]
        else:
            parts = [count, "None of them fits your rules and budget, so I won't buy anything."]
    if chat.get("once"):
        parts.append("That's just for this order, so I won't keep it.")
    parts.extend(spoken_confirmations(chat.get("confirmations") or []))
    return " ".join(p for p in parts if p)


def spoken_confirmations(confirmations: Sequence[Mapping[str, Any]]) -> list[str]:
    """Short spoken forms of the memory confirmations Harbor also writes in the thread."""
    out: list[str] = []
    for item in confirmations:
        layer, ok, text = item.get("layer"), bool(item.get("ok")), str(item.get("text") or "")
        if layer == "session":
            out.append("I saved that to this conversation's memory." if ok else "I couldn't save that to this conversation's memory.")
        elif layer == "note" and ok and text.startswith("New note: "):
            content = text[len("New note: "):].rsplit(" (confidence", 1)[0]
            out.append(f"I noted: {content} Tap Make this a permanent rule if you want to keep it.")
        elif layer == "note" and ok and text.startswith("Rated "):
            out.append(text.split(":", 1)[0] + ".")
        elif layer == "note" and not ok:
            out.append("I couldn't save the note.")
        elif layer == "long_term" and ok and text.startswith("Replaced your earlier rule"):
            out.append("It replaces your earlier rule, which stays in the history.")
        elif layer == "long_term" and ok:
            out.append("That was already in LightHouse's long-term memory." if text.startswith("Already")
                       else "Saved to LightHouse's long-term memory.")
        elif layer == "long_term":
            out.append("I couldn't save that to long-term memory.")
        elif layer == "pinned" and ok:
            if text.startswith("Pinned: "):
                out.append("Pinned. New conversations will start with it.")
            elif text.startswith("Already pinned"):
                out.append("It was already pinned.")
            elif text.startswith("Unpinned your earlier"):
                out.append("I unpinned the earlier one.")
            else:
                out.append("Unpinned." + (" Your rule is back to the brief." if "back to the brief" in text else ""))
        elif layer == "pinned":
            out.append("I couldn't check my pinned notes." if "check" in text else "I couldn't change the pins.")
    return list(dict.fromkeys(out))  # say each line once


# --- Matching a spoken confirmation ------------------------------------------------------------


@dataclass(frozen=True)
class Binding:
    """What one challenge confirms, all from the server's own ranking."""

    session_id: str
    offer_id: str
    seller_id: str
    seller: str  # "Pine" or "Greenleaf"
    tier: str  # mode: speakers, basic, scan, full, organic or conventional
    price: int
    query: str
    budget: int | None = None
    exclude: tuple[str, ...] = ()
    currency: str = "credits"  # "credits" or "usd"
    week: int | None = None
    items: tuple[str, ...] = ()
    line: str | None = None

    @property
    def credits(self) -> int:
        return self.price

    @property
    def prompt(self) -> str:
        spoken_price = say_dollars(self.price) if self.currency == "usd" else say_credits(self.price)
        return f"To confirm, say: buy {self.seller}, {TIER_SPOKEN[self.tier]}, {spoken_price}."

    @property
    def phrase(self) -> str:
        unit = f"dollar{'' if self.price == 1 else 's'}" if self.currency == "usd" else f"credit{'' if self.price == 1 else 's'}"
        return f"buy {self.seller}, {TIER_SPOKEN[self.tier]}, {self.price} {unit}"


@dataclass(frozen=True)
class Verdict:
    ok: bool
    code: str
    message: str


def match_confirmation(transcript: str, binding: Binding, seller_names: Mapping[str, str]) -> Verdict:
    """Does what the buyer said confirm exactly this seller, tier and price, and nothing else?"""
    norm = _normalize(transcript)
    if not norm:
        return Verdict(False, "empty", "I didn't hear a confirmation, so nothing was bought.")
    if _ECHO_RE.search(norm):
        return Verdict(False, "echo", "That sounded like my own prompt, so nothing was bought.")
    if _NEGATION_RE.search(norm):
        return Verdict(False, "negated", "Okay, nothing was bought.")
    named = {sid for sid, name in seller_names.items() if _has(name.casefold(), norm)}
    numbers = numbers_in(norm)
    tiers = {mode for mode, words in TIER_WORDS.items() if any(_has(w, norm) for w in words)}
    if not named and not numbers and not tiers:
        return Verdict(False, "bare_yes", "A yes alone isn't enough to buy: I need the seller, tier and price.")
    if named != {binding.seller_id}:
        heard = ", ".join(seller_names[sid] for sid in sorted(named)) or "no seller"
        return Verdict(False, "wrong_seller", f"I heard {heard}, but this offer is from {binding.seller}. Nothing was bought.")
    # "speaker names" also contains no other tier word; "quick" and "full" must not both appear.
    if tiers != {binding.tier}:
        return Verdict(False, "wrong_tier", f"That didn't match the tier, {TIER_SPOKEN[binding.tier]}. Nothing was bought.")
    if set(numbers) != {binding.price}:
        if binding.currency == "usd":
            unit = f"dollar{'' if binding.price == 1 else 's'}"
        else:
            unit = f"credit{'' if binding.price == 1 else 's'}"
        return Verdict(False, "wrong_price", f"That didn't match the price of {binding.price} {unit}. Nothing was bought.")
    return Verdict(True, "match", "Confirmed.")


# --- Challenges and the voice spending cap ------------------------------------------------------


@dataclass
class Challenge:
    id: str
    binding: Binding
    issued_at: float
    used: bool = False


class VoiceLedger:
    """Credits spent by voice, per conversation, in a private JSON file under the run directory."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = asyncio.Lock()

    def _read(self) -> dict[str, int]:
        try:
            fd = os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, "rb") as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
                raise PermissionError("The voice spending ledger must be a private file owned by this user.")
            raw = json.loads(handle.read() or b"{}")
        if not isinstance(raw, dict) or not all(
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0 for k, v in raw.items()
        ):
            raise ValueError("The voice spending ledger is not valid.")
        return raw

    def _write(self, data: Mapping[str, int]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".voice-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(dict(data), handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def spent(self, session_id: str) -> int:
        async with self._lock:
            return self._read().get(session_id, 0)

    async def reserve(self, session_id: str, credits: int, cap: int) -> bool:
        """Count ``credits`` against the conversation's cap, or refuse when it would pass the cap."""
        async with self._lock:
            data = self._read()
            if data.get(session_id, 0) + credits > cap:
                return False
            data[session_id] = data.get(session_id, 0) + credits
            self._write(data)
            return True

    async def adjust(self, session_id: str, delta: int) -> None:
        """Give back a reservation (or correct it to what the order really cost)."""
        async with self._lock:
            data = self._read()
            data[session_id] = max(0, data.get(session_id, 0) + delta)
            self._write(data)


@dataclass
class VoiceGuard:
    """Live challenges (one per conversation) and the ledger. Lives in the web process."""

    ledger: VoiceLedger
    clock: Callable[[], float] = time.monotonic
    ttl_s: float = CHALLENGE_TTL_S
    cap: int = VOICE_CAP_CREDITS
    _live: dict[str, Challenge] = field(default_factory=dict)
    _by_session: dict[str, str] = field(default_factory=dict)

    @classmethod
    def for_run(cls, run_dir: Path, **kwargs: Any) -> "VoiceGuard":
        return cls(VoiceLedger(Path(run_dir) / LEDGER_FILE), **kwargs)

    def issue(self, binding: Binding) -> Challenge:
        old = self._by_session.pop(binding.session_id, None)
        if old is not None:
            self._live.pop(old, None)  # only the latest read-back can be confirmed
        challenge = Challenge(secrets.token_urlsafe(18), binding, self.clock())
        self._live[challenge.id] = challenge
        self._by_session[binding.session_id] = challenge.id
        self._sweep()
        return challenge

    def take(self, session_id: str, challenge_id: str) -> tuple[Challenge | None, str]:
        """Consume a challenge. Returns it with "ok", or None with why it can't be used."""
        challenge = self._live.get(challenge_id)
        if challenge is None or challenge.binding.session_id != session_id:
            return None, "unknown"
        if challenge.used:
            return None, "used"
        challenge.used = True  # single use: the first attempt consumes it, whatever its outcome
        if self._by_session.get(session_id) == challenge_id:
            self._by_session.pop(session_id, None)
        if self.clock() - challenge.issued_at > self.ttl_s:
            return None, "expired"
        return challenge, "ok"

    def _sweep(self) -> None:
        # Keep used and expired challenges a while so a replay is told "already used".
        horizon = self.clock() - 10 * self.ttl_s
        for cid in [cid for cid, c in self._live.items() if c.issued_at < horizon]:
            self._live.pop(cid, None)


def receipt(seller: str, amount: int, *, currency: str = "credits") -> str:
    if currency == "usd":
        return f"Bought {seller}, {amount} dollar{'' if amount == 1 else 's'} delivered."
    return f"Bought {seller}, {amount} credit{'' if amount == 1 else 's'}."
