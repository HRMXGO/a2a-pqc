"""Public-URL checks for Caption Desk on Luxor (stdlib only; run locally with python3 -I).

Usage: python3 -I deploy/luxor_verify_app.py [--expect-run=RUN] [--allow-writes] [--protected-runs=demo]
         [--expect-app=caption-market] [--expect-title=TEXT] [--env-file=deploy/.env.luxor] URL STEP...

Read-only steps (safe on the demo run): anon, page, page-has:TEXT, page-lacks:TEXT, health, state[:PARSER], ask,
buy[:SELLER], search:QUERY[:EXPECT], chat:MESSAGE[:EXPECT], purchase:QUERY[:SELLER] (captions and contract review
only), restart-buyer, build[:ID].
(Caption and contract orders, searches and chat messages never write a rule into the Cognee store; only load,
load-build and feedback do. A chat message may keep that conversation's filters in Cognee session memory; it never
buys or saves a rule. A grocery purchase advances the run's demo week in grocery_orders.json, so purchase: for a
grocery_basket offer is treated as a write step.)
Write steps change the run's Cognee store or persisted state: feedback (stores the next version of a rule;
versions are never removed), cut, restore (persisted memory cutoff), and purchase: when the selected offer is a
grocery_basket (advances the demo week). They need --allow-writes and are ALWAYS refused when /health reports a
protected run (default: demo), because a corrected or week-advanced demo store loses the live week-1 demo moment
(P8 review B1, F4). The run is read from the anonymous /health before any step runs.

  anon            GET /health is open and says app=caption-market; GET / and POST /api/buy without auth -> 401
  page            authenticated GET / (HTML + CSP) and its static assets -> 200; non-empty <title>
                  (containing --expect-title if given; the product name changes, so it is not hard-coded)
  page-has:TEXT   authenticated GET / contains TEXT (e.g. the agent's on-screen name)
  page-lacks:TEXT authenticated GET / does not contain TEXT (e.g. a removed form's id)
  health          print run, buyer_pid, memory_connected
  state[:PARSER]  authenticated GET /api/state -> status ok, same run as /health, memory_connected true; prints the
                  chat's intent parser (and why it fell back); PARSER, if given, must appear in its name or label
                  (e.g. gemini, keywords)
  ask             POST /api/ask -> show which seller qualifies
  buy[:SELLER]    POST /api/buy -> status selected (and seller name == SELLER if given)
  search:QUERY[:EXPECT]  POST /api/ask {"query": QUERY} (directory search, scored by recalled rules).
                  EXPECT: none (no matches) | any (at least one offer) | A,B,... (each seller name appears)
  chat:MESSAGE[:EXPECT]  POST /api/chat {"message": MESSAGE} (a new conversation; MESSAGE has no ':'), as the
                  page's chat box does -> prints the parser that read it and the scored offers; EXPECT as for search
  purchase:QUERY[:SELLER]  search QUERY, then POST /api/buy {"query", "offer_id"} (plus shown week and total for
                  groceries) for the top eligible offer, as the page's Buy button does -> status selected (seller ==
                  SELLER if given). Read-only for captions and contracts; a grocery_basket purchase advances the demo
                  week and is therefore a write step (refused with exit 3 on protected runs, needs --allow-writes
                  elsewhere)
  feedback[:MODE[:CAP]]  POST /api/feedback (default speakers:5). MODE speakers|basic is a caption rule (F1),
                  full|scan a contract review rule (F2, "product": "contract_review"), organic|any a grocery rule
                  (F3, "product": "groceries"). A new rule is stored as the next version and becomes 💡House's rule;
                  the rule it already follows is a no-op. Prints the version, whether anything was written, and the
                  rule history.
  restart-buyer   POST /api/restart-buyer -> new buyer PID != old PID
  cut             POST /api/cognee-access {"connected": false}, then POST /api/buy must fail closed:
                  HTTP 503, status=error, reason_code=memory_disconnected
  restore         POST /api/cognee-access {"connected": true}
  build[:ID]      POST /api/build-answer -> an Entire checkpoint id (== ID if given)
Credentials: MARKET_DEMO_USER / MARKET_DEMO_PASSWORD from --env-file (default deploy/.env.luxor). Never printed.
Exit 0 only if every step passes.
"""

