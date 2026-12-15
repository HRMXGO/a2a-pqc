"""Regression tests for the final review round.

- trail_8_9_10 I1: the CLI catch-all must say on stderr which exception class
  stopped `serve` (or any other command), without message text or paths.
- trail_14_to_18 I1: `feedback` runs recall + write + verified recall + graph
  recall per dataset; its worker timeout must cover the whole chain.
- trail_14_to_18 I2: peers started by `serve` exit when their parent dies, so a
  supervisor restart can bind the same ports instead of looping on port_busy.
"""

from __future__ import annotations

import asyncio
import os
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

import pytest

import market.peers as peers_mod
from market.memory import READ_TIMEOUT_S, WRITE_TIMEOUT_S, resolve_run_paths
from market.peers import BuyerWorkerController, PeerCluster, watch_parent
from market.wire import WireError

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- trail_8_9_10 I1 -------------------------------------------------------


def test_cli_startup_failure_names_exception_class_on_stderr_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import market.__main__ as cli

    async def _boom(*_a: Any, **_k: Any) -> Any:
        raise OSError(48, "address already in use /Users/someone/.env sk-ant-not-a-key")

    monkeypatch.setattr(cli, "_dispatch_async", _boom)
    code = cli.run_cli(["--json", "serve"])
    captured = capsys.readouterr()
    assert code == 1
    # The payload stays generic.
    assert '"internal_error"' in captured.out
    assert "OSError" not in captured.out
    # The supervisor log (stderr) gets the class, never the text or paths.
    assert "internal_error (OSError)" in captured.err
    for leak in ("address already in use", "/Users/someone", "sk-ant-", "Traceback"):
        assert leak not in captured.err
        assert leak not in captured.out


# --- trail_14_to_18 I1 -----------------------------------------------------


def test_feedback_timeout_covers_the_whole_mutation_chain(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="fbto", env={"APP_STATE_DIR": str(tmp_path / "st")})
    ctl = BuyerWorkerController(paths, broker_port=1)
    # recall + write + verified recall + one graph recall per dataset (2).
    chain = READ_TIMEOUT_S + WRITE_TIMEOUT_S + READ_TIMEOUT_S + 2 * READ_TIMEOUT_S
    assert ctl.timeout_for("feedback") > chain
    # Read-only ops keep the shorter limit.
    assert ctl.timeout_for("ask") == pytest.approx(125.0)
    assert ctl.timeout_for("buy") == pytest.approx(125.0)
    assert ctl.timeout_for("ask_build") == pytest.approx(125.0)


_SLOW_FEEDBACK_WORKER = """
import asyncio, sys
from market.peers import run_buyer_worker_loop

class SlowService:
    async def ask(self):
        await asyncio.sleep(float(sys.argv[3]))
        return {"stale": "ask"}

    async def feedback(self, mode, cap):
        await asyncio.sleep(float(sys.argv[3]))
        return {"status": "selected", "mode": mode, "cap": cap}

asyncio.run(run_buyer_worker_loop(int(sys.argv[1]), int(sys.argv[2]), SlowService()))
"""


