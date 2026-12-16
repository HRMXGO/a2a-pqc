"""Safe error contract: reason codes, HTTP status classes and no leaked details."""

from __future__ import annotations

import ast
import json
import asyncio
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from market.buyer import (
    _ERROR_STATUS_MAP,
    EvidenceError,
    error_http_status,
    render_webvtt,
    validate_webvtt,
)
from market.memory import resolve_run_paths
from market.web import CSRF_HEADER, CSRF_VALUE, create_web_app

REPO_ROOT = Path(__file__).resolve().parent.parent
_ERROR_CALLS = ("MemoryError", "EvidenceError", "WireError", "SessionStoreError", "error_payload", "_json_error")

# Intended status for every reason code (v2.1:150): invalid input 400, busy or
# ineligible 409, invalid peer 502, memory or local service unavailable 503,
# timeout 504. A new code must be classified here and in _ERROR_STATUS_MAP.
INTENDED_STATUS: dict[str, int] = {
    # Invalid client or operator input.
    "bad_request": 400,
    "invalid_session": 400,
    "invalid_note": 400,
    # A note the conversation doesn't have.
    "note_not_found": 404,
    "pin_not_found": 404,
    "note_not_usable": 409,
    "offer_changed": 409,
    "invalid_feedback": 400,
    "invalid_run_name": 400,
    "invalid_build_excerpt": 400,
    "invalid_seed_files": 400,
    "missing_build_excerpt": 400,
    "auth_required": 400,
    "invalid_role": 400,
    "invalid_order_body": 400,
    "invalid_headers": 400,
    "unauthorized": 401,
    "forbidden_origin": 403,
    "missing_csrf_header": 403,
    # Busy, ineligible or conflicting state.
    "memory_busy": 409,
    "no_eligible_seller": 409,
    "already_loaded": 409,
    "too_many_corrections": 409,
    "already_initialized": 409,
    "store_not_clean": 409,
    # Invalid peer: seller, relay, A2A, envelope or receipt content.
    "peer_error": 502,
    "peer_exited": 502,
    "port_busy": 502,
    "invalid_receipt": 502,
    "seller_declined": 502,
    "invalid_vtt": 502,
    "invalid_card": 502,
    "tls_error": 502,
    "tls_probe_failed": 502,
    "invalid_json": 502,
    "duplicate_json_key": 502,
    "invalid_utf8": 502,
    "payload_too_large": 502,
    "invalid_rpc": 502,
    "invalid_envelope": 502,
    "invalid_header": 502,
    "invalid_base64": 502,
    "invalid_nonce": 502,
    "invalid_ciphertext": 502,
    "auth_failed": 502,
    "seller_mismatch": 502,
    "direction_mismatch": 502,
    "epoch_mismatch": 502,
    "order_mismatch": 502,
    "replayed_nonce": 502,
    # Memory or local buyer service unavailable (fail closed).
    "memory_unavailable": 503,
    "memory_disconnected": 503,
    "memory_write_failed": 503,
    "not_loaded": 503,
    "invalid_readiness": 503,
    "provider_drift": 503,
    "dataset_isolation_error": 503,
    "missing_api_key": 503,
    "unsafe_env": 503,
    "build_memory_unavailable": 503,
    "graph_unverified": 503,
    "unexpected_dataset": 503,
    "invalid_chunk_entry": 503,
    "malformed_evidence": 503,
    "forbidden_marker": 503,
    "incomplete_evidence": 503,
    "unexpected_evidence": 503,
    "conflicting_evidence": 503,
    "invalid_rule_cap": 503,
    "worker_unavailable": 503,
    "session_unavailable": 503,
    "reason_not_saved": 503,
    "session_write_failed": 503,
    "note_failed": 503,
    "rating_failed": 503,
    "restart_failed": 503,
    "not_initialized": 503,
    "invalid_keys": 503,
    "invalid_key": 503,
    "invalid_certificate": 503,
    "tls_leaf_expired": 503,
    "tls_leaf_expiring": 503,
    # Timeouts.
    "memory_timeout": 504,
    "peer_timeout": 504,
    # Internal.
    "internal_error": 500,
    "not_implemented": 501,
}