from __future__ import annotations

import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TIMEOUT_S = 300
WRITE_STEPS = {"feedback", "cut", "restore"}


def load_creds(path: Path) -> tuple[str, str]:
    vals: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if m:
            vals[m.group(1)] = m.group(2).strip().strip("'\"")
    return vals.get("MARKET_DEMO_USER", "producer") or "producer", vals["MARKET_DEMO_PASSWORD"]


class Client:
    def __init__(self, url: str, user: str, secret: str) -> None:
        self.url = url.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()

    def req(self, method: str, path: str, body: dict | None = None, auth: bool = True):
        headers = {"Accept": "application/json, text/html"}
        data = None
        if auth:
            headers["Authorization"] = self.auth
        if method == "POST":
            headers.update({"Content-Type": "application/json", "Origin": self.url, "X-Caption-Desk": "1"})
            data = json.dumps(body or {}).encode()
        r = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(r, timeout=TIMEOUT_S) as resp:
                status, hdrs, raw = resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            status, hdrs, raw = e.code, dict(e.headers), e.read()
        ms = (time.perf_counter() - t0) * 1000
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw.decode("utf-8", "replace")
        return status, hdrs, payload, ms


def hget(headers: dict, name: str) -> str:
    return next((v for k, v in headers.items() if k.lower() == name.lower()), "")


def seller_of(p) -> str | None:
    sel = (p.get("decision") or {}).get("selected") if isinstance(p, dict) else None
    return (sel or {}).get("seller_name") or (sel or {}).get("seller_id")


def offers_of(p) -> tuple[dict, list]:
    d = p.get("decision") if isinstance(p, dict) and isinstance(p.get("decision"), dict) else {}
    return d, d.get("offers") or (p.get("offers") if isinstance(p, dict) else None) or []


def _format_offer(o: dict) -> str:
    name = o.get("seller_name") or o.get("seller_id")
    base = f"{name} {o.get('record_id')} {o.get('mode')}"
    if o.get("deliverable_kind") == "grocery_basket" or isinstance(o.get("quote"), dict):
        q = o.get("quote") if isinstance(o.get("quote"), dict) else {}
        price = f"${q.get('total')} week={q.get('week')}" if q else "unquoted"
        return (
            f"{base} {price}{' eligible' if o.get('eligible') else ''}"
            f"{' SELECTED' if o.get('selected') else ''}"
        )
    return (
        f"{base} {o.get('credits')}cr score={o.get('score')}"
        f"{' eligible' if o.get('eligible') else ''}"
        f"{' SELECTED' if o.get('selected') else ''}"
    )


def shown_offers(offers: list) -> str:
    return "; ".join(_format_offer(o) for o in offers)


def offers_match(offers: list, expect: str) -> bool:
    """EXPECT: none (no offers) | '' or any (at least one) | A,B,... (each name appears in some seller name)."""
    names = [str(o.get("seller_name") or o.get("seller_id") or "?") for o in offers]
    if expect == "none":
        return not offers
    if expect in ("", "any"):
        return bool(offers)
    return all(any(w.lower() in n.lower() for n in names) for w in expect.split(","))


