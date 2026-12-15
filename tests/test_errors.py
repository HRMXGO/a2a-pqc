"""Safe error contract: reason codes, HTTP status classes and no leaked details."""

from __future__ import annotations

import ast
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
_ERROR_CALLS = ("MemoryError", "EvidenceError", "WireError", "error_payload", "_json_error")

# Intended status for every reason code (v2.1:150): invalid input 400, busy or
# ineligible 409, invalid peer 502, memory or local service unavailable 503,
# timeout 504. A new code must be classified here and in _ERROR_STATUS_MAP.
INTENDED_STATUS: dict[str, int] = {
    # Invalid client or operator input.
    "bad_request": 400,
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
    "conflicting_correction": 409,
    "already_initialized": 409,
    # Invalid peer: seller, relay, A2A, envelope or receipt content.
    "peer_error": 502,
    "peer_exited": 502,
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
    "unexpected_dataset": 503,
    "invalid_chunk_entry": 503,
    "malformed_evidence": 503,
    "forbidden_marker": 503,
    "incomplete_evidence": 503,
    "unexpected_evidence": 503,
    "conflicting_evidence": 503,
    "invalid_rule_cap": 503,
    "worker_unavailable": 503,
    "restart_failed": 503,
    "not_initialized": 503,
    "invalid_keys": 503,
    "invalid_key": 503,
    # Timeouts.
    "memory_timeout": 504,
    "peer_timeout": 504,
    # Internal.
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
    assert backend.calls == []


def test_web_peer_output_errors_are_502(tmp_path: Path) -> None:
    results = _post_all(
        tmp_path,
        _StubBackend(EvidenceError("invalid_vtt", "Returned WebVTT cues do not match.")),
        [("/api/buy", b"{}")],
    )
    status, payload, _text = results[0]
    assert status == 502
    assert payload["reason_code"] == "invalid_vtt"
