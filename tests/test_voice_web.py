"""Buying by voice, end to end through the web app, with every guard enforced by the server.

Real web app, ranking, memory adapter and Cognee session helpers; fake directory and sellers.
The page only relays transcripts: these tests post them directly, the way a hostile page could.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from market.buyer import EvidenceError, error_http_status
from market.voice import LEDGER_FILE, VoiceGuard
from market.web import CSRF_HEADER, CSRF_VALUE, InProcessBuyerBackend, create_web_app
from tests.test_chat_web import HEADERS, ORIGIN, Market
from tests.test_contract_market import CONTRACTS_FILE, _rows_from_registry
from tests.test_voice import Clock
from tests.test_web_t7_fixes import _serve

FIRST = "I need captions with speaker names for my workshop, max 5 credits"
PHRASE = "buy Pine, speaker names, four credits"


def _run(market: Market, scenario) -> Clock:
    clock = Clock()

    async def main() -> None:
        await market.service.load(*market.seeds)
        await market.service.load_contracts(CONTRACTS_FILE)
        guard = VoiceGuard.for_run(market.paths.run_dir, clock=clock)
        app = create_web_app(
            market.paths, InProcessBuyerBackend(market.service, initial_pid=77),
            env={"MARKET_ORIGIN": ORIGIN}, voice_guard=guard,
        )
        runner, port = await _serve(app)
        session = aiohttp.ClientSession(trust_env=False, headers=HEADERS)
        base = f"http://127.0.0.1:{port}"

        async def post(op: str, body: Any, expected: int = 200) -> dict[str, Any]:
            async with session.post(f"{base}/api/{op}", json=body) as response:
                payload = await response.json()
                assert response.status == expected, payload
                return payload

        try:
            await scenario(post, session, base, clock, guard)
        finally:
            await session.close()
            await runner.cleanup()

    asyncio.run(main())
    return clock


async def _conversation(post) -> tuple[str, dict[str, Any]]:
    first = await post("chat", {"message": FIRST})
    return first["chat"]["session_id"], first


def _ask(sid: str, offer_id: str = "P1", **extra: Any) -> dict[str, Any]:
    return {"session_id": sid, "query": "captions with speaker names", "offer_id": offer_id, "budget": 5, **extra}


async def _challenge(post, sid: str, **extra: Any) -> dict[str, Any]:
    data = await post("voice/challenge", _ask(sid, **extra))
    assert data["status"] == "challenge", data
    return data["voice"]


def _orders(market: Market) -> int:
    return market.client.execute_order.await_count


def test_the_chat_reply_is_spoken_and_ends_with_should_i_buy_it(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        _, first = await _conversation(post)
        assert first["chat"]["spoken"] == (
            "I found two sellers. Pine fits best at four credits. Should I buy it? "
            "I saved that to this conversation's memory."
        )
        question = await post("chat", {"message": "basic captions with speaker names for my workshop"})
        assert question["status"] == "clarify" and question["chat"]["spoken"] == question["chat"]["reply"]

    _run(market, scenario)


def test_happy_path_read_back_spoken_confirmation_and_receipt(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        assert voice["prompt"] == "To confirm, say: buy Pine, speaker names, four credits."
        assert voice["spoken"] == voice["prompt"]
        assert (voice["seller"], voice["tier"], voice["credits"], voice["expires_in_s"]) == ("Pine", "speaker names", 4, 10.0)
        assert (voice["spent"], voice["cap"]) == (0, 10) and _orders(market) == 0  # a read-back buys nothing

        clock.now += 6
        bought = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": "Buy Pine speaker names 4 credits"})
        assert bought["status"] == "bought" and bought["purchase_status"] == "selected"
        assert bought["voice"]["receipt"] == bought["voice"]["spoken"] == "Bought Pine, 4 credits."
        assert (bought["voice"]["spent"], bought["voice"]["cap"]) == (4, 10)
        assert bought["order"]["offer_id"] == "P1" and bought["order"]["credits"] == 4
        # The existing purchase ran: ranking, rules and the seller order, exactly once.
        assert _orders(market) == 1
        tier = market.client.execute_order.await_args.args[0]
        assert (tier["seller_id"], tier["record_id"], tier["credits"]) == ("pine", "P1", 4)
        assert json.loads((market.paths.run_dir / LEDGER_FILE).read_text()) == {sid: 4}

        # Reusing the same challenge buys nothing more.
        again = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert (again["status"], again["voice"]["code"]) == ("rejected", "used") and _orders(market) == 1

    _run(market, scenario)


def test_wrong_seller_wrong_price_wrong_tier_and_bare_yes_buy_nothing(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        for said, code in [
            ("buy Oak, speaker names, four credits", "wrong_seller"),
            ("buy Pine, speaker names, five credits", "wrong_price"),
            ("buy Pine, basic captions, four credits", "wrong_tier"),
            ("yes", "bare_yes"),
            ("yes, buy it", "bare_yes"),
            ("To confirm, say: buy Pine, speaker names, four credits.", "echo"),
        ]:
            voice = await _challenge(post, sid)
            refused = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": said})
            assert (refused["status"], refused["voice"]["code"]) == ("rejected", code), said
            assert refused["voice"]["spoken"].endswith("Say yes to hear the phrase again, or tap Buy.")
            # The attempt spent the challenge: the right phrase now is too late.
            reused = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
            assert reused["voice"]["code"] == "used"
        voice = await _challenge(post, sid)
        no = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": "no, cancel"})
        assert no["voice"] == {"code": "negated", "spoken": "Okay, nothing was bought."}
        assert _orders(market) == 0 and not (market.paths.run_dir / LEDGER_FILE).exists()

    _run(market, scenario)


def test_a_challenge_expires_after_ten_seconds_and_harbor_can_ask_again(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        clock.now += 10.5
        late = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert late["status"] == "expired"
        assert late["voice"] == {"code": "expired", "spoken": "That took longer than ten seconds, so nothing was bought."}
        assert (await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE}))["voice"]["code"] == "used"
        assert _orders(market) == 0
        # Asking again issues a fresh challenge, which works within its own ten seconds.
        fresh = await _challenge(post, sid)
        assert fresh["challenge_id"] != voice["challenge_id"]
        clock.now += 9.9
        ok = await post("voice/confirm", {"session_id": sid, "challenge_id": fresh["challenge_id"], "transcript": PHRASE})
        assert ok["status"] == "bought" and _orders(market) == 1

    _run(market, scenario)


def test_a_challenge_works_only_in_its_own_conversation_and_only_the_latest_counts(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        other, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        foreign = await post("voice/confirm", {"session_id": other, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert foreign["voice"]["code"] == "unknown"
        newer = await _challenge(post, sid)
        stale = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert stale["voice"]["code"] == "unknown" and _orders(market) == 0
        ok = await post("voice/confirm", {"session_id": sid, "challenge_id": newer["challenge_id"], "transcript": PHRASE})
        assert ok["status"] == "bought" and _orders(market) == 1

    _run(market, scenario)


def test_the_voice_cap_of_ten_credits_per_conversation_requires_a_tap_above_it(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        for spent in (4, 8):
            voice = await _challenge(post, sid)
            bought = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
            assert bought["voice"]["spent"] == spent
        # 8 + 4 > 10: no read-back, Harbor asks for a tap instead.
        over = await post("voice/challenge", _ask(sid))
        assert over["status"] == "tap" and over["voice"]["code"] == "voice_cap"
        assert over["voice"]["spoken"] == (
            "Buying by voice is limited to ten credits per conversation, and you've used 8. "
            "Tap Buy to confirm Pine for four credits."
        )
        assert _orders(market) == 2
        # The tap path is unchanged and not counted against the voice cap.
        tapped = await post("buy", {"query": "captions with speaker names", "offer_id": "P1", "budget": 5})
        assert tapped["order"]["offer_id"] == "P1" and _orders(market) == 3
        # Another conversation has its own cap.
        fresh, _ = await _conversation(post)
        assert (await _challenge(post, fresh))["spent"] == 0

    _run(market, scenario)


def test_the_cap_is_checked_again_when_the_confirmation_arrives(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        assert await guard.ledger.reserve(sid, 7, 10)  # spent elsewhere meanwhile
        over = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert (over["status"], over["voice"]["code"], over["voice"]["spent"]) == ("tap", "voice_cap", 7)
        assert _orders(market) == 0 and await guard.ledger.spent(sid) == 7

    _run(market, scenario)


def test_a_price_change_after_the_read_back_buys_nothing_and_spends_nothing(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        rows = market.client.discover.return_value
        market.client.discover.return_value = [{**r, "credits": 5} if r["record_id"] == "P1" else r for r in rows]
        # The existing check against the seller bulletin in Cognee catches it first.
        changed = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE}, 503)
        assert changed["reason_code"] == "conflicting_evidence"
        assert _orders(market) == 0 and await guard.ledger.spent(sid) == 0

    _run(market, scenario)


def test_a_purchase_bound_to_a_seller_tier_and_price_buys_nothing_else(tmp_path: Path) -> None:
    market = Market(tmp_path)
    query = "captions with speaker names"

    async def scenario() -> None:
        await market.service.load(*market.seeds)
        await market.service.load_contracts(CONTRACTS_FILE)
        for expect in [
            {"seller_id": "pine", "mode": "speakers", "credits": 3},
            {"seller_id": "oak", "mode": "speakers", "credits": 4},
            {"seller_id": "pine", "mode": "basic", "credits": 4},
        ]:
            with pytest.raises(EvidenceError) as exc:
                await market.service.purchase(query, "P1", budget=5, expect=expect)
            assert exc.value.code == "offer_changed" and error_http_status("offer_changed") == 409
        for bad in [{"seller_id": "pine"}, {"seller_id": "pine", "mode": "speakers", "credits": True}, ["pine"]]:
            with pytest.raises(EvidenceError) as exc:
                await market.service.purchase(query, "P1", expect=bad)
            assert exc.value.code == "bad_request"
        assert _orders(market) == 0
        done = await market.service.purchase(query, "P1", budget=5, expect={"seller_id": "pine", "mode": "speakers", "credits": 4})
        assert done["order"]["offer_id"] == "P1" and _orders(market) == 1

    asyncio.run(scenario())


def test_the_existing_purchase_checks_still_refuse_and_release_the_reservation(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        # The tier went offline after the read-back: the purchase re-ranks and refuses.
        market.client.discover.return_value = [r for r in market.client.discover.return_value if r["record_id"] != "P1"]
        refused = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE}, 409)
        assert refused["status"] == "refused" and refused["purchase_status"] == "refused"
        assert refused["voice"]["spoken"] == "LightHouse didn't buy it: the offer no longer meets your rules. Nothing was spent."
        assert refused["decision"]["selected"] is None
        assert _orders(market) == 0 and await guard.ledger.spent(sid) == 0

        # A failure inside the purchase also gives the reservation back.
        market.client.discover.return_value = _rows_from_registry()
        voice = await _challenge(post, sid)
        await post("cognee-access", {"connected": False})
        failed = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE}, 503)
        assert failed["reason_code"] == "memory_disconnected"
        assert _orders(market) == 0 and await guard.ledger.spent(sid) == 0

    _run(market, scenario)


def test_offers_that_do_not_fit_are_never_read_back(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        for offer_id, extra in [("O1", {"budget": 4}), ("P1", {"budget": 3}), ("P1", {"exclude": ["pine"]}), ("Z9", {})]:
            data = await post("voice/challenge", _ask(sid, offer_id, **extra))
            assert data["status"] == "unavailable", (offer_id, extra)
            assert "challenge_id" not in data["voice"]

    _run(market, scenario)


def test_voice_endpoints_validate_everything_the_page_sends(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        cid = voice["challenge_id"]
        for bad in [
            {"query": "captions with speaker names", "offer_id": "P1"},
            _ask("chat-forged"),
            _ask(sid, "P-1"),
            _ask(sid, budget=0),
            _ask(sid, extra=1),
            {**_ask(sid), "query": ""},
        ]:
            assert (await post("voice/challenge", bad, 400))["reason_code"] in ("bad_request", "invalid_session", "invalid_budget")
        for bad in [
            {"session_id": sid, "challenge_id": cid},
            {"session_id": sid, "challenge_id": cid, "transcript": PHRASE, "extra": 1},
            {"session_id": sid, "challenge_id": "../x", "transcript": PHRASE},
            {"session_id": sid, "challenge_id": cid, "transcript": 4},
            {"session_id": sid, "challenge_id": cid, "transcript": "x" * 301},
            {"session_id": "chat-forged", "challenge_id": cid, "transcript": PHRASE},
        ]:
            await post("voice/confirm", bad, 400)
        # None of those attempts touched the challenge.
        ok = await post("voice/confirm", {"session_id": sid, "challenge_id": cid, "transcript": PHRASE})
        assert ok["status"] == "bought" and _orders(market) == 1

        body = json.dumps({"session_id": sid, "challenge_id": cid, "transcript": PHRASE})
        for path in ("voice/challenge", "voice/confirm"):
            for headers, code in [
                ({"Origin": "https://evil.example", CSRF_HEADER: CSRF_VALUE}, "forbidden_origin"),
                ({"Origin": ORIGIN, CSRF_HEADER: "0"}, "missing_csrf_header"),
            ]:
                async with aiohttp.ClientSession(trust_env=False) as other:
                    async with other.post(f"{base}/api/{path}", data=body, headers={**headers, "Content-Type": "application/json"}) as r:
                        assert r.status == 403 and (await r.json())["reason_code"] == code
                        assert "default-src 'self'" in r.headers["Content-Security-Policy"]

    _run(market, scenario)


def test_the_page_ships_voice_as_a_same_origin_script(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        async with session.get(f"{base}/static/voice.js") as r:
            assert r.status == 200 and r.headers["Content-Type"].startswith("application/javascript")
            js = await r.text()
            assert "script-src 'self'" in r.headers["Content-Security-Policy"]
        assert "SpeechRecognition" in js and "synth.speak(" in js
        assert "fetch(" not in js and "innerHTML" not in js and "Storage" not in js
        async with session.get(f"{base}/") as r:
            html = await r.text()
        assert html.index('src="/static/voice.js"') < html.index('src="/static/app.js"')
        assert "in Chrome, speech is processed by Google." in html
        assert 'id="btn-voice"' in html and 'id="voice-state" role="status"' in html

    _run(market, scenario)


def test_a_tampered_voice_ledger_fails_closed_and_buys_nothing(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        ledger = market.paths.run_dir / LEDGER_FILE
        ledger.write_text(json.dumps({sid: 0}))
        ledger.chmod(0o644)  # readable by others: no longer trusted
        for op, body in [
            ("voice/challenge", _ask(sid)),
            ("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE}),
        ]:
            failed = await post(op, body, 500)
            assert failed["reason_code"] == "internal_error" and "Traceback" not in json.dumps(failed)
        assert _orders(market) == 0

    _run(market, scenario)


def test_the_ledger_records_what_the_order_really_cost(tmp_path: Path) -> None:
    market = Market(tmp_path)
    market.client.execute_order.side_effect = lambda tier, required_mode: {
        "order_elapsed_ms": 3.0, "seller_id": tier["seller_id"], "offer_id": tier["record_id"],
        "credits": tier["credits"] + 1, "mode": tier["mode"],
    }

    async def scenario(post, session, base, clock, guard) -> None:
        sid, _ = await _conversation(post)
        voice = await _challenge(post, sid)
        bought = await post("voice/confirm", {"session_id": sid, "challenge_id": voice["challenge_id"], "transcript": PHRASE})
        assert bought["voice"]["receipt"] == "Bought Pine, 5 credits." and bought["voice"]["spent"] == 5

    _run(market, scenario)


def test_grocery_voice_purchase_a9_to_a9f_ledger_untouched_and_i27(tmp_path: Path) -> None:
    from market.groceries import USUAL_LIST
    from market.memory import read_grocery_orders, record_grocery_delivery
    from tests.test_grocery_chat import GROCERIES_FILE

    market = Market(tmp_path)
    market.client.execute_order.side_effect = lambda tier, required_mode: {
        "order_elapsed_ms": 2.0,
        "seller_id": tier["seller_id"],
        "seller_name": tier["seller_name"],
        "offer_id": tier["record_id"],
        "mode": required_mode,
        "deliverable_kind": "grocery_basket",
        "basket": {
            "week": tier["quote"]["week"],
            "lines": tier["quote"]["lines"],
            "delivery": tier["quote"]["delivery"],
            "total": tier["quote"]["total"],
        },
        "receipt_text": "Week 2 delivery",
    }

    async def scenario(post, session, base, clock, guard) -> None:
        await market.service.load_groceries(GROCERIES_FILE)
        # Seed a credit spend first so voice_spend.json already exists on disk, then verify byte-identical (I8).
        ledger_path = market.paths.run_dir / LEDGER_FILE
        await guard.ledger.reserve("chat-" + "a" * 32 + "-" + "b" * 32, 4, 10)
        ledger_before = ledger_path.read_bytes()

        # Advance to week 2 and set organic rule (matching A7 / A9).
        record_grocery_delivery(market.paths, USUAL_LIST)
        await post("feedback", {"product": "groceries", "mode": "organic", "cap": 60})
        eight = list(USUAL_LIST) + ["avocados"]

        chat = await post("chat", {"message": "Same list, plus avocados. Under $60."})
        sid = chat["chat"]["session_id"]
        assert "credit" not in json.dumps(chat).casefold()

        # SD9: week/total refused on /api/voice/challenge.
        await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight, "week": 2, "total": 55},
            400,
        )

        # A9f: Valley G5 ($63 > $60) is unavailable -> no read-back.
        over = await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G5", "budget": 60, "items": eight},
        )
        assert over["status"] == "unavailable" and _orders(market) == 0

        # A9: Challenge for Greenleaf organic G3 ($55).
        ch = await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight},
        )
        assert ch["status"] == "challenge"
        assert ch["voice"]["prompt"] == "To confirm, say: buy Greenleaf, organic, fifty five dollars."
        assert ch["voice"]["currency"] == "usd" and ch["voice"]["total"] == 55
        assert "credit" not in json.dumps(ch).casefold()

        # A9c / A9d: bare yes, wrong seller/tier/price, negated, echo, expired, used -> nothing bought.
        for bad_said, expected_code in (
            ("yes", "bare_yes"),
            ("buy Harvest, organic, 55", "wrong_seller"),
            ("buy Greenleaf, conventional, 55", "wrong_tier"),
            ("buy Greenleaf, organic, 50 dollars", "wrong_price"),
            ("no, buy Greenleaf, organic, 55", "negated"),
            ("to confirm say buy Greenleaf organic 55", "echo"),
        ):
            c = await post(
                "voice/challenge",
                {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight},
            )
            rej = await post(
                "voice/confirm",
                {"session_id": sid, "challenge_id": c["voice"]["challenge_id"], "transcript": bad_said},
            )
            assert rej["status"] == "rejected" and rej["voice"]["code"] == expected_code
            assert _orders(market) == 0

        # A9b: Confirm with exact spoken phrase -> bought, delivery counter 1 -> 2, ledger byte-identical (I8).
        c_ok = await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight},
        )
        bought = await post(
            "voice/confirm",
            {
                "session_id": sid,
                "challenge_id": c_ok["voice"]["challenge_id"],
                "transcript": "buy Greenleaf, organic, fifty five dollars",
            },
        )
        assert bought["status"] == "bought"
        assert bought["voice"]["spoken"] == "Bought Greenleaf, 55 dollars delivered."
        assert "credit" not in json.dumps(bought).casefold()
        assert _orders(market) == 1
        assert read_grocery_orders(market.paths)["delivered"] == 2
        assert ledger_path.read_bytes() == ledger_before

        # A9e / I27: week changes between challenge and confirm (another tab bought) -> refused, no order sealed.
        c_stale = await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight},
        )
        assert c_stale["status"] == "challenge"
        record_grocery_delivery(market.paths, eight)  # simulates another tab buying in between
        stale_resp = await post(
            "voice/confirm",
            {
                "session_id": sid,
                "challenge_id": c_stale["voice"]["challenge_id"],
                "transcript": f"buy Greenleaf, organic, {c_stale['voice']['total']} dollars",
            },
            400,
        )
        assert stale_resp["reason_code"] == "bad_request"
        assert stale_resp["message"] == "The prices changed since your search. Search again."
        assert _orders(market) == 1
        assert ledger_path.read_bytes() == ledger_before

        # Rule tightens between challenge and confirm -> 409 refused, no order sealed, no "credit".
        c_rule = await post(
            "voice/challenge",
            {"session_id": sid, "query": "groceries", "offer_id": "G3", "budget": 60, "items": list(USUAL_LIST)},
        )
        assert c_rule["status"] == "challenge"
        await post("feedback", {"product": "groceries", "mode": "organic", "cap": 30})
        refused = await post(
            "voice/confirm",
            {
                "session_id": sid,
                "challenge_id": c_rule["voice"]["challenge_id"],
                "transcript": f"buy Greenleaf, organic, {c_rule['voice']['total']} dollars",
            },
            409,
        )
        assert refused["status"] == "refused" and "credit" not in json.dumps(refused).casefold()
        assert _orders(market) == 1
        assert ledger_path.read_bytes() == ledger_before

    _run(market, scenario)
