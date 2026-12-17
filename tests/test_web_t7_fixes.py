"""Regression tests for the Trail #7 review fixes (I1 orphaned children, I2 group label, I3 cutoff sync)."""

from __future__ import annotations

import asyncio
import base64
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web

import market.web as web_mod
from market.memory import resolve_run_paths
from market.peers import BuyerWorkerController
from market.web import CSRF_HEADER, CSRF_VALUE, create_web_app, serve_app
from market.wire import WireError

STATIC = Path(web_mod.__file__).resolve().parent / "static"
_SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def _spawn_sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # nosec B603
        _SLEEPER, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def _reap(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.kill()
        proc.wait(5)


class _FakeCluster:
    """Stands in for PeerCluster: owns real child processes so reaping is observable."""

    instances: list[_FakeCluster] = []

    def __init__(self, *_a: Any, **_k: Any) -> None:
        self.procs: list[subprocess.Popen[bytes]] = []
        self.stopped = False
        _FakeCluster.instances.append(self)

    async def start(self) -> dict[str, Any]:
        self.procs = [_spawn_sleeper() for _ in range(3)]
        return {}

    async def stop(self) -> None:
        self.stopped = True
        for proc in self.procs:
            if proc.poll() is None:
                proc.terminate()
                await asyncio.to_thread(proc.wait, 5)


class _FakeWorker:
    """Stands in for BuyerWorkerController with a real child process."""

    instances: list[_FakeWorker] = []
    fail_start = False

    def __init__(self, *_a: Any, **_k: Any) -> None:
        self.proc: subprocess.Popen[bytes] | None = None
        self.stopped = False
        _FakeWorker.instances.append(self)

    @property
    def cutoff(self) -> bool:
        return False

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        return {"cutoff": enabled}

    async def start(self) -> int:
        if _FakeWorker.fail_start:
            raise WireError("worker_unavailable", "Buyer worker failed startup ping.")
        self.proc = _spawn_sleeper()
        return self.proc.pid

    async def stop(self) -> None:
        self.stopped = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            await asyncio.to_thread(self.proc.wait, 5)

    async def call(self, op: str, **kwargs: Any) -> dict[str, Any]:  # pragma: no cover
        raise AssertionError("not used")

    async def restart(self) -> dict[str, Any]:  # pragma: no cover
        raise AssertionError("not used")


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch):
    _FakeCluster.instances = []
    _FakeWorker.instances = []
    _FakeWorker.fail_start = False
    monkeypatch.setattr(web_mod, "PeerCluster", _FakeCluster)
    monkeypatch.setattr(web_mod, "BuyerWorkerController", _FakeWorker)
    yield
    for c in _FakeCluster.instances:
        for p in c.procs:
            _reap(p)
    for w in _FakeWorker.instances:
        if w.proc is not None:
            _reap(w.proc)


def _paths(tmp_path: Path, run: str = "t7"):
    return resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})


# ---------------------------------------------------------------- I1


def test_backend_start_failure_stops_peer_cluster_in_on_startup(tmp_path: Path, fakes: None) -> None:
    cluster = _FakeCluster()
    _FakeWorker.fail_start = True
    worker = _FakeWorker()
    app = create_web_app(_paths(tmp_path), worker, peer_cluster=cluster)  # type: ignore[arg-type]

    async def _run() -> None:
        runner = web.AppRunner(app)
        with pytest.raises(WireError):
            await runner.setup()
        await runner.cleanup()

    asyncio.run(_run())
    assert cluster.stopped
    assert cluster.procs and all(p.poll() is not None for p in cluster.procs)


def test_serve_app_reaps_peers_when_buyer_worker_start_fails(tmp_path: Path, fakes: None) -> None:
    _FakeWorker.fail_start = True
    with pytest.raises(WireError):
        asyncio.run(serve_app(_paths(tmp_path), host="127.0.0.1", port=0, base_port=1))
    (cluster,) = _FakeCluster.instances
    assert cluster.stopped
    assert cluster.procs and all(p.poll() is not None for p in cluster.procs)


def test_serve_app_reaps_all_children_when_web_port_is_busy(tmp_path: Path, fakes: None) -> None:
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    busy_port = holder.getsockname()[1]
    try:
        with pytest.raises(OSError):
            asyncio.run(serve_app(_paths(tmp_path), host="127.0.0.1", port=busy_port, base_port=1))
    finally:
        holder.close()
    (cluster,) = _FakeCluster.instances
    (worker,) = _FakeWorker.instances
    assert cluster.stopped and worker.stopped
    assert all(p.poll() is not None for p in cluster.procs)
    assert worker.proc is not None and worker.proc.poll() is not None


