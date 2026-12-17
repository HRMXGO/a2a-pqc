from __future__ import annotations

import asyncio
import base64
import json
import re
from html.parser import HTMLParser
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
    STATIC_ALLOWLIST,
    STATIC_DIR,
    InProcessBuyerBackend,
    create_web_app,
)
from market.wire import WireError, init_run_crypto
from tests.test_memory import FakeCogneeSDK
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster


def test_page_scripts_are_local() -> None:
    scripts: list[str | None] = []

    class ScriptParser(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == "script":
                scripts.append(dict(attrs).get("src"))

    ScriptParser().feed((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
    assert {"/static/app.js", "/static/lighthouse.js"}.issubset(scripts)
    for src in scripts:
        assert src and src.startswith("/static/") and src in STATIC_ALLOWLIST
        filename, content_type = STATIC_ALLOWLIST[src]
        assert content_type.startswith("application/javascript")
        assert (STATIC_DIR / filename).is_file()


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

                # 2. Search, selection and memory controls ship as CSP-safe static assets.
                async with sess.get(f"{base_url}/") as r:
                    assert r.status == 200
                    html = await r.text()
                    assert "You are the buyer. 💡House is your AI buying agent." in re.sub(r"<[^>]+>", "", html)
                    assert "<title>A2A SS Marketplace* · LightHouse</title>" in html
                    assert "A2A SS Marketplace*<small>* A2A Secure and Smart Marketplace.</small>" in html
                    assert "Caption Desk" not in html
                    assert "Tell 💡House what you need." in html
                    assert (
                        "Where buying and selling agents trade securely, whether your business is open or closed. "
                        "Your buying and selling agents work side by side: buy what you need, and earn from what you sell."
                    ) in html
                    assert 'placeholder="Groceries, workshop captions or contract review"' in html
                    assert "value=" not in html.split('<input id="query"', 1)[1].split(">", 1)[0]
                    assert 'id="sidebar" aria-label="Your order and what LightHouse remembers" hidden' in html
                    # Keep the ticking clock outside the live status announcement.
                    assert 'id="progress-time" role="timer" aria-live="off" hidden' in html
                    assert 'id="duration" hidden' in html
                    assert 'maxlength="120"' in html
                    for control, label in {
                        "search": "Search",
                        "buy": "Buy selected tier",
                        "restart": "Restart 💡House",
                        "voice": "Talk to 💡House",
                        "cutoff": "Cut memory",
                        "restore": "Reconnect memory",
                        "build": "Ask about our build",
                    }.items():
                        button = re.search(rf'<button [^>]*id="btn-{control}"[^>]*>(.*?)</button>', html)
                        assert button and re.sub(r"<[^>]+>", "", button[1]) == label
                        if "💡House" in label:
                            assert f'aria-label="{label.replace("💡House", "LightHouse")}"' in button[0]
                    assert 'id="btn-download"' in html and "Download .vtt" in html
                    assert 'id="search-form"' in html
                    # Harbor is taught only in the chat or by voice: What Harbor remembers is read-only.
                    memory = html.split('<section class="card memory"', 1)[1].split("</section>", 1)[0]
                    assert not re.search(r"<(?:form|input|button|select|textarea|fieldset)\b", memory)
                    for gone in ("feedback-form", "btn-change", "btn-feedback", "cap-input", "caption-style",
                                 "review-depth", "depth-hint", "Change my preferences", "Save to 💡House’s memory"):
                        assert gone not in html
                    for shown in ('id="rule-reason"', 'id="rule-versions"', 'id="memory-pin-list"', 'id="teach-hint"'):
                        assert shown in memory
                    assert 'id="catalog" role="radiogroup"' in html
                    assert 'src="/static/app.js"' in html
                    assert not re.search(r"<style\b|\s(?:style|on\w+)=|<script(?![^>]*\bsrc=)", html, re.I)
                async with sess.get(f"{base_url}/static/style.css") as r:
                    assert r.status == 200
                    css = await r.text()
                    assert "prefers-reduced-motion: no-preference" in css
                    assert 'button[aria-busy="true"]::before' in css
                async with sess.get(f"{base_url}/static/app.js") as r:
                    assert r.status == 200
                    js = await r.text()
                    assert "localStorage" not in js and "innerHTML" not in js
                    for action in ("ask", "buy", "restart-buyer", "cognee-access", "build-answer"):
                        assert f'apiPost("/api/{action}"' in js
                    # /api/feedback stays for the chat's own path and operators; the page never calls it.
                    assert "/api/feedback" not in js
                    assert "too_many_corrections" in js and "not_loaded" in js
                    assert "conflicting_correction" not in js
                    assert "No selling agents are available" in js
                    assert "Ask 💡House to buy captions" in js and "Ask 💡House to buy a review" in js
                    assert "sample NDA" in js and "findings table" in js
                    assert "next step" not in js
                    assert "Starting a brand-new process and reloading 💡House’s Cognee memory" in js
                    assert "performance.now()" in js and "clearInterval(" in js
                    assert 'radio.type = "radio"' in js and "tier.breakdown" in js
                    for gone in ("feedback-form", "btn-change", "canSavePreferences", "captionStyle", "reviewDepth"):
                        assert gone not in js
                    for company in ("Mint", "Pine", "Oak"):
                        assert company not in html and company not in js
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

                # 4. Find sellers uses recalled offers, without fetching any seller card or ordering.
                before_discovery = cluster["broker_app"][TELEMETRY_KEY]["request_count"]
                async with sess.post(f"{base_url}/api/ask", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    assert r.headers.get("Cache-Control") == "no-store"
                    d = await r.json()
                    assert d["decision"]["selected"]["seller_id"] == "mint"
                    assert d["decision"]["effective_rule"] == {"mode": "basic", "cap": 5}
                    assert [
                        (offer["record_id"], offer["credits"], offer["eligible"])
                        for offer in d["decision"]["offers"]
                    ] == [("M1", 2, True), ("P1", 4, True)]
                    assert len(d["evidence"]["graph_links"]) >= 2
                assert cluster["broker_app"][TELEMETRY_KEY]["request_count"] == before_discovery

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

                # A different rule is stored as the next version and becomes Harbor's rule.
                async with sess.post(
                    f"{base_url}/api/feedback", json={"mode": "speakers", "cap": 4}, headers=ok_headers
                ) as r:
                    assert r.status == 200
                    v2 = await r.json()
                    assert v2["version"] == 2 and v2["mutated"] is True
                    assert v2["decision"]["selected"]["seller_id"] == "pine"

                before_restart = cluster["broker_app"][TELEMETRY_KEY]["request_count"]
                async with sess.post(f"{base_url}/api/restart-buyer", data=b"{}", headers=ok_headers) as r:
                    assert r.status == 200
                    rst = await r.json()
                    assert rst["old_pid"] == 4100 and rst["new_pid"] == 4101
                    assert rst["recalled"]["decision"]["selected"]["seller_id"] == "pine"

                async with sess.post(f"{base_url}/api/ask", json={}, headers=ok_headers) as r:
                    assert r.status == 200
                    again = (await r.json())["decision"]
                    assert again["effective_rule"] == {"mode": "speakers", "cap": 4}
                    assert [(rule["record_id"], rule["version"]) for rule in again["rules"]] == [
                        ("B1", 0), ("F1", 1), ("F1", 2),
                    ]
                    assert again["offers"][0]["status_label"] == "Missing speaker names"
                    assert again["selected"]["seller_id"] == "pine"
                assert cluster["broker_app"][TELEMETRY_KEY]["request_count"] == before_restart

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
    origin = "https://caption-desk.example"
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
    from market.wire import TLS_LEAF_ROLES

    # Broker and every seller, then the web port after them.
    base_port = _free_port_block(len(TLS_LEAF_ROLES) + 1)
    web_port = base_port + len(TLS_LEAF_ROLES)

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

                hdrs = {
                    "Origin": base_url,
                    CSRF_HEADER: CSRF_VALUE,
                    "Content-Type": "application/json",
                }
                # Search the real peer processes through the buyer pipe. This
                # run has no ready memory store, so the SDK must stay unloaded.
                async with sess.post(
                    f"{base_url}/api/ask", json={"query": "captions for a workshop"}, headers=hdrs
                ) as r:
                    assert r.status == 200
                    directory = await r.json()
                    assert directory["status"] == "unscored"
                    assert [o["record_id"] for o in directory["offers"]] == ["M1", "P2", "P1", "O1"]
                async with sess.post(
                    f"{base_url}/api/ask", json={"query": "boba tea nearby"}, headers=hdrs
                ) as r:
                    assert r.status == 200
                    assert (await r.json())["offers"] == []

                # Restart the real buyer worker via HTTP and confirm the changed PID.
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


def test_web_live_search_explicit_purchase_and_memory_boundaries(tmp_path: Path) -> None:
    """Real loopback HTTP, directory, sealed order and selection. Only Cognee is a fake."""
    offers, brief, _ = _write_demo_files(tmp_path)
    paths = resolve_run_paths(run="shop", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base = _free_port_block(5)
    origin = f"http://127.0.0.1:{base + 4}"
    headers = {"Origin": origin, CSRF_HEADER: CSRF_VALUE}
    query = {"query": "captions for a workshop"}

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base, include_oak=True)
        client = MarketplaceClient(paths, broker_port=base)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk)
        service = BuyerService(adapter, client=client)
        backend = InProcessBuyerBackend(service, initial_pid=1234)
        runner = await _start_web(create_web_app(paths, backend, port=base + 4, env={}), base + 4)
        stats = cluster["broker_app"][TELEMETRY_KEY]
        try:
            async with aiohttp.ClientSession(trust_env=False, headers=headers) as session:
                async def post(op: str, body: dict[str, Any], expected: int = 200) -> dict[str, Any]:
                    async with session.post(f"{origin}/api/{op}", json=body) as response:
                        payload = await response.json()
                        assert response.status == expected, payload
                        return payload

                for bad in ["", " ", "a" * 121, True, None, ["captions"]]:
                    await post("ask", {"query": bad}, 400)
                for bad_id in ["", "A/1", 2, True, "X" * 17]:
                    await post("buy", {**query, "offer_id": bad_id}, 400)
                await post("buy", {**query, "offer_id": "M1", "credits": 1}, 400)
                await post("buy", query, 400)
                await post("buy", {"test_cutoff": True}, 400)
                assert stats["request_count"] == 0

                # Published prices can be read before seeding. No guessed scores or decision.
                setup = await post("ask", query)
                assert setup["status"] == "unscored" and "decision" not in setup
                assert len(setup["offers"]) == 4
                assert all("score" not in tier for tier in setup["offers"])
                unseeded = await post("buy", {**query, "offer_id": "M1"}, 503)
                assert unseeded["reason_code"] == "not_loaded"
                assert not sdk.recall_calls

                await adapter.load_seeds(offers, brief)
                result = await post("ask", query)
                assert result["decision"]["selected"]["record_id"] == "M1"
                assert [o["score"] for o in result["decision"]["offers"]] == [100, 98, 96, 94]
                before = len(sdk.recall_calls)
                other = {"query": "boba tea nearby"}
                empty = await post("ask", other)
                assert empty["status"] == "empty" and empty["offers"] == []
                assert empty["query"] == other["query"] and len(sdk.recall_calls) == before
                declined = await post("buy", {**other, "offer_id": "M1"}, 409)
                assert declined["status"] == "refused" and "order" not in declined
                assert not any(stats["seller_hits"].values())

                # Producer can choose a valid tier other than Harbor's recommendation.
                basic = await post("buy", {**query, "offer_id": "P2"})
                assert basic["order"]["seller_id"] == "pine" and basic["order"]["credits"] == 3
                assert "Ana:" not in basic["order"]["vtt"]
                await post("feedback", {"mode": "speakers", "cap": 5})
                restart = await post("restart-buyer", {})
                assert restart["new_pid"] != restart["old_pid"]
                updated = await post("ask", query)
                assert updated["decision"]["selected"]["record_id"] == "P1"
                hits = stats["seller_hits"].copy()
                for offer_id in ("P2", "M1", "XX"):
                    blocked = await post("buy", {**query, "offer_id": offer_id}, 409)
                    assert blocked["status"] == "refused" and "order" not in blocked
                assert stats["seller_hits"] == hits
                named = await post("buy", {**query, "offer_id": "O1"})
                assert named["order"]["credits"] == 5
                assert "Ana: Doors open." in named["order"]["vtt"]
                assert named["order"]["badges"]["connection"]["hop2_tls"] == "TLSv1.3"

                await post("cognee-access", {"connected": False})
                before_cut = stats["request_count"]
                for op, body in (("ask", query), ("buy", {**query, "offer_id": "O1"}), ("buy", {"test_cutoff": True})):
                    refused = await post(op, body, 503)
                    assert refused["reason_code"] == "memory_disconnected"
                assert stats["request_count"] == before_cut
                await post("cognee-access", {"connected": True})
                await post("buy", {"test_cutoff": True}, 400)
                assert stats["request_count"] == before_cut
        finally:
            await runner.cleanup()
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())
