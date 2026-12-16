"""Offline guards for the Luxor deploy tooling (P8 review B1, I1, trail_1 I4, trail_8_9_10 I2).

The sandbox side (deploy/luxor_remote.sh) runs locally with HOME pointed at a temp dir; the operator side
(deploy/luxor_deploy.sh) runs against a fake `luxor` CLI that maps /home/tenki to that temp dir.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parent.parent
REMOTE = REPO / "deploy" / "luxor_remote.sh"
DEPLOY = REPO / "deploy" / "luxor_deploy.sh"
BASH = shutil.which("bash") or "/bin/bash"

FAKE_LUXOR = r"""#!/usr/bin/env bash
# Fake luxor CLI for tests: the "sandbox" is $FAKE_HOME on this machine.
map() { printf '%s' "${1//\/home\/tenki/$FAKE_HOME}"; }
case "$1 $2" in
  "auth token") echo token ;;
  "sandbox set") ;;
  "sandbox ports") echo '[{"port": 8000, "preview_url": "https://caption-desk-demo.example"}]' ;;
  "sandbox exec")
    shift 2
    while [ $# -gt 0 ]; do
      case $1 in
        --session) shift 2 ;;
        -c) shift; HOME=$FAKE_HOME bash -c "$(map "$*")"; exit $? ;;
        *) shift ;;
      esac
    done ;;
  "sandbox write")
    shift 2; path=""; data=""; file=""
    while [ $# -gt 0 ]; do
      case $1 in
        --path) path=$(map "$2"); shift 2 ;;
        --data) data=$2; shift 2 ;;
        --data-file) file=$2; shift 2 ;;
        *) shift ;;
      esac
    done
    mkdir -p "$(dirname "$path")"
    if [ -n "$file" ]; then cp "$file" "$path"; else printf '%s' "$data" >"$path"; fi ;;
  *) echo "fake luxor: unsupported: $*" >&2; exit 9 ;;
