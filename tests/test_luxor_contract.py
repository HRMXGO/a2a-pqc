from __future__ import annotations

import asyncio
import base64
import json
import os
import random
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from aiohttp.test_utils import TestClient, TestServer

from market import DLT_JSON_BACKEND
from market.buyer import BuyerService
from market.memory import (
    MemoryAdapter,
    configure_cognee_env,
    resolve_run_paths,
)
from market.peers import BuyerWorkerController
from market.web import APP_ID, InProcessBuyerBackend, create_web_app
from market.wire import TLS_LEAF_ROLES, WireError, init_run_crypto
from tests.test_memory import FakeCogneeSDK

# Placeholder public origin; the real preview URL is never committed (the repo is public).
LUXOR_ORIGIN = "https://caption-desk-demo.example"


# serve + one port per peer (broker and each seller), with headroom so adding a seller cannot push a peer
# outside the reserved block.
PORT_BLOCK = len(TLS_LEAF_ROLES) + 3


def _free_port_block(count: int = PORT_BLOCK) -> int:
    """A random free block below the ephemeral range. Several worktrees run this suite on the same host at
    once, so a fixed start (29300) let concurrent runs race for the same block between check and bind."""
    sockets: list[socket.socket] = []
    rng = random.Random()
    for _ in range(400):
        base = rng.randrange(20000, 48000 - count)
        try:
            for offset in range(count):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.bind(("127.0.0.1", base + offset))
                sockets.append(s)
            return base
        except OSError:
            pass
        finally:
            for s in sockets:
                s.close()
            sockets.clear()
    raise RuntimeError("No free port block available")


def _luxor_env(tmp_path: Path, *, password: str = "demo-secret-token") -> dict[str, str]:
    state = tmp_path / "state"
    deploy_dir = tmp_path / ".deploy"
    deploy_dir.mkdir(parents=True, exist_ok=True)
    deploy_cognee_env = deploy_dir / "cognee.env"
    deploy_cognee_env.touch(mode=0o600, exist_ok=True)
    os.chmod(deploy_cognee_env, 0o600)
    env: dict[str, str] = {
        "APP_STATE_DIR": str(state),
        "SYSTEM_ROOT_DIRECTORY": str(state / "cognee" / "system"),
        "DATA_ROOT_DIRECTORY": str(state / "cognee" / "data"),
        "COGNEE_LOGS_DIR": str(state / "cognee" / "logs"),
        "FASTEMBED_CACHE_PATH": str(state / "models" / "fastembed"),
        "HF_HOME": str(state / "models" / "huggingface"),
        "COGNEE_ENV_FILE": str(deploy_cognee_env),
        "HOST": "0.0.0.0",
        "PORT": "8000",
        "PUBLIC_ORIGIN": LUXOR_ORIGIN,
        "MARKET_ORIGIN": LUXOR_ORIGIN,
        "MARKET_RUN": "stage",
        "LLM_PROVIDER": "anthropic",
        "LLM_MODEL": "anthropic/claude-opus-5-5",
        "LLM_API_KEY": "test-placeholder-key",
        "EMBEDDING_PROVIDER": "fastembed",
        "EMBEDDING_MODEL": "sentence-transformers/all-MiniLM-L6-v2",
        "EMBEDDING_DIMENSIONS": "384",
    }
    if password:
        env["MARKET_DEMO_USER"] = "producer"
        env["MARKET_DEMO_PASSWORD"] = password
    return env


def test_luxor_env_paths_and_cognee_config_contract(tmp_path: Path) -> None:
    env = _luxor_env(tmp_path)
    paths = resolve_run_paths(env=env, repo_root=tmp_path)
    assert paths.run == "stage"
    assert paths.state_root == (tmp_path / "state").resolve()
    assert paths.run_dir == (tmp_path / "state" / "stage").resolve()
    assert paths.system_root == (tmp_path / "state" / "cognee" / "system" / "stage").resolve()
    assert paths.data_root == (tmp_path / "state" / "cognee" / "data" / "stage").resolve()
    assert paths.cache_root == (tmp_path / "state" / "cognee" / "cache" / "stage").resolve()
    assert paths.cognee_logs_dir == (tmp_path / "state" / "cognee" / "logs" / "stage").resolve()

    # Re-resolving with already-run-scoped env vars must never double-append 'stage'.
    cfg = configure_cognee_env(paths, environ=env)
    assert cfg["provider_valid"] is True
    assert env["COGNEE_ENV_FILE"] == str(paths.cognee_env_file)
    assert env["FASTEMBED_CACHE_PATH"] == str(tmp_path / "state" / "models" / "fastembed")
    assert env["HF_HOME"] == str(tmp_path / "state" / "models" / "huggingface")
    assert env["DLT_USE_JSON"] == DLT_JSON_BACKEND

    paths2 = resolve_run_paths(env=env, repo_root=tmp_path)
    assert paths2.system_root == paths.system_root
    assert paths2.data_root == paths.data_root
    assert paths2.cache_root == paths.cache_root
    assert paths2.cognee_logs_dir == paths.cognee_logs_dir


