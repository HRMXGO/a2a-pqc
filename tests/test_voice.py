"""Voice purchase guards and Harbor's spoken replies, without a web server.

The phrase matcher, the one-time challenges (10 seconds, single use, bound to a conversation)
and the per-conversation voice spending cap. End to end checks are in test_voice_web.py.
"""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import pytest

from market.chat_session import SELLER_NAMES
from market.voice import (
    CHALLENGE_ID_RE,
    LEDGER_FILE,
    Binding,
    VoiceGuard,
    VoiceLedger,
    match_confirmation,
    numbers_in,
    receipt,
    say_credits,
    say_number,
    spoken_confirmations,
    spoken_reply,
)

PINE = Binding("chat-a", "P1", "pine", "Pine", "speakers", 4, "captions with speaker names", 5)
CEDAR = Binding("chat-a", "C1", "cedar", "Cedar", "scan", 3, "contract review quick scan")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _code(text: str, binding: Binding = PINE) -> str:
    return match_confirmation(text, binding, SELLER_NAMES).code


def test_harbor_reads_back_the_exact_seller_tier_and_price() -> None:
    assert PINE.prompt == "To confirm, say: buy Pine, speaker names, four credits."
    assert PINE.phrase == "buy Pine, speaker names, 4 credits"
    assert CEDAR.prompt == "To confirm, say: buy Cedar, quick scan, three credits."
    assert receipt("Pine", 4) == "Bought Pine, 4 credits." and receipt("Mint", 1) == "Bought Mint, 1 credit."
    assert [say_number(n) for n in (0, 4, 13, 20, 21, 99)] == ["zero", "four", "thirteen", "twenty", "twenty one", "ninety nine"]
    assert say_credits(1) == "one credit" and say_credits(10) == "ten credits"


def test_numbers_are_read_as_digits_or_words() -> None:
    assert numbers_in("buy Pine for 4 credits") == [4]
    assert numbers_in("buy pine, speaker names, four credits") == [4]
    assert numbers_in("twenty-one credits, then 7") == [21, 7]
    assert numbers_in("twenty credits") == [20]
    assert numbers_in("someone said nothing") == []


@pytest.mark.parametrize("said", [
    "buy Pine, speaker names, four credits",
    "LightHouse, buy Pine, speaker names, four credits",
    "Buy pine speaker names 4 credits",
    "Pine, speaker names, four credits please",
    "um buy Pine with speaker names for four credits",
])
def test_the_full_phrase_in_digits_or_words_confirms(said: str) -> None:
    assert match_confirmation(said, PINE, SELLER_NAMES).ok


@pytest.mark.parametrize("said, code", [
    ("yes", "bare_yes"),
    ("yes please, buy it", "bare_yes"),
    ("go ahead", "bare_yes"),
    ("", "empty"),
    ("   ", "empty"),
    ("buy Oak, speaker names, four credits", "wrong_seller"),
    ("buy Pine and Oak, speaker names, four credits", "wrong_seller"),
    ("yes, speaker names, four credits", "wrong_seller"),
    ("buy Pine, speaker names, five credits", "wrong_price"),
    ("buy Pine, speaker names, 4 or 5 credits", "wrong_price"),
    ("buy Pine, speaker names", "wrong_price"),
    ("buy Pine, basic captions, four credits", "wrong_tier"),
    ("buy Pine, four credits", "wrong_tier"),
    ("no, don't buy Pine, speaker names, four credits", "negated"),
    ("wait", "negated"),
    # Harbor's own prompt, picked up by the mic, never confirms.
    ("To confirm, say: buy Pine, speaker names, four credits.", "echo"),
    ("say buy Pine speaker names four credits", "echo"),
])
def test_anything_short_of_the_exact_phrase_is_rejected(said: str, code: str) -> None:
    verdict = match_confirmation(said, PINE, SELLER_NAMES)
    assert (verdict.ok, verdict.code) == (False, code)


def test_a_contract_tier_needs_its_own_words() -> None:
    assert _code("buy Cedar quick scan three credits", CEDAR) == "match"
    assert _code("buy Cedar full review three credits", CEDAR) == "wrong_tier"
    assert _code("buy Cedar quick scan and full review three credits", CEDAR) == "wrong_tier"
    assert _code("buy Willow quick scan three credits", CEDAR) == "wrong_seller"


