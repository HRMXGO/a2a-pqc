"""Teaching 💡House from the page happens only in the chat (or by voice), for both products.

The page script runs in Node against a minimal DOM built from index.html (tests/page_harness.mjs),
talking to a real local web app over the chat test market (fake Cognee and session cache, mocked
sellers, the keyword reader), so nothing here reaches the network.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from tests.test_pins_page import _drive

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "market" / "static"
NODE = shutil.which("node")
DEAL_BREAKER = "uncapped liability is a deal-breaker, always get a full review"
LOOSER = "From now on a quick risk scan is enough for contracts, max 5 credits"


def _said(words: str) -> str:
    """The panel quotes the buyer's own words with the time they said them (local time)."""
    return rf"“{re.escape(words)}” \(your words, \d\d:\d\d\)"


def test_what_harbor_remembers_is_read_only_and_the_page_never_saves_a_rule_itself() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    memory = html.split('<section class="card memory"', 1)[1].split("</section>", 1)[0]
    assert not re.search(r"<(?:form|input|button|select|textarea|fieldset|label)\b", memory)
    assert 'id="rule-reason"' in memory and 'id="rule-versions"' in memory and 'id="memory-pin-list"' in memory
    assert "tell 💡House in the chat or by voice" in re.sub(r"<[^>]+>", "", memory)
    testing = html.split('<section class="card testing"', 1)[1].split("</section>", 1)[0]
    assert 'id="btn-restart"' in testing and 'id="btn-cutoff"' in testing
    # /api/feedback stays the chat's internal path and the operators'; the page never calls it.
    assert "/api/feedback" not in js and "feedback-form" not in js and "reviewDepth" not in js
    # Reasons are only ever the buyer's own words, as Cognee kept them: none is written in the page.
    assert "deal-breaker" not in js and "Uncapped liability" not in js and "confidentiality" not in js
    assert "innerHTML" not in js and "localStorage" not in js
    assert not re.search(r"<style\b|\s(?:style|on\w+)=|<script(?![^>]*\bsrc=)", html, re.I)


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_the_page_teaches_a_contract_rule_in_the_chat_and_shows_why_in_the_buyers_words(tmp_path) -> None:
    result = _drive(tmp_path, "teach")
    steps = result["steps"]

    search = steps["search"]
    assert search["title"] == "💡House recommends Cedar Contract Review"
    assert search["label"] == "Review depth"
    assert (search["style"], search["budget"], search["reason"]) == ("Quick risk scan", "Up to 6 credits", None)
    assert search["source"] == (
        "From your contract brief (B2) in Cognee. 💡House follows your latest rule and keeps the history."
    )
    assert search["versions"] == ["B2 · your contract brief | Quick risk scan, up to 6 credits | 💡House follows this one."]
    assert search["history_hidden"] is False and search["pins"] == [] and search["testing_hidden"] is False
    assert "contract_offers_v1" in search["sources"] and "contract_rules_v1" in search["sources"]

    permanent = steps["permanent"]
    assert any(re.search(r"as a contract rule \(v1\)\. Your words are kept with it: “" + re.escape(DEAL_BREAKER), line)
               for line in permanent["log"])
    content = "Contract reviews must be a full clause review."
    pinned = permanent["notes"][0]
    assert pinned.startswith(f"Pinned rule | {content} | ") and re.search(_said(DEAL_BREAKER), pinned)

    taught = steps["taught"]
    assert (taught["style"], taught["budget"]) == ("Full clause review", "Up to 6 credits")
    assert re.fullmatch(_said(DEAL_BREAKER), taught["reason"])
    assert taught["source"] == "Your correction v1 (replaced your contract brief B2). History in Cognee: B2 · v1 10:00."
    newest, brief = taught["versions"]
    assert re.fullmatch(
        r"v1 · 10:00 \| Full clause review, up to 6 credits \| " + _said(DEAL_BREAKER) + r" \| 💡House follows this one\.",
        newest,
    )
    assert brief == "B2 · your contract brief | Quick risk scan, up to 6 credits"
    (pin,) = taught["pins"]
    assert re.fullmatch(re.escape(content) + r" \| " + _said(DEAL_BREAKER), pin)
    assert "from note" in taught["excerpts"]  # F2 v1 names its note; the words are not in the record
    assert DEAL_BREAKER not in taught["excerpts"]

    replaced = steps["replaced"]
    assert (replaced["style"], replaced["budget"]) == ("Quick risk scan", "Up to 5 credits")
    assert re.fullmatch(_said(LOOSER), replaced["reason"])
    v2, v1, _brief = replaced["versions"]
    assert v2.startswith("v2 · 10:00 | Quick risk scan, up to 5 credits | “From now on a quick risk scan")
    assert v2.endswith("| 💡House follows this one.")
    assert re.fullmatch(r"v1 · 10:00 \| Full clause review, up to 6 credits \| " + _said(DEAL_BREAKER), v1)

    restarted = steps["restarted"]
    assert restarted["process"] == "Restart · PID 91 → 92"
    assert restarted["versions"] == replaced["versions"] and restarted["reason"] == replaced["reason"]
    assert restarted["log"][0].startswith("💡House | 💡House restarted.")
    assert steps["cut"]["test_button"] == "Ask 💡House to buy a review"
    assert "spent 0 credits" in steps["refused"]["explanation"]

    paths = [c["path"] for c in result["calls"]]
    assert "/api/feedback" not in paths
    assert paths.count("/api/chat/note") == 2
