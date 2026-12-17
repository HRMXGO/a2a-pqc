"""Weekly grocery delivery: the marketplace's third product.

Pure, deterministic catalog, seeded 4-week flyer generator, basket pricing, and
item/line parsers. Imports nothing from ``market`` so every layer can import it
without a cycle. Fictional sample data only.
"""

from __future__ import annotations

import functools
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

GROCERY_SERVICE = "Grocery delivery"
ITEMS: tuple[str, ...] = (
    "spinach",
    "carrots",
    "broccoli",
    "tomatoes",
    "apples",
    "bananas",
    "strawberries",
    "avocados",
    "lettuce",
    "onions",
    "potatoes",
    "oranges",
)
_ITEM_INDEX: dict[str, int] = {name: idx for idx, name in enumerate(ITEMS)}
USUAL_LIST: tuple[str, ...] = ITEMS[:7]
WEEKS = 4
MIN_ITEM_PRICE = 1
MAX_ITEM_PRICE = 20
SEED_RE = re.compile(r"^(?:demo|[0-9a-f]{16})$")


@dataclass(frozen=True)
class Store:
    company: str
    distance_tenths: int
    delivery: int


STORES: dict[str, Store] = {
    "corner": Store("Corner Fresh", 42, 7),
    "greenleaf": Store("Greenleaf Market", 11, 3),
    "harvest": Store("Harvest Co-op", 25, 5),
    "valley": Store("Valley Organics", 98, 14),
}

GROCERY_SELLERS: dict[str, dict[str, tuple[str, str]]] = {
    "corner": {
        "G1": ("conventional", "Conventional fruit and vegetables, delivered weekly."),
    },
    "greenleaf": {
        "G2": ("conventional", "Conventional fruit and vegetables, delivered weekly."),
        "G3": ("organic", "Certified organic fruit and vegetables, delivered weekly."),
    },
    "harvest": {
        "G4": ("organic", "Certified organic fruit and vegetables, delivered weekly."),
    },
    "valley": {
        "G5": ("organic", "Certified organic fruit and vegetables, delivered weekly."),
    },
}

NEVER_STOCKED: dict[str, frozenset[str]] = {
    "G4": frozenset({"avocados"}),
}

LINE_LABELS: dict[str, str] = {
    "conventional": "Conventional produce",
    "organic": "Organic produce",
}

_OFFER_META: dict[str, tuple[str, str]] = {
    offer_id: (sid, line)
    for sid, tiers in GROCERY_SELLERS.items()
    for offer_id, (line, _) in tiers.items()
}

_BASE_PRICES: dict[str, int] = {
    "spinach": 6,
    "carrots": 3,
    "broccoli": 5,
    "tomatoes": 6,
    "apples": 7,
    "bananas": 3,
    "strawberries": 8,
    "avocados": 4,
    "lettuce": 3,
    "onions": 2,
    "potatoes": 4,
    "oranges": 5,
}

_STORE_ADJUST: dict[str, int] = {
    "corner": 0,
    "greenleaf": 1,
    "harvest": 1,
    "valley": -1,
}

# Fixed weeks 1 and 2 for the "demo" seed so the approved demo script replays exactly.
_DEMO_WEEKS: dict[str, tuple[tuple[int | None, ...], tuple[int | None, ...]]] = {
    "G1": (
        (6, 3, 5, 6, 7, 3, 8, 4, 3, 2, 4, 5),
        (6, 3, 5, 6, 7, 3, 8, 4, 3, 2, 4, 5),
    ),
    "G2": (
        (7, 4, 6, 7, 8, 4, 10, 5, 4, 2, 4, 6),
        (6, 3, 5, 6, 7, 3, 9, 4, 4, 2, 4, 6),
    ),
    "G3": (
        (8, 5, 7, 8, 9, 5, 10, 6, 5, 3, 5, 7),
        (7, 4, 6, 7, 8, 4, 10, 6, 5, 3, 5, 7),
    ),
    "G4": (
        (8, 4, 7, 9, 9, 5, 10, None, 5, 3, 5, 6),
        (8, 4, 7, 8, 9, 5, 9, None, 5, 3, 5, 6),
    ),
    "G5": (
        (7, 4, 6, 6, 8, 4, 9, 5, 4, 2, 4, 6),
        (7, 4, 6, 6, 8, 4, 9, 5, 4, 2, 4, 6),
    ),
}


