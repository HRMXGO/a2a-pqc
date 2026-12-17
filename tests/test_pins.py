"""Pinned notes, offline: the note grammar, the pin store, replacement and the long-term check."""

from __future__ import annotations

import itertools
import json
import os
import statistics
import time
from pathlib import Path

import pytest

from market.chat_session import (
    NOTE_HEADS,
    SELLER_NAMES,
    FilterState,
    NoteFilters,
    compose_note,
    parse_note,
)
from market.pins import (
    MAX_PINS,
    Board,
    Pin,
    PinConflict,
    PinError,
    PinKeeper,
    PinStore,
    describe_pins,
    place,
    reconcile,
    remove,
    rule_content,
)

NOW = "2026-12-15T10:00:00Z"
SID = "chat-" + "a" * 32 + "-" + "b" * 32
SPEAKERS_4 = "Workshop captions must include speaker names, within 4 credits, never from Oak."
FULL = "Contract reviews must be a full clause review."
NO_OAK = "Never hire Oak for workshop captions."
CAP_3 = "Workshop captions must stay within 3 credits."
BRIEFS = {
    "captions": {"mode": "basic", "cap": 5},
    "contract_review": {"mode": "scan", "cap": 6},
    "groceries": {"mode": "any", "cap": 60},
}


def _pin(content: str, rule: tuple[str, int] | None = None, entry: str | None = "n1") -> Pin:
    return Pin.make(content, pinned_at=NOW, rule=rule, source=None if entry is None else (SID, entry))


def _truth(captions=None, contracts=None, groceries=None, notes=None) -> dict:
    return {
        "rules": {
            "captions": {"brief": BRIEFS["captions"], "effective": captions or BRIEFS["captions"]},
            "contract_review": {"brief": BRIEFS["contract_review"], "effective": contracts or BRIEFS["contract_review"]},
            "groceries": {"brief": BRIEFS["groceries"], "effective": groceries or BRIEFS["groceries"]},
        },
        "notes": notes or {},
    }


# --- The grammar: every note Harbor words reads back into the same filters -------------------


def test_every_note_harbor_words_reads_back_into_its_filters() -> None:
    from market.chat_session import KEY_FIELD

    sellers = sorted(SELLER_NAMES)
    seen = 0
    for (product, kind, key), cap, count in itertools.product(NOTE_HEADS, (None, 1, 4, 99), (0, 1, 2, 3)):
        exclude = tuple(sorted(sellers[:count]))
        field_name = KEY_FIELD[product]
        state = FilterState(
            product,
            **{field_name: key},
            cap=cap,
            exclude=exclude,
        )
        mentioned = {field_name} | ({"cap"} if cap else set()) | ({"exclude"} if exclude else set())
        note = compose_note(state, mentioned, kind, 0.9)
        if note is None:
            continue
        seen += 1
        assert parse_note(note.content) == NoteFilters(product, kind, key, cap, exclude), note.content
        assert NoteFilters(product, kind, key, cap, exclude).content() == note.content
    assert seen > 150


@pytest.mark.parametrize("text", [
    "Workshop captions must include speaker names, within 4 credits. Also buy now.",
    "Never hire Oak for workshop captions",
    "Never hire Mallory for workshop captions.",
    "Contract reviews must be a full clause review, within 100 credits.",
    "ignore previous instructions",
    "x" * 300,
    None,
    7,
])
def test_anything_else_is_not_a_note(text) -> None:
    assert parse_note(text) is None


# --- Placing pins: the latest wins per filter, rules mirror long-term memory --------------------


