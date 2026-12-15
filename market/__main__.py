from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from market.buyer import BuyerService, error_payload
from market.memory import (
    MemoryAdapter,
    MemoryError,
    check_provider_config,
    resolve_run_paths,
)
from market.wire import WireError, init_run_crypto

REPO_ROOT = Path(__file__).resolve().parent.parent


def _default_adapter(run: str | None = None) -> MemoryAdapter:
    paths = resolve_run_paths(run=run, repo_root=REPO_ROOT)
    dotenv_candidate = REPO_ROOT / ".env"
    dotenv_path = dotenv_candidate if dotenv_candidate.is_file() else None
    return MemoryAdapter(paths, dotenv_path=dotenv_path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m market",
        description="Caption Desk A2A marketplace buyer and services.",
    )
    parser.add_argument("--run", default=None, help="Private run label (overrides MARKET_RUN).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_load = sub.add_parser("load", help="Load sample offers and brief into Cognee.")
    p_load.add_argument("--offers", default=str(REPO_ROOT / "data" / "offers.txt"))
    p_load.add_argument("--brief", default=str(REPO_ROOT / "data" / "brief.txt"))

    sub.add_parser("ask", help="Recall memory and explain which seller qualifies.")

    p_fb = sub.add_parser("feedback", help="Record a producer correction in Cognee.")
    p_fb.add_argument("mode", choices=("speakers",))
    p_fb.add_argument("--cap", type=int, required=True)

    p_lb = sub.add_parser("load-build", help="Load reviewed build checkpoint excerpt.")
    p_lb.add_argument("--file", default=str(REPO_ROOT / "data" / "build_decision.txt"))

    sub.add_parser("ask-build", help="Ask Cognee about the recorded build decision.")
    sub.add_parser("check-config", help="Report boolean provider configuration readiness.")
    sub.add_parser("init", help="Provision per-run keys and TLS certificates.")
    sub.add_parser("buy", help="Recall memory and execute an encrypted caption purchase.")

    p_peer = sub.add_parser("peer", help="Run a persistent local peer service.")
    p_peer.add_argument("role", choices=("broker", "mint", "pine"))
    p_peer.add_argument("--port", type=int, default=None)

    sub.add_parser("serve", help="Run the Caption Desk web server and local peers.")
    return parser


def _print_result(payload: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    status = payload.get("status", "ok")
    if status == "error":
        print(f"error ({payload.get('reason_code')}): {payload.get('message')}")
        return
    if "decision" in payload:
        dec = payload["decision"]
        print(f"run={payload.get('run')} pid={payload.get('pid')} status={status}")
        print(f"decision: {dec.get('summary')}")
        for offer in dec.get("offers", []):
            marker = "*" if offer.get("selected") else "-"
            print(
                f"  {marker} {offer['seller_name']}: {offer['credits']} credits, "
                f"{offer['mode']} ({offer['status_label']})"
            )
        evidence = payload.get("evidence") or {
            "excerpts": payload.get("excerpts", []),
            "graph_status": payload.get("graph_status"),
            "graph_links": payload.get("graph_links", []),
        }
        timing = payload.get("timing_ms")
        elapsed = timing.get("recall_ms") if isinstance(timing, dict) else timing
        print(
            f"memory: {len(evidence.get('excerpts', []))} excerpts, "
            f"graph={evidence.get('graph_status')} ({len(evidence.get('graph_links', []))} links), "
            f"elapsed={elapsed} ms"
        )
        return
    if "checkpoint_id" in payload and "answer" in payload:
        print(f"checkpoint={payload['checkpoint_id']} pid={payload.get('pid')}")
        print(f"question: {payload.get('question')}")
        print(f"answer: {payload.get('answer')}")
        return
    print(json.dumps(payload, sort_keys=True))


async def _dispatch_async(
    args: argparse.Namespace,
    adapter_factory: Callable[[str | None], MemoryAdapter],
) -> tuple[int, dict[str, Any]]:
    if args.command == "check-config":
        dotenv_candidate = REPO_ROOT / ".env"
        flags = check_provider_config(
            dotenv_path=dotenv_candidate if dotenv_candidate.is_file() else None
        )
        return 0, {"status": "ok", **flags}

    adapter = adapter_factory(args.run)
    service = BuyerService(adapter)

    if args.command == "init":
        res = init_run_crypto(adapter.paths)
        return 0, res
    if args.command == "load":
        res = await service.load(Path(args.offers), Path(args.brief))
        return 0, res
    if args.command == "ask":
        res = await service.ask()
        return (0 if res["status"] == "selected" else 2), res
    if args.command == "feedback":
        res = await service.feedback(args.mode, args.cap)
        return (0 if res["status"] == "selected" else 2), res
    if args.command == "load-build":
        res = await service.load_build(Path(args.file))
        return 0, res
    if args.command == "ask-build":
        res = await service.ask_build()
        return 0, res
    return 1, error_payload(
        "not_implemented",
        f"Command '{args.command}' is implemented in a later phase.",
        run=adapter.paths.run,
        pid=os.getpid(),
    )


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    adapter_factory: Callable[[str | None], MemoryAdapter] = _default_adapter,
) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        code, payload = asyncio.run(_dispatch_async(args, adapter_factory))
    except (MemoryError, WireError) as exc:
        payload = error_payload(exc.code, exc.message, pid=os.getpid())
        _print_result(payload, as_json=args.as_json)
        return 1
    _print_result(payload, as_json=args.as_json)
    return code


def main() -> None:  # pragma: no cover
    sys.exit(run_cli())


if __name__ == "__main__":  # pragma: no cover
    main()