@dataclass(frozen=True)
class Quote:
    week: int
    items: tuple[str, ...]
    missing: tuple[str, ...]
    lines: tuple[tuple[str, int], ...]
    subtotal: int
    delivery: int
    total: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "week": self.week,
            "items": list(self.items),
            "missing": list(self.missing),
            "lines": [[item, price] for item, price in self.lines],
            "subtotal": self.subtotal,
            "delivery": self.delivery,
            "total": self.total,
        }


def _gen_price(seed: str, week: int, offer_id: str, sid: str, line: str, item: str) -> int | None:
    if item in NEVER_STOCKED.get(offer_id, ()):
        return None
    digest = hashlib.sha256(f"{seed}:{week}:{offer_id}:{item}".encode("utf-8")).digest()
    h = int.from_bytes(digest[:8], "big")
    if (h >> 8) % 10 == 0:
        return None
    base = _BASE_PRICES[item]
    organic_add = max(1, base // 4) if line == "organic" else 0
    noise = (h % 3) - 1
    price = base + organic_add + _STORE_ADJUST[sid] + noise
    return max(MIN_ITEM_PRICE, min(MAX_ITEM_PRICE, price))


@functools.lru_cache(maxsize=32)
def flyer(seed: str, offer_id: str) -> tuple[tuple[int | None, ...], ...]:
    """Deterministic 4-week × 12-item price table (whole dollars, or None if out of stock)."""
    if not isinstance(seed, str) or not SEED_RE.fullmatch(seed):
        raise ValueError(f"Invalid grocery seed: {seed!r}")
    meta = _OFFER_META.get(offer_id)
    if meta is None:
        raise ValueError(f"Unknown grocery offer: {offer_id!r}")
    sid, line = meta
    rows: list[tuple[int | None, ...]] = []
    demo = _DEMO_WEEKS[offer_id] if seed == "demo" else None
    for week in range(1, WEEKS + 1):
        if demo is not None and week <= len(demo):
            rows.append(demo[week - 1])
        else:
            rows.append(tuple(_gen_price(seed, week, offer_id, sid, line, item) for item in ITEMS))
    return tuple(rows)


def week_of(delivered: int) -> int:
    if type(delivered) is not int or delivered < 0:
        raise ValueError("delivered must be a non-negative integer.")
    return delivered % WEEKS + 1


def canonical_items(names: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    for name in names:
        if not isinstance(name, str) or name not in _ITEM_INDEX:
            raise ValueError(f"Unknown grocery item: {name!r}")
        seen.add(name)
    return tuple(item for item in ITEMS if item in seen)


def quote(
    flyer_rows: Sequence[Sequence[int | None]],
    delivery: int,
    week: int,
    wanted: Sequence[str],
) -> Quote:
    """Price a wanted list against one week of a store's flyer."""
    if type(week) is not int or not 1 <= week <= WEEKS:
        raise ValueError(f"Invalid week: {week!r}")
    if type(delivery) is not int or delivery < 0:
        raise ValueError(f"Invalid delivery fee: {delivery!r}")
    if len(flyer_rows) != WEEKS:
        raise ValueError("Flyer must have four weekly rows.")
    row = flyer_rows[week - 1]
    if len(row) != len(ITEMS):
        raise ValueError("Flyer week row length must match ITEMS.")
    items: list[str] = []
    missing: list[str] = []
    lines: list[tuple[str, int]] = []
    subtotal = 0
    for item in canonical_items(wanted):
        price = row[_ITEM_INDEX[item]]
        if price is None:
            missing.append(item)
        else:
            items.append(item)
            lines.append((item, price))
            subtotal += price
    return Quote(
        week=week,
        items=tuple(items),
        missing=tuple(missing),
        lines=tuple(lines),
        subtotal=subtotal,
        delivery=delivery,
        total=subtotal + delivery,
    )


def price_order(
    seed: str,
    offer_id: str,
    basket: Mapping[str, Any],
) -> tuple[str | None, dict[str, Any] | None]:
    """Re-price a validated grocery order against the seller's own flyer."""
    meta = _OFFER_META.get(offer_id)
    if meta is None:
        raise ValueError(f"Unknown grocery offer: {offer_id!r}")
    sid, _ = meta
    q = quote(flyer(seed, offer_id), STORES[sid].delivery, basket["week"], basket["items"])
    if q.missing:
        return "invalid_terms", None
    if q.total != basket["total"]:
        return "price_mismatch", None
    return None, {
        "week": q.week,
        "lines": [[item, price] for item, price in q.lines],
        "delivery": q.delivery,
        "total": q.total,
    }


def render_receipt_text(basket: Mapping[str, Any], *, company: str, mode: str) -> str:
    """Plain-text grocery delivery receipt for download next to the on-page table."""
    label = LINE_LABELS.get(mode, mode)
    out = [f"Week {basket['week']} delivery from {company}", label, ""]
    for item, price in basket["lines"]:
        out.append(f"  {item}: ${price}")
    out.append(f"  Delivery: ${basket['delivery']}")
    out.append(f"  Total: ${basket['total']}")
    return "\n".join(out) + "\n"


# --- deterministic item and produce-line parsers --------------------------------------

ITEM_WORDS: dict[str, str] = {
    "spinach": "spinach",
    "carrot": "carrots",
    "carrots": "carrots",
    "broccoli": "broccoli",
    "tomato": "tomatoes",
    "tomatoes": "tomatoes",
    "apple": "apples",
    "apples": "apples",
    "banana": "bananas",
    "bananas": "bananas",
    "strawberry": "strawberries",
    "strawberries": "strawberries",
    "avocado": "avocados",
    "avocados": "avocados",
    "lettuce": "lettuce",
    "onion": "onions",
    "onions": "onions",
    "potato": "potatoes",
    "potatoes": "potatoes",
    "orange": "oranges",
    "oranges": "oranges",
}

_ITEM_ALT = "|".join(sorted(ITEM_WORDS, key=len, reverse=True))
_ITEM_WORD_RE = re.compile(rf"\b({_ITEM_ALT})\b")
_ITEM_LIST = rf"(?:(?:the|some)\s+)?(?:{_ITEM_ALT})(?:\s*(?:,|\band\b|\bor\b)\s*(?:(?:the|some)\s+)?(?:{_ITEM_ALT}))*"
_REMOVE_RE = re.compile(rf"\b(?:without|no|minus|drop|skip|remove)\s+({_ITEM_LIST})\b")
_ADD_RE = re.compile(rf"\b(?:plus|add|also)\s+({_ITEM_LIST})\b")
_BASE_RE = re.compile(
    r"\b(?:same\s+list|usual|the\s+list|"
    r"(?:veggies|vegetables)\s+and\s+fruits?|"
    r"fruits?\s+and\s+(?:veggies|vegetables))\b"
)
_BASE_AND_RE = re.compile(rf"\s*,?\s*\band\s+({_ITEM_LIST})\b")
_MY_GROCERIES_RE = re.compile(r"\bmy\s+groceries\b")

_ORGANIC_RE = re.compile(r"\borganic\b", re.IGNORECASE)
_ORGANIC_NEG_RE = re.compile(
    r"\b(?:"
    r"non[- ]organic"
    r"|(?:not|no|without)\s+(?:be\s+|need\s+to\s+be\s+)?organic"
    r"|(?:doesn'?t|don'?t|do\s+not|does\s+not)\s+(?:have|need)\s+to\s+be\s+organic"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ItemEdit:
    base: bool
    named: tuple[str, ...]
    add: tuple[str, ...]
    remove: tuple[str, ...]


def _extract_items(chunk: str) -> list[str]:
    return [ITEM_WORDS[w] for w in _ITEM_WORD_RE.findall(chunk)]


def _mask(text: str, pattern: re.Pattern[str], bucket: set[str]) -> str:
    def _collect(match: re.Match[str]) -> str:
        bucket.update(_extract_items(match.group(1)))
        return " " * (match.end() - match.start())

    return pattern.sub(_collect, text)


def parse_items(text: str) -> ItemEdit:
    """Extract base-list cues, named items, additions and removals from a chat turn."""
    low = text.casefold()
    base_match = _BASE_RE.search(low)
    explicit_base = base_match is not None

    removed: set[str] = set()
    added: set[str] = set()
    rest = _mask(low, _REMOVE_RE, removed)
    rest = _mask(rest, _ADD_RE, added)

    if base_match is not None:
        tail = rest[base_match.end():]
        and_match = _BASE_AND_RE.match(tail)
        if and_match is not None:
            added.update(_extract_items(and_match.group(1)))
            start = base_match.end() + and_match.start()
            end = base_match.end() + and_match.end()
            rest = rest[:start] + " " * (end - start) + rest[end:]

    named_set = set(_extract_items(rest))
    base = explicit_base or (bool(_MY_GROCERIES_RE.search(low)) and not named_set)
    return ItemEdit(
        base=base,
        named=canonical_items(sorted(named_set)),
        add=canonical_items(sorted(added)),
        remove=canonical_items(sorted(removed)),
    )


def parse_line(text: str) -> str:
    """Return 'organic' if the turn asks for organic produce, else 'not_mentioned'."""
    stripped = _ORGANIC_NEG_RE.sub(" ", text)
    return "organic" if _ORGANIC_RE.search(stripped) else "not_mentioned"
