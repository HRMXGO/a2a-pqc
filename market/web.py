from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import logging
import os
import signal
from pathlib import Path
from typing import Any, Mapping, Protocol

from aiohttp import web

from market.buyer import BuyerService, EvidenceError, error_http_status, error_payload
from market.memory import MemoryError, RunPaths
from market.peers import DEFAULT_BASE_PORT, BuyerWorkerController, PeerCluster
from market.wire import WireError, strict_loads_json

APP_ID = "caption-market"
_LOG = logging.getLogger(__name__)
MAX_API_BODY_BYTES = 4096
CSRF_HEADER = "X-Caption-Desk"
CSRF_VALUE = "1"
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_ALLOWLIST: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/static/lighthouse.js": ("lighthouse.js", "application/javascript; charset=utf-8"),
}

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


class BuyerBackend(Protocol):
    @property
    def cutoff(self) -> bool: ...

    @property
    def pid(self) -> int | None: ...

    def set_cutoff(self, enabled: bool) -> dict[str, Any]: ...

    async def start(self) -> int: ...

    async def stop(self) -> None: ...

    async def call(self, op: str, **kwargs: Any) -> dict[str, Any]: ...

    async def restart(self) -> dict[str, Any]: ...


class InProcessBuyerBackend:
    """In-process BuyerBackend adapter for deterministic unit/handler testing."""

    def __init__(self, service: BuyerService, *, initial_pid: int | None = None) -> None:
        self._service = service
        self._lock = asyncio.Lock()
        self._pid = initial_pid if initial_pid is not None else os.getpid()
        self._cutoff = False

    @property
    def cutoff(self) -> bool:
        # The service's adapter persists the flag; fall back to the local copy for fakes.
        return self._cutoff or bool(getattr(self._service, "cutoff", False))

    @property
    def pid(self) -> int | None:
        return self._pid

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        self._cutoff = bool(enabled)
        self._service.set_cutoff(self._cutoff)
        self._cutoff = self.cutoff if enabled else False
        return {
            "cutoff": self._cutoff,
            "status": "disconnected" if self._cutoff else "connected",
            "message": "Memory disconnected" if self._cutoff else "Memory connected",
            "pid": self._pid,
        }

    async def start(self) -> int:
        return self._pid

    async def stop(self) -> None:
        return None

    async def call(self, op: str, **kwargs: Any) -> dict[str, Any]:
        if self.cutoff:
            raise MemoryError("memory_disconnected", "Memory disconnected")
        if op == "buy" and kwargs.get("test_cutoff"):
            raise WireError("bad_request", "Memory has been restored. Search again before ordering.")
        if self._lock.locked():
            raise MemoryError("memory_busy", "Another operation is already in progress.")
        async with self._lock:
            if op == "ask":
                res = await self._service.ask()
            elif op == "search":
                res = await self._service.search(kwargs["query"])
            elif op == "purchase":
                res = await self._service.purchase(kwargs["query"], kwargs["offer_id"])
            elif op == "buy":
                res = await self._service.buy()
            elif op == "feedback":
                res = await self._service.feedback(
                    str(kwargs["mode"]),
                    kwargs["cap"],
                    *((str(kwargs["product"]),) if "product" in kwargs else ()),
                )
            elif op == "ask_build":
                res = await self._service.ask_build()
            else:
                raise WireError("bad_request", "Unsupported operation.")
            res["pid"] = self._pid
            return res

    async def restart(self) -> dict[str, Any]:
        if self._lock.locked():
            raise MemoryError("memory_busy", "Cannot restart buyer while an operation is active.")
        async with self._lock:
            old_pid = self._pid
            self._pid += 1
            return {
                "status": "restarted",
                "old_pid": old_pid,
                "new_pid": self._pid,
                "cutoff": self.cutoff,
            }


def _normalize_origin(raw: str) -> str:
    return raw.strip().rstrip("/")


def _is_loopback_host(host: str) -> bool:
    return host.strip() in ("127.0.0.1", "localhost", "::1")


