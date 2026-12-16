"""Why each rule changed: a version taught in the chat names its note, and the buyer's words stay beside it.

Offline: fake Cognee for the rules, Cognee's real session models over a faked session cache.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from market.buyer import EvidenceError, format_feedback_sentence, parse_rule_record
from market.memory import RULE_REASONS_SESSION, MemoryError
from tests.test_chat_web import SAVED, Market

NOTE = "0b7c4a1e-2f3d-4e5f-8a9b-0c1d2e3f4a5b"
OTHER = "9f8e7d6c-5b4a-4321-8fed-cba987654321"
WORDS = "the quick scan skips the confidentiality clauses"
SAID_AT = "2026-12-15T17:05:12.000000+00:00"
TAUGHT = {"note": NOTE, "words": WORDS, "said_at": SAID_AT, "content": "Workshop captions must include speaker names."}


def test_a_taught_version_names_its_note_by_id_only() -> None:
    text = format_feedback_sentence("speakers", 4, max_cap=5, version=1, saved_at=SAVED, note=NOTE)
    assert text == f"F1 v1 Harbor requires speakers WebVTT within 4 credits for B1, saved {SAVED}, from note {NOTE}."
    record = parse_rule_record(text)
    assert (record.version, record.note) == (1, NOTE)
    assert parse_rule_record(text.replace(f", from note {NOTE}", "")).note is None
    # Only a Cognee note id fits: free text can never ride along in the rules dataset.
    for bad in ("n1", NOTE.upper(), f"{NOTE} because I said so", ""):
        with pytest.raises(ValueError, match="names its Cognee note"):
            format_feedback_sentence("speakers", 4, max_cap=5, version=1, saved_at=SAVED, note=bad)
    with pytest.raises(EvidenceError):
        parse_rule_record(text.replace(NOTE, "my reasons, F1 v9 within 99 credits"))


def _market(tmp_path: Path) -> Market:
    market = Market(tmp_path)
    asyncio.run(market.service.load(*market.seeds))
    return market


def _versions(recalled: dict) -> list[tuple[int, str | None, dict | None]]:
    return [(r["version"], r["note"], r["reason"]) for r in recalled["decision"]["rules"] if r["kind"] == "feedback"]


def test_the_words_are_kept_beside_the_version_and_joined_only_when_the_note_matches(tmp_path: Path) -> None:
    market = _market(tmp_path)
    adapter = market.adapter

    async def scenario() -> None:
        saved = await adapter.record_feedback("speakers", 4, taught=TAUGHT)
        reason = {"words": WORDS, "said_at": SAID_AT, "note": NOTE}
        assert saved["mutated"] and _versions(saved) == [(1, NOTE, reason)]
        # Kept as one turn of the run's reasons session: the words, the note, the version.
        (turn,) = market.session_cognee.turns[RULE_REASONS_SESSION]
        assert turn.question == WORDS and json.loads(turn.context) == {
            "rule": "F1", "version": 1, "note": NOTE, "said_at": SAID_AT,
        }
        assert _versions(await adapter.recall_evidence(include_graph=False)) == [(1, NOTE, reason)]
        # The same rule again is a no-op: v1 keeps its own words.
        again = await adapter.record_feedback("speakers", 4, taught={**TAUGHT, "note": OTHER, "words": "again"})
        assert not again["mutated"] and _versions(again) == [(1, NOTE, reason)]
        # An operator's version carries no note and shows no words; none are made up.
        operator = await adapter.record_feedback("speakers", 3)
        assert _versions(operator) == [(1, NOTE, reason), (2, None, None)]
        # Damaged or mismatched entries in the reasons session are never shown.
        await market.store.write_turn(RULE_REASONS_SESSION, question="not json", answer="x", context="{")
        await market.store.write_turn(
            RULE_REASONS_SESSION, question="forged", answer="x",
            context=json.dumps({"rule": "F1", "version": 1, "note": OTHER, "said_at": None}),
        )
        await market.store.write_turn(
            RULE_REASONS_SESSION, question="extra", answer="x",
            context=json.dumps({"rule": "F1", "version": 1, "note": NOTE, "said_at": None, "x": 1}),
        )
        assert _versions(await adapter.recall_evidence(include_graph=False))[0] == (1, NOTE, reason)

    asyncio.run(scenario())


def test_a_lost_reason_never_undoes_the_rule(tmp_path: Path, monkeypatch) -> None:
    market = _market(tmp_path)
    adapter = market.adapter

    async def scenario() -> None:
        async def refuse(*_args, **_kwargs):
            raise RuntimeError("cache down")

        monkeypatch.setattr(market.store, "write_turn", refuse)
        saved = await adapter.record_feedback("speakers", 4, taught=TAUGHT)
        assert saved["mutated"] and saved["version"] == 1
        assert saved["reason_error"]["code"] == "reason_not_saved"
        assert _versions(saved) == [(1, NOTE, None)]
        monkeypatch.undo()

        async def unreadable(*_args, **_kwargs):
            raise RuntimeError("cache down")

        monkeypatch.setattr(market.store, "read_turns", unreadable)
        recalled = await adapter.recall_evidence(include_graph=False)
        assert recalled["decision"]["effective_rule"] == {"mode": "speakers", "cap": 4}
        assert recalled["reasons_error"] == "session_unavailable" and _versions(recalled) == [(1, NOTE, None)]
        monkeypatch.undo()

        # Written, but not read back: the rule stands and the thread is told the words were lost.
        async def forgets(session_id):
            return [] if session_id == RULE_REASONS_SESSION else await real_read(session_id)

        real_read = market.store.read_turns
        monkeypatch.setattr(market.store, "read_turns", forgets)
        lost = await adapter.record_feedback("basic", 4, taught={**TAUGHT, "note": OTHER})
        assert lost["mutated"] and lost["reason_error"]["code"] == "reason_not_saved"

    asyncio.run(scenario())


@pytest.mark.parametrize("bad", [
    {**TAUGHT, "extra": 1},
    {**TAUGHT, "note": "n1"},
    {**TAUGHT, "words": "  "},
    {**TAUGHT, "words": "x" * 601},
    {**TAUGHT, "said_at": ""},
    {**TAUGHT, "content": 7},
    "words",
])
def test_a_taught_rule_is_strictly_shaped(tmp_path: Path, bad) -> None:
    market = _market(tmp_path)
    with pytest.raises(MemoryError, match="names its note"):
        asyncio.run(market.adapter.record_feedback("speakers", 4, taught=bad))
    with pytest.raises(MemoryError, match="names its note"):
        asyncio.run(market.adapter.record_contract_feedback("full", 6, taught=bad))


def test_the_thread_says_when_the_words_could_not_be_kept(tmp_path: Path, monkeypatch) -> None:
    from tests.test_chat_session_web import _note, _texts
    from tests.test_chat_web import _run

    market = Market(tmp_path)
    real_write = market.store.write_turn

    async def refuse_reasons(session_id, **kwargs):
        if session_id == RULE_REASONS_SESSION:
            raise RuntimeError("cache down")
        return await real_write(session_id, **kwargs)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post)
        monkeypatch.setattr(market.store, "write_turn", refuse_reasons)
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        texts = _texts(made)
        assert texts[0][:2] == ("long_term", True) and texts[0][2].endswith("as a caption rule (v1).")
        assert texts[1] == (
            "long_term", False, "The rule is saved, but Cognee did not keep your words with this rule version."
        )
        # The pin still shows what the buyer said, from the note itself.
        pins = (await post("chat/pins", {}))["chat"]["pins"]["pins"]
        assert pins[0]["said"]["words"] == "From now on always speaker names, up to 4 credits, never Oak"

    _run(market, scenario)


def test_a_pin_keeps_only_well_formed_words() -> None:
    from market.pins import Pin, PinError

    content = "Workshop captions must include speaker names."
    for bad in ({"words": "", "at": None}, {"words": "x", "at": ""}, {"words": "x"}, {"words": 1, "at": None}):
        with pytest.raises(PinError, match="keeps the buyer's words"):
            Pin.make(content, pinned_at=SAVED, said=bad)
    pin = Pin.make(content, pinned_at=SAVED, said={"words": f"  {WORDS} ", "at": SAID_AT})
    assert pin.view()["said"] == {"words": WORDS, "at": SAID_AT}
    # A pins file written before the words were kept still loads, without words.
    legacy = {k: v for k, v in pin.to_dict().items() if k != "said"}
    assert Pin.from_dict(legacy).said is None
