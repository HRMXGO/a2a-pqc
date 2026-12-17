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
    assert r.returncode != 0 and "already holds a correction (F1, F2 or F3)" in r.stderr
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
    assert r.returncode != 0 and "already holds a correction (F1, F2 or F3)" in r.stderr
    assert "APP_EXTRA_ENV=MARKET_RUN=demo2" in conf.read_text()


# ---------- demo4: the chat's Gemini key reaches the one file the app reads, and only that file ----------


def _bundle(home: Path, files: dict[str, str]) -> None:
    import base64
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    deploy = home / ".deploy"
    deploy.mkdir(parents=True, exist_ok=True)
    (deploy / "bundle.tgz.b64").write_text(base64.b64encode(buf.getvalue()).decode())


def _gnu_base64(tmp_path: Path) -> dict[str, str]:
    """The sandbox has GNU `base64 -d`; macOS's base64 spells it differently, so shim it for the test."""
    shim = tmp_path / "bin"
    shim.mkdir()
    b64 = shim / "base64"
    b64.write_text("#!/bin/sh\nexec python3 -c 'import base64, sys; "
                   "sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))'\n")
    b64.chmod(0o755)
    return {"PATH": f"{shim}:{os.environ['PATH']}"}


def test_unpack_links_the_private_intent_key_as_the_release_env(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = _gnu_base64(tmp_path)
    _bundle(home, {"market/__init__.py": ""})
    r = _remote(home, "unpack", env=env)
    assert r.returncode == 0, r.stderr
    assert not os.path.lexists(home / "app" / ".env")  # no key file: no link, keyword rules

    intent = home / ".deploy" / "intent.env"
    intent.write_text("GEMINI_API_KEY=test-only\n")
    intent.chmod(0o644)
    _bundle(home, {"market/__init__.py": ""})
    assert _remote(home, "unpack", env=env).returncode == 0
    link = home / "app" / ".env"
    assert link.is_symlink() and Path(os.readlink(link)) == intent
    assert stat.S_IMODE(intent.stat().st_mode) == 0o600  # tightened on every run of the script
    assert not os.path.lexists(home / "app.prev" / ".env")  # the previous release had no key
    status = _remote(home, "status", env={"APP_PORT": "9"})
    assert "chat intent key: linked" in status.stderr + status.stdout
    assert "test-only" not in status.stderr + status.stdout


def test_deploy_ships_the_gemini_key_only_to_intent_env() -> None:
    text = DEPLOY.read_text()
    strip = re.search(r"grep -vE '([^']+)' \"\$ENV_FILE\"", text)
    assert strip and "GEMINI_API_KEY" in strip.group(1)  # kept out of app.env and every process env
    assert re.search(r"grep -E '[^']*GEMINI_API_KEY[^']*' \\\n\s*\"\$ENV_FILE\" \| tail -n 1", text)
    assert '--path "$RDEPLOY/intent.env"' in text and 'chmod 600 $RDEPLOY/intent.env' in text


class _ChatClient(_FakeClient):
    HTML = ('<html><head><title>A2A SS Marketplace* · LightHouse</title><script src="/static/app.js"></script>'
            '</head><body><h1>Tell 💡House what you need.</h1><form id="chat-form"></form></body></html>')
    STATE = {"status": "ok", "app": "caption-market", "run": "demo4", "pid": 7, "cutoff": False,
             "memory_connected": True,
             "intent": {"parser": "gemini-decision-2", "label": "Gemini Decision 2", "reason": None}}

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        _FakeClient.calls.append((method, path))
        if path == "/":
            return 200, {}, self.HTML, 1.0
        if path == "/api/state":
            return 200, {}, self.STATE, 1.0
        if path == "/api/chat":
            assert set(body) == {"message"}  # a new conversation; never resolved slots or a session id
            contract = "contract" in body["message"]
            offers = ([{"seller_name": "Cedar Contracts", "record_id": "C1", "score": 100, "selected": True},
                       {"seller_name": "Willow Legal", "record_id": "W1", "score": 96}] if contract else
                      [{"seller_name": "Mint Captions", "record_id": "M1", "score": 100, "selected": True}])
            chat = {"status": "search", "intent": {"parser": {"name": "gemini-decision-2",
                                                              "label": "Gemini Decision 2", "latency_ms": 812}}}
            return 200, {}, {"status": "selected", "decision": {"product": "x", "offers": offers}, "chat": chat}, 1.0
        return super().req(method, path, body, auth)


def test_verifier_chat_page_text_and_intent_parser_steps(verifier: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(verifier, "Client", _ChatClient)
    _FakeClient.run = "demo4"
    url = "https://caption-desk-demo.example"
    prot = "--protected-runs=demo,demo2,demo3,demo4"
    assert verifier.main([prot, "--expect-run=demo4", url, "page-has:💡House", "page-lacks:feedback-form",
                          "state:gemini", "chat:I need captions for my workshop:Mint",
                          "chat:I need a contract review:Cedar,Willow"]) == 0
    assert verifier.main([prot, url, "page-has:Change my preferences"]) == 1
    assert verifier.main([prot, url, "page-lacks:chat-form"]) == 1
    assert verifier.main([prot, url, "state:keywords"]) == 1
    assert verifier.main([prot, url, "chat:I need captions:Cedar"]) == 1
    # Every check above is read-only: nothing but GETs and chat messages was sent.
    assert {p for m, p in _FakeClient.calls if m == "POST"} == {"/api/chat"}


# ---------- Grocery deploy guards (SD7, I13, F4 / AC-7) ----------


def test_run_state_reports_grocery_fields_after_checkpoint_and_f3_corrected(tmp_path: Path) -> None:
    import json

    state = tmp_path / "state"
    (tmp_path / "app" / "data").mkdir(parents=True)
    (tmp_path / "app" / "data" / "contracts.txt").write_text("C1\n")
    (tmp_path / "app" / "data" / "groceries.txt").write_text("G1\n")
    _ready(
        state / "g1",
        expected_rule_count=1,
        build_checkpoint_id="CP1",
        contract_offers_dataset_id="c1",
        contract_rules_dataset_id="c2",
        contract_expected_rule_count=1,
        grocery_offers_dataset_id="g1",
        grocery_rules_dataset_id="g2",
        grocery_expected_rule_count=1,
    )
    (state / "g1" / "groceries_loading.json").write_text("{}")
    (state / "g1" / "grocery_orders.json").write_text(json.dumps({"delivered": 2, "last_items": ["spinach"]}))

    _ready(
        state / "g2",
        expected_rule_count=1,
        build_checkpoint_id="CP1",
        grocery_offers_dataset_id="g3",
        grocery_rules_dataset_id="g4",
        grocery_expected_rule_count=2,
    )

    out1 = _remote(tmp_path, "run-state", "g1").stdout.strip()
    assert "contract_rules=1 corrected=0 checkpoint=CP1 " in out1  # SD7: existing prefix unchanged
    after_cp = out1.split("checkpoint=CP1 ", 1)[1]
    assert after_cp == "groceries_available=1 groceries_attempted=1 groceries=1 grocery_rules=1 grocery_delivered=2"

    out2 = _remote(tmp_path, "run-state", "g2").stdout.strip()
    assert "corrected=1 checkpoint=CP1 " in out2  # F3 alone counts as corrected
    assert "grocery_rules=2 grocery_delivered=0" in out2


def test_switch_run_refuses_protected_run_with_f3_or_grocery_deliveries(tmp_path: Path) -> None:
    import json

    home, cli = _fake_luxor(tmp_path)
    conf = _write_conf(
        home,
        "START_CMD=exec\\ python\\ -m\\ market\\ serve\n"
        "APP_EXTRA_ENV=MARKET_RUN=stage\n"
        "PROTECTED_RUNS=demo\\ demo5\n",
    )
    _ready(
        home / "state" / "demo",
        expected_rule_count=1,
        build_checkpoint_id="CP1",
        grocery_offers_dataset_id="go",
        grocery_rules_dataset_id="gr",
        grocery_expected_rule_count=2,
    )
    r1 = _deploy(cli, home, "switch-run", "demo")
    assert r1.returncode != 0 and "already holds a correction (F1, F2 or F3)" in r1.stderr

    _ready(
        home / "state" / "demo5",
        expected_rule_count=1,
        build_checkpoint_id="CP1",
        grocery_offers_dataset_id="go",
        grocery_rules_dataset_id="gr",
        grocery_expected_rule_count=1,
    )
    (home / "state" / "demo5" / "grocery_orders.json").write_text(json.dumps({"delivered": 1, "last_items": ["spinach"]}))
    r2 = _deploy(cli, home, "switch-run", "demo5")
    assert r2.returncode != 0 and "grocery delivery" in r2.stderr and "week 1" in r2.stderr
    assert "APP_EXTRA_ENV=MARKET_RUN=stage" in conf.read_text()


def test_bootstrap_run_uses_demo_grocery_seed_for_protected_runs_and_loads_groceries(tmp_path: Path) -> None:
    home, cli = _fake_luxor(tmp_path)
    _write_conf(
        home,
        "START_CMD=exec\\ python\\ -m\\ market\\ serve\n"
        "APP_EXTRA_ENV=MARKET_RUN=other\n"
        "PROTECTED_RUNS=demo\n",
    )
    (home / "app" / "data").mkdir(parents=True)
    (home / "app" / "data" / "contracts.txt").write_text("C1\n")
    (home / "app" / "data" / "groceries.txt").write_text("G1\n")
    (home / "venv" / "bin").mkdir(parents=True)
    log_file = home / "calls.log"
    py_shim = home / "venv" / "bin" / "python"
    py_shim.write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {log_file}\n")
    py_shim.chmod(0o755)

    r_demo = _deploy(cli, home, "bootstrap-run", "demo")
    assert r_demo.returncode == 0, r_demo.stdout + r_demo.stderr
    demo_cmds = log_file.read_text().splitlines()
    assert "-m market --run demo init --grocery-seed demo" in demo_cmds
    assert "-m market --run demo --json load-groceries" in demo_cmds
    assert demo_cmds.index("-m market --run demo --json load-groceries") < demo_cmds.index(
        "-m market --run demo --json load-build"
    )

    log_file.write_text("")
    r_stage = _deploy(cli, home, "bootstrap-run", "stage")
    assert r_stage.returncode == 0, r_stage.stdout + r_stage.stderr
    stage_cmds = log_file.read_text().splitlines()
    assert "-m market --run stage init" in stage_cmds
    assert not any("--grocery-seed demo" in cmd for cmd in stage_cmds)
    assert "-m market --run stage --json load-groceries" in stage_cmds


class _GroceryVerifyClient(_FakeClient):
    BUY_BODIES: list[Any] = []
    GROCERY_OFFERS = [
        {
            "seller_name": "Corner",
            "seller_id": "corner",
            "record_id": "G1",
            "mode": "conventional",
            "deliverable_kind": "grocery_basket",
            "quote": {"week": 1, "total": 45},
            "eligible": True,
            "selected": True,
        },
        {
            "seller_name": "Greenleaf",
            "seller_id": "greenleaf",
            "record_id": "G3",
            "mode": "organic",
            "deliverable_kind": "grocery_basket",
            "quote": {"week": 1, "total": 55},
            "eligible": True,
        },
    ]

    def req(self, method: str, path: str, body: Any = None, auth: bool = True) -> Any:
        _FakeClient.calls.append((method, path))
        if path == "/api/ask":
            if body and "grocer" in body.get("query", "").lower():
                return 200, {}, {"status": "selected", "decision": {"product": "groceries", "offers": self.GROCERY_OFFERS}}, 1.0
            return 200, {}, {"status": "selected", "decision": {"product": "captions", "offers": _SearchClient.OFFERS}}, 1.0
        if path == "/api/chat":
            return 200, {}, {
                "status": "selected",
                "decision": {"product": "groceries", "offers": self.GROCERY_OFFERS},
                "chat": {"status": "search", "intent": {"parser": {"name": "keywords", "label": "Keyword rules", "latency_ms": 0.1}}},
            }, 1.0
        if path == "/api/buy":
            _GroceryVerifyClient.BUY_BODIES.append(body)
            seller = "Corner" if body.get("offer_id") == "G1" else "Mint"
            return 200, {}, {"status": "selected", "decision": {"selected": {"seller_name": seller}}}, 1.0
        return super().req(method, path, body, auth)


def test_verifier_grocery_purchase_guard_and_shown_offers(verifier: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(verifier, "Client", _GroceryVerifyClient)
    url = "https://caption-desk-demo.example"

    shown = verifier.shown_offers(_GroceryVerifyClient.GROCERY_OFFERS)
    assert "$45 week=1" in shown and "$55 week=1" in shown and "cr" not in shown

    # F4 / AC-7: grocery purchase on protected run refused with exit 3 before any POST /api/buy (even with --allow-writes).
    _FakeClient.run = "demo"
    _FakeClient.calls = []
    _GroceryVerifyClient.BUY_BODIES = []
    assert verifier.main(["--allow-writes", url, "purchase:groceries:Corner"]) == 3
    assert _GroceryVerifyClient.BUY_BODIES == []

    # Read-only grocery chat and caption purchase still pass on protected run.
    assert verifier.main([url, "chat:Veggies and fruit for the week, under $60:Corner"]) == 0
    assert verifier.main([url, "purchase:captions:Mint"]) == 0
    assert _GroceryVerifyClient.BUY_BODIES == [{"query": "captions", "offer_id": "M1"}]

    # On non-protected run, grocery purchase requires --allow-writes, and with it sends week & total.
    _FakeClient.run = "stage"
    _GroceryVerifyClient.BUY_BODIES = []
    assert verifier.main([url, "purchase:groceries:Corner"]) == 3
    assert _GroceryVerifyClient.BUY_BODIES == []
    assert verifier.main(["--allow-writes", url, "purchase:groceries:Corner"]) == 0
    assert _GroceryVerifyClient.BUY_BODIES == [{"query": "groceries", "offer_id": "G1", "week": 1, "total": 45}]