def badges_of(p) -> str:
    """Short proof strings from an order result (TLS group / sealed preview), whatever the nesting."""
    found: list[str] = []

    def walk(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
        elif isinstance(o, str) and re.search(r"group|tls_version|cipher|preview", key, re.I):
            found.append(f"{key}={o[:40]}")

    walk(p)
    return ", ".join(dict.fromkeys(found))[:300]


def main(argv: list[str]) -> int:
    opts = {a.split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "1") for a in argv if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    env_file = opts.get("--env-file", "deploy/.env.luxor")
    protected = {r for r in opts.get("--protected-runs", "demo").split(",") if r}
    expect_app = opts.get("--expect-app", "caption-market")
    expect_title = opts.get("--expect-title", "")
    if len(args) < 2:
        print(__doc__)
        return 2
    url, steps = args[0], args[1:]
    if not url.startswith("https://"):
        print("refused: URL must be https:// (Basic Auth credentials are sent)")
        return 2
    c = Client(url, *load_creds(Path(env_file)))
    s0, _, h0, _ = c.req("GET", "/health", auth=False)
    run = h0.get("run") if isinstance(h0, dict) else None
    print(f"target: /health {s0} app={h0.get('app') if isinstance(h0, dict) else '?'} run={run}", flush=True)
    if "--expect-run" in opts and run != opts["--expect-run"]:
        print(f"refused: served run is {run!r}, expected {opts['--expect-run']!r}; no step was run")
        return 1
    writes = [st for st in steps if st.partition(":")[0] in WRITE_STEPS]
    if writes and run in protected:
        print(f"refused: {writes} would write into protected run {run!r} (protected: {sorted(protected)}); "
              "no step was run")
        return 3
    if writes and "--allow-writes" not in opts:
        print(f"refused: {writes} write into run {run!r}; pass --allow-writes on a rehearsal run; no step was run")
        return 3
    ok_all = True

    def report(step: str, ok: bool, msg: str) -> None:
        nonlocal ok_all
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'}  {step:<14} {msg}", flush=True)

    for step in steps:
        name, _, want = step.partition(":")
        if name == "anon":
            s1, _, h, _ = c.req("GET", "/health", auth=False)
            s2, hd2, _, _ = c.req("GET", "/", auth=False)
            s3, _, _, _ = c.req("POST", "/api/buy", auth=False)
            ok = s1 == 200 and isinstance(h, dict) and h.get("app") == expect_app and s2 == 401 and s3 == 401
            report(step, ok, f"/health {s1} app={h.get('app') if isinstance(h, dict) else '?'}; anon GET / {s2} "
                             f"(WWW-Authenticate: {'yes' if hget(hd2, 'WWW-Authenticate') else 'no'}); anon POST /api/buy {s3}")
        elif name == "page":
            s, hd, body, ms = c.req("GET", "/")
            html = body if isinstance(body, str) else ""
            assets = re.findall(r'(?:src|href)="(/[^"]+\.(?:js|css))"', html)
            st = {a: c.req("GET", a)[0] for a in assets}
            m = re.search(r"<title>([^<]*)</title>", html)
            title = m.group(1).strip() if m else ""
            title_ok = bool(title) and (not expect_title or expect_title in title)
            ok = s == 200 and title_ok and all(v == 200 for v in st.values()) and bool(assets)
            csp = hget(hd, "Content-Security-Policy")
            report(step, ok, f"GET / {s} in {ms:.0f} ms, title={title!r}"
                             f"{'' if title_ok else f' (expected {expect_title!r})'}, CSP={'yes' if csp else 'no'}, "
                             f"assets {st}")
        elif name in ("search", "purchase"):
            query, _, expect = want.partition(":")
            s, _, p, ms = c.req("POST", "/api/ask", {"query": query})
            d, offers = offers_of(p)
            shown = shown_offers(offers)
            status = p.get("status") if isinstance(p, dict) else None
            if name == "search":
                ok = s == 200 and offers_match(offers, expect)
                scored = all(o.get("score") is not None or o.get("quote") is not None for o in offers)
                ev = p.get("evidence") if isinstance(p, dict) and isinstance(p.get("evidence"), dict) else {}
                srcs = ", ".join(str(x.get("dataset_name") or x.get("label")) for x in ev.get("sources") or [])
                rd = p.get("readiness") if isinstance(p, dict) and isinstance(p.get("readiness"), dict) else {}
                rk = {k: v for k, v in rd.items() if "count" in k or "loaded" in k}
                report(step, ok, f"HTTP {s} in {ms:.0f} ms status={status} product={d.get('product')} "
                                 f"scored={scored} offers [{shown}]"
                                 f"{f' memory=[{srcs}]' if srcs else ''}{f' readiness={rk}' if rk else ''}")
            else:
                sel = next((o for o in offers if o.get("selected")), None)
                if s != 200 or sel is None:
                    report(step, False, f"search HTTP {s} status={status}: no selected offer [{shown}]")
                    continue
                buy_body: dict[str, object] = {"query": query, "offer_id": sel.get("record_id")}
                if sel.get("deliverable_kind") == "grocery_basket":
                    if run in protected:
                        print(
                            f"refused: {step!r} would buy groceries and advance the demo week in protected run "
                            f"{run!r} (protected: {sorted(protected)}); no order was placed"
                        )
                        return 3
                    if "--allow-writes" not in opts:
                        print(
                            f"refused: {step!r} buys groceries and advances the week in run {run!r}; "
                            "pass --allow-writes on a rehearsal run; no order was placed"
                        )
                        return 3
                    q = sel.get("quote") if isinstance(sel.get("quote"), dict) else {}
                    if "week" in q and "total" in q:
                        buy_body["week"] = q["week"]
                        buy_body["total"] = q["total"]
                s2, _, p2, ms2 = c.req("POST", "/api/buy", buy_body)
                seller = seller_of(p2)
                ok = (s2 == 200 and isinstance(p2, dict) and p2.get("status") == "selected"
                      and (not expect or expect.lower() in str(seller).lower()))
                report(step, ok, f"best match {sel.get('seller_name')} {sel.get('record_id')}; buy HTTP {s2} in "
                                 f"{ms2:.0f} ms status={p2.get('status') if isinstance(p2, dict) else '?'} "
                                 f"seller={seller} {badges_of(p2)}")
        elif name in ("page-has", "page-lacks"):
            s, _, body, ms = c.req("GET", "/")
            html = body if isinstance(body, str) else ""
            found = bool(want) and want in html
            ok = s == 200 and bool(html) and (found if name == "page-has" else not found)
            report(step, ok, f"GET / {s} in {ms:.0f} ms: {want!r} {'found' if found else 'not found'}")
        elif name == "chat":
            message, _, expect = want.partition(":")
            s, _, p, ms = c.req("POST", "/api/chat", {"message": message})
            d, offers = offers_of(p)
            chat = p.get("chat") if isinstance(p, dict) and isinstance(p.get("chat"), dict) else {}
            intent = chat.get("intent") if isinstance(chat.get("intent"), dict) else {}
            parser = intent.get("parser") if isinstance(intent.get("parser"), dict) else {}
            ok = s == 200 and bool(chat) and offers_match(offers, expect)
            scored = all(o.get("score") is not None or o.get("quote") is not None for o in offers)
            note = f" notice={parser.get('notice')!r}" if parser.get("notice") else ""
            report(step, ok, f"HTTP {s} in {ms:.0f} ms status={p.get('status') if isinstance(p, dict) else p!r:.80} "
                             f"plan={chat.get('status')} read_by={parser.get('label')} "
                             f"({parser.get('latency_ms')} ms){note} product={d.get('product')} scored={scored} "
                             f"offers [{shown_offers(offers)}]")
        elif name == "state":
            s, _, st, _ = c.req("GET", "/api/state")
            it = st.get("intent") if isinstance(st, dict) and isinstance(st.get("intent"), dict) else {}
            parser_ok = not want or want.lower() in f"{it.get('parser')} {it.get('label')}".lower()
            ok = (s == 200 and isinstance(st, dict) and st.get("status") == "ok" and st.get("run") == run
                  and st.get("memory_connected") is True and parser_ok)
            report(step, ok, f"HTTP {s} {json.dumps(st, ensure_ascii=False)[:500]}"
                             f"{'' if parser_ok else f' (expected parser {want!r})'}")
        elif name == "health":
            s, _, h, _ = c.req("GET", "/health", auth=False)
            report(step, s == 200, json.dumps(h)[:200])
        elif name in ("ask", "buy"):
            s, _, p, ms = c.req("POST", f"/api/{name}")
            seller = seller_of(p)
            ok = s == 200 and isinstance(p, dict) and p.get("status") == "selected" and (not want or seller == want)
            extra = f" badges: {badges_of(p)}" if name == "buy" and ok else ""
            report(step, ok, f"HTTP {s} in {ms:.0f} ms status={p.get('status') if isinstance(p, dict) else p!r:.80} "
                             f"reason={p.get('reason_code') if isinstance(p, dict) else ''} seller={seller} "
                             f"buyer_pid={p.get('pid') if isinstance(p, dict) else ''}{extra}")
        elif name == "feedback":
            mode, _, cap_s = (want or "speakers").partition(":")
            if mode not in ("speakers", "basic", "full", "scan", "organic", "any") or not re.fullmatch(r"[1-9][0-9]?", cap_s or "5"):
                report(step, False, "usage: feedback[:speakers|basic|full|scan|organic|any[:CAP 1-99]]")
                continue
            body: dict[str, object] = {"mode": mode, "cap": int(cap_s or "5")}
            if mode in ("full", "scan"):
                body = {"product": "contract_review", **body}
            elif mode in ("organic", "any"):
                body = {"product": "groceries", **body}
            s, _, p, ms = c.req("POST", "/api/feedback", body)
            ok = s == 200 and isinstance(p, dict) and p.get("status") not in ("error", "refused")
            d = p.get("decision") if isinstance(p, dict) and isinstance(p.get("decision"), dict) else {}
            history = ", ".join(
                f"{r.get('record_id')}" + (f" v{r.get('version')}" if r.get("version") else "")
                + (f" {r.get('mode')}/{r.get('cap')}" if isinstance(r, dict) else "")
                for r in d.get("rules") or [] if isinstance(r, dict)
            )
            report(step, ok, f"HTTP {s} in {ms:.0f} ms status={p.get('status') if isinstance(p, dict) else p!r:.80} "
                             f"reason={p.get('reason_code') if isinstance(p, dict) else ''} "
                             f"version={p.get('version') if isinstance(p, dict) else ''} "
                             f"written={p.get('mutated') if isinstance(p, dict) else ''} "
                             f"rule={d.get('effective_rule')} history=[{history}]")
        elif name == "restart-buyer":
            s, _, p, ms = c.req("POST", "/api/restart-buyer")
            o, n = (p.get("old_pid"), p.get("new_pid")) if isinstance(p, dict) else (None, None)
            rec = p.get("recalled") if isinstance(p, dict) else None
            ok = s == 200 and o and n and o != n
            report(step, bool(ok), f"HTTP {s} in {ms:.0f} ms buyer PID {o} -> {n}; fresh recall seller={seller_of(rec)}")
        elif name == "cut":
            s1, _, p1, _ = c.req("POST", "/api/cognee-access", {"connected": False})
            s2, _, p2, ms = c.req("POST", "/api/buy")
            # Disconnected memory fails closed: HTTP 503, status=error, reason_code=memory_disconnected
            # (409/refused is reserved for no_eligible_seller, v2.1:150).
            ok = (s1 == 200 and s2 == 503 and isinstance(p2, dict) and p2.get("status") == "error"
                  and p2.get("reason_code") == "memory_disconnected")
            report(step, ok, f"cut HTTP {s1} ({p1.get('status') if isinstance(p1, dict) else p1!r:.60}); buy HTTP {s2} in "
                             f"{ms:.0f} ms status={p2.get('status') if isinstance(p2, dict) else ''} "
                             f"reason={p2.get('reason_code') if isinstance(p2, dict) else ''}")
        elif name == "build":
            s, _, p, ms = c.req("POST", "/api/build-answer")
            cp = re.search(r"01[0-9A-HJKMNP-TV-Z]{24}", json.dumps(p))
            got = cp.group(0) if cp else None
            ok = s == 200 and (got == want if want else bool(got))
            report(step, ok, f"HTTP {s} in {ms:.0f} ms checkpoint_id={got}")
        elif name == "restore":
            s, _, p, _ = c.req("POST", "/api/cognee-access", {"connected": True})
            report(step, s == 200, f"HTTP {s} status={p.get('status') if isinstance(p, dict) else p!r:.60}")
        else:
            report(step, False, "unknown step")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
