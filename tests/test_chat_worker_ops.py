"""The chat's session ops over the buyer worker's private JSON-line pipe.

Real BuyerService, memory adapter and Cognee session helpers behind ``run_buyer_worker_loop``:
every payload has to survive the worker's JSON encoding, and errors come back as safe codes.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from market.chat_session import ChatSessionIds, FilterState, permanent_session_id
from market.memory import IMPROVE_TIMEOUT_S, WRITE_TIMEOUT_S, resolve_run_paths
from market.peers import ALLOWED_WORKER_OPS, MUTATING_WORKER_OPS, BuyerWorkerController, run_buyer_worker_loop
from tests.test_chat_web import Market

NOTE = {"kind": "rule", "section": "rules", "confidence": 0.92,
        "content": "Workshop captions must include speaker names, within 4 credits, never from Oak."}


def test_session_ops_cross_the_worker_pipe_as_json(tmp_path: Path) -> None:
    market = Market(tmp_path)
    sid = ChatSessionIds.for_run(market.paths.run_dir).issue()
    state = FilterState("captions", "speakers", cap=4, exclude=("oak",), lasting=True)

    async def main() -> None:
        await market.service.load(*market.seeds)
        req_r, req_w = os.pipe()
        resp_r, resp_w = os.pipe()
        worker = asyncio.create_task(run_buyer_worker_loop(req_r, resp_w, market.service))
        with os.fdopen(req_w, "w", encoding="utf-8", buffering=1) as req, os.fdopen(
            resp_r, "r", encoding="utf-8", buffering=1
        ) as resp:

            def send(obj: dict[str, Any]) -> dict[str, Any]:
                req.write(json.dumps(obj) + "\n")
                req.flush()
                return json.loads(resp.readline())

            async def call(obj: dict[str, Any]) -> dict[str, Any]:
                return await asyncio.to_thread(send, obj)

            wrote = await call({"op": "session_write", "session_id": sid, "message": "max 4, never Oak",
                                "reply": "ok", "filters": state.to_dict(), "note": NOTE})
            assert wrote["ok"] and wrote["payload"]["note"]["ok"] and wrote["payload"]["filters"] == state.to_dict()
            read = await call({"op": "session_read", "session_id": sid})
            entry = read["payload"]["notes"][0]["id"]
            assert read["payload"]["turns"] == 1

            query = "captions with speaker names"
            searched = await call({"op": "search", "query": query, "budget": 4, "exclude": ["oak"]})
            offers = {o["record_id"]: o["status_label"] for o in searched["payload"]["decision"]["offers"]}
            assert offers == {"P1": "Available", "O1": "Excluded by you"}
            refused = await call({"op": "purchase", "query": query, "offer_id": "O1", "exclude": ["oak"]})
            assert refused["ok"] and refused["payload"]["status"] == "refused"
            assert market.client.execute_order.await_count == 0

            rated = await call({"op": "note_rate", "session_id": sid, "entry_id": entry, "rating": "helpful"})
            assert rated["ok"] and rated["payload"]["rated"]["helpful"] == 1
            made = await call({"op": "note_permanent", "session_id": sid, "entry_id": entry})
            assert made["ok"] and made["payload"]["rule"]["ok"] and made["payload"]["rule"]["cap"] == 4
            assert made["payload"]["distill"]["ok"] is True
            assert market.session_cognee.improve_calls[0]["session_ids"] == [permanent_session_id(sid, entry)]

            bad = await call({"op": "session_read", "session_id": "chat-nope"})
            assert bad == {"ok": False, "code": "bad_request", "message": "Invalid conversation id."}
            market.adapter.set_cutoff(True)
            cut = await call({"op": "session_read", "session_id": sid})
            assert cut["ok"] is False and cut["code"] == "memory_disconnected"
            assert (await call({"op": "shutdown"}))["ok"] is True
        await worker

    asyncio.run(main())


def test_the_session_ops_are_allowlisted_and_permanent_gets_the_longest_timeout(tmp_path: Path) -> None:
    assert {"session_read", "session_write", "note_rate", "note_permanent"} <= ALLOWED_WORKER_OPS
    assert MUTATING_WORKER_OPS == {"feedback", "note_permanent"}
    paths = resolve_run_paths(run="ops", env={"APP_STATE_DIR": str(tmp_path / "state")})
    worker = BuyerWorkerController(paths, broker_port=1)
    # A correction (recall, write, verified recall) plus improve() must never be cut off mid-write.
    assert worker.timeout_for("note_permanent") == worker.timeout_for("feedback") + IMPROVE_TIMEOUT_S + 2 * WRITE_TIMEOUT_S
    assert worker.timeout_for("session_write") == worker.timeout_for("ask")