def test_rejections_say_plainly_that_nothing_was_bought() -> None:
    for said in ["yes", "buy Oak speaker names four credits", "buy Pine speaker names five credits", "no"]:
        message = match_confirmation(said, PINE, SELLER_NAMES).message
        assert "nothing was bought" in message.lower() or "need the seller, tier and price" in message


def test_a_challenge_is_single_use_and_bound_to_its_conversation(tmp_path: Path) -> None:
    clock = Clock()
    guard = VoiceGuard.for_run(tmp_path, clock=clock)
    challenge = guard.issue(PINE)
    assert CHALLENGE_ID_RE.fullmatch(challenge.id)
    assert guard.take("chat-b", challenge.id) == (None, "unknown")  # another conversation
    taken, why = guard.take("chat-a", challenge.id)
    assert why == "ok" and taken is challenge
    assert guard.take("chat-a", challenge.id) == (None, "used")
    assert guard.take("chat-a", "x" * 24) == (None, "unknown")


def test_a_challenge_expires_after_ten_seconds_and_is_spent_by_the_attempt(tmp_path: Path) -> None:
    clock = Clock()
    guard = VoiceGuard.for_run(tmp_path, clock=clock)
    fresh = guard.issue(PINE)
    clock.now += 10.0
    assert guard.take("chat-a", fresh.id)[1] == "ok"  # exactly ten seconds is still in time
    late = guard.issue(PINE)
    clock.now += 10.01
    assert guard.take("chat-a", late.id) == (None, "expired")
    assert guard.take("chat-a", late.id) == (None, "used")


def test_a_new_read_back_cancels_the_previous_one(tmp_path: Path) -> None:
    clock = Clock()
    guard = VoiceGuard.for_run(tmp_path, clock=clock)
    first = guard.issue(PINE)
    second = guard.issue(PINE)
    assert first.id != second.id
    assert guard.take("chat-a", first.id) == (None, "unknown")
    assert guard.take("chat-a", second.id)[1] == "ok"
    # Old challenges are forgotten after a while; a replay is still refused.
    clock.now += 1000
    guard.issue(CEDAR)
    assert guard.take("chat-a", second.id) == (None, "unknown")


def test_the_voice_cap_is_per_conversation_and_kept_in_a_private_file(tmp_path: Path) -> None:
    ledger = VoiceLedger(tmp_path / "run" / LEDGER_FILE)

    async def scenario() -> None:
        assert await ledger.spent("chat-a") == 0
        assert await ledger.reserve("chat-a", 4, 10) and await ledger.reserve("chat-a", 6, 10)
        assert not await ledger.reserve("chat-a", 1, 10)
        assert await ledger.reserve("chat-b", 10, 10)  # another conversation has its own cap
        await ledger.adjust("chat-a", -6)
        assert await ledger.spent("chat-a") == 4
        await ledger.adjust("chat-a", -40)
        assert await ledger.spent("chat-a") == 0

    asyncio.run(scenario())
    path = tmp_path / "run" / LEDGER_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # A new process reads the same ledger: the cap survives a restart of the web server.
    assert asyncio.run(VoiceLedger(path).spent("chat-b")) == 10


def test_a_tampered_or_shared_ledger_is_refused(tmp_path: Path) -> None:
    path = tmp_path / LEDGER_FILE
    path.write_text('{"chat-a": 3}')
    os.chmod(path, 0o644)
    with pytest.raises(PermissionError):
        asyncio.run(VoiceLedger(path).spent("chat-a"))
    for bad in ['["chat-a"]', '{"chat-a": -1}', '{"chat-a": true}', '{"chat-a": "3"}']:
        path.write_text(bad)
        os.chmod(path, 0o600)
        with pytest.raises(ValueError):
            asyncio.run(VoiceLedger(path).spent("chat-a"))