def _allowed_origins(host: str, port: int, env: Mapping[str, str]) -> set[str]:
    origins: set[str] = set()
    if _is_loopback_host(host):
        origins.add(f"http://127.0.0.1:{port}")
        origins.add(f"http://localhost:{port}")
    for key in ("MARKET_ORIGIN", "PUBLIC_ORIGIN"):
        val = env.get(key, "").strip()
        if val:
            origins.add(_normalize_origin(val))
    return origins


def _check_basic_auth(request: web.Request, expected_user: str, expected_secret: str) -> bool:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Basic "):
        return False
    encoded = header[6:].strip()
    try:
        decoded = base64.b64decode(encoded.encode("ascii"), validate=True).decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError, binascii.Error, ValueError):
        return False
    if ":" not in decoded:
        return False
    user, secret = decoded.split(":", 1)
    user_ok = hmac.compare_digest(user.encode("utf-8"), expected_user.encode("utf-8"))
    secret_ok = hmac.compare_digest(secret.encode("utf-8"), expected_secret.encode("utf-8"))
    return user_ok and secret_ok


def _json_error(code: str, message: str, *, run: str, pid: int | None, status: int | None = None) -> web.Response:
    payload = error_payload(code, message, run=run, pid=pid)
    http_status = status if status is not None else error_http_status(code)
    payload["http_status"] = http_status
    return web.json_response(payload, status=http_status)


async def _parse_api_body(request: web.Request) -> dict[str, Any]:
    ctype = request.headers.get("Content-Type", "")
    if not ctype.lower().startswith("application/json"):
        raise WireError("bad_request", "API requests must use Content-Type: application/json.")
    if request.content_length is not None and request.content_length > MAX_API_BODY_BYTES:
        raise WireError("bad_request", "Request body exceeds 4 KiB limit.")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.content.iter_chunked(1024):
        total += len(chunk)
        if total > MAX_API_BODY_BYTES:
            raise WireError("bad_request", "Request body exceeds 4 KiB limit.")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw.strip():
        return {}
    try:
        return strict_loads_json(raw, max_bytes=MAX_API_BODY_BYTES)
    except WireError as exc:
        # JSON codes map to 502 for peer output; a bad client body is a 400.
        raise WireError("bad_request", "Request body must be one UTF-8 JSON object.") from exc


def _search_query(body: dict[str, Any], *, purchase: bool = False) -> str:
    keys = {"query", "offer_id"} if purchase else {"query"}
    query = body.get("query")
    if set(body) != keys or not isinstance(query, str) or not query.strip() or len(query) > 120:
        raise WireError("bad_request", "Enter a search of 1 to 120 characters.")
    if purchase:
        offer_id = body["offer_id"]
        if not isinstance(offer_id, str) or not offer_id.isascii() or not offer_id.isalnum() or len(offer_id) > 16:
            raise WireError("bad_request", "Choose a valid seller tier.")
    return query.strip()


