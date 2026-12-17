"""Security, schema, allowlist, and HTTP serving checks for grocery store SVG logos."""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import aiohttp
from aiohttp import web

from market.groceries import GROCERY_SELLERS
from market.memory import resolve_run_paths
from market.web import STATIC_ALLOWLIST, STATIC_DIR, create_web_app
from tests.test_peers import _free_port_block
from tests.test_web_t7_fixes import _NoSpawnWorker

LOGOS_DIR = STATIC_DIR / "logos"
MAX_SVG_BYTES = 1536
SVG_NS = "{http://www.w3.org/2000/svg}"
ALLOWED_TAGS = frozenset({"svg", "g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon"})
ALLOWED_ATTRS = frozenset({
    "viewBox", "width", "height", "x", "y", "rx", "ry", "cx", "cy", "r",
    "x1", "y1", "x2", "y2", "d", "points",
    "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "transform",
})
FORBIDDEN_RE = re.compile(
    r"<!doctype|<!entity|<script|<style|<foreignobject|\bon[a-z]+\s*=|\bhref\s*=|\bxlink:|\bstyle\s*=|url\s*\(|javascript:|data:",
    re.I,
)


def _local_tag(tag: str) -> str:
    assert tag.startswith(SVG_NS), f"unexpected namespace in tag {tag!r}"
    return tag[len(SVG_NS):]


def test_grocery_svg_logos_exist_are_safe_and_distinct() -> None:
    seen_contents: set[bytes] = set()
    for sid in sorted(GROCERY_SELLERS):
        path = LOGOS_DIR / f"{sid}.svg"
        assert path.is_file(), f"missing logo {path}"
        raw_bytes = path.read_bytes()
        assert 0 < len(raw_bytes) <= MAX_SVG_BYTES, f"{path.name} is {len(raw_bytes)} bytes (> {MAX_SVG_BYTES})"
        seen_contents.add(raw_bytes)
        raw_text = raw_bytes.decode("utf-8")
        assert not FORBIDDEN_RE.search(raw_text), f"forbidden token in {path.name}"

        root = ET.fromstring(raw_text)
        assert _local_tag(root.tag) == "svg"
        assert root.attrib.get("viewBox") == "0 0 48 48"
        for elem in root.iter():
            tag = _local_tag(elem.tag)
            assert tag in ALLOWED_TAGS, f"disallowed SVG tag {tag!r} in {path.name}"
            for attr in elem.attrib:
                assert attr in ALLOWED_ATTRS, f"disallowed SVG attr {attr!r} in {path.name}"
    assert len(seen_contents) == len(GROCERY_SELLERS)


def test_app_js_logos_match_static_allowlist() -> None:
    expected = {sid: f"/static/logos/{sid}.svg" for sid in GROCERY_SELLERS}
    for sid, route in expected.items():
        assert route in STATIC_ALLOWLIST
        filename, content_type = STATIC_ALLOWLIST[route]
        assert filename == f"logos/{sid}.svg"
        assert content_type == "image/svg+xml; charset=utf-8"

    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    match = re.search(r"const LOGOS\s*=\s*\{([^}]+)\};", js)
    assert match, "LOGOS map not found in app.js"
    found = dict(re.findall(r"(\w+)\s*:\s*\"([^\"]+)\"", match.group(1)))
    assert found == expected


def test_web_app_serves_allowlisted_svg_logos_with_security_headers(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="logos1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    port = _free_port_block(1)

    async def _run() -> None:
        app = create_web_app(paths, _NoSpawnWorker(paths, broker_port=1), port=port, env={})
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        base = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession(trust_env=False) as sess:
                for sid in sorted(GROCERY_SELLERS):
                    async with sess.get(f"{base}/static/logos/{sid}.svg") as resp:
                        assert resp.status == 200
                        assert resp.headers["Content-Type"].startswith("image/svg+xml")
                        assert resp.headers["X-Content-Type-Options"] == "nosniff"
                        assert resp.headers["X-Frame-Options"] == "DENY"
                        csp = resp.headers["Content-Security-Policy"]
                        assert "img-src 'self' data:" in csp
                        assert "script-src 'self'" in csp
                        assert await resp.read() == (LOGOS_DIR / f"{sid}.svg").read_bytes()

                for bad in ("/static/logos/unknown.svg", "/static/logos/../index.html"):
                    async with sess.get(f"{base}{bad}") as resp:
                        assert resp.status == 404
        finally:
            await runner.cleanup()

    asyncio.run(_run())