def test_luxor_exposed_web_auth_origin_and_cutoff_contract(tmp_path: Path) -> None:
    async def _run() -> None:
        env_no_pw = _luxor_env(tmp_path, password="")
        paths = resolve_run_paths(env=env_no_pw, repo_root=tmp_path)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk)
        repo_root = Path(__file__).resolve().parent.parent
        offers = repo_root / "data" / "offers.txt"
        brief = repo_root / "data" / "brief.txt"
        await adapter.load_seeds(offers, brief)
        backend = InProcessBuyerBackend(BuyerService(adapter))

        # Fail closed on 0.0.0.0 without MARKET_DEMO_PASSWORD.
        with pytest.raises(WireError) as exc_info:
            create_web_app(paths, backend, host="0.0.0.0", port=8000, env=env_no_pw)
        assert exc_info.value.code == "auth_required"

        # Full Luxor exposed contract with Basic Auth + PUBLIC_ORIGIN/MARKET_ORIGIN.
        env = _luxor_env(tmp_path, password="luxor-stage-password")
        app = create_web_app(paths, backend, host="0.0.0.0", port=8000, env=env)
        auth_hdr = "Basic " + base64.b64encode(b"producer:luxor-stage-password").decode("ascii")
        api_headers = {
            "Authorization": auth_hdr,
            "Origin": LUXOR_ORIGIN,
            "X-Caption-Desk": "1",
            "Content-Type": "application/json",
        }

        async with TestClient(TestServer(app)) as client:
            # Anonymous GET /health stays open and reports app=caption-market.
            r_health = await client.get("/health")
            assert r_health.status == 200
            health = await r_health.json()
            assert health["app"] == APP_ID
            assert health["run"] == "stage"
            assert health["memory_connected"] is True

            # Anonymous page & API are rejected with 401 Basic challenge.
            r_anon_page = await client.get("/")
            assert r_anon_page.status == 401
            assert "Basic" in r_anon_page.headers.get("WWW-Authenticate", "")
            r_anon_buy = await client.post("/api/buy", data="{}")
            assert r_anon_buy.status == 401

            # Authenticated page and static assets work with CSP headers.
            for asset in ("/", "/static/style.css", "/static/app.js"):
                r_asset = await client.get(asset, headers={"Authorization": auth_hdr})
                assert r_asset.status == 200
                assert "Content-Security-Policy" in r_asset.headers

            # Authenticated API works for LUXOR_ORIGIN and rejects foreign origins.
            r_ask = await client.post("/api/ask", headers=api_headers, data="{}")
            assert r_ask.status == 200
            ask_payload = await r_ask.json()
            assert ask_payload["status"] == "selected"
            assert ask_payload["decision"]["selected"]["seller_id"] == "mint"

            r_foreign = await client.post(
                "/api/ask",
                headers={**api_headers, "Origin": "https://evil.example"},
                data="{}",
            )
            assert r_foreign.status == 403

            # Cut Cognee -> POST /api/buy refuses fail-closed with 503 memory_disconnected.
            r_cut = await client.post(
                "/api/cognee-access",
                headers=api_headers,
                data=json.dumps({"connected": False}),
            )
            assert r_cut.status == 200
            r_buy_cut = await client.post("/api/buy", headers=api_headers, data="{}")
            assert r_buy_cut.status == 503
            cut_payload = await r_buy_cut.json()
            assert cut_payload["status"] == "error"
            assert cut_payload["reason_code"] == "memory_disconnected"

            # Restore Cognee -> ask works again.
            r_restore = await client.post(
                "/api/cognee-access",
                headers=api_headers,
                data=json.dumps({"connected": True}),
            )
            assert r_restore.status == 200
            r_ask2 = await client.post("/api/ask", headers=api_headers, data="{}")
            assert r_ask2.status == 200

    asyncio.run(_run())