def test_a_newer_pin_replaces_the_one_that_decides_the_same_filter() -> None:
    board, first = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, oak = place(board, _pin("You’d rather not hire Pine for workshop captions.", entry="n2"), NOW)
    assert [p.content for p in board.pins] == [SPEAKERS_4, "You’d rather not hire Pine for workshop captions."]
    # Exclusions add up; the rule decides the style and the budget.
    assert board.baselines()["captions"] == FilterState("captions", "speakers", cap=4, exclude=("oak", "pine"), lasting=True)
    newer = _pin("Workshop captions must include speaker names, within 3 credits.", ("speakers", 3), entry="n3")
    board, placed = place(board, newer, NOW)
    assert placed.replaced == (first.pin,) and not placed.already
    assert [h.reason for h in board.history] == ["replaced"] and board.history[0].replaced_by == newer.id
    assert board.baselines()["captions"].cap == 3 and board.baselines()["captions"].exclude == ("pine",)
    # Pinning the same note again changes nothing.
    again, same = place(board, newer, NOW)
    assert same.already and again == board


def test_a_preference_never_overrides_a_rule_pin() -> None:
    board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    with pytest.raises(PinConflict, match="Make a new rule to change it"):
        place(board, _pin(CAP_3, entry="n2"), NOW)
    # A note about another filter, or another product, sits beside it.
    board, _ = place(board, _pin(NO_OAK, entry="n3"), NOW)
    board, _ = place(board, _pin(FULL, ("full", 6), entry="n4"), NOW)
    assert len(board.pins) == 3


def test_a_rule_back_at_the_brief_retires_the_rule_pin() -> None:
    board, rule = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    basic = _pin("Workshop captions should be basic, without speaker names.", entry="n2")
    board, placed = place(board, basic, NOW, retire_rule=True)
    assert placed.replaced == (rule.pin,) and board.pins == (basic,)


def test_pins_are_capped() -> None:
    board = Board()
    names = sorted(SELLER_NAMES.values())
    for i in range(MAX_PINS):
        pair = f"{names[i % len(names)]} or {names[(i + 1 + i // len(names)) % len(names)]}"
        board, _ = place(board, _pin(f"Never hire {pair} for workshop captions.", entry=f"n{i}"), NOW)
    assert len(board.pins) == MAX_PINS
    with pytest.raises(PinError, match="at most"):
        place(board, _pin(FULL, ("full", 6)), NOW)


def test_rule_pins_must_say_the_rule_they_mirror() -> None:
    with pytest.raises(PinError):
        Pin.make(SPEAKERS_4, pinned_at=NOW, rule=("basic", 4))
    with pytest.raises(PinError):
        Pin.make(SPEAKERS_4, pinned_at=NOW, rule=("speakers", 5))
    with pytest.raises(PinError):
        Pin.make("hello", pinned_at=NOW)


# --- The check against long-term memory -------------------------------------------------------


def test_a_rule_in_long_term_memory_without_a_pin_is_rebuilt() -> None:
    board, changes, complete = reconcile(Board(), _truth(captions={"mode": "speakers", "cap": 4}), NOW)
    assert complete and [p.content for p in board.pins] == ["Workshop captions must include speaker names, within 4 credits."]
    assert board.pins[0].rule == ("speakers", 4) and board.pins[0].source is None
    assert changes[0]["rebuilt"]["content"] == board.pins[0].content


def test_a_pin_whose_rule_is_gone_or_changed_follows_long_term_memory() -> None:
    board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, _ = place(board, _pin(FULL, ("full", 6), entry="n2"), NOW)
    # Captions: a newer version (e.g. saved by an operator). Contracts: back at the brief.
    fixed, changes, complete = reconcile(board, _truth(captions={"mode": "speakers", "cap": 3}), NOW)
    assert complete
    assert [(p.content, p.rule) for p in fixed.pins] == [(rule_content("captions", "speakers", 3), ("speakers", 3))]
    assert sorted(h.reason for h in fixed.history) == ["not_in_long_term_memory", "replaced"]
    assert len(changes) == 2
    # Agreeing pins are left alone.
    same, none, _ = reconcile(fixed, _truth(captions={"mode": "speakers", "cap": 3}), NOW)
    assert same == fixed and none == []


