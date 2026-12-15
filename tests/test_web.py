from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from market.buyer import BuyerService
from market.memory import MemoryAdapter, resolve_run_paths
from market.peers import TELEMETRY_KEY, MarketplaceClient
from market.web import (
    APP_ID,
    CSRF_HEADER,
    CSRF_VALUE,
    InProcessBuyerBackend,
    create_web_app,
)
from market.wire import WireError, init_run_crypto
from tests.test_memory import FakeCogneeSDK
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster


def _write_demo_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    offers = tmp_path / "offers.txt"
    brief = tmp_path / "brief.txt"
    build = tmp_path / "build_decision.txt"
    offers.write_text(
        "M1 Mint offers basic WebVTT for 2 credits.\n"
        "P1 Pine offers speakers WebVTT for 4 credits.\n",
        encoding="utf-8",
    )
    brief.write_text("B1 Harbor needs basic WebVTT within 5 credits.\n", encoding="utf-8")
    build.write_text(
        "CHECKPOINT 01M9XPZNB47866NTK3HW3EGTJF: Enforced private COGNEE_ENV_FILE and fail-closed F1 completeness.\n",
        encoding="utf-8",
    )
    return offers, brief, build


async def _start_web(app: web.Application, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    return runner


def test_web_console_full_flow_controls_badges_and_security(tmp_path: Path) -> None:
    offers, brief, build = _write_demo_files(tmp_path)
    paths = resolve_run_paths(run="web1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(4)
    web_port = base_port + 3

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base_port)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=build)
        await adapter.load_seeds(offers, brief)
        await adapter.load_build_decision()
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
        service = BuyerService(adapter, client=client)
        backend = InProcessBuyerBackend(service, initial_pid=4100)

        app = create_web_app(paths, backend, host="127.0.0.1", port=web_port, env={})
        runner = await _start_web(app, web_port)
        base_url = f"http://127.0.0.1:{web_port}"
        ok_headers = {
            "Origin": base_url,
            CSRF_HEADER: CSRF_VALUE,
            "Content-Type": "application/json",
        }

        try:
            async with aiohttp.ClientSession(trust_env=False) as sess:
                # 1. /health reports caption-market (not deploy-smoke) + security headers
                async with sess.get(f"{base_url}/health") as r:
                    assert r.status == 200
                    assert r.headers["X-Content-Type-Options"] == "nosniff"
                    assert r.headers["X-Frame-Options"] == "DENY"
                    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
                    assert "Access-Control-Allow-Origin" not in r.headers
                    hd = await r.json()
                    assert hd["status"] == "ok"
                    assert hd["app"] == APP_ID
                    assert hd["buyer_pid"] == 4100

                # 2. Static allowlist serves HTML/CSS/JS with exact required button labels & rejects traversal
                async with sess.get(f"{base_url}/") as r:
                    assert r.status == 200
                    html = await r.text()
                    assert "Restart buyer" in html
                    assert "Cut Cognee" in html
                    assert "Ask about our build" in html
                    assert "Buy captions" in html
                async with sess.get(f"{base_url}/static/style.css") as r:
                    assert r.status == 200
                async with sess.get(f"{base_url}/static/app.js") as r:
                    assert r.status == 200
                    js = await r.text()
                    assert "localStorage" not in js and "innerHTML" not in js
                async with sess.get(f"{base_url}/static/../web.py") as r:
                    assert r.status == 404

                # 3. Origin, CSRF header, content-type, and 4 KiB body guards
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b"{}",
                    headers={"Origin": "https://evil.example", CSRF_HEADER: CSRF_VALUE, "Content-Type": "application/json"},
                ) as r:
                    assert r.status == 403
                    assert (await r.json())["reason_code"] == "forbidden_origin"
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b"{}",
                    headers={"Origin": base_url, "Content-Type": "application/json"},
                ) as r:
                    assert r.status == 403
                    assert (await r.json())["reason_code"] == "missing_csrf_header"
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b"{}",
                    headers={"Origin": base_url, CSRF_HEADER: CSRF_VALUE, "Content-Type": "text/plain"},
                ) as r:
                    assert r.status == 400
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b" " * 5000,
                    headers=ok_headers,
                ) as r:
                    assert r.status == 400

                # 4. Initial ask -> Mint at 2 with graph links & no-store header
                async with sess.post(f"{base_url}/api/ask", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    assert r.headers.get("Cache-Control") == "no-store"
                    d = await r.json()
                    assert d["decision"]["selected"]["seller_id"] == "mint"
                    assert len(d["evidence"]["graph_links"]) >= 2

                # 5. Buy Mint -> basic WebVTT + both encryption badges
                async with sess.post(f"{base_url}/api/buy", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    d = await r.json()
                    assert d["order"]["seller_id"] == "mint"
                    assert "Doors open." in d["order"]["vtt"]
                    assert "Ana:" not in d["order"]["vtt"]
                    assert d["order"]["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
                    assert d["order"]["badges"]["sealed_message"]["order_ciphertext_bytes"] >= 16

                # 6. Feedback speakers cap 5 -> Restart buyer -> changed PID (4100 -> 4101) -> fresh recall selects Pine
                async with sess.post(
                    f"{base_url}/api/feedback",
                    data=json.dumps({"mode": "speakers", "cap": 5}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 200
                    fb = await r.json()
                    assert fb["decision"]["selected"]["seller_id"] == "pine"

                async with sess.post(f"{base_url}/api/restart-buyer", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    rst = await r.json()
                    assert rst["old_pid"] == 4100 and rst["new_pid"] == 4101
                    assert rst["recalled"]["decision"]["selected"]["seller_id"] == "pine"

                # 7. Buy Pine -> speaker-labeled WebVTT ("Ana: Doors open.")
                async with sess.post(f"{base_url}/api/buy", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    bp = await r.json()
                    assert bp["pid"] == 4101
                    assert bp["order"]["seller_id"] == "pine"
                    assert "Ana: Doors open." in bp["order"]["vtt"]

                # 8. Cut Cognee -> buy refuses with 503 and ZERO relay requests; persists across restart
                hits_before = cluster["broker_app"][TELEMETRY_KEY]["request_count"]
                async with sess.post(
                    f"{base_url}/api/cognee-access",
                    data=json.dumps({"connected": False}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 200
                    assert (await r.json())["message"] == "Memory disconnected"

                async with sess.post(f"{base_url}/api/buy", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 503
                    assert (await r.json())["reason_code"] == "memory_disconnected"
                assert cluster["broker_app"][TELEMETRY_KEY]["request_count"] == hits_before

                async with sess.post(f"{base_url}/api/restart-buyer", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    rst2 = await r.json()
                    assert rst2["cutoff"] is True and rst2["recalled"] is None

                # Restore Cognee -> Ask about our build succeeds after restart
                async with sess.post(
                    f"{base_url}/api/cognee-access",
                    data=json.dumps({"connected": True}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 200

                async with sess.post(f"{base_url}/api/build-answer", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    ba = await r.json()
                    assert ba["checkpoint_id"] == "01M9XPZNB47866NTK3HW3EGTJF"
                    assert "COGNEE_ENV_FILE" in ba["answer"]

                # Invalid payloads rejected cleanly
                async with sess.post(
                    f"{base_url}/api/feedback",
                    data=json.dumps({"mode": "speakers", "cap": True}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 400
                async with sess.post(
                    f"{base_url}/api/cognee-access",
                    data=json.dumps({"connected": "yes"}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 400
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=json.dumps({"extra": 1}).encode(),
                    headers=ok_headers,
                ) as r:
                    assert r.status == 400
        finally:
            await runner.cleanup()
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


def test_exposed_mode_requires_basic_auth_and_allows_unauthenticated_health(tmp_path: Path) -> None:
    offers, brief, _ = _write_demo_files(tmp_path)
    paths = resolve_run_paths(run="webauth", env={"APP_STATE_DIR": str(tmp_path / "st")})
    sdk = FakeCogneeSDK()
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(offers, brief))
    backend = InProcessBuyerBackend(BuyerService(adapter), initial_pid=5000)

    # Exposed host (0.0.0.0) without MARKET_DEMO_PASSWORD MUST fail closed!
    with pytest.raises(WireError) as exc:
        create_web_app(paths, backend, host="0.0.0.0", port=8000, env={})  # nosec B104
    assert exc.value.code == "auth_required"

    # With MARKET_DEMO_PASSWORD + MARKET_ORIGIN, anonymous / and /api/ask return 401; /health returns 200
    web_port = _free_port_block(1)
    origin = f"https://demo.example.sb.luxor.sh"
    env = {
        "MARKET_DEMO_USER": "producer",
        "MARKET_DEMO_PASSWORD": "synthetic-demo-passphrase",
        "MARKET_ORIGIN": origin,
    }
    app = create_web_app(paths, backend, host="0.0.0.0", port=web_port, env=env)  # nosec B104

    async def _run() -> None:
        runner = await _start_web(app, web_port)
        base_url = f"http://127.0.0.1:{web_port}"
        good_auth = "Basic " + base64.b64encode(b"producer:synthetic-demo-passphrase").decode("ascii")
        bad_auth = "Basic " + base64.b64encode(b"producer:wrong").decode("ascii")
        try:
            async with aiohttp.ClientSession(trust_env=False) as sess:
                # /health is unauthenticated
                async with sess.get(f"{base_url}/health") as r:
                    assert r.status == 200
                    assert (await r.json())["app"] == APP_ID

                # Anonymous / and /api/ask denied with 401
                async with sess.get(f"{base_url}/") as r:
                    assert r.status == 401
                    assert "Basic" in r.headers.get("WWW-Authenticate", "")
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b"{}",
                    headers={"Origin": origin, CSRF_HEADER: CSRF_VALUE, "Content-Type": "application/json"},
                ) as r:
                    assert r.status == 401

                # Bad credentials denied with 401
                async with sess.get(f"{base_url}/", headers={"Authorization": bad_auth}) as r:
                    assert r.status == 401

                # Valid credentials + configured MARKET_ORIGIN succeed
                async with sess.get(f"{base_url}/", headers={"Authorization": good_auth}) as r:
                    assert r.status == 200
                async with sess.post(
                    f"{base_url}/api/ask",
                    data=b"{}",
                    headers={
                        "Authorization": good_auth,
                        "Origin": origin,
                        CSRF_HEADER: CSRF_VALUE,
                        "Content-Type": "application/json",
                    },
                ) as r:
                    assert r.status == 200
                    assert (await r.json())["decision"]["selected"]["seller_id"] == "mint"

                # Refusal status 409 when cap=3 leaves no eligible seller
                async with sess.post(
                    f"{base_url}/api/feedback",
                    data=json.dumps({"mode": "speakers", "cap": 3}).encode(),
                    headers={
                        "Authorization": good_auth,
                        "Origin": origin,
                        CSRF_HEADER: CSRF_VALUE,
                        "Content-Type": "application/json",
                    },
                ) as r:
                    assert r.status == 200
                async with sess.post(
                    f"{base_url}/api/buy",
                    data=b"{}",
                    headers={
                        "Authorization": good_auth,
                        "Origin": origin,
                        CSRF_HEADER: CSRF_VALUE,
                        "Content-Type": "application/json",
                    },
                ) as r:
                    assert r.status == 409
                    assert (await r.json())["reason_code"] == "no_eligible_seller"
        finally:
            await runner.cleanup()

    asyncio.run(_run())


def test_serve_app_starts_real_peers_and_buyer_worker_cleanly(tmp_path: Path) -> None:
    from market.web import serve_app

    paths = resolve_run_paths(run="serve1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(4)
    web_port = base_port + 3

    async def _run() -> None:
        task = asyncio.create_task(
            serve_app(paths, host="127.0.0.1", port=web_port, base_port=base_port)
        )
        base_url = f"http://127.0.0.1:{web_port}"
        try:
            # Wait for /health to report caption-market with live worker PID
            async with aiohttp.ClientSession(trust_env=False) as sess:
                healthy = None
                for _ in range(60):
                    try:
                        async with sess.get(f"{base_url}/health") as r:
                            if r.status == 200:
                                healthy = await r.json()
                                break
                    except aiohttp.ClientError:
                        await asyncio.sleep(0.1)
                assert healthy is not None
                assert healthy["app"] == APP_ID
                assert isinstance(healthy["buyer_pid"], int)

                # Restart real buyer worker via HTTP and confirm changed PID
                hdrs = {
                    "Origin": base_url,
                    CSRF_HEADER: CSRF_VALUE,
                    "Content-Type": "application/json",
                }
                async with sess.post(f"{base_url}/api/restart-buyer", data=b"{}", headers=hdrs) as r:
                    assert r.status == 200
                    rst = await r.json()
                    assert rst["old_pid"] == healthy["buyer_pid"]
                    assert rst["new_pid"] != rst["old_pid"]
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(_run())


def test_web_unexpected_exception_returns_safe_500_no_traceback(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="weberr", env={"APP_STATE_DIR": str(tmp_path / "st")})

    class FailingBackend:
        cutoff = False
        pid = 9999

        def set_cutoff(self, enabled: bool) -> dict[str, Any]:
            raise RuntimeError("secret-internal-path /private/leak")

        async def start(self) -> int:
            return 9999

        async def stop(self) -> None:
            return None

        async def call(self, op: str, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("secret-internal-path /private/leak")

        async def restart(self) -> dict[str, Any]:
            raise RuntimeError("secret-internal-path /private/leak")

    web_port = _free_port_block(1)
    app = create_web_app(paths, FailingBackend(), host="127.0.0.1", port=web_port, env={})

    async def _run() -> None:
        runner = await _start_web(app, web_port)
        base_url = f"http://127.0.0.1:{web_port}"
        hdrs = {"Origin": base_url, CSRF_HEADER: CSRF_VALUE, "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession(trust_env=False) as sess:
                for route, payload in (
                    ("/api/ask", {}),
                    ("/api/buy", {}),
                    ("/api/feedback", {"mode": "speakers", "cap": 5}),
                    ("/api/restart-buyer", {}),
                    ("/api/cognee-access", {"connected": False}),
                    ("/api/build-answer", {}),
                ):
                    async with sess.post(f"{base_url}{route}", data=json.dumps(payload).encode(), headers=hdrs) as r:
                        assert r.status == 500
                        body = await r.json()
                        assert body["reason_code"] == "internal_error"
                        assert "secret-internal-path" not in json.dumps(body)
        finally:
            await runner.cleanup()

    asyncio.run(_run())