def create_web_app(
    paths: RunPaths,
    backend: BuyerBackend,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    env: Mapping[str, str] | None = None,
    peer_cluster: PeerCluster | None = None,
) -> web.Application:
    source_env = env if env is not None else os.environ
    demo_user = source_env.get("MARKET_DEMO_USER", "producer").strip() or "producer"
    demo_secret = source_env.get("MARKET_DEMO_PASSWORD", "").strip()
    is_exposed = not _is_loopback_host(host)
    if is_exposed and not demo_secret:
        raise WireError(
            "auth_required",
            "Refusing to serve on a non-loopback interface without MARKET_DEMO_PASSWORD.",
        )
    origins = _allowed_origins(host, port, source_env)

    @web.middleware
    async def security_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
        # 1. Authenticate every path except unauthenticated GET /health when configured.
        if demo_secret and not (request.method == "GET" and request.path == "/health"):
            if not _check_basic_auth(request, demo_user, demo_secret):
                resp: web.StreamResponse = web.json_response(
                    error_payload("unauthorized", "Authentication required.", run=paths.run),
                    status=401,
                    headers={"WWW-Authenticate": 'Basic realm="Caption Desk"'},
                )
                _apply_security_headers(resp, request.path)
                return resp

        # 2. Enforce configured Origin + custom header on browser API writes.
        if request.path.startswith("/api/") and request.method == "POST":
            origin = _normalize_origin(request.headers.get("Origin", ""))
            if not origin or origin not in origins:
                resp = _json_error(
                    "forbidden_origin",
                    "Request origin is not allowed.",
                    run=paths.run,
                    pid=backend.pid,
                    status=403,
                )
                _apply_security_headers(resp, request.path)
                return resp
            if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                resp = _json_error(
                    "missing_csrf_header",
                    "Missing required request header.",
                    run=paths.run,
                    pid=backend.pid,
                    status=403,
                )
                _apply_security_headers(resp, request.path)
                return resp

        try:
            resp = await handler(request)
        except web.HTTPException as exc:
            _apply_security_headers(exc, request.path)
            raise
        except Exception as exc:
            # Safe JSON 500: no traceback or exception text reaches the client.
            _LOG.error(
                "internal_error on %s %s (%s)", request.method, request.path, type(exc).__name__
            )
            resp = _json_error(
                "internal_error",
                "Unexpected internal error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )
        _apply_security_headers(resp, request.path)
        return resp

    app = web.Application(middlewares=[security_middleware], client_max_size=MAX_API_BODY_BYTES + 256)

    async def on_startup(_app: web.Application) -> None:
        # aiohttp skips on_cleanup when startup fails, so reap every child here:
        # a supervisor restart must never find orphans holding the peer ports.
        try:
            if peer_cluster is not None:
                await peer_cluster.start()
            await backend.start()
        except BaseException:
            try:
                await backend.stop()
            finally:
                if peer_cluster is not None:
                    await peer_cluster.stop()
            raise

    async def on_cleanup(_app: web.Application) -> None:
        await backend.stop()
        if peer_cluster is not None:
            await peer_cluster.stop()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "app": APP_ID,
                "run": paths.run,
                "buyer_pid": backend.pid,
                "memory_connected": not backend.cutoff,
            }
        )

    async def handle_state(_request: web.Request) -> web.Response:
        # Authenticated read of the persisted cutoff so a reloaded page never inverts the toggle.
        cut = backend.cutoff
        return web.json_response(
            {
                "status": "ok",
                "app": APP_ID,
                "run": paths.run,
                "pid": backend.pid,
                "cutoff": cut,
                "memory_connected": not cut,
            }
        )

    async def handle_static(request: web.Request) -> web.Response:
        entry = STATIC_ALLOWLIST.get(request.path)
        if entry is None:
            raise web.HTTPNotFound()
        filename, content_type = entry
        file_path = STATIC_DIR / filename
        if not file_path.is_file():
            raise web.HTTPNotFound()
        return web.Response(body=file_path.read_bytes(), content_type=content_type.split(";")[0], charset="utf-8")

    async def handle_ask(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            # Keep the original empty-body recall for existing clients.
            if body:
                data = await backend.call("search", query=_search_query(body))
            else:
                data = await backend.call("ask")
            return web.json_response(data)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    async def handle_buy(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            if set(body) == {"test_cutoff"} and body["test_cutoff"] is True:
                data = await backend.call("buy", test_cutoff=True)
            elif body:
                query = _search_query(body, purchase=True)
                data = await backend.call("purchase", query=query, offer_id=body["offer_id"])
            else:
                data = await backend.call("buy")
            if data.get("status") == "refused":
                return web.json_response(data, status=409)
            return web.json_response(data)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    async def handle_feedback(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            # Captions keep the original body; contract review adds an explicit product.
            if set(body.keys()) not in ({"mode", "cap"}, {"product", "mode", "cap"}):
                raise WireError(
                    "bad_request", "/api/feedback requires exact keys 'mode' and 'cap', plus optional 'product'."
                )
            product = body.get("product", "captions")
            mode = body["mode"]
            cap = body["cap"]
            # Each saved rule becomes the next correction version; the latest one is Harbor's rule.
            modes = {"captions": ("basic", "speakers"), "contract_review": ("scan", "full")}
            if product not in modes:
                raise WireError("invalid_feedback", "Correction product must be 'captions' or 'contract_review'.")
            if mode not in modes[product] or isinstance(cap, bool) or not isinstance(cap, int) or not (1 <= cap <= 99):
                raise WireError(
                    "invalid_feedback",
                    f"Correction requires mode {' or '.join(modes[product])} and integer cap 1..99.",
                )
            if product == "captions":
                data = await backend.call("feedback", mode=mode, cap=cap)
            else:
                data = await backend.call("feedback", mode=mode, cap=cap, product=product)
            return web.json_response(data)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    async def handle_restart_buyer(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            if body:
                raise WireError("bad_request", "/api/restart-buyer expects an empty JSON object.")
            restarted = await backend.restart()
            result: dict[str, Any] = {
                "status": "restarted",
                "run": paths.run,
                "old_pid": restarted["old_pid"],
                "new_pid": restarted["new_pid"],
                "cutoff": restarted["cutoff"],
                "recalled": None,
            }
            if not restarted["cutoff"]:
                try:
                    result["recalled"] = await backend.call("ask")
                except (MemoryError, WireError, EvidenceError) as exc:
                    result["recall_error"] = error_payload(
                        exc.code, exc.message, run=paths.run, pid=restarted["new_pid"]
                    )
            return web.json_response(result)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    async def handle_cognee_access(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            if set(body.keys()) != {"connected"} or not isinstance(body["connected"], bool):
                raise WireError("bad_request", "/api/cognee-access requires boolean 'connected'.")
            connected = body["connected"]
            state = backend.set_cutoff(not connected)
            return web.json_response(
                {
                    "status": state["status"],
                    "connected": connected,
                    "cutoff": state["cutoff"],
                    "message": state["message"],
                    "run": paths.run,
                    "pid": backend.pid,
                }
            )
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    async def handle_build_answer(request: web.Request) -> web.Response:
        try:
            body = await _parse_api_body(request)
            if body:
                raise WireError("bad_request", "/api/build-answer expects an empty JSON object.")
            data = await backend.call("ask_build")
            return web.json_response(data)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _json_error(
                "internal_error",
                "Unexpected server error.",
                run=paths.run,
                pid=backend.pid,
                status=500,
            )

    app.router.add_get("/health", handle_health)
    for route_path in STATIC_ALLOWLIST:
        app.router.add_get(route_path, handle_static)
    app.router.add_get("/api/state", handle_state)
    app.router.add_post("/api/ask", handle_ask)
    app.router.add_post("/api/buy", handle_buy)
    app.router.add_post("/api/feedback", handle_feedback)
    app.router.add_post("/api/restart-buyer", handle_restart_buyer)
    app.router.add_post("/api/cognee-access", handle_cognee_access)
    app.router.add_post("/api/build-answer", handle_build_answer)
    return app


def _apply_security_headers(resp: web.StreamResponse, path: str) -> None:
    resp.headers["Content-Security-Policy"] = CSP_HEADER
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"


async def serve_app(
    paths: RunPaths,
    *,
    host: str | None = None,
    port: int | None = None,
    base_port: int | None = None,
    repo_root: Path | None = None,
) -> None:
    bind_host = host or os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
    bind_port = int(port if port is not None else os.environ.get("PORT", "8000"))
    peer_base = int(
        base_port if base_port is not None else os.environ.get("MARKET_BASE_PORT", str(DEFAULT_BASE_PORT))
    )
    root = repo_root or Path(__file__).resolve().parent.parent

    cluster = PeerCluster(paths, base_port=peer_base, repo_root=root)
    worker = BuyerWorkerController(paths, broker_port=peer_base, repo_root=root)
    app = create_web_app(
        paths,
        worker,
        host=bind_host,
        port=bind_port,
        peer_cluster=cluster,
    )
    runner = web.AppRunner(app)
    try:
        # Startup and bind share the cleanup path: a busy port or a failed child
        # start stops every peer and buyer process before the error propagates.
        await runner.setup()
        site = web.TCPSite(runner, bind_host, bind_port)
        await site.start()

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:  # pragma: no cover
                pass
        await stop_event.wait()
    finally:
        await runner.cleanup()
