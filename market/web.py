from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import logging
import os
import re
import signal
import time
from pathlib import Path
from typing import Any, Mapping, Protocol

from aiohttp import web

from market.buyer import (
    BuyerService,
    EvidenceError,
    error_http_status,
    error_payload,
    validate_budget,
    validate_exclude,
    validate_items,
    validate_line,
    validate_shown_price,
)
from market.chat_session import SELLER_NAMES, ChatSessionError, ChatSessionIds, FilterState, credits, money, parse_note
from market.groceries import USUAL_LIST, parse_items
from market.intent import (
    ChatRequestError,
    IntentReader,
    describe_filters,
    parse_chat_request,
    parse_seller_filter,
    plan_chat,
)
from market.memory import MemoryError, RunPaths, read_grocery_orders
from market.peers import (
    DEFAULT_BASE_PORT,
    BuyerWorkerController,
    PeerCluster,
    narrowing_kwargs,
    purchase_kwargs,
)
from market.voice import (
    CHALLENGE_ID_RE,
    MAX_TRANSCRIPT_CHARS,
    TIER_SPOKEN,
    Binding,
    VoiceGuard,
    match_confirmation,
    receipt,
    say_credits,
    spoken_confirmations,
    spoken_reply,
)
from market.pins import Pin, PinConflict, PinError, PinKeeper, PinStore, brief_for, describe_pins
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
    "/static/voice.js": ("voice.js", "application/javascript; charset=utf-8"),
    "/static/lighthouse.js": ("lighthouse.js", "application/javascript; charset=utf-8"),
    "/static/logos/corner.svg": ("logos/corner.svg", "image/svg+xml; charset=utf-8"),
    "/static/logos/greenleaf.svg": ("logos/greenleaf.svg", "image/svg+xml; charset=utf-8"),
    "/static/logos/harvest.svg": ("logos/harvest.svg", "image/svg+xml; charset=utf-8"),
    "/static/logos/valley.svg": ("logos/valley.svg", "image/svg+xml; charset=utf-8"),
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
                res = await self._service.search(kwargs["query"], **narrowing_kwargs(kwargs))
            elif op == "purchase":
                res = await self._service.purchase(kwargs["query"], kwargs["offer_id"], **purchase_kwargs(kwargs))
            elif op == "session_read":
                res = await self._service.session_read(kwargs["session_id"])
            elif op == "session_write":
                res = await self._service.session_write(
                    kwargs["session_id"],
                    message=kwargs["message"],
                    reply=kwargs["reply"],
                    filters=kwargs["filters"],
                    note=kwargs.get("note"),
                )
            elif op == "note_rate":
                res = await self._service.note_rate(kwargs["session_id"], kwargs["entry_id"], kwargs["rating"])
            elif op == "note_permanent":
                res = await self._service.note_permanent(kwargs["session_id"], kwargs["entry_id"])
            elif op == "pins_truth":
                res = await self._service.pins_truth(kwargs.get("notes") or [])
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


def _search_query(body: dict[str, Any], *, purchase: bool = False, quoted: bool = False) -> str:
    keys = {"query", "offer_id"} if purchase else {"query"}
    optional = {"budget", "exclude", "items", "line"}
    if quoted:
        optional |= {"week", "total"}
    query = body.get("query")
    if set(body) - optional != keys or not isinstance(query, str) or not query.strip() or len(query) > 120:
        raise WireError("bad_request", "Enter a search of 1 to 120 characters.")
    if purchase:
        offer_id = body["offer_id"]
        if not isinstance(offer_id, str) or not offer_id.isascii() or not offer_id.isalnum() or len(offer_id) > 16:
            raise WireError("bad_request", "Choose a valid seller tier.")
    return query.strip()


def _budget_kwargs(body: dict[str, Any]) -> dict[str, Any]:
    """An optional buyer budget (from the chat). It can only tighten the remembered cap."""
    if "budget" not in body:
        return {}
    if body["budget"] is None:
        raise WireError("bad_request", "A budget must be a whole number of credits from 1 to 99.")
    return {"budget": validate_budget(body["budget"])}


def _narrow_kwargs(body: dict[str, Any]) -> dict[str, Any]:
    """Optional narrowing filters from the chat (budget, exclude, grocery items and line)."""
    extra = _budget_kwargs(body)
    if "exclude" in body:
        if body["exclude"] is None:
            raise WireError("bad_request", "Excluded sellers must be a list of seller ids.")
        excluded = validate_exclude(body["exclude"])
        if excluded:
            extra["exclude"] = list(excluded)
    if "items" in body:
        if body["items"] is None:
            raise WireError("bad_request", "Grocery items must be a list of 1 to 12 known items.")
        items = validate_items(body["items"])
        if items:
            extra["items"] = list(items)
    if "line" in body:
        if body["line"] is None:
            raise WireError("bad_request", "Grocery line filter must be 'organic' or omitted.")
        extra["line"] = validate_line(body["line"])
    return extra