esac
"""


def _remote(home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    run_env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    run_env.update(env or {})
    return subprocess.run([BASH, str(REMOTE), *args], env=run_env, capture_output=True, text=True, timeout=60)


def _write_conf(home: Path, text: str) -> Path:
    conf = home / ".deploy" / "app.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(text)
    return conf


# ---------- B1: feedback can never be written into a protected (demo) run by tooling ----------


def test_remote_run_refuses_feedback_on_protected_run(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    _write_conf(tmp_path, "APP_EXTRA_ENV=MARKET_RUN=demo\n")
    r = _remote(tmp_path, "run", "true", "feedback", env={"ALLOW_WRITES": "1"})
    assert r.returncode == 3
    assert "protected run 'demo'" in r.stdout


def test_remote_run_refuses_feedback_via_run_flag_and_without_allow_writes(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    _write_conf(tmp_path, "APP_EXTRA_ENV=MARKET_RUN=stage\n")
    # --run demo targets the protected run even while stage is served.
    r = _remote(tmp_path, "run", "true", "--run", "demo", "feedback", env={"ALLOW_WRITES": "1"})
    assert r.returncode == 3 and "protected run 'demo'" in r.stdout
    # An unprotected run still needs the explicit ALLOW_WRITES=1.
    r = _remote(tmp_path, "run", "true", "feedback")
    assert r.returncode == 3 and "ALLOW_WRITES=1" in r.stdout
    r = _remote(tmp_path, "run", "true", "feedback", env={"ALLOW_WRITES": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    # Non-writing commands on the demo run are untouched by the guard.
    r = _remote(tmp_path, "run", "true", "--run", "demo", "init")
    assert r.returncode == 0, r.stdout + r.stderr


def _load_verifier() -> Any:
    spec = importlib.util.spec_from_file_location("luxor_verify_app", REPO / "deploy" / "luxor_verify_app.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeClient:
    run = "demo"
    calls: list[tuple[str, str]] = []

    def __init__(self, *_a: Any) -> None:
        pass

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        _FakeClient.calls.append((method, path))
        if path == "/health":
            return 200, {}, {"status": "ok", "app": "caption-market", "run": _FakeClient.run}, 1.0
        if path == "/api/buy":
            return 200, {}, {"status": "selected", "decision": {"selected": {"seller_name": "Mint"}}}, 1.0
        return 200, {}, {"status": "ok"}, 1.0


@pytest.fixture()
def verifier(monkeypatch: pytest.MonkeyPatch) -> Any:
    mod = _load_verifier()
    monkeypatch.setattr(mod, "Client", _FakeClient)
    monkeypatch.setattr(mod, "load_creds", lambda _p: ("producer", "x"))
    _FakeClient.calls = []
    return mod


@pytest.mark.parametrize("step", ["feedback", "cut", "restore"])
def test_verifier_refuses_write_steps_on_demo_even_with_allow_writes(verifier: Any, step: str) -> None:
    _FakeClient.run = "demo"
    rc = verifier.main(["--allow-writes", "https://caption-desk-demo.example", "anon", step])
    assert rc == 3
    assert all(method == "GET" for method, _ in _FakeClient.calls), _FakeClient.calls  # nothing posted


def test_verifier_write_steps_need_allow_writes_on_rehearsal_run(verifier: Any) -> None:
    _FakeClient.run = "stage"
    assert verifier.main(["https://caption-desk-demo.example", "feedback"]) == 3
    assert not any(method == "POST" for method, _ in _FakeClient.calls)
    assert verifier.main(["--allow-writes", "https://caption-desk-demo.example", "feedback"]) == 0


def test_verifier_demo_read_only_steps_and_expect_run(verifier: Any) -> None:
    _FakeClient.run = "demo"
    assert verifier.main(["--expect-run=demo", "https://caption-desk-demo.example", "buy:Mint"]) == 0
    assert verifier.main(["--expect-run=demo", "https://caption-desk-demo.example", "buy:Pine"]) == 1
    _FakeClient.run = "stage"
    assert verifier.main(["--expect-run=demo", "https://caption-desk-demo.example", "buy:Mint"]) == 1


def test_verifier_requires_https(verifier: Any) -> None:
    assert verifier.main(["http://caption-desk-demo.example", "anon"]) == 2
    assert verifier.main(["file:///etc/passwd", "anon"]) == 2
    assert _FakeClient.calls == []


# ---------- I1: restart/rollback from a fresh shell keep the saved app config ----------


def _fake_luxor(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "sandbox_home"
    home.mkdir()
    cli = tmp_path / "luxor"
    cli.write_text(FAKE_LUXOR)
    cli.chmod(0o755)
    return home, cli


def _deploy(cli: Path, home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    run_env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "LUXOR": str(cli),
               "FAKE_HOME": str(home)}
    run_env.update(env or {})
    return subprocess.run([BASH, str(DEPLOY), *args], env=run_env, capture_output=True, text=True, timeout=120)


def test_config_from_fresh_shell_keeps_saved_app(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(
        home,
        "START_CMD=exec\\ python\\ -m\\ market\\ serve\nAPP_EXTRA_ENV=MARKET_RUN=demo\nEXPECT_APP=caption-market\n",
    )
    r = _deploy(cli, home, "config")  # no START_CMD/APP_EXTRA_ENV in this shell
    assert r.returncode == 0, r.stdout + r.stderr
    saved = conf.read_text()
    assert "START_CMD=exec\\ python\\ -m\\ market\\ serve" in saved
    assert "APP_EXTRA_ENV=MARKET_RUN=demo" in saved
    assert "PUBLIC_ORIGIN=https://caption-desk-demo.example" in saved
    assert "run=demo" in r.stderr


def test_config_changes_only_keys_set_explicitly(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(home, "START_CMD=exec\\ python\\ -m\\ market\\ serve\nAPP_EXTRA_ENV=MARKET_RUN=stage\n")
    r = _deploy(cli, home, "config", env={"APP_EXTRA_ENV": "MARKET_RUN=demo"})
    assert r.returncode == 0, r.stdout + r.stderr
    saved = conf.read_text()
    assert "APP_EXTRA_ENV=MARKET_RUN=demo" in saved
    assert "START_CMD=exec\\ python\\ -m\\ market\\ serve" in saved


def test_smoke_app_needs_explicit_smoke_flag(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(home, "APP_EXTRA_ENV=MARKET_RUN=demo\n")  # no START_CMD saved: would serve smoke app
    before = conf.read_text()
    r = _deploy(cli, home, "restart")
    assert r.returncode != 0
    assert "smoke app would replace the real app" in r.stderr
    assert conf.read_text() == before  # nothing committed, nothing started
    assert not (home / ".deploy" / "supervisor.pid").exists()


# ---------- trail_8_9_10 I2: recovery for a run left unusable by a failed load/feedback ----------


def test_reset_run_moves_state_aside_and_never_deletes(tmp_path: Path) -> None:
    state = tmp_path / "state"
    for d in ("demo", "cognee/system/demo", "cognee/data/demo"):
        (state / d).mkdir(parents=True)
        (state / d / "marker.txt").write_text("keep me")
    _write_conf(tmp_path, "APP_EXTRA_ENV=MARKET_RUN=stage\n")
    r = _remote(tmp_path, "reset-run", "demo")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moved 3 dir(s) aside" in r.stdout
    assert not (state / "demo").exists()
    moved = sorted(p.name for p in state.iterdir() if p.name.startswith("demo."))
    assert len(moved) == 1 and moved[0].startswith("demo.reset-")
    assert (state / moved[0] / "marker.txt").read_text() == "keep me"


def test_reset_run_refuses_the_served_running_run_and_bad_names(tmp_path: Path) -> None:
    _write_conf(tmp_path, "APP_EXTRA_ENV=MARKET_RUN=demo\n")
    (tmp_path / ".deploy" / "supervisor.pid").write_text(str(os.getpid()))  # a live pid: "running"
    r = _remote(tmp_path, "reset-run", "demo")
    assert r.returncode == 3 and "served run" in r.stdout
    assert _remote(tmp_path, "reset-run", "../etc").returncode == 2


def test_remote_deploy_dir_is_owner_only(tmp_path: Path) -> None:
    _remote(tmp_path, "conf-show")
    mode = stat.S_IMODE((tmp_path / ".deploy").stat().st_mode)
    assert mode == 0o700


# ---------- trail_1 I4: the public repo carries no live preview URL or Luxor sandbox/workspace id ----------

PREVIEW_HOST_RE = re.compile(rb"[a-z0-9]{16,}--[a-z0-9-]+\.[a-z0-9-]+\.sb\.(?:luxor|tenki)\.sh")
LUXOR_ID_RE = re.compile(
    rb"(?i)(?:sandbox|session|workspace)[^\n]{0,60}?\b[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)


def test_no_live_preview_url_or_luxor_ids_in_tracked_files() -> None:
    files = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.split(b"\0")
    offenders = []
    for rel in filter(None, files):
        path = REPO / rel.decode()
        if not path.is_file():
            continue
        data = path.read_bytes()
        for rx, what in ((PREVIEW_HOST_RE, "preview URL"), (LUXOR_ID_RE, "Luxor id")):
            m = rx.search(data)
            if m:
                offenders.append(f"{rel.decode()}@{m.start()} ({what})")
    assert offenders == [], offenders


def test_guard_patterns_catch_the_real_shapes() -> None:
    assert PREVIEW_HOST_RE.search(b"https://" + b"a" * 32 + b"--abcdef.us.sb.luxor.sh/health")
    # Built at runtime so this file never contains a matching id itself (it is scanned too).
    assert LUXOR_ID_RE.search(b"| Sandbox | id `" + b"01a27b00-0000-" + b"7000-8000-000000000000`")
    assert not PREVIEW_HOST_RE.search(b"https://caption-desk-demo.example")


# ---------- run-state: switch-run/bootstrap-run read the app's own markers ----------


def _ready(run_dir: Path, **fields: Any) -> None:
    import json

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "crypto").mkdir(exist_ok=True)
    (run_dir / "loading.json").write_text("{}")
    (run_dir / "ready.json").write_text(json.dumps(fields))


def test_run_state_reports_loaded_built_and_corrected(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _ready(state / "demo", expected_rule_count=1, build_checkpoint_id="CP1")
    _ready(state / "stage", expected_rule_count=2, build_checkpoint_id="CP1")
    (state / "broken").mkdir(parents=True)
    (state / "broken" / "loading.json").write_text("{}")  # a load that died before ready.json
    demo = _remote(tmp_path, "run-state", "demo").stdout
    assert "loaded=1 built=1 rules=1" in demo and "corrected=0 checkpoint=CP1" in demo
    stage = _remote(tmp_path, "run-state", "stage").stdout
    assert "rules=2" in stage and "corrected=1" in stage
    broken = _remote(tmp_path, "run-state", "broken").stdout
    assert "load_attempted=1 loaded=0 built=0" in broken
    assert "initialized=0 load_attempted=0 loaded=0" in _remote(tmp_path, "run-state", "fresh").stdout


def test_switch_run_refuses_unbuilt_or_corrected_protected_run(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(home, "START_CMD=exec\\ python\\ -m\\ market\\ serve\nAPP_EXTRA_ENV=MARKET_RUN=stage\n")
    _ready(home / "state" / "demo", expected_rule_count=2, build_checkpoint_id="CP1")  # corrected demo
    r = _deploy(cli, home, "switch-run", "demo")
    assert r.returncode != 0 and "already holds a correction (F1 or F2)" in r.stderr
    r = _deploy(cli, home, "switch-run", "rehearsal")  # never loaded
    assert r.returncode != 0 and "not loaded and built" in r.stderr
    assert "APP_EXTRA_ENV=MARKET_RUN=stage" in conf.read_text()  # served run unchanged
    assert not (home / ".deploy" / "supervisor.pid").exists()


def test_bootstrap_run_refuses_a_run_that_had_a_load_attempt(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    _write_conf(home, "START_CMD=exec\\ python\\ -m\\ market\\ serve\nAPP_EXTRA_ENV=MARKET_RUN=stage\n")
    (home / "state" / "demo").mkdir(parents=True)
    (home / "state" / "demo" / "loading.json").write_text("{}")
    r = _deploy(cli, home, "bootstrap-run", "demo")
    assert r.returncode != 0 and "already had a load attempt" in r.stderr


class _SearchClient(_FakeClient):
    OFFERS = [
        {"seller_name": "Mint Captions", "record_id": "M1", "mode": "basic", "credits": 2, "score": 90,
         "eligible": True, "selected": True},
        {"seller_name": "Pine Captions", "record_id": "P2", "mode": "basic", "credits": 3, "score": 80,
         "eligible": True},
        {"seller_name": "Oak Captions", "record_id": "O1", "mode": "speakers", "credits": 5, "score": 10},
    ]

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        _FakeClient.calls.append((method, path))
        if path == "/api/ask":
            if body and "boba" in body.get("query", ""):
                return 200, {}, {"status": "empty", "offers": []}, 1.0
            return 200, {}, {"status": "selected", "decision": {"product": "captions", "offers": self.OFFERS}}, 1.0
        if path == "/api/buy":
            assert body == {"query": "captions", "offer_id": "M1"}
            return 200, {}, {"status": "selected", "decision": {"selected": {"seller_name": "Mint Captions"}}}, 1.0
        return super().req(method, path, body, auth)


def test_verifier_search_and_purchase_steps_are_read_only_and_checked(verifier: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(verifier, "Client", _SearchClient)
    _FakeClient.run = "demo"
    url = "https://caption-desk-demo.example"
    assert verifier.main(["--expect-run=demo", url, "search:captions:Mint,Pine,Oak"]) == 0
    assert verifier.main([url, "search:captions:Mint,Harbor"]) == 1
    assert verifier.main([url, "search:boba tea nearby:none"]) == 0
    assert verifier.main([url, "search:captions:none"]) == 1
    assert verifier.main([url, "purchase:captions:Mint"]) == 0
    assert verifier.main([url, "purchase:captions:Pine"]) == 1


class _PageClient(_FakeClient):
    HTML = '<html><head><title>A2A SS Marketplace</title><link href="/static/style.css"></head></html>'

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        _FakeClient.calls.append((method, path))
        if path == "/":
            return 200, {"content-security-policy": "default-src 'self'"}, self.HTML, 1.0
        if path.startswith("/static/"):
            return 200, {}, "", 1.0
        return super().req(method, path, body, auth)


def test_verifier_page_title_is_not_hard_coded(verifier: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(verifier, "Client", _PageClient)
    _FakeClient.run = "demo"
    url = "https://caption-desk-demo.example"
    assert verifier.main([url, "page"]) == 0
    assert verifier.main(["--expect-title=A2A SS Marketplace", url, "page"]) == 0
    assert verifier.main(["--expect-title=Caption Desk", url, "page"]) == 1
    assert verifier.main(["--expect-app=other-app", url, "anon"]) == 1


def test_run_state_reports_contract_memory_and_f2_as_corrected(tmp_path: Path) -> None:
    state = tmp_path / "state"
    (tmp_path / "app" / "data").mkdir(parents=True)
    (tmp_path / "app" / "data" / "contracts.txt").write_text("C1\n")
    _ready(state / "demo3", expected_rule_count=1, build_checkpoint_id="CP1",
           contract_offers_dataset_id="x", contract_rules_dataset_id="y", contract_expected_rule_count=1)
    (state / "demo3" / "contracts_loading.json").write_text("{}")
    _ready(state / "demo4", expected_rule_count=1, build_checkpoint_id="CP1",
           contract_offers_dataset_id="x", contract_rules_dataset_id="y", contract_expected_rule_count=2)
    out = _remote(tmp_path, "run-state", "demo3").stdout
    assert "contracts_available=1 contracts_attempted=1 contracts=1 contract_rules=1 corrected=0" in out
    out4 = _remote(tmp_path, "run-state", "demo4").stdout
    assert "contract_rules=2 corrected=1" in out4  # F2 alone counts as corrected


def test_switch_run_refuses_protected_run_with_f2_correction(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(home, "START_CMD=exec\\ python\\ -m\\ market\\ serve\nAPP_EXTRA_ENV=MARKET_RUN=demo2\n"
                             "PROTECTED_RUNS=demo\\ demo2\\ demo3\n")
    _ready(home / "state" / "demo3", expected_rule_count=1, build_checkpoint_id="CP1",
           contract_offers_dataset_id="x", contract_rules_dataset_id="y", contract_expected_rule_count=2)
    r = _deploy(cli, home, "switch-run", "demo3")
    assert r.returncode != 0 and "already holds a correction (F1 or F2)" in r.stderr
    assert "APP_EXTRA_ENV=MARKET_RUN=demo2" in conf.read_text()
