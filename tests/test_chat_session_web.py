"""Chat conversations in Cognee session memory, end to end through the web app.

Real web app, ranking, memory adapter and Cognee session helpers; fake directory, Cognee graph
and session cache. Checks: signed conversation ids, recalled and reapplied filters, notes,
ratings, permanent rules through improve() and the caption correction path, and the
confirmations Harbor posts in the thread (only after the write was read back).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import aiohttp

from market.chat_session import CHAT_DATASET, ChatSessionIds, permanent_session_id
from market.web import InProcessBuyerBackend, create_web_app
from tests.test_chat_web import HEADERS, ORIGIN, SAVED, Market, _run, _session
from tests.test_web_t7_fixes import _serve

FIRST = "I need captions with speaker names for my workshop, max 5 credits"
F1_TEXT = f"F1 v1 Harbor requires speakers WebVTT within 4 credits for B1, saved {SAVED}."


def _texts(data: dict[str, Any]) -> list[tuple[str, bool, str]]:
    return [(c["layer"], c["ok"], c["text"]) for c in data["chat"]["confirmations"]]


def _from_note(record: str, note_id: str) -> str:
    """A correction taught in the chat names the note it came from."""
    return f"{record[:-1]}, from note {note_id}."


def test_a_conversation_gets_a_signed_id_and_refinements_build_on_it(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        first = await post("chat", {"message": FIRST})
        sid = first["chat"]["session_id"]
        ChatSessionIds.for_run(market.paths.run_dir).validate(sid)
        assert _texts(first) == [("session", True, "Saved to this conversation’s session memory: speaker names, max 5 credits.")]
        assert first["chat"]["recalled"] is None and first["timeline"][0]["step"] == "Read your message"

        cheaper = await post("chat", {"message": "under 4 credits please, and not Oak", "session_id": sid})
        chat = cheaper["chat"]
        assert chat["session_id"] == sid and chat["recalled"]["cap"] == 5
        assert chat["query"] == "captions with speaker names" and chat["budget"] == 3 and chat["exclude"] == ["oak"]
        assert chat["reply"].startswith("Refining this conversation’s search.")
        assert _texts(cheaper) == [
            ("session", True, "Saved to this conversation’s session memory: speaker names, max 3 credits, not Oak."),
        ]
        steps = [step["step"] for step in cheaper["timeline"][:2]]
        assert steps == ["Recalled this conversation", "Read your message"]
        assert cheaper["timeline"][0]["detail"] == "Cognee session memory held: speaker names, max 5 credits."
        o1 = next(o for o in cheaper["decision"]["offers"] if o["record_id"] == "O1")
        assert (o1["eligible"], o1["status_label"]) == (False, "Excluded by you")
        assert cheaper["job"]["excluded_sellers"] == ["oak"]

        # The same filters again: nothing new to store, so nothing is claimed.
        same = await post("chat", {"message": "under 4 credits please, and not Oak", "session_id": sid})
        assert same["chat"]["confirmations"] == [] and len(market.session_cognee.turns[sid]) == 2

        # Every turn is stored in the chat dataset's session, never as long-term memory.
        assert {c["dataset_name"] for c in market.session_cognee.remember_calls} == {CHAT_DATASET}
        assert {c["session_id"] for c in market.session_cognee.remember_calls} == {sid}
        assert all(c["self_improvement"] is False for c in market.session_cognee.remember_calls)
        assert market.session_cognee.improve_calls == [] and market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_forged_or_foreign_conversation_ids_are_refused(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        reads = len(market.session_cognee.remember_calls)
        forged = sid[:-1] + ("0" if sid[-1] != "0" else "1")
        other_run = ChatSessionIds(tmp_path / "other.key").issue()
        for bad in [forged, other_run, sid + "-permanent-0123456789abcdef", "chat-x", 7]:
            refused = await post("chat", {"message": "not Oak", "session_id": bad}, 400)
            assert refused["reason_code"] in ("invalid_session", "bad_request")
            await post("chat/resume", {"session_id": bad}, 400)
            await post("chat/note", {"session_id": bad, "entry_id": "e", "action": "helpful"}, 400)
        await post("chat/resume", {"session_id": sid, "extra": 1}, 400)
        for bad in [{"session_id": sid, "entry_id": "e", "action": "delete"},
                    {"session_id": sid, "entry_id": "../e", "action": "helpful"},
                    {"session_id": sid, "entry_id": "e"}]:
            await post("chat/note", bad, 400)
        assert len(market.session_cognee.remember_calls) == reads

    _run(market, scenario)


def test_new_endpoints_keep_the_origin_and_csrf_checks(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        for path in ("chat/resume", "chat/note"):
            async with aiohttp.ClientSession(trust_env=False) as other:
                async with other.post(f"{base}/api/{path}", json={}, headers={"Origin": "https://evil.example", "X-Caption-Desk": "1"}) as r:
                    assert r.status == 403 and (await r.json())["reason_code"] == "forbidden_origin"
                async with other.post(f"{base}/api/{path}", json={}, headers={"Origin": ORIGIN}) as r:
                    assert r.status == 403 and (await r.json())["reason_code"] == "missing_csrf_header"
                    assert "default-src 'self'" in r.headers["Content-Security-Policy"]

    _run(market, scenario)


def test_after_a_restart_or_refresh_the_filters_are_recalled_and_reapplied(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        await post("chat", {"message": "max 4 credits and skip Oak", "session_id": sid})
        restarted = await post("restart-buyer", {})
        assert restarted["new_pid"] != restarted["old_pid"]
        resumed = await post("chat/resume", {"session_id": sid})
        chat = resumed["chat"]
        assert chat["reply"] == (
            "Recalled from this conversation’s session memory. "
            "You asked for workshop captions with speaker names for at most 4 credits, not from Oak."
        )
        assert chat["filters"]["cap"] == 4 and chat["exclude"] == ["oak"] and chat["session"]["turns"] == 2
        assert resumed["decision"]["budget"]["applied"] == 4 and resumed["decision"]["selected"]["record_id"] == "P1"
        assert next(o for o in resumed["decision"]["offers"] if o["record_id"] == "O1")["status_label"] == "Excluded by you"
        empty = (await post("chat/resume", {"session_id": ChatSessionIds.for_run(market.paths.run_dir).issue()}))
        assert empty["status"] == "resumed" and empty["chat"]["filters"] is None and empty["chat"]["reply"] is None
        assert market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_a_new_web_process_accepts_the_conversation_it_issued_before(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def main() -> None:
        await market.service.load(*market.seeds)
        post, session, base, close = await _session(market)
        try:
            sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        finally:
            await close()
        # Same run directory, new web app: the signing key persisted with the run.
        app = create_web_app(market.paths, InProcessBuyerBackend(market.service, initial_pid=99),
                             env={"MARKET_ORIGIN": ORIGIN})
        runner, port = await _serve(app)
        try:
            async with aiohttp.ClientSession(trust_env=False, headers=HEADERS) as other:
                async with other.post(f"http://127.0.0.1:{port}/api/chat/resume", json={"session_id": sid}) as r:
                    assert r.status == 200 and (await r.json())["chat"]["filters"]["cap"] == 5
        finally:
            await runner.cleanup()

    asyncio.run(main())


def test_a_lasting_statement_becomes_a_note_with_a_confirmation(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        lasting = await post("chat", {"message": "From now on always speaker names, up to 4 credits, never Oak",
                                      "session_id": sid})
        content = "Workshop captions must include speaker names, within 4 credits, never from Oak."
        assert _texts(lasting) == [
            ("session", True, "Saved to this conversation’s session memory: speaker names, max 4 credits, not Oak."),
            ("note", True, f"New note: {content} (confidence 1.00)."),
        ]
        (note,) = lasting["chat"]["session"]["notes"]
        assert (note["kind"], note["content"], note["usable"], note["permanent"]) == ("rule", content, True, None)
        (row,) = market.session_cache.notes(sid)
        assert row["section"] == "rules" and row["source_qa_ids"]
        # Said again in other words that change nothing: Cognee merges the note, Harbor says so.
        again = await post("chat", {"message": "remember that", "session_id": sid})
        assert again["chat"]["confirmations"][-1] == {
            "layer": "note", "ok": True, "text": f"Note already kept: {content} (confidence 1.00)."
        }
        # A one-off applies to this search only and is never stored: no turn, no note, no rule.
        turns = len(market.session_cognee.turns[sid])
        writes = len(market.sdk.remember_calls)
        once = await post("chat", {"message": "just this time, max 3 credits", "session_id": sid})
        assert once["chat"]["once"] is True and once["chat"]["budget"] == 3 and once["job"]["applied_cap"] == 3
        assert once["chat"]["confirmations"] == [] and once["chat"]["note"] is None
        assert once["chat"]["reply"].endswith(
            "Just for this order: Harbor won’t keep it in this conversation’s memory, a note or a rule."
        )
        assert once["chat"]["spoken"].endswith("That's just for this order, so I won't keep it.")
        assert len(market.session_cognee.turns[sid]) == turns and len(market.sdk.remember_calls) == writes
        assert len(market.session_cache.notes(sid)) == 1 and market.session_cognee.improve_calls == []
        # The next message builds on the conversation's lasting filters, not on the one-off.
        after = await post("chat", {"message": "not Pine", "session_id": sid})
        assert after["chat"]["recalled"]["cap"] == 4 and after["chat"]["budget"] == 4
        assert after["chat"]["exclude"] == ["oak", "pine"]
        resumed = await post("chat/resume", {"session_id": sid})
        assert resumed["chat"]["budget"] == 4

    _run(market, scenario)


def test_failed_writes_are_said_plainly_and_the_search_still_shows(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        market.session_cache.drop_creates = True
        no_note = await post("chat", {"message": "always speaker names, max 4 credits", "session_id": sid})
        assert _texts(no_note)[1] == ("note", False, "Harbor couldn’t add the note: Cognee did not store the note.")
        assert _texts(no_note)[0][1] is True and no_note["decision"]["selected"]["record_id"] == "P1"

        market.session_cognee.fail_remember = True
        failed = await post("chat", {"message": "always speaker names, max 3 credits", "session_id": sid})
        assert _texts(failed) == [
            ("session", False, "Harbor couldn’t save this to the conversation’s session memory: Cognee did not "
             "store this turn in session memory. The results below still apply, but a refresh won’t recall these filters."),
            ("note", False, "Harbor didn’t add the note, because the session memory write failed."),
        ]
        assert failed["decision"]["budget"]["applied"] == 3 and "session" not in failed["chat"]

        market.session_cache.fail_reads = True
        market.session_cognee.fail_remember = False
        unread = await post("chat", {"message": "captions with speaker names", "session_id": sid})
        assert unread["chat"]["confirmations"][0] == {
            "layer": "session", "ok": False,
            "text": "Harbor couldn’t recall this conversation from session memory (Session memory is unavailable), "
                    "so it read this message on its own.",
        }
        assert unread["chat"]["recalled"] is None

    _run(market, scenario)


def test_disconnected_memory_still_stops_the_chat(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        await post("cognee-access", {"connected": False})
        for path, body in [("chat", {"message": "max 4", "session_id": sid}), ("chat/resume", {"session_id": sid})]:
            assert (await post(path, body, 503))["reason_code"] == "memory_disconnected"

    _run(market, scenario)


async def _note(post, message: str = "From now on always speaker names, up to 4 credits, never Oak") -> tuple[str, dict]:
    sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
    data = await post("chat", {"message": message, "session_id": sid})
    return sid, data["chat"]["session"]["notes"][0]


def test_ratings_are_confirmed_in_the_thread(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post)
        helpful = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "helpful"})
        assert _texts(helpful) == [("note", True, f"Rated helpful: {note['content']} (helpful 1, harmful 0).")]
        harmful = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "harmful"})
        assert _texts(harmful)[0][2].endswith("(helpful 1, harmful 1). Harbor won’t use it or make it permanent.")
        assert harmful["chat"]["session"]["notes"][0]["usable"] is False
        refused = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"}, 409)
        assert refused["reason_code"] == "note_not_usable"
        assert _texts(refused) == [("long_term", False, "Harbor couldn’t make the note permanent: This note was rated "
                                    "harmful or is below 75% confidence, so Harbor won’t make it permanent.")]
        missing = await post("chat/note", {"session_id": sid, "entry_id": "nope", "action": "helpful"}, 404)
        assert _texts(missing) == [("note", False, "Harbor couldn’t rate the note: Harbor can’t find that note in this conversation.")]
        assert market.session_cognee.improve_calls == [] and market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_make_permanent_writes_the_caption_rule_and_distills_only_that_note(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post)
        writes = len(market.sdk.remember_calls)
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        words = "From now on always speaker names, up to 4 credits, never Oak"
        assert _texts(made) == [
            ("long_term", True, "Made permanent: speaker names required within 4 credits, saved to Harbor’s "
             f"long-term memory as a caption rule (v1). Your words are kept with it: “{words}”."),
            ("long_term", True, f"Made permanent: “{note['content']}” Cognee saved and distilled it into Harbor’s "
             "long-term memory."),
            ("pinned", True, f"Pinned: new conversations start with “{note['content']}”."),
        ]
        # 1. The caption correction path (F1) the deterministic ranking reads, naming its note.
        assert [c["data"] for c in market.sdk.remember_calls[writes:]] == [_from_note(F1_TEXT, note["id"])]
        searched = await post("ask", {"query": "captions with speaker names"})
        assert searched["decision"]["effective_rule"] == {"mode": "speakers", "cap": 4}
        # The buyer's own words are kept beside that version and come back with every recall.
        (version,) = [r for r in searched["decision"]["rules"] if r["kind"] == "feedback"]
        reason = version["reason"]
        assert (version["note"], reason["note"], reason["words"]) == (note["id"], note["id"], words)
        said_turn = next(t for t in market.session_cognee.turns[sid] if t.question == words)
        assert reason["said_at"] == said_turn.time and reason["said_at"]
        pins = (await post("chat/pins", {}))["chat"]["pins"]["pins"]
        assert pins[0]["said"] == {"words": words, "at": reason["said_at"]}
        # 2. improve() on the chat dataset, over the note's own session only.
        pid = permanent_session_id(sid, note["id"])
        assert market.session_cognee.improve_calls == [{"dataset": CHAT_DATASET, "session_ids": [pid], "kwargs": {}}]
        assert [n["helpful_count"] for n in market.session_cache.notes(pid)] == [1]
        # 3. The conversation remembers that the note is permanent, and keeps its filters.
        assert made["chat"]["session"]["notes"][0]["permanent"] == {"rule": True, "distilled": True}
        assert made["chat"]["session"]["filters"]["cap"] == 4
        resumed = await post("chat/resume", {"session_id": sid})
        assert resumed["chat"]["session"]["notes"][0]["permanent"] == {"rule": True, "distilled": True}
        # A second click finds it already permanent: no new write and no second improve().
        writes = len(market.sdk.remember_calls)
        again = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        assert _texts(again) == [
            ("long_term", True, "Already permanent: speaker names required within 4 credits, in Harbor’s long-term memory."),
            ("long_term", True, f"Already permanent: “{note['content']}” is in Harbor’s long-term memory."),
            ("pinned", True, f"Already pinned: “{note['content']}”."),
        ]
        assert len(market.session_cognee.improve_calls) == 1 and len(market.sdk.remember_calls) == writes
        assert again["chat"]["session"]["notes"][0]["permanent"] == {"rule": True, "distilled": True}
        assert market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_a_permanent_rule_never_loosens_the_brief_and_the_latest_replaces_the_earlier(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post, "From now on speaker names are required, max 9 credits")
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        assert _texts(made)[0][2] == ("Made permanent: speaker names required within 5 credits (your brief allows at "
                                      "most 5 credits), saved to Harbor’s long-term memory as a caption rule (v1). "
                                      "Your words are kept with it: “From now on speaker names are required, max 9 "
                                      "credits”.")
        assert made["chat"]["permanent"]["rule"]["cap"] == 5
        # A later, different rule is the next version: it replaces the earlier one, history kept.
        sid2, other = await _note(post, "From now on speaker names must be included, within 3 credits")
        writes = len(market.sdk.remember_calls)
        newer = await post("chat/note", {"session_id": sid2, "entry_id": other["id"], "action": "permanent"})
        assert newer["status"] == "ok"
        assert _texts(newer)[:2] == [
            ("long_term", True, "Made permanent: speaker names required within 3 credits, saved to Harbor’s "
             "long-term memory as a caption rule (v2). Your words are kept with it: “From now on speaker names "
             "must be included, within 3 credits”."),
            ("long_term", True, "Replaced your earlier rule: speaker names within 5 credits (v1). Harbor follows "
             "the latest version; the history stays in Cognee."),
        ]
        assert [c["data"] for c in market.sdk.remember_calls[writes:]] == [_from_note(
            f"F1 v2 Harbor requires speakers WebVTT within 3 credits for B1, replacing v1, saved {SAVED}.", other["id"]
        )]
        ranked = await post("ask", {"query": "captions with speaker names"})
        assert ranked["decision"]["effective_rule"] == {"mode": "speakers", "cap": 3}
        versions = [r for r in ranked["decision"]["rules"] if r["kind"] == "feedback"]
        assert [r["version"] for r in versions] == [1, 2]
        # Each version keeps the words of its own note.
        assert [r["reason"]["words"] for r in versions] == [
            "From now on speaker names are required, max 9 credits",
            "From now on speaker names must be included, within 3 credits",
        ]

    _run(market, scenario)


def test_other_notes_become_long_term_memory_through_improve_alone(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post, "never hire Oak again, from now on")
        assert note["content"] == "Never hire Oak for workshop captions."
        writes = len(market.sdk.remember_calls)
        market.session_cognee.improve_stages = [("persist_session_qa", "completed"), ("distill_sessions", "skipped")]
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        assert _texts(made) == [
            ("long_term", True, f"Made permanent: “{note['content']}” Cognee saved it into Harbor’s long-term memory."),
            ("pinned", True, f"Pinned: new conversations start with “{note['content']}”."),
        ]
        assert len(market.sdk.remember_calls) == writes and made["chat"]["permanent"]["rule"] is None

    _run(market, scenario)


def test_a_failed_improve_is_said_plainly(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid, note = await _note(post, "never hire Oak again, from now on")
        market.session_cognee.improve_error = RuntimeError("LLM down")
        failed = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"}, 503)
        assert failed["status"] == "error"
        assert _texts(failed) == [("long_term", False, "Cognee couldn’t save the note to long-term memory: "
                                   "Session memory is unavailable."), ("pinned", False, "Not pinned, because the note didn’t reach long-term memory.")]
        assert failed["chat"]["session"]["notes"][0]["permanent"] is None
        market.session_cognee.improve_error = None
        market.session_cognee.improve_stages = [("persist_session_qa", "errored")]
        errored = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"}, 503)
        assert _texts(errored) == [
            ("long_term", False, "Cognee couldn’t save the note to long-term memory (improve errored)."), ("pinned", False, "Not pinned, because the note didn’t reach long-term memory."),
        ]
        assert failed["chat"]["pins"]["pins"] == errored["chat"]["pins"]["pins"] == []

    _run(market, scenario)


def test_buy_and_search_honour_excluded_sellers_and_validate_them(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        query = "captions with speaker names"
        refused = await post("buy", {"query": query, "offer_id": "P1", "exclude": ["pine"]}, 409)
        assert refused["status"] == "refused" and market.client.execute_order.await_count == 0
        bought = await post("buy", {"query": query, "offer_id": "O1", "exclude": ["pine"]})
        assert bought["order"]["offer_id"] == "O1"
        searched = await post("ask", {"query": query, "exclude": []})
        assert searched["decision"]["selected"]["record_id"] == "P1"
        for bad in [["acme"], "pine", ["pine", "pine"], [1], None]:
            await post("ask", {"query": query, "exclude": bad}, 400)
            await post("buy", {"query": query, "offer_id": "P1", "exclude": bad}, 400)
        assert market.client.execute_order.await_count == 1

    _run(market, scenario)


def test_the_chat_model_never_writes_long_term_memory(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        writes = len(market.sdk.remember_calls)
        sid = (await post("chat", {"message": FIRST}))["chat"]["session_id"]
        for message in ["always speaker names, max 4 credits", "never Oak from now on", "remember that",
                        "make it a rule: basic captions", "just this once, max 3 credits"]:
            await post("chat", {"message": message, "session_id": sid})
        assert len(market.sdk.remember_calls) == writes
        assert market.session_cognee.improve_calls == []
        assert json.dumps(market.session_cognee.remember_calls, default=str).count("harbor_rules") == 0

    _run(market, scenario)


CONTRACT_FIRST = "Quick risk scan of our NDA, up to 6 credits"
DEAL_BREAKER = "uncapped liability is a deal-breaker, always get a full review"


def test_contract_preferences_are_taught_in_the_conversation_like_captions(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        first = await post("chat", {"message": CONTRACT_FIRST})
        sid = first["chat"]["session_id"]
        assert first["decision"]["selected"]["record_id"] == "C1"  # brief B2 accepts a quick scan
        taught = await post("chat", {"message": DEAL_BREAKER, "session_id": sid})
        chat = taught["chat"]
        content = "Contract reviews must be a full clause review."
        assert chat["filters"]["depth"] == "full_review" and chat["budget"] == 6
        assert _texts(taught) == [
            ("session", True, "Saved to this conversation’s session memory: full clause review, max 6 credits."),
            ("note", True, f"New note: {content} (confidence 1.00)."),
        ]
        (note,) = chat["session"]["notes"]
        assert (note["kind"], note["content"]) == ("rule", content)
        assert taught["decision"]["selected"]["record_id"] == "W1"
        assert [c["data"] for c in market.sdk.remember_calls if "F2" in str(c.get("data"))] == []  # nothing long-term yet

        # Make this a permanent rule: F2 through the existing contract correction path.
        writes = len(market.sdk.remember_calls)
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        assert _texts(made)[0] == (
            "long_term", True,
            "Made permanent: a full clause review required within 6 credits, saved to Harbor’s long-term memory "
            f"as a contract rule (v1). Your words are kept with it: “{DEAL_BREAKER}”.",
        )
        assert made["chat"]["permanent"]["rule"]["product"] == "contract_review"
        assert [c["data"] for c in market.sdk.remember_calls[writes:]] == [_from_note(
            f"F2 v1 Harbor requires a full contract review within 6 credits for B2, saved {SAVED}.", note["id"]
        )]
        assert made["chat"]["spoken"].startswith("Saved to LightHouse's long-term memory.")
        # The deterministic ranking reads it: a quick scan no longer qualifies, in any conversation.
        ranked = await post("ask", {"query": "contract review"})
        assert ranked["decision"]["effective_rule"] == {"mode": "full", "cap": 6}
        (version,) = [r for r in ranked["decision"]["rules"] if r["kind"] == "feedback"]
        assert (version["note"], version["reason"]["words"]) == (note["id"], DEAL_BREAKER)
        scan = next(o for o in ranked["decision"]["offers"] if o["record_id"] == "C1")
        assert (scan["eligible"], scan["status_label"]) == (False, "Quick scan only")
        # Captions are unaffected.
        captions = await post("ask", {"query": "captions"})
        assert captions["decision"]["effective_rule"] == {"mode": "basic", "cap": 5}
        assert market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_a_contract_rule_never_loosens_brief_b2(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": CONTRACT_FIRST}))["chat"]["session_id"]
        data = await post("chat", {"message": "From now on contract reviews must be a full clause review, max 9 credits",
                                   "session_id": sid})
        note = data["chat"]["session"]["notes"][0]
        assert note["content"] == "Contract reviews must be a full clause review, within 9 credits."
        made = await post("chat/note", {"session_id": sid, "entry_id": note["id"], "action": "permanent"})
        assert _texts(made)[0][2] == (
            "Made permanent: a full clause review required within 6 credits (your contract brief allows at most "
            "6 credits), saved to Harbor’s long-term memory as a contract rule (v1). Your words are kept with it: "
            "“From now on contract reviews must be a full clause review, max 9 credits”."
        )
        assert made["chat"]["permanent"]["rule"]["cap"] == 6

    _run(market, scenario)


def test_a_one_off_contract_request_is_never_noted_or_stored(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        sid = (await post("chat", {"message": CONTRACT_FIRST}))["chat"]["session_id"]
        turns = len(market.session_cognee.turns[sid])
        once = await post("chat", {"message": "just this time, a full review", "session_id": sid})
        assert once["chat"]["once"] is True and once["chat"]["note"] is None
        assert once["decision"]["selected"]["record_id"] == "W1"  # it applies to this search
        assert len(market.session_cognee.turns[sid]) == turns and market.session_cache.notes(sid) == []
        resumed = await post("chat/resume", {"session_id": sid})
        assert resumed["chat"]["filters"]["depth"] == "quick_scan"  # the conversation kept its own filters

    _run(market, scenario)