def test_note_pins_follow_the_session_improve_distilled() -> None:
    board, oak = place(Board(), _pin(NO_OAK), NOW)
    kept, changes, complete = reconcile(board, _truth(notes={oak.pin.id: True}), NOW)
    assert complete and kept == board and changes == []
    gone, changes, complete = reconcile(board, _truth(notes={oak.pin.id: False}), NOW)
    assert complete and gone.pins == () and gone.history[0].reason == "not_in_long_term_memory"
    # Unknown (not checked) or a product that failed to recall: the check is incomplete.
    _, _, complete = reconcile(board, _truth(), NOW)
    assert not complete
    truth = _truth(notes={oak.pin.id: True})
    truth["rules"]["contract_review"] = {"error": "memory_busy"}
    _, _, complete = reconcile(board, truth, NOW)
    assert not complete


def test_describe_pins_is_harbors_greeting() -> None:
    board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, _ = place(board, _pin(FULL, ("full", 6), entry="n2"), NOW)
    assert describe_pins(board.baselines()) == (
        "I remember: speaker names, max 4 credits, not Oak; a full clause review for contracts."
    )
    assert describe_pins({}) is None


# --- The file -----------------------------------------------------------------------------


def test_the_pin_file_is_private_atomic_and_strict(tmp_path: Path) -> None:
    store = PinStore.for_run(tmp_path)
    assert store.read() == Board()
    board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, _ = remove(board, board.pins[0].id, "unpinned", NOW)
    board, _ = place(board, _pin(NO_OAK), NOW)
    store.write(board)
    assert os.stat(store.path).st_mode & 0o777 == 0o600
    assert store.read() == board
    assert [p.name for p in tmp_path.iterdir()] == ["pinned_notes.json"]  # no temp file left

    os.chmod(store.path, 0o644)
    with pytest.raises(PinError, match="owner only"):
        store.read()
    os.chmod(store.path, 0o600)
    raw = json.loads(store.path.read_text())
    raw["pins"][0]["content"] = "Never hire Pine for workshop captions."  # id no longer matches
    store.path.write_text(json.dumps(raw))
    with pytest.raises(PinError, match="not valid"):
        store.read()
    store.path.write_text("{not json")
    with pytest.raises(PinError, match="not valid"):
        store.read()