def test_a_failed_ledger_write_leaves_no_temporary_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = VoiceLedger(tmp_path / LEDGER_FILE)

    def boom(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("market.voice.os.replace", boom)
    with pytest.raises(OSError):
        asyncio.run(ledger.reserve("chat-a", 2, 10))
    assert list(tmp_path.iterdir()) == []


def _decision(selected: dict | None, sellers: list[str]) -> dict:
    return {"decision": {"selected": selected, "offers": [{"seller_id": s} for s in sellers]}}


def test_harbor_speaks_one_or_two_sentences_then_short_memory_lines() -> None:
    assert spoken_reply({"status": "clarify", "reply": "Should Harbor keep this?"}) == "Should LightHouse keep this?"
    pick = {"seller_name": "Pine", "credits": 4}
    chat = {"status": "search", "confirmations": [
        {"layer": "session", "ok": True, "text": "Saved to this conversation’s session memory: speaker names."},
        {"layer": "note", "ok": True, "text": "New note: Workshop captions must include speaker names. (confidence 0.99)."},
    ]}
    spoken = spoken_reply(chat, _decision(pick, ["mint", "pine", "pine", "oak"]))
    assert spoken == (
        "I found three sellers. Pine fits best at four credits. Should I buy it? "
        "I saved that to this conversation's memory. "
        "I noted: Workshop captions must include speaker names. Tap Make this a permanent rule if you want to keep it."
    )
    assert spoken_reply({"status": "search"}, _decision(None, ["oak"])) == (
        "I found one seller. None of them fits your rules and budget, so I won't buy anything."
    )
    assert spoken_reply({"status": "search"}, {"status": "empty", "offers": []}) == "No seller offers that right now."
    assert spoken_reply({"status": "search"}, {"status": "unscored", "offers": []}).startswith("The sellers are online")
    assert spoken_reply({"status": "search"}, _decision(None, [])) == "No seller offers that right now."
    question = {"status": "clarify", "reply": "Should the captions include speaker names?"}
    assert spoken_reply(question) == "Should the captions include speaker names?"


def test_memory_lines_name_the_layer_and_say_when_a_write_failed() -> None:
    lines = spoken_confirmations([
        {"layer": "session", "ok": False, "text": "Harbor couldn’t save this…"},
        {"layer": "note", "ok": False, "text": "Harbor couldn’t add the note: …"},
        {"layer": "note", "ok": True, "text": "Rated helpful: … (helpful 1, harmful 0)."},
        {"layer": "note", "ok": True, "text": "Note already kept: …"},
        {"layer": "long_term", "ok": True, "text": "Made permanent: speaker names required within 4 credits…"},
        {"layer": "long_term", "ok": True, "text": "Already permanent: …"},
        {"layer": "long_term", "ok": False, "text": "Cognee couldn’t save…"},
        {"layer": "session", "ok": False, "text": "again"},
    ])
    assert lines == [
        "I couldn't save that to this conversation's memory.",
        "I couldn't save the note.",
        "Rated helpful.",
        "Saved to LightHouse's long-term memory.",
        "That was already in LightHouse's long-term memory.",
        "I couldn't save that to long-term memory.",
    ]


def test_grocery_voice_binding_matching_and_spoken_reply() -> None:
    greenleaf = Binding(
        "chat-a", "G3", "greenleaf", "Greenleaf", "organic", 55, "groceries",
        60, (), "usd", 2, ("spinach", "avocados"), "organic",
    )
    assert greenleaf.prompt == "To confirm, say: buy Greenleaf, organic, fifty five dollars."
    assert greenleaf.phrase == "buy Greenleaf, organic, 55 dollars"
    assert receipt("Greenleaf", 55, currency="usd") == "Bought Greenleaf, 55 dollars delivered."
    assert receipt("Corner", 1, currency="usd") == "Bought Corner, 1 dollar delivered."

    assert match_confirmation("buy Greenleaf, organic, fifty five dollars", greenleaf, SELLER_NAMES).ok
    assert match_confirmation("buy greenleaf organic 55", greenleaf, SELLER_NAMES).ok
    assert _code("yes", greenleaf) == "bare_yes"
    assert _code("buy Greenleaf, conventional, 55", greenleaf) == "wrong_tier"
    wrong_p = match_confirmation("buy Greenleaf, organic, 50 dollars", greenleaf, SELLER_NAMES)
    assert wrong_p.code == "wrong_price" and "55 dollars" in wrong_p.message and "credit" not in wrong_p.message.casefold()
    assert _code("buy Harvest, organic, 55", greenleaf) == "wrong_seller"

    pick = {
        "seller_id": "greenleaf",
        "seller_name": "Greenleaf",
        "company": "Greenleaf Market",
        "deliverable_kind": "grocery_basket",
        "quote": {"week": 2, "items": ["a"] * 8, "missing": [], "total": 55},
    }
    spoken = spoken_reply(
        {"status": "search"},
        {"decision": {"offers": [{"seller_id": s} for s in ("corner", "greenleaf", "harvest", "valley")], "selected": pick}},
    )
    assert spoken == "I found four sellers. Greenleaf Market fits best: 8 of 8 items, fifty five dollars delivered. Should I buy it?"
    assert "credit" not in spoken.casefold()
