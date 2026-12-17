from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from market.buyer import BuyerService, EvidenceError, error_payload
from market.memory import (
    MemoryAdapter,
    MemoryError,
    check_provider_config,
    resolve_run_paths,
)
from market.peers import (
    DEFAULT_BASE_PORT,
    SELLER_OFFSETS,
    MarketplaceClient,
    PeerCluster,
    run_buyer_worker_loop,
    run_peer_server,
)
from market.web import serve_app
from market.wire import (
    TLS_SERVE_MIN_REMAINING,
    WireError,
    check_tls_leaves,
    crypto_dir,
    init_run_crypto,
    rotate_run_tls,
)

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

    fb_help = (
        "Teach 💡House a rule. It is stored in Cognee as the next version of the correction: "
        "'speakers' or 'basic' for captions (F1), 'full' or 'scan' for contract review (F2), "
        "'organic' or 'any' for groceries (F3)."
    )
    p_fb = sub.add_parser(
        "feedback",
        help=fb_help,
        description=fb_help + " 💡House follows the latest version and keeps the earlier ones as history; "
        "saving the rule it already follows changes nothing. The cap may not exceed the brief's.",
    )
    p_fb.add_argument("mode", choices=("speakers", "basic", "full", "scan", "organic", "any"))
    p_fb.add_argument("--cap", type=int, required=True)

    p_lc = sub.add_parser(
        "load-contracts",
        help="Add the contract review sample (offers C1, C2, W1 and brief B2) to a loaded run, once.",
    )
    p_lc.add_argument("--contracts", default=str(REPO_ROOT / "data" / "contracts.txt"))

    p_lg = sub.add_parser(
        "load-groceries",
        help="Add the grocery sample (offers G1-G5 and brief B3) to a loaded run, once.",
    )
    p_lg.add_argument("--groceries", default=str(REPO_ROOT / "data" / "groceries.txt"))

    sub.add_parser(
        "load-build",
        help="Operator only: load the reviewed excerpt from data/build_decision.txt once per run.",
    )

    sub.add_parser("ask-build", help="Ask Cognee about the recorded build decision.")
    sub.add_parser("check-config", help="Report boolean provider configuration readiness.")
    p_init = sub.add_parser("init", help="Provision per-run keys and TLS certificates.")
    p_init_mode = p_init.add_mutually_exclusive_group()
    p_init_mode.add_argument(
        "--rotate-tls",
        action="store_true",
        help="Replace only the short-lived TLS leaves of an initialized run; keeps the AEAD keys.",
    )
    p_init_mode.add_argument(
        "--grocery-seed",
        default=None,
        help="Seed for grocery weekly flyers ('demo' or 16 lowercase hex chars; default random).",
    )
    p_buy = sub.add_parser("buy", help="Recall memory and execute an encrypted caption purchase.")
    p_buy.add_argument(
        "--broker-port",
        type=int,
        default=int(os.environ.get("MARKET_BASE_PORT", str(DEFAULT_BASE_PORT))),
    )
    p_buy.add_argument(
        "--launch-peers",
        action="store_true",
        help="Start temporary local peers for this CLI purchase if not already running.",
    )

    p_peer = sub.add_parser("peer", help="Run a persistent local peer service.")
    p_peer.add_argument("role", choices=("broker", *SELLER_OFFSETS))
    p_peer.add_argument("--port", type=int, default=None)
    p_peer.add_argument("--broker-port", type=int, default=None)
    for seller_id in SELLER_OFFSETS:
        p_peer.add_argument(f"--{seller_id}-port", type=int, default=None)
    p_peer.add_argument("--parent-pid", type=int, default=None, help=argparse.SUPPRESS)

    p_worker = sub.add_parser("buyer-worker", help="Internal restartable buyer worker loop.")
    p_worker.add_argument("--broker-port", type=int, required=True)
    p_worker.add_argument("--req-fd", type=int, required=True)
    p_worker.add_argument("--resp-fd", type=int, required=True)

    p_serve = sub.add_parser("serve", help="Run the Caption Desk web server and local peers.")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--base-port", type=int, default=None)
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
            if "credits" in offer:
                print(
                    f"  {marker} {offer['seller_name']}: {offer['credits']} credits, "
                    f"{offer['mode']} ({offer['status_label']})"
                )
            elif "quote" in offer:
                print(
                    f"  {marker} {offer['seller_name']}: ${offer['quote']['total']} delivered, "
                    f"{offer['mode']} ({offer['status_label']})"
                )
            else:
                print(
                    f"  {marker} {offer['seller_name']}: {offer['mode']}, "
                    f"{offer['distance_tenths'] / 10:.1f} mi, ${offer['delivery']} delivery"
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
        # M2: every returned source ID, its dataset and Cognee data/chunk IDs.
        for excerpt in evidence.get("excerpts", []):
            parts = [
                "  source",
                str(excerpt.get("record_id") or "?"),
                str(excerpt.get("dataset_name") or "?"),
                f"dataset={str(excerpt.get('dataset_id') or '?')[:8]}",
            ]
            if excerpt.get("data_id"):
                parts.append(f"data={excerpt['data_id']}")
            if excerpt.get("chunk_id"):
                parts.append(f"chunk={excerpt['chunk_id']}")
            print(" ".join(parts))
        order = payload.get("order")
        if isinstance(order, dict) and order.get("vtt"):
            print(
                f"order={order['order_id']} tls={order['badges']['connection']['label']} "
                f"sealed={order['badges']['sealed_message']['order_ciphertext_bytes']}B"
            )
            print(order["vtt"], end="")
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
        res = (
            rotate_run_tls(adapter.paths)
            if args.rotate_tls
            else init_run_crypto(adapter.paths, grocery_seed=args.grocery_seed)
        )
        return 0, res
    if args.command == "load":
        res = await service.load(Path(args.offers), Path(args.brief))
        return 0, res
    if args.command == "ask":
        res = await service.ask()
        return (0 if res["status"] == "selected" else 2), res
    if args.command == "feedback":
        if args.mode in ("full", "scan"):
            product = "contract_review"
        elif args.mode in ("organic", "any"):
            product = "groceries"
        else:
            product = "captions"
        res = await service.feedback(args.mode, args.cap, product)
        return (0 if res["status"] in ("selected", "recalled") else 2), res
    if args.command == "load-contracts":
        res = await service.load_contracts(Path(args.contracts))
        return 0, res
    if args.command == "load-groceries":
        res = await service.load_groceries(Path(args.groceries))
        return 0, res
    if args.command == "peer":
        base_port = int(os.environ.get("MARKET_BASE_PORT", str(DEFAULT_BASE_PORT)))
        offsets = {"broker": 0, **SELLER_OFFSETS}
        port = args.port if args.port is not None else (base_port + offsets[args.role])
        await run_peer_server(
            adapter.paths,
            args.role,
            port=port,
            # Sellers advertise the broker's URL in their card: default to the base port,
            # never to port - 1 (that is Mint's port when Pine is started by hand).
            broker_port=args.broker_port if args.broker_port is not None else base_port,
            seller_ports={
                sid: port_override
                for sid in SELLER_OFFSETS
                if (port_override := getattr(args, f"{sid}_port")) is not None
            },
            parent_pid=args.parent_pid,
        )
        return 0, {"status": "stopped", "role": args.role}

    if args.command == "buyer-worker":
        client = MarketplaceClient(adapter.paths, broker_port=args.broker_port)
        worker_service = BuyerService(adapter, client=client)
        try:
            await run_buyer_worker_loop(args.req_fd, args.resp_fd, worker_service)
        finally:
            await client.close()
        return 0, {"status": "stopped"}

    if args.command == "buy":
        cluster: PeerCluster | None = None
        broker_port = args.broker_port
        if args.launch_peers:
            cluster = PeerCluster(adapter.paths, base_port=broker_port, repo_root=REPO_ROOT)
            await cluster.start()
        client = MarketplaceClient(adapter.paths, broker_port=broker_port)
        try:
            res = await service.buy(client=client)
        finally:
            await client.close()
            if cluster is not None:
                await cluster.stop()
        return (0 if res["status"] == "selected" else 2), res

    if args.command == "serve":
        if crypto_dir(adapter.paths).exists():
            check_tls_leaves(adapter.paths, min_remaining=TLS_SERVE_MIN_REMAINING)
        await serve_app(
            adapter.paths,
            host=args.host,
            port=args.port,
            base_port=args.base_port,
            repo_root=REPO_ROOT,
        )
        return 0, {"status": "stopped"}

    if args.command == "load-build":
        res = await service.load_build()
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
    except (MemoryError, WireError, EvidenceError) as exc:
        payload = error_payload(exc.code, exc.message, pid=os.getpid())
        _print_result(payload, as_json=args.as_json)
        return 1
    except Exception as exc:
        # Never print a traceback, path or exception text (v2.1:150). The class name
        # goes to stderr (the supervisor log) so a failed `serve` start-up is diagnosable.
        print(f"internal_error ({type(exc).__name__})", file=sys.stderr, flush=True)
        payload = error_payload("internal_error", "Unexpected internal error.", pid=os.getpid())
        _print_result(payload, as_json=args.as_json)
        return 1
    _print_result(payload, as_json=args.as_json)
    return code


def main() -> None:  # pragma: no cover
    sys.exit(run_cli())


if __name__ == "__main__":  # pragma: no cover
    main()
