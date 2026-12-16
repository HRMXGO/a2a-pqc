"""Pinned notes through the web API, offline (fake Cognee, mocked sellers, keyword reader)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import aiohttp

from market.pins import PINS_FILE, pin_id
from market.web import CSRF_HEADER, CSRF_VALUE
from tests.test_chat_session_web import _note, _texts
from tests.test_chat_web import ORIGIN, SAVED, Market, _run, _session

SPEAKERS = "Workshop captions must include speaker names, within 4 credits, never from Oak."
CONTRACT_FIRST = "Quick risk scan of our NDA, up to 6 credits"
DEAL_BREAKER = "uncapped liability is a deal-breaker, always get a full review"


async def _permanent(post, sid: str, note: dict[str, Any], expected: int = 200) -> dict[str, Any]:
    return await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"}, expected)


def _pins(data: dict[str, Any]) -> list[str]:
    return [p["content"] for p in data["chat"]["pins"]["pins"]]


def test_a_new_conversation_starts_from_the_pinned_notes(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        empty = await post("chat/pins", {})
        assert empty["chat"]["greeting"] is None and empty["chat"]["pins"]["pins"] == []
        sid, note = await _note(post)
        made = await _permanent(post, sid, note)
        assert _pins(made) == [SPEAKERS]
        assert made["chat"]["spoken"].endswith("Pinned. New conversations will start with it.")
        # Teach a contract rule in another conversation and pin it too.
        csid = (await post("chat", {"message": CONTRACT_FIRST}))["chat"]["session_id"]
        taught = await post("chat", {"message": DEAL_BREAKER, "session_id": csid})
        await _permanent(post, csid, taught["chat"]["session"]["notes"][0])

        # A new conversation reads the pins first and greets with them.
        recalls = len(market.sdk.recall_calls)
        start = await post("chat/pins", {})
        chat = start["chat"]
        assert chat["greeting"] == "I remember: speaker names, max 4 credits, not Oak; a full clause review for contracts."
        assert chat["spoken"] == chat["greeting"]
        assert [(p["product"], p["rule"]) for p in chat["pins"]["pins"]] == [("captions", True), ("contract_review", True)]
        assert 0 <= chat["pins"]["read_ms"] < 50
        assert len(market.sdk.recall_calls) == recalls  # no Cognee search to read the pins

        # Its first message applies them where it says nothing else.
        first = await post("chat", {"message": "I need captions for my workshop"})
        reply = first["chat"]
        assert reply["pinned"] is True and reply["reply"].startswith("Starting from your pinned notes.")
        assert reply["filters"] == {
            "product": "captions", "style": "speakers", "depth": "not_mentioned", "cap": 4, "exclude": ["oak"],
            "lasting": False,
        }
        assert first["job"]["excluded_sellers"] == ["oak"] and first["job"]["applied_cap"] == 4
        step = next(s for s in first["timeline"] if s["step"] == "Read pinned notes")
        assert "no LLM call, no graph search" in step["detail"] and step["elapsed_ms"] < 50
        # What the message says wins over a pin.
        cheap = await post("chat", {"message": "basic captions for my workshop, max 2 credits"})
        assert cheap["chat"]["filters"]["style"] == "basic" and cheap["chat"]["budget"] == 2
        assert cheap["chat"]["exclude"] == ["oak"]
        # A contract conversation starts from the contract pin only.
        nda = await post("chat", {"message": "review our NDA"})
        assert nda["chat"]["filters"]["depth"] == "full_review" and nda["chat"]["exclude"] == []
        assert nda["decision"]["selected"]["record_id"] == "W1"
        # The resumed conversation lists the pins too.
        resumed = await post("chat/resume", {"session_id": sid})
        assert _pins(resumed) == [SPEAKERS, "Contract reviews must be a full clause review."]

    _run(market, scenario)


def test_the_latest_rule_replaces_the_pin_and_the_old_one_moves_to_history(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post)
        await _permanent(post, sid, note)
        sid2, newer = await _note(post, "From now on speaker names must be included, within 3 credits")
        made = await _permanent(post, sid2, newer)
        assert _texts(made)[1][2].startswith("Replaced your earlier rule: speaker names within 4 credits (v1).")
        assert _texts(made)[-2:] == [
            ("pinned", True, "Pinned: new conversations start with “Workshop captions must include speaker names, "
             "within 3 credits.”."),
            ("pinned", True, f"Unpinned your earlier rule “{SPEAKERS}”: the newer one replaces it, and it moves to "
             "the pin history."),
        ]
        pins = made["chat"]["pins"]
        assert [p["content"] for p in pins["pins"]] == ["Workshop captions must include speaker names, within 3 credits."]
        assert [(h["content"], h["reason"]) for h in pins["history"]] == [(SPEAKERS, "replaced")]
        start = await post("chat/pins", {})
        assert start["chat"]["greeting"] == "I remember: speaker names, max 3 credits."

    _run(market, scenario)


def test_one_off_requests_never_pin(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post)
        await _permanent(post, sid, note)
        once = await post("chat", {"message": "just this time, max 2 credits and Oak is fine", "session_id": sid})
        assert once["chat"]["once"] is True and once["chat"]["note"] is None
        assert _pins(once) == [SPEAKERS]
        fresh = await post("chat", {"message": "only for this purchase, captions up to 3 credits"})
        assert fresh["chat"]["once"] is True and fresh["chat"]["budget"] == 3
        assert fresh["chat"]["confirmations"] == [] and "session" not in fresh["chat"]
        start = await post("chat/pins", {})
        assert start["chat"]["greeting"] == "I remember: speaker names, max 4 credits, not Oak."
        assert json.loads((market.paths.run_dir / PINS_FILE).read_text())["history"] == []

    _run(market, scenario)


def test_unpinning_a_note_and_a_rule(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, oak = await _note(post, "never hire Oak again, from now on")
        await _permanent(post, sid, oak)
        sid2, rule = await _note(post)
        made = await _permanent(post, sid2, rule)
        pins = made["chat"]["pins"]["pins"]
        assert [p["content"] for p in pins] == ["Never hire Oak for workshop captions.", SPEAKERS]

        # A note: it leaves the pins, and new conversations no longer start with it.
        note_pin = pins[0]["id"]
        out = await post("chat/unpin", {"pin_id": note_pin, "session_id": sid})
        assert _texts(out) == [("pinned", True, "Unpinned “Never hire Oak for workshop captions.”. New conversations "
                                "no longer start with it; it moves to the pin history.")]
        assert _pins(out) == [SPEAKERS]
        await post("chat/unpin", {"pin_id": note_pin}, 404)

        # A rule: its correction goes back to the brief as the next version, history kept.
        writes = len(market.sdk.remember_calls)
        out = await post("chat/unpin", {"pin_id": pins[1]["id"]})
        assert _texts(out) == [("pinned", True, f"Unpinned “{SPEAKERS}”. Your caption rule is back to the brief: "
                                "basic captions within 5 credits (v2); the history stays in Cognee.")]
        assert out["chat"]["spoken"] == "Unpinned. Your rule is back to the brief."
        assert [c["data"] for c in market.sdk.remember_calls[writes:]] == [
            f"F1 v2 Harbor requires basic WebVTT within 5 credits for B1, replacing v1, saved {SAVED}."
        ]
        assert _pins(out) == [] and [h["reason"] for h in out["chat"]["pins"]["history"]] == ["unpinned", "unpinned"]
        ranked = await post("ask", {"query": "captions"})
        assert ranked["decision"]["effective_rule"] == {"mode": "basic", "cap": 5}
        assert (await post("chat/pins", {}))["chat"]["greeting"] is None

        for bad in [{}, {"pin_id": "pin-xyz"}, {"pin_id": note_pin, "extra": 1}, {"pin_id": note_pin, "session_id": "chat-x"}]:
            await post("chat/unpin", bad, 400)
        await post("chat/pins", {"x": 1}, 400)

    _run(market, scenario)


def test_a_harmful_rating_removes_the_pin(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, oak = await _note(post, "never hire Oak again, from now on")
        await _permanent(post, sid, oak)
        rated = await post("chat/note", {"session_id": sid, "entry_id": oak["id"], "action": "harmful"})
        assert _texts(rated)[-1] == (
            "pinned", True, "A harmful note never stays pinned. Unpinned “Never hire Oak for workshop captions.”. "
            "New conversations no longer start with it; it moves to the pin history.",
        )
        assert _pins(rated) == [] and rated["chat"]["pins"]["history"][0]["reason"] == "harmful"
        # A harmful pinned rule goes back to the brief, like an unpin.
        sid2, rule = await _note(post)
        await _permanent(post, sid2, rule)
        rated = await post("chat/note", {"session_id": sid2, "entry_id": rule["id"], "action": "harmful"})
        assert "Your caption rule is back to the brief" in _texts(rated)[-1][2] and _pins(rated) == []

    _run(market, scenario)


def test_a_preference_that_contradicts_a_pinned_rule_is_not_pinned(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, rule = await _note(post)
        await _permanent(post, sid, rule)
        sid2, cap = await _note(post, "from now on, max 3 credits")
        assert cap["content"] == "Workshop captions must stay within 3 credits."
        made = await _permanent(post, sid2, cap)
        assert made["status"] == "ok"  # Cognee distilled it
        assert _texts(made)[-1] == ("pinned", False, f"Not pinned: Your permanent rule “{SPEAKERS}” decides that for "
                                    "new conversations. Make a new rule to change it.")
        assert _pins(made) == [SPEAKERS]

    _run(market, scenario)


def test_at_startup_pins_are_rebuilt_from_long_term_memory(tmp_path: Path) -> None:
    market = Market(tmp_path)
    pins_file = market.paths.run_dir / PINS_FILE

    async def scenario(post, session, base) -> None:
        sid, rule = await _note(post)
        await _permanent(post, sid, rule)
        sid2, oak = await _note(post, "never hire Pine again, from now on")
        # This conversation started from the pinned rule, so its note keeps Oak out too.
        assert oak["content"] == "Never hire Oak or Pine for workshop captions."
        await _permanent(post, sid2, oak)
        assert len(json.loads(pins_file.read_text())["pins"]) == 2
        # Lost pins: a restarted web process rebuilds the rule pin from F1. The note pin is gone
        # with the file; making it permanent again pins it (its distillation is already done).
        pins_file.unlink()
        post2, _session2, _base2, close = await _session(market)
        try:
            start = await post2("chat/pins", {})
            assert start["chat"]["greeting"] == "I remember: speaker names, max 4 credits."
            rebuilt = json.loads(pins_file.read_text())["pins"]
            assert [(p["content"], p["source"]) for p in rebuilt] == [
                ("Workshop captions must include speaker names, within 4 credits.", None)
            ]
            # Rebuilt from F1 v1, the pin still shows the words Cognee kept beside that version.
            assert rebuilt[0]["said"]["words"] == "From now on always speaker names, up to 4 credits, never Oak"
            assert start["chat"]["pins"]["pins"][0]["said"] == rebuilt[0]["said"]
            again = await _permanent(post2, sid2, oak)
            assert _texts(again)[-1] == ("pinned", True, f"Pinned: new conversations start with “{oak['content']}”.")
        finally:
            await close()

        # A rule pin that disagrees with long-term memory (edited to 2 credits) is replaced at
        # startup, and a note pin whose source note turned harmful elsewhere is dropped.
        data = json.loads(pins_file.read_text())
        edited = "Workshop captions must include speaker names, within 2 credits."
        for pin in data["pins"]:
            if pin["rule"] is not None:
                pin.update(id=pin_id("captions", edited), content=edited, rule={"mode": "speakers", "cap": 2})
        pins_file.write_text(json.dumps(data))
        await market.store.rate_note(sid2, oak["id"], "harmful")
        post3, _s3, _b3, close3 = await _session(market)
        try:
            start = await post3("chat/pins", {})
            assert start["chat"]["greeting"] == "I remember: speaker names, max 4 credits."
            history = [(h["content"], h["reason"]) for h in start["chat"]["pins"]["history"]]
            assert history[:2] == [
                (oak["content"], "not_in_long_term_memory"),
                (edited, "replaced"),
            ]
        finally:
            await close3()

    _run(market, scenario)


def test_an_unsafe_pin_file_is_never_applied(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, rule = await _note(post)
        await _permanent(post, sid, rule)
        os.chmod(market.paths.run_dir / PINS_FILE, 0o644)
        post2, _s, _b, close = await _session(market)
        try:
            start = await post2("chat/pins", {})
            assert start["chat"]["greeting"] is None and start["chat"]["pins"]["verified"] is False
            assert start["chat"]["notice"] == ("The pinned notes file must be readable by its owner only, so new "
                                               "conversations start without pinned notes.")
            chat = await post2("chat", {"message": "I need captions for my workshop"})
            assert chat["chat"]["pinned"] is False and chat["chat"]["filters"]["style"] == "not_mentioned"
            assert chat["chat"]["confirmations"][0] == {
                "layer": "pinned", "ok": False,
                "text": "The pinned notes file must be readable by its owner only, so this conversation starts "
                        "without pinned notes.",
            }
        finally:
            await close()

    _run(market, scenario)


def test_an_operator_rule_and_the_pins_never_disagree(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, rule = await _note(post)
        await _permanent(post, sid, rule)
        await post("feedback", {"mode": "speakers", "cap": 3})  # an operator's rule (/api/feedback), F1 v2
        start = await post("chat/pins", {})
        assert start["chat"]["greeting"] == "I remember: speaker names, max 3 credits."
        assert start["chat"]["pins"]["history"][0]["content"] == SPEAKERS
        # No words were said for the operator's version, so its pin shows none (none are made up).
        assert start["chat"]["pins"]["pins"][0]["said"] is None
        ranked = await post("ask", {"query": "captions"})
        assert [(r["version"], r["note"], r["reason"] is None) for r in ranked["decision"]["rules"][1:]] == [
            (1, rule["id"], False), (2, None, True),
        ]

    _run(market, scenario)


def test_pin_endpoints_keep_the_origin_and_csrf_checks(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        for path in ("chat/pins", "chat/unpin"):
            for headers, code in [
                ({"Origin": "https://evil.example", CSRF_HEADER: CSRF_VALUE}, "forbidden_origin"),
                ({"Origin": ORIGIN, CSRF_HEADER: "0"}, "missing_csrf_header"),
            ]:
                async with aiohttp.ClientSession(trust_env=False) as other:
                    async with other.post(f"{base}/api/{path}", json={}, headers=headers) as response:
                        assert response.status == 403
                        assert (await response.json())["reason_code"] == code

    _run(market, scenario)