def _raised_codes() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted((REPO_ROOT / "market").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            first = node.args[0]
            if (
                name in _ERROR_CALLS
                and isinstance(first, ast.Constant)
                and isinstance(first.value, str)
            ):
                found.setdefault(first.value, []).append(f"{path.name}:{node.lineno}")
    return found


def test_every_raised_code_has_its_intended_status_class() -> None:
    raised = _raised_codes()
    assert "invalid_vtt" in raised and "missing_build_excerpt" in raised

    unclassified = sorted(set(raised) - set(INTENDED_STATUS))
    assert unclassified == [], f"classify these codes: {unclassified}"

    unmapped = sorted(code for code in raised if code not in _ERROR_STATUS_MAP)
    assert unmapped == [], f"codes falling back to the default status: {unmapped}"

    assert set(_ERROR_STATUS_MAP) == set(INTENDED_STATUS)
    wrong = {
        code: (error_http_status(code), want)
        for code, want in INTENDED_STATUS.items()
        if error_http_status(code) != want
    }
    assert wrong == {}


def test_invalid_vtt_is_bad_peer_and_operator_input_is_400() -> None:
    assert error_http_status("invalid_vtt") == 502
    assert error_http_status("invalid_receipt") == 502
    assert error_http_status("missing_build_excerpt") == 400


def test_invalid_caption_mode_raises_safe_evidence_error() -> None:
    with pytest.raises(EvidenceError) as exc_validate:
        validate_webvtt(render_webvtt("basic"), "deluxe")
    assert exc_validate.value.code == "bad_request"

    with pytest.raises(EvidenceError) as exc_render:
        render_webvtt("deluxe")
    assert exc_render.value.code == "bad_request"


class _StubBackend:
    """Minimal BuyerBackend whose operations raise a configured exception."""

    def __init__(self, exc: BaseException | None = None) -> None:
        self.exc = exc
        self.calls: list[str] = []

    @property
    def cutoff(self) -> bool:
        return False

    @property
    def pid(self) -> int | None:
        return 4242

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        return {"cutoff": enabled, "status": "connected", "message": "Memory connected"}

    async def start(self) -> int:
        return 4242

    async def stop(self) -> None:
        return None

    async def call(self, op: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(op)
        if self.exc is not None:
            raise self.exc
        return {"status": "ok", "pid": 4242}

    async def restart(self) -> dict[str, Any]:
        if self.exc is not None:
            raise self.exc
        return {"status": "restarted", "old_pid": 4242, "new_pid": 4243, "cutoff": False}


_WEB_PORT = 8000
_OK_HEADERS = {
    "Content-Type": "application/json",
    "Origin": f"http://127.0.0.1:{_WEB_PORT}",
    CSRF_HEADER: CSRF_VALUE,
}


def _post_all(
    tmp_path: Path,
    backend: _StubBackend,
    requests: list[tuple[str, bytes]],
) -> list[tuple[int, dict[str, Any], str]]:
    paths = resolve_run_paths(run="errweb", env={"APP_STATE_DIR": str(tmp_path / "st")})

    async def _run() -> list[tuple[int, dict[str, Any], str]]:
        app = create_web_app(paths, backend, host="127.0.0.1", port=_WEB_PORT, env={})
        out: list[tuple[int, dict[str, Any], str]] = []
        async with TestClient(TestServer(app)) as client:
            for route, body in requests:
                resp = await client.post(route, data=body, headers=_OK_HEADERS)
                text = await resp.text()
                out.append((resp.status, await resp.json(), text))
        return out

    return asyncio.run(_run())


def test_web_malformed_request_body_is_400_not_peer_or_memory_status(tmp_path: Path) -> None:
    backend = _StubBackend()
    results = _post_all(
        tmp_path,
        backend,
        [
            ("/api/ask", b"{not json"),
            ("/api/ask", b'{"a": 1, "a": 2}'),
            ("/api/feedback", b"\xff\xfe"),
        ],
    )
    for status, payload, _text in results:
        assert status == 400
        assert payload["reason_code"] == "bad_request"
        assert payload["http_status"] == 400
    # Only the startup check of the pinned notes reached the backend: no malformed body did.
    assert backend.calls == ["pins_truth"]


def test_web_peer_output_errors_are_502(tmp_path: Path) -> None:
    results = _post_all(
        tmp_path,
        _StubBackend(EvidenceError("invalid_vtt", "Returned WebVTT cues do not match.")),
        [("/api/buy", b"{}")],
    )
    status, payload, _text = results[0]
    assert status == 502
    assert payload["reason_code"] == "invalid_vtt"


# --- I2: no tracebacks, paths or exception text; safe codes and exit 1 -------


def _cli(argv: list[str], factory: Any, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    from market.__main__ import run_cli

    code = run_cli(argv, adapter_factory=factory)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def _assert_safe(output: str, *leaks: str) -> None:
    assert "Traceback" not in output
    for leak in leaks:
        assert leak not in output


def test_cli_unreadable_seed_files_give_safe_invalid_seed_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from market.memory import MemoryAdapter
    from tests.test_memory import FakeCogneeSDK, _write_seed_files

    offers, brief = _write_seed_files(tmp_path)
    missing = tmp_path / "secret-dir" / "nope.txt"
    a_dir = tmp_path / "a-directory"
    a_dir.mkdir()
    not_utf8 = tmp_path / "latin1.txt"
    not_utf8.write_bytes(b"M1 Mint offers basic WebVTT for 2 credits.\xff\n")

    for i, bad in enumerate((missing, a_dir, not_utf8)):
        paths = resolve_run_paths(run=f"seed{i}", env={"APP_STATE_DIR": str(tmp_path / f"st{i}")})
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk)
        code, out = _cli(
            ["--json", "load", "--offers", str(bad), "--brief", str(brief)],
            lambda _r: adapter,
            capsys,
        )
        assert code == 1
        _assert_safe(out, str(bad), str(tmp_path))
        payload = json.loads(out)
        assert payload["reason_code"] == "invalid_seed_files"
        assert payload["http_status"] == 400
        assert sdk.remember_calls == []
        assert not paths.ready_file.exists()

    # Human output is safe too.
    paths = resolve_run_paths(run="seedh", env={"APP_STATE_DIR": str(tmp_path / "sth")})
    adapter = MemoryAdapter(paths, sdk=FakeCogneeSDK())
    code, out = _cli(["load", "--offers", str(missing), "--brief", str(brief)], lambda _r: adapter, capsys)
    assert code == 1 and "invalid_seed_files" in out
    _assert_safe(out, str(missing))
    assert offers.is_file()


def test_cli_unreadable_build_excerpt_gives_safe_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from market.memory import MemoryAdapter
    from tests.test_memory import FakeCogneeSDK, _write_seed_files

    offers, brief = _write_seed_files(tmp_path)
    not_utf8 = tmp_path / "build-latin1.txt"
    not_utf8.write_bytes(b"CHECKPOINT 01M9XPYBVCY5ZFYDPGT8AR18EP: caf\xe9 decision text\n")
    a_dir = tmp_path / "build-dir"
    a_dir.mkdir()

    for i, (excerpt, want) in enumerate(
        ((not_utf8, "invalid_build_excerpt"), (a_dir, "missing_build_excerpt"))
    ):
        paths = resolve_run_paths(run=f"bx{i}", env={"APP_STATE_DIR": str(tmp_path / f"bst{i}")})
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=excerpt)
        asyncio.run(adapter.load_seeds(offers, brief))
        remembered = len(sdk.remember_calls)
        code, out = _cli(["--json", "load-build"], lambda _r: adapter, capsys)
        assert code == 1
        _assert_safe(out, str(excerpt))
        payload = json.loads(out)
        assert payload["reason_code"] == want and payload["http_status"] == 400
        assert len(sdk.remember_calls) == remembered


class _BrokenAdapter:
    """Adapter stand-in whose recall fails in ways the CLI does not expect."""

    def __init__(self, tmp_path: Path, mode: str) -> None:
        self.paths = resolve_run_paths(run="broken", env={"APP_STATE_DIR": str(tmp_path / "bst")})
        self.mode = mode

    async def recall_evidence(self, *, include_graph: bool = True) -> dict[str, Any]:
        if self.mode == "raise":
            raise RuntimeError("leaked detail /Users/someone/.env sk-ant-not-a-key")
        # Missing "decision": format_decision_response raises KeyError.
        return {"run": "broken", "pid": 1, "timing_ms": {}, "evidence": {}, "readiness": {}}


def test_cli_unexpected_exception_prints_generic_internal_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from market.__main__ import run_cli

    for mode in ("raise", "keyerror"):
        adapter = _BrokenAdapter(tmp_path, mode)
        code = run_cli(["--json", "ask"], adapter_factory=lambda _r, a=adapter: a)
        captured = capsys.readouterr()
        out = captured.out
        assert code == 1
        _assert_safe(out + captured.err, "leaked detail", "/Users/someone", "sk-ant-", "decision")
        # stderr names only the exception class, for the supervisor log.
        assert captured.err.strip() in ("internal_error (RuntimeError)", "internal_error (KeyError)")
        payload = json.loads(out)
        assert payload["status"] == "error"
        assert payload["reason_code"] == "internal_error"
        assert payload["http_status"] == 500

        code, out = _cli(["ask"], lambda _r, a=adapter: a, capsys)
        assert code == 1 and "internal_error" in out
        _assert_safe(out, "leaked detail", "sk-ant-")


def test_web_unexpected_exception_is_generic_500(tmp_path: Path) -> None:
    backend = _StubBackend(RuntimeError("leaked detail /Users/someone/.env sk-ant-not-a-key"))
    results = _post_all(
        tmp_path,
        backend,
        [("/api/ask", b"{}"), ("/api/buy", b"{}"), ("/api/restart-buyer", b"{}")],
    )
    for status, payload, text in results:
        assert status == 500
        assert payload["reason_code"] == "internal_error"
        assert payload["http_status"] == 500
        _assert_safe(text, "leaked detail", "/Users/someone", "sk-ant-")