class _SlowWorker(BuyerWorkerController):
    def __init__(self, *args: Any, script: Path, sleep_s: float, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._script = script
        self._sleep_s = sleep_s

    def _worker_argv(self, req_fd: int, resp_fd: int) -> list[str]:
        return [sys.executable, str(self._script), str(req_fd), str(resp_fd), str(self._sleep_s)]


def test_slow_feedback_is_not_killed_at_the_read_timeout(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="fbslow", env={"APP_STATE_DIR": str(tmp_path / "st")})
    script = tmp_path / "slow_feedback_worker.py"
    script.write_text(_SLOW_FEEDBACK_WORKER, encoding="utf-8")

    async def _run() -> None:
        worker = _SlowWorker(
            paths,
            broker_port=1,
            repo_root=REPO_ROOT,
            extra_env={"PYTHONPATH": str(REPO_ROOT)},
            script=script,
            sleep_s=1.0,
            rpc_timeout_s=0.3,
            mutating_rpc_timeout_s=10.0,
        )
        try:
            pid1 = await worker.start()
            res = await worker.call("feedback", mode="speakers", cap=5)
            assert res["status"] == "selected"
            # Same worker: it was allowed to finish, not killed mid-mutation.
            assert worker.pid == pid1
            # A read past the read limit still times out and recycles the worker.
            with pytest.raises(WireError) as exc:
                await worker.call("ask")
            assert exc.value.code == "memory_timeout"
        finally:
            await worker.stop()

    asyncio.run(_run())


# --- trail_14_to_18 I2 -----------------------------------------------------


def test_watch_parent_stops_when_parent_changes() -> None:
    async def _run() -> None:
        stop = asyncio.Event()
        # A parent pid that is not ours: the watcher must stop the peer.
        await asyncio.wait_for(watch_parent(os.getppid() + 999_999, stop, interval_s=0.05), 2.0)
        assert stop.is_set()

        stop2 = asyncio.Event()
        task = asyncio.create_task(watch_parent(os.getppid(), stop2, interval_s=0.05))
        await asyncio.sleep(0.3)
        assert not stop2.is_set() and not task.done()
        stop2.set()
        await asyncio.wait_for(task, 2.0)

    asyncio.run(_run())


def test_peer_cluster_passes_its_pid_to_every_peer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = resolve_run_paths(run="ppid", env={"APP_STATE_DIR": str(tmp_path / "st")})
    seen: list[list[str]] = []

    def _fake_popen(argv: list[str], **_k: Any) -> Any:
        seen.append(list(argv))
        raise OSError("stop after recording argv")

    monkeypatch.setattr(peers_mod.subprocess, "Popen", _fake_popen)
    cluster = PeerCluster(paths, base_port=1, repo_root=REPO_ROOT)
    with pytest.raises(OSError):
        asyncio.run(cluster.start())
    assert seen, "no peer was spawned"
    for argv in seen:
        i = argv.index("--parent-pid")
        assert argv[i + 1] == str(os.getpid())


def test_peer_exits_when_parent_is_killed(tmp_path: Path) -> None:
    """A peer whose parent died must not keep holding its port."""
    code = (
        "import asyncio, os, signal, sys\n"
        "from market.peers import watch_parent\n"
        "async def main():\n"
        "    stop = asyncio.Event()\n"
        "    await asyncio.wait_for(watch_parent(int(sys.argv[1]), stop, interval_s=0.05), 10)\n"
        "asyncio.run(main())\n"
    )
    # Middle process spawns the child with its own pid as parent, then dies.
    middle = (
        "import subprocess, sys, os\n"
        f"p = subprocess.Popen([sys.executable, '-c', {code!r}, str(os.getpid())], "
        "stdout=subprocess.PIPE)\n"
        "print(p.pid, flush=True)\n"
        "os._exit(0)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    out = subprocess.run(  # nosec B603
        [sys.executable, "-c", middle], capture_output=True, text=True, env=env, timeout=20
    )
    child_pid = int(out.stdout.strip())
    deadline = asyncio.run(_wait_gone(child_pid, 5.0))
    assert deadline, "orphaned peer kept running after its parent died"


async def _wait_gone(pid: int, limit_s: float) -> bool:
    loop = asyncio.get_running_loop()
    end = loop.time() + limit_s
    while loop.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        await asyncio.sleep(0.05)
    return False


# --- decision checkpoint (trail_8_9_10 I3, trail_1 I3) -------------------


def test_build_decision_cites_the_orjson_decision_checkpoint() -> None:
    from market.memory import parse_build_excerpt

    raw = (REPO_ROOT / "data" / "build_decision.txt").read_text(encoding="utf-8")
    cid, text = parse_build_excerpt(raw)
    assert cid == "01M9XVCCJDESHFF8V6NTQWWMRK"
    for must in ("cc12135", "DLT_USE_JSON", "simplejson", "orjson", "fastapi", "import cognee"):
        assert must in text
    for stale in ("01M9XPYBVCY5ZFYDPGT8AR18EP", "01M9XPZNB47866NTK3HW3EGTJF"):
        assert stale not in raw