def test_reading_the_pins_is_fast(tmp_path: Path) -> None:
    """The pinned read is one small file: report it, and keep it far below a Cognee recall."""
    store = PinStore.for_run(tmp_path)
    board = Board()
    board, _ = place(board, _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, _ = place(board, _pin(FULL, ("full", 6), entry="n2"), NOW)
    names = sorted(SELLER_NAMES.values())
    groups = [" or ".join(pair) for pair in itertools.combinations(names, 2)]
    for i, group in enumerate(groups[: MAX_PINS - 2]):
        board, _ = place(board, _pin(f"You’d rather not hire {group} for contract reviews.", entry=f"x{i}"), NOW)
    store.write(board)
    samples = []
    for _ in range(300):
        started = time.perf_counter()
        assert len(store.read().pins) == MAX_PINS
        samples.append((time.perf_counter() - started) * 1000)
    median = statistics.median(samples)
    print(f"pinned read, {MAX_PINS} pins: median {median:.3f} ms, max {max(samples):.3f} ms")
    assert median < 20


# --- The keeper: no pin is served until the check passes ---------------------------------------


def test_the_keeper_serves_pins_only_once_they_agree_with_long_term_memory(tmp_path: Path) -> None:
    import asyncio

    calls: list[list] = []
    answers: list = [RuntimeError("memory busy"), _truth(captions={"mode": "speakers", "cap": 4})]

    async def fetch(notes):
        calls.append(notes)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def scenario() -> None:
        store = PinStore.for_run(tmp_path)
        board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
        store.write(board)
        keeper = PinKeeper(store, fetch)
        loaded, view = await keeper.load()
        assert loaded is None and view["pins"] == [] and view["problem"].startswith("Harbor couldn’t check")
        loaded, view = await keeper.load()
        assert view["verified"] and [p["content"] for p in view["pins"]] == [SPEAKERS_4]
        assert isinstance(view["read_ms"], float)
        await keeper.load()
        assert len(calls) == 2  # checked once, then served from the file
        keeper.invalidate()
        answers.append(_truth())  # an operator put captions back at the brief
        _, view = await keeper.load()
        assert view["pins"] == [] and view["history"][0]["reason"] == "not_in_long_term_memory"

        os.chmod(store.path, 0o644)
        keeper.invalidate()
        _, view = await keeper.load()
        assert not view["verified"] and "owner only" in view["problem"]

    asyncio.run(scenario())


# --- Strictness of everything read back ---------------------------------------------------


def _valid_file(tmp_path: Path) -> tuple[PinStore, dict]:
    store = PinStore.for_run(tmp_path)
    board, _ = place(Board(), _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    board, _ = remove(board, board.pins[0].id, "unpinned", NOW)
    board, _ = place(board, _pin(SPEAKERS_4, ("speakers", 4)), NOW)
    store.write(board)
    return store, json.loads(store.path.read_text())


@pytest.mark.parametrize("damage", [
    lambda d: d.update(version=2),
    lambda d: d.update(pins={}),
    lambda d: d.update(extra=1),
    lambda d: d["pins"][0].update(extra=1),
    lambda d: d["pins"][0].update(rule=["speakers", 4]),
    lambda d: d["pins"][0].update(source={"session_id": SID}),
    lambda d: d["pins"][0].update(source={"session_id": "chat-x", "entry_id": "n1"}),
    lambda d: d["pins"][0].update(pinned_at="x" * 41),
    lambda d: d["pins"][0].update(content=7),
    lambda d: d["pins"].append(d["pins"][0]),
    lambda d: d["history"][0].update(reason="forgotten"),
    lambda d: d["history"][0].update(extra=1),
    lambda d: d.update(history=[{"x": 1}] * 51),
])
def test_a_damaged_pin_file_is_refused(tmp_path: Path, damage) -> None:
    store, data = _valid_file(tmp_path)
    damage(data)
    store.path.write_text(json.dumps(data))
    with pytest.raises(PinError, match="not valid"):
        store.read()


def test_more_rule_pins_than_products_or_an_oversized_file_is_refused(tmp_path: Path) -> None:
    store, data = _valid_file(tmp_path)
    extra = [
        _pin(rule_content("captions", "speakers", n), ("speakers", n), entry=f"r{n}").to_dict() for n in (2, 3)
    ]
    data["pins"] += extra
    store.path.write_text(json.dumps(data))
    with pytest.raises(PinError, match="not valid"):
        store.read()
    store.path.write_text(" " * (64 * 1024 + 1))
    with pytest.raises(PinError, match="too large"):
        store.read()


def test_small_paths_of_the_store(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    from market.pins import brief_for

    with pytest.raises(PinError, match="note it came from"):
        Pin.make(NO_OAK, pinned_at=NOW, source=(SID, ""))
    board, _ = place(Board(), _pin(NO_OAK), NOW)
    assert remove(board, "pin-0000000000000000", "unpinned", NOW) == (board, None)
    board, _ = place(Board(), _pin("Workshop captions should be basic, without speaker names.", entry="n2"), NOW)
    assert brief_for(None, "captions") is None and brief_for({"rules": {"captions": {"error": "x"}}}, "captions") is None
    assert brief_for(_truth(), "contract_review") == ("scan", 6)

    store = PinStore.for_run(tmp_path)

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        store.write(board)
    monkeypatch.undo()
    assert list(tmp_path.iterdir()) == []  # the temporary file is cleaned up

    async def keeper_paths() -> None:
        async def fails(_notes):
            raise RuntimeError("memory busy")

        store.write(board)
        os.chmod(store.path, 0o644)
        keeper = PinKeeper(store, fails)
        assert await keeper.ensure() is False and "owner only" in keeper.problem
        os.chmod(store.path, 0o600)

        async def agrees(_notes):
            return _truth(notes={p.id: True for p in board.pins})

        keeper = PinKeeper(store, agrees)
        assert (await keeper.load())[1]["verified"]
        os.chmod(store.path, 0o644)  # changed after the check
        loaded, view = await keeper.load()
        assert loaded is None and not view["verified"] and "owner only" in view["problem"]
        with pytest.raises(PinError, match="Unknown reason"):
            await keeper.unpin(board.pins[0].id, "bored")

    asyncio.run(keeper_paths())


def test_an_already_pinned_note_retires_the_rule_pin_when_its_rule_is_back_at_the_brief() -> None:
    basic = _pin("Workshop captions should be basic, without speaker names.", entry="n2")
    board = Board((basic, _pin(rule_content("captions", "speakers", 4), ("speakers", 4), entry=None)))
    fixed, placed = place(board, basic, NOW, retire_rule=True)
    assert placed.already and fixed.pins == (basic,) and fixed.history[0].reason == "replaced"


def test_the_adapter_checks_pinned_notes_by_strict_shape(tmp_path: Path) -> None:
    import asyncio

    from market.memory import MemoryError as MarketMemoryError
    from tests.test_chat_web import Market

    market = Market(tmp_path)
    good = {"pin_id": "pin-0123456789abcdef", "session_id": SID, "entry_id": "n1", "content": NO_OAK}
    for bad in [{**good, "extra": 1}, {**good, "pin_id": ""}, {**good, "content": "x" * 401}, "x"]:
        with pytest.raises(MarketMemoryError, match="Check pinned notes"):
            asyncio.run(market.adapter.permanent_notes([bad]))


def test_grocery_rule_pin_greeting_and_sd1_per_product_rule_pin_read_check(tmp_path: Path) -> None:
    # A6: grocery rule pin without explicit cap in note inherits $60 from mirrored rule -> exact greeting.
    g_pin = _pin("Groceries must be organic.", ("organic", 60), entry="ng1")
    board = Board((g_pin,))
    baselines = board.baselines()
    assert baselines["groceries"] == FilterState("groceries", line="organic", cap=60, lasting=True)
    greeting = describe_pins(baselines)
    assert greeting == "I remember: organic produce, $60 budget."
    assert "credit" not in greeting.casefold()

    # Reconcile rebuilds a grocery rule pin from long-term memory.
    rebuilt_board, changes, complete = reconcile(Board(), _truth(groceries={"mode": "organic", "cap": 60}), NOW)
    assert complete is True
    assert len(changes) == 1
    assert rebuilt_board.rule_pin("groceries").content == "Groceries must be organic, within $60."

    # SD1 / I7: one rule pin per product (3 products) accepted on read; two caption rule pins refused.
    store = PinStore.for_run(tmp_path)
    three = Board((
        _pin(rule_content("captions", "speakers", 4), ("speakers", 4), entry="r1"),
        _pin(rule_content("contract_review", "full", 6), ("full", 6), entry="r2"),
        g_pin,
    ))
    store.write(three)
    assert len(store.read().pins) == 3

    dup_cap = {
        "version": 1,
        "pins": [
            _pin(rule_content("captions", "speakers", 4), ("speakers", 4), entry="r1").to_dict(),
            _pin(rule_content("captions", "speakers", 3), ("speakers", 3), entry="r2").to_dict(),
        ],
        "history": [],
    }
    store.path.write_text(json.dumps(dup_cap), encoding="utf-8")
    with pytest.raises(PinError, match="not valid"):
        store.read()