NOTE_ENTRY_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
NOTE_ACTIONS = ("helpful", "harmful", "permanent")
PIN_ID_RE = re.compile(r"^pin-[0-9a-f]{16}$")
# How the thread names each correction mode (F1 captions, F2 contract review, F3 groceries).
RULE_WORDS = {
    "speakers": "speaker names",
    "basic": "basic captions",
    "full": "a full clause review",
    "scan": "a quick risk scan",
    "organic": "organic groceries",
    "any": "conventional or organic groceries",
}
_RULE_KIND = {
    "captions": "caption rule",
    "contract_review": "contract rule",
    "groceries": "grocery rule",
}
_BRIEF_KIND = {
    "captions": "brief",
    "contract_review": "contract brief",
    "groceries": "grocery brief",
}


def _confirm(layer: str, ok: bool, text: str) -> dict[str, Any]:
    """One line Harbor posts in the chat thread after a memory write, or after it failed."""
    return {"layer": layer, "ok": ok, "text": text}


def _permanent_confirmations(outcome: Mapping[str, Any]) -> list[dict[str, Any]]:
    note = outcome["note"]
    out: list[dict[str, Any]] = []
    rule = outcome.get("rule")
    if rule is not None:
        product = str(rule.get("product") or "captions")
        kind = _RULE_KIND.get(product, "caption rule")
        if rule["ok"]:
            limit = f"{RULE_WORDS[rule['mode']]} required within {money(product, rule['cap'])}"
            if rule.get("requested") is not None and rule["requested"] > rule["brief_cap"]:
                brief = _BRIEF_KIND.get(product, "brief")
                limit += f" (your {brief} allows at most {money(product, rule['brief_cap'])})"
            if rule.get("mutated"):
                version = f" (v{rule['version']})" if rule.get("version") else ""
                reason = rule.get("reason")
                kept = f" Your words are kept with it: “{reason['words']}”." if reason else ""
                out.append(_confirm(
                    "long_term", True,
                    f"Made permanent: {limit}, saved to Harbor’s long-term memory as a {kind}{version}.{kept}",
                ))
                if rule.get("reason_error"):
                    out.append(_confirm(
                        "long_term", False, f"The rule is saved, but {rule['reason_error']['message']}"
                    ))
                old = rule.get("replaced")
                if old:
                    out.append(_confirm(
                        "long_term", True,
                        f"Replaced your earlier rule: {RULE_WORDS[old['mode']]} within {money(product, old['cap'])} "
                        f"(v{old['version']}). Harbor follows the latest version; the history stays in Cognee.",
                    ))
            else:
                out.append(_confirm(
                    "long_term", True, f"Already permanent: {limit}, in Harbor’s long-term memory."
                ))
        else:
            out.append(_confirm(
                "long_term", False,
                f"Harbor couldn’t save the {kind} to long-term memory: {rule['message']}",
            ))
    distill = outcome.get("distill") or {}
    if distill.get("status") == "already":
        out.append(_confirm(
            "long_term", True, f"Already permanent: “{note['content']}” is in Harbor’s long-term memory."
        ))
    elif distill.get("ok"):
        detail = (
            "Cognee saved and distilled it"
            if distill.get("distilled") == "completed"
            else "Cognee saved it"
        )
        out.append(_confirm(
            "long_term", True,
            f"Made permanent: “{note['content']}” {detail} into Harbor’s long-term memory.",
        ))
    elif "message" in distill:
        out.append(_confirm(
            "long_term", False,
            f"Cognee couldn’t save the note to long-term memory: {distill['message']}",
        ))
    else:
        out.append(_confirm(
            "long_term", False,
            f"Cognee couldn’t save the note to long-term memory (improve {distill.get('status') or 'failed'}).",
        ))
    if outcome.get("session_error"):
        out.append(_confirm(
            "session", False,
            "Harbor couldn’t mark the note as permanent in this conversation’s session memory, "
            "so the panel may not show it after a refresh.",
        ))
    return out