def test_buyer_worker_scrubs_demo_password_and_serve_sigterm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        repo_root = Path(__file__).resolve().parent.parent
        env = _luxor_env(tmp_path, password="top-secret-demo-pass")
        paths = resolve_run_paths(env=env, repo_root=repo_root)
        init_run_crypto(paths)

        # Verify BuyerWorkerController scrubs HTTP auth secrets from worker child env.
        captured_env: dict[str, str] = {}
        orig_popen = subprocess.Popen

        def spy_popen(argv: Any, *args: Any, **kwargs: Any) -> Any:
            captured_env.update(kwargs.get("env") or {})
            return orig_popen(argv, *args, **kwargs)

        monkeypatch.setenv("MARKET_DEMO_PASSWORD", "top-secret-demo-pass")
        monkeypatch.setenv("MARKET_DEMO_USER", "producer")
        monkeypatch.setattr(subprocess, "Popen", spy_popen)

        base = _free_port_block()
        worker = BuyerWorkerController(paths, broker_port=base + 1, repo_root=repo_root)
        try:
            pid = await worker.start()
            assert pid > 0
            assert "MARKET_DEMO_PASSWORD" not in captured_env
            assert "MARKET_DEMO_USER" not in captured_env
            assert captured_env["MARKET_RUN"] == "stage"
        finally:
            await worker.stop()

        # Subprocess smoke of `python -m market serve` under Luxor-shaped env vars + SIGTERM cleanup.
        # A port block can still be taken between the free-port check and serve's own bind (another suite on
        # the host), so an early exit retries on a fresh block; serve's stderr is kept for the failure message.
        attempts: list[str] = []
        proc: subprocess.Popen[bytes] | None = None
        health: dict[str, Any] | None = None
        for _attempt in range(3):
            serve_env = dict(os.environ)
            serve_env.update(env)
            serve_env["HOST"] = "127.0.0.1"
            serve_env["PORT"] = str(base)
            serve_env["MARKET_BASE_PORT"] = str(base + 1)
            err_path = tmp_path / f"serve_stderr_{_attempt}.log"
            with open(err_path, "wb") as err_file:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "market", "serve"],
                    cwd=str(repo_root),
                    env=serve_env,
                    stdout=subprocess.DEVNULL,
                    stderr=err_file,
                )
            health_url = f"http://127.0.0.1:{base}/health"
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    with urlopen(health_url, timeout=1.5) as resp:
                        health = json.loads(resp.read().decode("utf-8"))
                        break
                except Exception:
                    await asyncio.sleep(0.15)
            if health is not None:
                break
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)
            attempts.append(
                f"ports {base}-{base + PORT_BLOCK - 1}: exit {proc.returncode}; stderr tail: "
                + err_path.read_text(errors="replace")[-1500:]
            )
            proc = None
            base = _free_port_block()
        assert proc is not None and health is not None, "serve never became healthy:\n" + "\n".join(attempts)
        try:
            assert health["app"] == APP_ID
            assert health["run"] == "stage"
            assert isinstance(health["buyer_pid"], int) and health["buyer_pid"] > 0

            # Anonymous GET / returns 401 when MARKET_DEMO_PASSWORD is set.
            with pytest.raises(HTTPError) as http_exc:
                urlopen(f"http://127.0.0.1:{base}/", timeout=2.0)
            assert http_exc.value.code == 401

            # Authenticated GET / succeeds.
            auth_val = "Basic " + base64.b64encode(b"producer:top-secret-demo-pass").decode("ascii")
            req = Request(f"http://127.0.0.1:{base}/", headers={"Authorization": auth_val})
            with urlopen(req, timeout=2.0) as resp:
                assert resp.status == 200
                assert b"A2A SS Marketplace*" in resp.read()
        finally:
            proc.send_signal(signal.SIGTERM)
            exit_code = proc.wait(timeout=10.0)
            assert exit_code == 0, f"serve SIGTERM exit {exit_code}; stderr tail: " + (
                tmp_path / f"serve_stderr_{len(attempts)}.log"
            ).read_text(errors="replace")[-1500:]

    asyncio.run(_run())