def test_buyer_worker_spawn_reaps_child_when_startup_ping_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import market.peers as peers_mod

    spawned: list[subprocess.Popen[bytes]] = []
    real_popen = subprocess.Popen

    def fake_popen(_argv: Any, **kw: Any) -> subprocess.Popen[bytes]:
        proc = real_popen(_SLEEPER, **kw)  # nosec B603
        spawned.append(proc)
        return proc

    async def failing_rpc(self: Any, request: Any, *, timeout_s: float = 95.0) -> dict[str, Any]:
        raise WireError("memory_timeout", "Buyer worker request timed out.")

    monkeypatch.setattr(peers_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(BuyerWorkerController, "_rpc_unlocked", failing_rpc)
    ctrl = BuyerWorkerController(_paths(tmp_path), broker_port=1)
    try:
        with pytest.raises(WireError):
            asyncio.run(ctrl.start())
        assert spawned
        assert spawned[0].poll() is not None, "worker child left running after failed startup ping"
        assert ctrl.pid is None
    finally:
        for p in spawned:
            _reap(p)


# ---------------------------------------------------------------- I2


def test_connection_badge_discloses_group_is_from_handshake_probe() -> None:
    from market.peers import connection_badge

    badge = connection_badge("TLSv1.3", "X25519MLKEM768", "TLSv1.3", "X25519MLKEM768")
    assert badge["hop1_tls"] == "TLSv1.3" and badge["hop2_tls"] == "TLSv1.3"
    assert badge["group_source"] == "handshake_probe"
    assert "probe" in badge["label"]
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    group_text = js.split('showText("probe",', 1)[1].split(";", 1)[0]
    assert "handshake probe" in group_text
    assert "hop1_group" in group_text and "hop2_group" in group_text


# ---------------------------------------------------------------- I3


class _NoSpawnWorker(BuyerWorkerController):
    async def start(self) -> int:
        return 4242

    async def stop(self) -> None:
        return None


async def _serve(app: web.Application) -> tuple[web.AppRunner, int]:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    return runner, port


def test_api_state_reports_persisted_cutoff_after_reload(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    env = {"MARKET_DEMO_PASSWORD": "s3cret", "MARKET_ORIGIN": "https://demo.example"}
    auth = "Basic " + base64.b64encode(b"producer:s3cret").decode("ascii")

    async def _run() -> None:
        app1 = create_web_app(paths, _NoSpawnWorker(paths, broker_port=1), host="0.0.0.0", env=env)
        runner1, port1 = await _serve(app1)
        try:
            async with aiohttp.ClientSession() as s:
                base = f"http://127.0.0.1:{port1}"
                async with s.get(f"{base}/api/state") as r:
                    assert r.status == 401
                async with s.get(f"{base}/api/state", headers={"Authorization": auth}) as r:
                    assert r.status == 200
                    assert r.headers["Cache-Control"] == "no-store"
                    body = await r.json()
                    assert body["memory_connected"] is True
                async with s.post(
                    f"{base}/api/cognee-access",
                    json={"connected": False},
                    headers={
                        "Authorization": auth,
                        "Origin": "https://demo.example",
                        CSRF_HEADER: CSRF_VALUE,
                    },
                ) as r:
                    assert r.status == 200
        finally:
            await runner1.cleanup()

        # A page reload (or a full serve restart) must see the persisted cutoff.
        app2 = create_web_app(paths, _NoSpawnWorker(paths, broker_port=1), host="0.0.0.0", env=env)
        runner2, port2 = await _serve(app2)
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    f"http://127.0.0.1:{port2}/api/state", headers={"Authorization": auth}
                ) as r:
                    body = await r.json()
                    assert body["memory_connected"] is False
                    assert body["cutoff"] is True
                    assert body["app"] == web_mod.APP_ID
        finally:
            await runner2.cleanup()

    asyncio.run(_run())


def test_page_syncs_cutoff_and_waits_for_an_explicit_search() -> None:
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    startup = js.split("async function loadState()", 1)[1].split("async function search()", 1)[0]
    assert 'fetch("/api/state"' in startup and "state.memory_connected" in startup
    assert "disconnected()" in startup and "apiPost(" not in startup
    # All commands use a single error handler, including a failed recall after restart.
    assert "showFailure(action, error)" in js
    failure = js.split("function showFailure(action, error)", 1)[1].split("function controls()", 1)[0]
    assert 'code === "memory_disconnected"' in failure and "disconnected(" in failure
    assert 'run("search", search)' in js
    assert 'apiPost("/api/ask", { query:' in js
    # A chat budget rides along with the purchase; the server re-ranks with it.
    assert 'apiPost("/api/buy", { query: searched, offer_id: selected.record_id, ...narrowing(), ...shownPrice(selected) }' in js
    assert 'apiPost("/api/buy", { test_cutoff: true }' in js