def create_web_app(
    paths: RunPaths,
    backend: BuyerBackend,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    env: Mapping[str, str] | None = None,
    peer_cluster: PeerCluster | None = None,
    intent_reader: IntentReader | None = None,
    voice_guard: VoiceGuard | None = None,
    pin_keeper: PinKeeper | None = None,
) -> web.Application:
    source_env = env if env is not None else os.environ
    # Voice purchase challenges and the per-conversation voice spending cap live server-side.
    guard = voice_guard if voice_guard is not None else VoiceGuard.for_run(paths.run_dir)
    # Pinned notes: a fast local copy of every permanent note, checked against long-term memory.
    pins = pin_keeper if pin_keeper is not None else PinKeeper(
        PinStore.for_run(paths.run_dir),
        lambda notes: backend.call("pins_truth", notes=notes),
    )
    # Without a reader (tests, no GEMINI_API_KEY) the chat uses deterministic keyword rules.
    reader = intent_reader if intent_reader is not None else IntentReader()
    demo_user = source_env.get("MARKET_DEMO_USER", "producer").strip() or "producer"
    demo_secret = source_env.get("MARKET_DEMO_PASSWORD", "").strip()
    is_exposed = not _is_loopback_host(host)
    if is_exposed and not demo_secret:
        raise WireError(
            "auth_required",
            "Refusing to serve on a non-loopback interface without MARKET_DEMO_PASSWORD.",
        )
    origins = _allowed_origins(host, port, source_env)
    # Conversation ids are signed with a private per-run key, so only ids this run issued work.
    chat_ids = ChatSessionIds.for_run(paths.run_dir)

    def _conversation(raw: Any, *, issue: bool) -> tuple[str, bool]:
        if raw is None and issue:
            return chat_ids.issue(), True
        try:
            return chat_ids.validate(raw), False
        except ChatSessionError as exc:
            raise WireError("invalid_session", exc.message) from exc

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
        reader.prepare()  # never raises: a missing SDK only switches the chat to keyword rules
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
        # Check the pins against long-term memory before the first conversation. Never fails
        # startup: until the check passes, no pin is applied and the chat says so.
        await pins.ensure()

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
                "intent": reader.status(),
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
                data = await backend.call("search", query=_search_query(body), **_narrow_kwargs(body))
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
                query = _search_query(body, purchase=True, quoted=True)
                extra = _narrow_kwargs(body)
                if "week" in body or "total" in body:
                    week, total = validate_shown_price(body.get("week"), body.get("total"))
                    extra["week"] = week
                    extra["total"] = total
                data = await backend.call(
                    "purchase", query=query, offer_id=body["offer_id"], **extra
                )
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

    def _chat_error(exc: MemoryError | WireError | EvidenceError, chat: dict[str, Any] | None) -> web.Response:
        payload = error_payload(exc.code, exc.message, run=paths.run, pid=backend.pid)
        if chat is not None:
            payload["chat"] = chat
        return web.json_response(payload, status=error_http_status(exc.code))

    def _internal_error() -> web.Response:
        return _json_error("internal_error", "Unexpected server error.", run=paths.run, pid=backend.pid, status=500)

    async def handle_chat(request: web.Request) -> web.Response:
        """Read the buyer's message, then ask, decline, or run the existing scored search.

        The intent only picks a canonical search, an optional budget and excluded sellers. A
        message refines the filters this conversation stored in Cognee session memory. Scoring is
        the existing deterministic ranking; buying and permanent rules still need the buyer's click.
        """
        chat: dict[str, Any] | None = None
        try:
            body = await _parse_api_body(request)
            try:
                req = parse_chat_request(body)
            except ChatRequestError as exc:
                raise WireError(exc.code, exc.message) from exc
            session_id, fresh = _conversation(req.session_id, issue=True)
            confirmations: list[dict[str, Any]] = []
            prior: FilterState | None = None
            recall_ms = None
            if not fresh:
                started = time.perf_counter()
                try:
                    view = await backend.call("session_read", session_id=session_id)
                    prior = FilterState.from_dict(view["filters"]) if view.get("filters") else None
                except (MemoryError, WireError, EvidenceError) as exc:
                    if exc.code in ("memory_disconnected", "memory_busy"):
                        raise
                    confirmations.append(_confirm(
                        "session", False,
                        f"Harbor couldn’t recall this conversation from session memory "
                        f"({exc.message.rstrip('.')}), so it read this message on its own.",
                    ))
                recall_ms = round((time.perf_counter() - started) * 1000, 2)
            # Pinned notes: one small local read, applied where this conversation has no filters yet.
            board, pinned_view = await pins.load()
            intent = await reader.read(req.turns, req.resolved)
            joined = " ".join(req.turns)
            usual = read_grocery_orders(paths)["last_items"] or USUAL_LIST
            plan = plan_chat(
                intent,
                prior=prior,
                sellers=parse_seller_filter(joined),
                pinned=board.baselines() if board is not None else None,
                items=parse_items(joined),
                usual=usual,
            )
            if pinned_view["problem"] and prior is None:
                confirmations.append(_confirm(
                    "pinned", False, f"{pinned_view['problem']}, so this conversation starts without pinned notes."
                ))
            chat = {
                **plan,
                "intent": intent.to_dict(),
                "session_id": session_id,
                "recalled": prior.to_dict() if prior else None,
                "confirmations": confirmations,
                "pins": pinned_view,
            }
            if plan["status"] != "search":
                chat["spoken"] = spoken_reply(chat)
                return web.json_response({"status": plan["status"], "chat": chat, "run": paths.run, "pid": backend.pid})
            state = FilterState.from_dict(plan["filters"])
            data = await backend.call("search", query=plan["query"], **narrowing_kwargs(plan))
            # A one-off applies to this search only: the conversation keeps its earlier filters.
            if not plan["once"] and (state != prior or plan["note"] is not None):
                await _store_turn(chat, session_id, req.turns, plan, state)
            # What Harbor says aloud in voice mode: one or two sentences, then the memory lines.
            chat["spoken"] = spoken_reply(chat, data)
            if isinstance(data.get("timeline"), list):
                parsed_by = chat["intent"]["parser"]["label"]
                steps = []
                if prior is not None:
                    steps.append({
                        "step": "Recalled this conversation",
                        "detail": f"Cognee session memory held: {prior.describe()}.",
                        "elapsed_ms": recall_ms,
                        "status": "ok",
                    })
                if plan["pinned"]:
                    count = len(pinned_view["pins"])
                    steps.append({
                        "step": "Read pinned notes",
                        "detail": f"{count} pinned note{'' if count == 1 else 's'} from this run’s pin file "
                                  "(no LLM call, no graph search), applied where you didn’t say otherwise.",
                        "elapsed_ms": pinned_view["read_ms"],
                        "status": "ok",
                    })
                steps.append({
                    "step": "Read your message",
                    "detail": f"{parsed_by} read what you asked for. Number and name parsers read the budget and sellers.",
                    "elapsed_ms": intent.latency_ms,
                    "status": "ok",
                })
                data["timeline"][0:0] = steps
            return web.json_response({**data, "chat": chat})
        except (MemoryError, WireError, EvidenceError) as exc:
            return _chat_error(exc, chat)
        except Exception:
            return _internal_error()

    async def _store_turn(
        chat: dict[str, Any], session_id: str, turns: list[str], plan: Mapping[str, Any], state: FilterState
    ) -> None:
        """Store the applied filters (and a lasting note) in Cognee, then confirm in the thread."""
        confirmations = chat["confirmations"]
        note = plan["note"]
        try:
            stored = await backend.call(
                "session_write",
                session_id=session_id,
                message=" / ".join(turns)[:600],
                reply=plan["reply"][:600],
                filters=plan["filters"],
                note=note,
            )
        except (MemoryError, WireError, EvidenceError) as exc:
            confirmations.append(_confirm(
                "session", False,
                f"Harbor couldn’t save this to the conversation’s session memory: {exc.message} "
                "The results below still apply, but a refresh won’t recall these filters.",
            ))
            if note is not None:
                confirmations.append(_confirm("note", False, "Harbor didn’t add the note, because the session memory write failed."))
            return
        confirmations.append(_confirm(
            "session", True, f"Saved to this conversation’s session memory: {state.describe()}."
        ))
        chat["session"] = {key: stored[key] for key in ("session_id", "turns", "filters", "notes")}
        if note is None:
            return
        result = stored.get("note") or {}
        if result.get("ok"):
            kept = result["note"]
            lead = "New note" if result.get("new") else "Note already kept"
            confirmations.append(_confirm("note", True, f"{lead}: {kept['content']} (confidence {kept['confidence']:.2f})."))
        else:
            confirmations.append(_confirm(
                "note", False, f"Harbor couldn’t add the note: {result.get('message') or 'Cognee did not store it.'}"
            ))

    async def handle_chat_resume(request: web.Request) -> web.Response:
        """Recall a conversation from Cognee session memory and reapply its latest filters."""
        chat: dict[str, Any] | None = None
        try:
            body = await _parse_api_body(request)
            if set(body) != {"session_id"}:
                raise WireError("bad_request", "/api/chat/resume requires exactly 'session_id'.")
            session_id, _ = _conversation(body["session_id"], issue=False)
            view = await backend.call("session_read", session_id=session_id)
            session = {key: view[key] for key in ("session_id", "turns", "filters", "notes")}
            chat = {
                "status": "resumed",
                "session_id": session_id,
                "session": session,
                "confirmations": [],
                "pins": (await pins.load())[1],
            }
            if not view.get("filters"):
                chat.update({"reply": None, "filters": None})
                return web.json_response({"status": "resumed", "chat": chat, "run": paths.run, "pid": backend.pid})
            state = FilterState.from_dict(view["filters"])
            chat.update({
                "reply": "Recalled from this conversation’s session memory. " + describe_filters(state),
                "query": state.query,
                "budget": state.cap,
                "exclude": list(state.exclude),
                "items": list(state.items) if state.product == "groceries" and state.items else None,
                "line": state.line if state.product == "groceries" and state.line != "not_mentioned" else None,
                "filters": state.to_dict(),
            })
            data = await backend.call("search", query=state.query, **narrowing_kwargs(chat))
            chat["spoken"] = "I recalled this conversation. " + spoken_reply(chat, data)
            return web.json_response({**data, "chat": chat})
        except (MemoryError, WireError, EvidenceError) as exc:
            return _chat_error(exc, chat)
        except Exception:
            return _internal_error()

    async def handle_chat_note(request: web.Request) -> web.Response:
        """Rate a note, or make it permanent (the only path to long-term memory from the chat)."""
        chat: dict[str, Any] | None = None
        try:
            body = await _parse_api_body(request)
            if (
                set(body) != {"session_id", "entry_id", "action"}
                or body["action"] not in NOTE_ACTIONS
                or not isinstance(body["entry_id"], str)
                or not NOTE_ENTRY_RE.fullmatch(body["entry_id"])
            ):
                raise WireError("bad_request", "Choose a note and helpful, harmful or permanent.")
            session_id, _ = _conversation(body["session_id"], issue=False)
            entry_id, action = body["entry_id"], body["action"]
            chat = {"status": action, "session_id": session_id, "confirmations": []}
            if action in ("helpful", "harmful"):
                try:
                    view = await backend.call("note_rate", session_id=session_id, entry_id=entry_id, rating=action)
                except (MemoryError, WireError, EvidenceError) as exc:
                    chat["confirmations"].append(_confirm("note", False, f"Harbor couldn’t rate the note: {exc.message}"))
                    raise
                rated = view["rated"]
                tail = (
                    " Harbor won’t use it or make it permanent."
                    if action == "harmful"
                    else ""
                )
                chat["confirmations"].append(_confirm(
                    "note", True,
                    f"Rated {action}: {rated['content']} (helpful {rated['helpful']}, harmful {rated['harmful']}).{tail}",
                ))
                if action == "harmful":
                    for pin in pins.pins_from(session_id, entry_id):
                        chat["confirmations"].append(await _release(pin, "harmful"))
                    chat["pins"] = (await pins.load())[1]
                chat["session"] = {key: view[key] for key in ("session_id", "turns", "filters", "notes")}
                chat["spoken"] = " ".join(spoken_confirmations(chat["confirmations"]))
                return web.json_response({"status": "ok", "chat": chat, "run": paths.run, "pid": backend.pid})
            try:
                outcome = await backend.call("note_permanent", session_id=session_id, entry_id=entry_id)
            except (MemoryError, WireError, EvidenceError) as exc:
                chat["confirmations"].append(_confirm(
                    "long_term", False, f"Harbor couldn’t make the note permanent: {exc.message}"
                ))
                raise
            chat["confirmations"].extend(_permanent_confirmations(outcome))
            chat["confirmations"].extend(await _pin_permanent(outcome, session_id, entry_id))
            chat["pins"] = (await pins.load())[1]
            chat["permanent"] = {"rule": outcome.get("rule"), "distill": outcome.get("distill")}
            view = outcome.get("session")
            if view is None:
                try:
                    view = await backend.call("session_read", session_id=session_id)
                except (MemoryError, WireError, EvidenceError):
                    view = None
            if view is not None:
                chat["session"] = {key: view[key] for key in ("session_id", "turns", "filters", "notes")}
            ok = any(c["ok"] and c["layer"] == "long_term" for c in chat["confirmations"])
            chat["spoken"] = " ".join(spoken_confirmations(chat["confirmations"]))
            return web.json_response(
                {"status": "ok" if ok else "error", "chat": chat, "run": paths.run, "pid": backend.pid},
                status=200 if ok else 503,
            )
        except (MemoryError, WireError, EvidenceError) as exc:
            return _chat_error(exc, chat)
        except Exception:
            return _internal_error()

    async def _pin_permanent(outcome: Mapping[str, Any], session_id: str, entry_id: str) -> list[dict[str, Any]]:
        """Pin a note once long-term memory confirmed it (the rule, or Cognee's distillation)."""
        note = outcome["note"]
        parsed = parse_note(note["content"])
        rule = outcome.get("rule")
        distill = outcome.get("distill") or {}
        if parsed is None:
            return [_confirm("pinned", False, "Not pinned: Harbor pins only notes in its own wording.")]
        retire_rule = False
        if rule is not None:
            if not rule["ok"]:
                return [_confirm(
                    "pinned", False,
                    "Not pinned, because the rule isn’t in Harbor’s long-term memory: pins never disagree with it.",
                )]
            mirrors: tuple[str, int] | None = (rule["mode"], rule["cap"])
            brief = rule.get("brief") or {}
            if mirrors == (brief.get("mode"), brief.get("cap")):
                # The newest version equals the brief: no rule beyond the brief to mirror.
                mirrors, retire_rule = None, True
            content = parsed.content(cap=None if parsed.cap is None else rule["cap"])
        else:
            if not (distill.get("ok") or distill.get("status") == "already"):
                return [_confirm("pinned", False, "Not pinned, because the note didn’t reach long-term memory.")]
            mirrors, content = None, note["content"]
        # The pin shows the buyer's own words: those kept with the rule it mirrors, else the note's.
        reason = (rule or {}).get("reason") if mirrors is not None else None
        said = {"words": reason["words"], "at": reason["said_at"]} if reason else outcome.get("said")
        try:
            pin = Pin.make(
                content, pinned_at=pins.store.now(), rule=mirrors, source=(session_id, entry_id), said=said
            )
            placed = await pins.pin(pin, retire_rule=retire_rule)
        except PinConflict as exc:
            return [_confirm("pinned", False, f"Not pinned: {exc.message}")]
        except PinError as exc:
            return [_confirm("pinned", False, f"Harbor couldn’t pin the note: {exc.message}")]
        out = [_confirm(
            "pinned", True,
            f"Already pinned: “{placed.pin.content}”." if placed.already
            else f"Pinned: new conversations start with “{placed.pin.content}”.",
        )]
        for old in placed.replaced:
            out.append(_confirm(
                "pinned", True,
                f"Unpinned your earlier {old.kind} “{old.content}”: the newer one replaces it, "
                "and it moves to the pin history.",
            ))
        return out

    async def _release(pin: Pin, reason: str) -> dict[str, Any]:
        """Unpin. A rule pin mirrors the latest correction, so its rule goes back to the brief first."""
        if pin.rule is not None:
            brief = brief_for(pins.truth, pin.product)
            if brief is None:
                truth = await backend.call("pins_truth", notes=[])
                brief = brief_for(truth, pin.product)
            kind = _RULE_KIND.get(pin.product, "caption rule")
            if brief is None:
                return _confirm("pinned", False, f"Harbor couldn’t read your {kind}’s brief, so “{pin.content}” stays pinned.")
            try:
                # The next correction version equals the brief; earlier versions stay in Cognee.
                data = await backend.call("feedback", mode=brief[0], cap=brief[1], product=pin.product)
            except (MemoryError, WireError, EvidenceError) as exc:
                return _confirm(
                    "pinned", False,
                    f"Harbor couldn’t take the {kind} out of long-term memory ({exc.message.rstrip('.')}), "
                    f"so “{pin.content}” stays pinned: pins never disagree with long-term memory.",
                )
            await pins.unpin(pin.id, reason)
            version = f" (v{data['version']})" if data.get("version") else ""
            lead = "A harmful note never stays pinned. " if reason == "harmful" else ""
            return _confirm(
                "pinned", True,
                f"{lead}Unpinned “{pin.content}”. Your {kind} is back to the brief: "
                f"{RULE_WORDS[brief[0]]} within {money(pin.product, brief[1])}{version}; the history stays in Cognee.",
            )
        await pins.unpin(pin.id, reason)
        lead = "A harmful note never stays pinned. " if reason == "harmful" else ""
        return _confirm(
            "pinned", True,
            f"{lead}Unpinned “{pin.content}”. New conversations no longer start with it; it moves to the pin history.",
        )

    async def handle_chat_pins(request: web.Request) -> web.Response:
        """What a new conversation starts from: the pinned notes and Harbor's greeting."""
        try:
            body = await _parse_api_body(request)
            if body:
                raise WireError("bad_request", "/api/chat/pins takes an empty JSON object.")
            board, view = await pins.load()
            greeting = describe_pins(board.baselines()) if board is not None else None
            chat: dict[str, Any] = {"status": "pins", "pins": view, "greeting": greeting, "spoken": greeting or ""}
            if view["problem"]:
                chat["notice"] = f"{view['problem']}, so new conversations start without pinned notes."
            return web.json_response({"status": "ok", "chat": chat, "run": paths.run, "pid": backend.pid})
        except (MemoryError, WireError, EvidenceError) as exc:
            return _chat_error(exc, None)
        except Exception:
            return _internal_error()

    async def handle_chat_unpin(request: web.Request) -> web.Response:
        """Unpin a note. Only the buyer's click does this; the chat model never does."""
        chat: dict[str, Any] | None = None
        try:
            body = await _parse_api_body(request)
            if (
                "pin_id" not in body
                or not set(body) <= {"pin_id", "session_id"}
                or not isinstance(body["pin_id"], str)
                or not PIN_ID_RE.fullmatch(body["pin_id"])
            ):
                raise WireError("bad_request", "Choose a pinned note to unpin.")
            session_id = _conversation(body["session_id"], issue=False)[0] if "session_id" in body else None
            chat = {"status": "unpin", "session_id": session_id, "confirmations": []}
            board, _ = await pins.load()
            pin = board.find(body["pin_id"]) if board is not None else None
            if pin is None:
                raise WireError("pin_not_found", "Harbor can’t find that pinned note.")
            confirmation = await _release(pin, "unpinned")
            chat["confirmations"].append(confirmation)
            chat["pins"] = (await pins.load())[1]
            chat["spoken"] = " ".join(spoken_confirmations(chat["confirmations"]))
            ok = confirmation["ok"]
            return web.json_response(
                {"status": "ok" if ok else "error", "chat": chat, "run": paths.run, "pid": backend.pid},
                status=200 if ok else 503,
            )
        except (MemoryError, WireError, EvidenceError) as exc:
            return _chat_error(exc, chat)
        except Exception:
            return _internal_error()

    def _voice(status: str, voice: dict[str, Any], data: Mapping[str, Any] | None = None, http: int = 200) -> web.Response:
        body = {**(data or {}), "status": status, "voice": voice, "run": paths.run, "pid": backend.pid}
        if data is not None:
            body["purchase_status"] = data.get("status")
        return web.json_response(body, status=http)

    async def handle_voice_challenge(request: web.Request) -> web.Response:
        """Read back the exact seller, tier and price, and issue a one-time voice confirmation.

        Everything in the challenge comes from the server's own ranking of this offer; the page
        only says which tier is on screen. Above the conversation's voice cap, a tap is required.
        """
        try:
            body = await _parse_api_body(request)
            if "session_id" not in body:
                raise WireError("bad_request", "A voice purchase needs this conversation's id.")
            session_id, _ = _conversation(body.pop("session_id"), issue=False)
            query = _search_query(body, purchase=True)
            narrow = _narrow_kwargs(body)
            offer_id = body["offer_id"]
            data = await backend.call("search", query=query, **narrow)
            offers = (data.get("decision") or {}).get("offers") or []
            offer = next((o for o in offers if o.get("record_id") == offer_id), None)
            if offer is None or not offer.get("eligible") or offer.get("mode") not in TIER_SPOKEN:
                return _voice("unavailable", {
                    "spoken": "That offer doesn't fit your rules and budget any more, so I can't buy it. Search again to see current offers.",
                })
            if offer.get("deliverable_kind") == "grocery_basket":
                grocery_info = (data.get("decision") or {}).get("grocery") or {}
                binding = Binding(
                    session_id=session_id,
                    offer_id=offer_id,
                    seller_id=offer["seller_id"],
                    seller=offer["seller_name"],
                    tier=offer["mode"],
                    price=int(offer["quote"]["total"]),
                    query=query,
                    budget=narrow.get("budget"),
                    exclude=tuple(narrow.get("exclude", ())),
                    currency="usd",
                    week=int(grocery_info["week"]),
                    items=tuple(grocery_info.get("items") or ()),
                    line=narrow.get("line"),
                )
                challenge = guard.issue(binding)
                return _voice("challenge", {
                    "challenge_id": challenge.id,
                    "prompt": binding.prompt,
                    "spoken": binding.prompt,
                    "phrase": binding.phrase,
                    "expires_in_s": guard.ttl_s,
                    "offer_id": offer_id,
                    "seller": binding.seller,
                    "tier": TIER_SPOKEN[binding.tier],
                    "total": binding.price,
                    "currency": "usd",
                })
            binding = Binding(
                session_id=session_id,
                offer_id=offer_id,
                seller_id=offer["seller_id"],
                seller=offer["seller_name"],
                tier=offer["mode"],
                price=int(offer["credits"]),
                query=query,
                budget=narrow.get("budget"),
                exclude=tuple(narrow.get("exclude", ())),
            )
            spent = await guard.ledger.spent(session_id)
            if spent + binding.price > guard.cap:
                return _voice("tap", {
                    "code": "voice_cap",
                    "spent": spent,
                    "cap": guard.cap,
                    "spoken": (
                        f"Buying by voice is limited to {say_credits(guard.cap)} per conversation, and you've "
                        f"used {spent}. Tap Buy to confirm {binding.seller} for {say_credits(binding.price)}."
                    ),
                })
            challenge = guard.issue(binding)
            return _voice("challenge", {
                "challenge_id": challenge.id,
                "prompt": binding.prompt,
                "spoken": binding.prompt,
                "phrase": binding.phrase,
                "expires_in_s": guard.ttl_s,
                "offer_id": offer_id,
                "seller": binding.seller,
                "tier": TIER_SPOKEN[binding.tier],
                "credits": binding.price,
                "spent": spent,
                "cap": guard.cap,
            })
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _internal_error()

    async def handle_voice_confirm(request: web.Request) -> web.Response:
        """Buy by voice only when every guard passes; the page relays the transcript, nothing more."""
        try:
            body = await _parse_api_body(request)
            if set(body) != {"session_id", "challenge_id", "transcript"}:
                raise WireError("bad_request", "/api/voice/confirm requires session_id, challenge_id and transcript.")
            session_id, _ = _conversation(body["session_id"], issue=False)
            challenge_id, transcript = body["challenge_id"], body["transcript"]
            if not isinstance(challenge_id, str) or not CHALLENGE_ID_RE.fullmatch(challenge_id):
                raise WireError("bad_request", "Unknown voice confirmation.")
            if not isinstance(transcript, str) or len(transcript) > MAX_TRANSCRIPT_CHARS:
                raise WireError("bad_request", f"A transcript is text of at most {MAX_TRANSCRIPT_CHARS} characters.")
            challenge, why = guard.take(session_id, challenge_id)
            if challenge is None:
                if why == "expired":
                    return _voice("expired", {"code": "expired", "spoken": "That took longer than ten seconds, so nothing was bought."})
                spoken = (
                    "That confirmation was already used, so nothing more was bought."
                    if why == "used" else "There's no purchase waiting for your confirmation, so nothing was bought."
                )
                return _voice("rejected", {"code": why, "spoken": spoken})
            binding = challenge.binding
            verdict = match_confirmation(transcript, binding, SELLER_NAMES)
            if not verdict.ok:
                tail = "" if verdict.code == "negated" else " Say yes to hear the phrase again, or tap Buy."
                return _voice("rejected", {"code": verdict.code, "spoken": verdict.message + tail})
            if binding.currency == "usd":
                expect = {"seller_id": binding.seller_id, "mode": binding.tier, "total": binding.price}
                narrow = {
                    "budget": binding.budget,
                    "exclude": list(binding.exclude),
                    "items": list(binding.items) if binding.items else None,
                    "line": binding.line,
                }
                data = await backend.call(
                    "purchase",
                    query=binding.query,
                    offer_id=binding.offer_id,
                    expect=expect,
                    week=binding.week,
                    total=binding.price,
                    **narrowing_kwargs(narrow),
                )
                order = data.get("order")
                if not order:
                    return _voice("refused", {
                        "code": "refused",
                        "spoken": "LightHouse didn't buy it: the offer no longer meets your rules. Nothing was spent.",
                    }, data, http=409)
                text = receipt(binding.seller, int(order["basket"]["total"]), currency="usd")
                return _voice("bought", {
                    "code": "bought",
                    "receipt": text,
                    "spoken": text,
                    "currency": "usd",
                }, data)
            if not await guard.ledger.reserve(session_id, binding.price, guard.cap):
                spent = await guard.ledger.spent(session_id)
                return _voice("tap", {
                    "code": "voice_cap",
                    "spent": spent,
                    "cap": guard.cap,
                    "spoken": f"That would pass the {say_credits(guard.cap)} voice limit for this conversation. Tap Buy to confirm.",
                })
            expect = {"seller_id": binding.seller_id, "mode": binding.tier, "credits": binding.price}
            narrow = {"budget": binding.budget, "exclude": list(binding.exclude)}
            try:
                data = await backend.call(
                    "purchase", query=binding.query, offer_id=binding.offer_id, expect=expect, **narrowing_kwargs(narrow)
                )
            except BaseException:
                await guard.ledger.adjust(session_id, -binding.price)  # nothing was spent
                raise
            order = data.get("order")
            if not order:
                await guard.ledger.adjust(session_id, -binding.price)
                return _voice("refused", {
                    "code": "refused",
                    "spoken": "LightHouse didn't buy it: the offer no longer meets your rules. Nothing was spent.",
                }, data, http=409)
            if order["credits"] != binding.price:  # the seller price check should prevent this; record the real spend
                await guard.ledger.adjust(session_id, order["credits"] - binding.price)
            text = receipt(binding.seller, order["credits"])
            return _voice("bought", {
                "code": "bought",
                "receipt": text,
                "spoken": text,
                "spent": await guard.ledger.spent(session_id),
                "cap": guard.cap,
            }, data)
        except (MemoryError, WireError, EvidenceError) as exc:
            return _json_error(exc.code, exc.message, run=paths.run, pid=backend.pid)
        except Exception:
            return _internal_error()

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
            modes = {
                "captions": ("basic", "speakers"),
                "contract_review": ("scan", "full"),
                "groceries": ("organic", "any"),
            }
            if product not in modes:
                raise WireError(
                    "invalid_feedback", "Correction product must be 'captions', 'contract_review', or 'groceries'."
                )
            if mode not in modes[product] or isinstance(cap, bool) or not isinstance(cap, int) or not (1 <= cap <= 99):
                raise WireError(
                    "invalid_feedback",
                    f"Correction requires mode {' or '.join(modes[product])} and integer cap 1..99.",
                )
            try:
                if product == "captions":
                    data = await backend.call("feedback", mode=mode, cap=cap)
                else:
                    data = await backend.call("feedback", mode=mode, cap=cap, product=product)
            finally:
                # The rules may have changed: the pins are checked again before their next use.
                pins.invalidate()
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
    app.router.add_post("/api/chat", handle_chat)
    app.router.add_post("/api/chat/resume", handle_chat_resume)
    app.router.add_post("/api/chat/note", handle_chat_note)
    app.router.add_post("/api/chat/pins", handle_chat_pins)
    app.router.add_post("/api/chat/unpin", handle_chat_unpin)
    app.router.add_post("/api/voice/challenge", handle_voice_challenge)
    app.router.add_post("/api/voice/confirm", handle_voice_confirm)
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
        # GEMINI_API_KEY is read from the repo .env only, never from the process environment.
        intent_reader=IntentReader.from_dotenv(root / ".env"),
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
