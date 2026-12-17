// Runs market/static/app.js against a minimal fake DOM built from index.html, with fetch
// pointed at a real local web app. Drives one scenario and prints what the page showed.
// Usage: node tests/page_harness.mjs <base-url> <index.html> <app.js> <scenario>
import { readFileSync } from "node:fs";
import vm from "node:vm";

const [base, htmlPath, jsPath, scenario] = process.argv.slice(2);
const html = readFileSync(htmlPath, "utf8");

class El {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.id = attrs.id ?? "";
    this.hidden = "hidden" in attrs;
    this.disabled = "disabled" in attrs;
    this.value = attrs.value ?? "";
    this.max = attrs.max ?? "";
    this.min = attrs.min ?? "";
    this._text = "";
    this.childNodes = [];
    this.dataset = {};
    this.attrs = { ...attrs };
    this.listeners = {};
    this.className = attrs.class ?? "";
    this._classes = new Set(this.className ? this.className.split(/\s+/) : []);
  }
  get textContent() {
    return this._text + this.childNodes.map((c) => c.textContent).join("");
  }
  set textContent(v) {
    this._text = String(v ?? "");
    this.childNodes = [];
  }
  get valueAsNumber() { return Number(this.value); }
  checkValidity() {
    const n = Number(this.value);
    return this.value !== "" && Number.isInteger(n)
      && (this.min === "" || n >= Number(this.min)) && (this.max === "" || n <= Number(this.max));
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n instanceof El) n.parent = this;
      this.childNodes.push(typeof n === "string" ? { textContent: n } : n);
    }
  }
  get children() { return this.childNodes.filter((c) => c instanceof El); }
  get firstElementChild() { return this.children[0] ?? null; }
  remove() {
    if (this.parent) this.parent.childNodes = this.parent.childNodes.filter((c) => c !== this);
    this.parent = null;
  }
  replaceChildren(...nodes) {
    this._text = "";
    this.childNodes = [];
    this.append(...nodes);
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatch(type) {
    for (const fn of this.listeners[type] || []) fn({ type, target: this, preventDefault() {} });
  }
  click() { this.dispatch("click"); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  get classList() {
    const set = this._classes;
    return {
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      contains: (c) => set.has(c),
      toggle: (c, on = !set.has(c)) => (on ? set.add(c) : set.delete(c), on),
    };
  }
  focus() {}
  scrollIntoView() {}
  setCustomValidity() {}
  closest() { return null; }
  querySelector() { return new El("input"); }
  querySelectorAll() { return []; }
}

// Elements by id, with the initial hidden/value/max attributes from index.html.
const nodes = new Map();
for (const match of html.matchAll(/<(\w+)([^>]*\sid="([\w-]+)"[^>]*)>/g)) {
  const attrs = {};
  for (const a of match[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[a[1]] = a[2] ?? "";
  const node = new El(match[1], attrs);
  const text = html.slice(match.index + match[0].length).match(/^([^<]*)</);
  if (text && text[1].trim()) node._text = text[1].trim();
  nodes.set(attrs.id, node);
}
const body = new El("body");
globalThis.document = {
  body,
  activeElement: body,
  getElementById: (id) => {
    if (!nodes.has(id)) nodes.set(id, new El("div", { id }));
    return nodes.get(id);
  },
  createElement: (tag) => new El(tag),
  querySelectorAll: () => [],
};

const calls = [];
const realFetch = globalThis.fetch;
globalThis.fetch = (path, options = {}) => {
  calls.push({ path, method: options.method ?? "GET", body: options.body ? JSON.parse(options.body) : null });
  return realFetch(base + path, { ...options, headers: { ...(options.headers || {}), Origin: base } });
};

const byId = (id) => document.getElementById(id);
const text = (id) => (byId(id).hidden ? null : byId(id).textContent.trim());
async function until(check, what, ms = 8000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (check()) return;
    await new Promise((r) => setTimeout(r, 20));
  }
  throw new Error(`Timed out waiting for ${what}; title=${byId("task-title").textContent}; problem=${byId("problem").textContent}`);
}
const titled = (prefix) => until(() => byId("task-title").textContent.startsWith(prefix), prefix);
const rows = (id) => byId(id).childNodes.map((row) => row.childNodes.map((c) => c.textContent).join(" | "));
// What 💡House remembers, read-only: the rule, the buyer's words, the version history, the pins.
const memory = () => ({
  label: byId("style-label").textContent,
  style: text("style"),
  budget: text("budget"),
  reason: text("rule-reason"),
  source: text("source"),
  rule: text("rule"),
  history_hidden: byId("rule-history").hidden,
  versions: rows("rule-versions"),
  pins: byId("memory-pins").hidden ? [] : rows("memory-pin-list"),
  testing_hidden: byId("testing").hidden,
  sources: byId("sources").textContent,
  excerpts: byId("excerpts").textContent,
});
const nodesOf = (node) => [node, ...(node.childNodes ?? []).flatMap((c) => (c instanceof El ? nodesOf(c) : []))];
const button = (label) => nodesOf(byId("notes-list")).find((n) => n.tagName === "BUTTON" && n.textContent === label);
const lines = () => byId("chat-log").childNodes.map((row) => row.childNodes.map((c) => c.textContent).join(" | "));
const notes = () => byId("notes-list").childNodes.map((row) => row.childNodes.map((c) => c.textContent).join(" | "));
const send = (message) => {
  byId("chat-input").value = message;
  byId("chat-form").dispatch("submit");
};
const idle = () => until(() => !byId("btn-chat").disabled, "idle");
const search = async (words) => {
  byId("query").value = words;
  byId("search-form").dispatch("submit");
  await titled("💡House recommends");
  await idle();
};

if (scenario === "pins" || scenario === "teach" || scenario === "grocery" || scenario === "grocery_unscored") {
  // The conversation id lives in this tab's sessionStorage.
  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
}

const downloads = [];
const spokenLines = [];
let fakeRec = null;
if (scenario === "grocery") {
  // Capture blob downloads created by #btn-download (V2a).
  const origCreateElement = document.createElement;
  const blobs = new Map();
  let blobSeq = 0;
  globalThis.URL.createObjectURL = (blob) => {
    const url = `blob:test/${++blobSeq}`;
    blobs.set(url, blob);
    return url;
  };
  globalThis.URL.revokeObjectURL = () => {};
  document.createElement = (tag) => {
    const el = origCreateElement(tag);
    if (tag.toLowerCase() === "a") {
      el.click = () => {
        const blob = blobs.get(el.href);
        downloads.push({ download: el.download, type: blob?.type ?? null, blob });
      };
    }
    return el;
  };
  // Load voice.js with deterministic fake Web Speech APIs to exercise §18.3 voice handlers.
  const voicePath = jsPath.replace(/app\.js$/, "voice.js");
  vm.runInThisContext(readFileSync(voicePath, "utf8"), { filename: "voice.js" });
  globalThis.SpeechRecognition = class FakeRecognition {
    constructor() { fakeRec = this; }
    start() {}
    abort() { this.onend?.(); }
  };
  globalThis.SpeechSynthesisUtterance = class FakeUtterance {
    constructor(t) { this.text = t; }
  };
  globalThis.speechSynthesis = {
    cancel() {},
    speak(u) {
      spokenLines.push({ text: u.text, muted: byId("voice-state").dataset.state === "muted" });
      setTimeout(() => u.onend?.(), 5);
    },
  };
}
vm.runInThisContext(readFileSync(jsPath, "utf8"), { filename: "app.js" });
const out = { steps: {} };
await until(() => byId("memory-status").textContent === "Memory enabled", "page load");

if (scenario === "teach") {
  // 💡House is taught only in the chat: a note, then Make this a permanent rule.
  await search("contract review");
  out.steps.search = { title: byId("task-title").textContent, ...memory() };

  send("Quick risk scan of our NDA, up to 6 credits");
  await titled("💡House recommends");
  await idle();
  send("uncapped liability is a deal-breaker, always get a full review");
  await until(() => button("Make this a permanent rule"), "a note");
  await idle();
  button("Make this a permanent rule").click();
  await until(() => button("Unpin"), "a pin");
  await idle();
  out.steps.permanent = { log: lines().slice(-4), notes: notes() };

  await search("contract review");
  out.steps.taught = memory();

  // The next rule replaces it: a new version with its own words, the history kept.
  send("From now on a quick risk scan is enough for contracts, max 5 credits");
  await until(() => notes().some((n) => n.includes("quick risk scan") && n.includes("Make this a permanent rule")), "a second note");
  await idle();
  const second = nodesOf(byId("notes-list")).filter((n) => n.tagName === "BUTTON" && n.textContent === "Make this a permanent rule");
  second[second.length - 1].click();
  await until(() => lines().some((l) => l.includes("Replaced your earlier rule")), "the replacement");
  await idle();
  await search("contract review");
  out.steps.replaced = memory();

  // A restarted buyer recalls the rules, then this tab's conversation, from Cognee.
  byId("btn-restart").click();
  await until(() => (text("process-change") || "").startsWith("Restart"), "the restart");
  await idle();
  out.steps.restarted = { process: text("process-change"), log: lines().slice(-1), ...memory() };

  byId("btn-cutoff").click();
  await titled("💡House’s memory is disconnected");
  out.steps.cut = { test_button: text("btn-test") };
  byId("btn-test").click();
  await titled("💡House refused to buy");
  out.steps.refused = { explanation: text("explanation") };
  byId("btn-restore").click();
  await titled("Memory reconnected");
} else if (scenario === "pins") {
  out.steps.start = { log: lines(), notes_hidden: byId("notes").hidden };
  send("I need captions with speaker names for my workshop, max 5 credits");
  await titled("💡House recommends");
  send("From now on always speaker names, up to 4 credits, never Oak");
  await until(() => button("Make this a permanent rule"), "a note");
  button("Make this a permanent rule").click();
  await until(() => button("Unpin"), "a pin");
  await until(() => !byId("btn-chat").disabled, "idle");
  out.steps.pinned = { log: lines().slice(-4), notes: notes() };

  byId("btn-new-chat").click();
  await until(() => lines().some((l) => l.includes("I remember:")), "the greeting");
  out.steps.fresh = { log: lines(), notes: notes() };
  await until(() => !byId("btn-chat").disabled, "idle");
  send("I need captions for my workshop");
  await until(() => lines().some((l) => l.includes("Starting from your pinned notes")), "the pinned search");
  await until(() => !byId("btn-chat").disabled, "idle");
  out.steps.applied = { log: lines().filter((l) => l.includes("pinned notes")), query: byId("query").value };

  button("Unpin").click();
  await until(() => !button("Unpin"), "unpinned");
  out.steps.unpinned = { log: lines().slice(-2), notes: notes() };
} else if (scenario === "grocery_unscored") {
  const catalogSnapshot = () => byId("catalog").children.map((card) => {
    const head = card.children[0];
    const profile = card.children[1];
    const tiers = card.children.slice(2);
    const headImgs = nodesOf(head).filter((n) => n.tagName === "IMG").map((n) => ({ src: n.getAttribute("src"), alt: n.getAttribute("alt"), cls: n.className }));
    const headSpans = head.children.filter((n) => n.tagName === "SPAN").map((n) => n.textContent);
    const cardImgs = nodesOf(profile).filter((n) => n.tagName === "IMG").map((n) => ({ src: n.getAttribute("src"), alt: n.getAttribute("alt"), cls: n.className }));
    return {
      company: head.children.find((n) => n.tagName === "H3")?.textContent ?? "",
      head_imgs: headImgs,
      head_initials: headSpans,
      card_imgs: cardImgs,
      tiers: tiers.map((t) => t.textContent),
    };
  });
  byId("query").value = "groceries";
  byId("search-form").dispatch("submit");
  await titled("4 demo sellers online");
  await idle();
  out.steps.unscored = {
    title: text("task-title"),
    explanation: text("explanation"),
    headline: text("headline"),
    style_label: byId("style-label").textContent,
    budget_label: byId("budget-label").textContent,
    rule: text("rule"),
    cards: catalogSnapshot(),
  };
} else if (scenario === "grocery") {
  const catalogSnapshot = () => byId("catalog").children.map((card) => {
    const head = card.children[0];
    const profile = card.children[1];
    const tiers = card.children.slice(2);
    const headImgs = nodesOf(head).filter((n) => n.tagName === "IMG").map((n) => ({ src: n.getAttribute("src"), alt: n.getAttribute("alt"), cls: n.className }));
    const headSpans = head.children.filter((n) => n.tagName === "SPAN").map((n) => n.textContent);
    const cardImgs = nodesOf(profile).filter((n) => n.tagName === "IMG").map((n) => ({ src: n.getAttribute("src"), alt: n.getAttribute("alt"), cls: n.className }));
    return {
      company: head.children.find((n) => n.tagName === "H3")?.textContent ?? "",
      head_imgs: headImgs,
      head_initials: headSpans,
      card_imgs: cardImgs,
      tiers: tiers.map((t) => ({
        text: t.textContent,
        rejected: t.classList.contains("rejected"),
        reason: t.children.find((c) => c.className === "reason")?.textContent ?? null,
      })),
    };
  });
  const receiptSnapshot = () => ({
    visible: !byId("captions").hidden && !byId("basket").hidden,
    heading: text("caption-heading"),
    info: text("caption-info"),
    icon_hidden: byId("caption-icon").hidden,
    logo_hidden: byId("receipt-logo").hidden,
    logo_src: byId("receipt-logo").getAttribute("src"),
    logo_alt: byId("receipt-logo").getAttribute("alt"),
    download_label: text("download-label"),
    body_rows: rows("basket-body"),
    foot_rows: rows("basket-foot"),
    protection: text("protection"),
  });

  // 1. Caption search keeps letter initials (no logos).
  await search("captions");
  out.steps.captions = { cards: catalogSnapshot() };

  // 2. Clarify includes Groceries; clicking "Something else" exercises V3 not_offered text.
  send("book me a hotel room");
  await titled("💡House has a question");
  await idle();
  const clarifyButtons = nodesOf(byId("chat-options")).filter((n) => n.tagName === "BUTTON");
  out.steps.clarify_options = clarifyButtons.map((b) => b.textContent);
  clarifyButtons.find((b) => b.textContent === "Something else").click();
  await titled("No seller offers that here");
  await idle();
  out.steps.not_offered = { title: text("task-title"), explanation: text("explanation") };

  // 3. Week 1 grocery chat: "Veggies and fruit for the week, under $60"
  send("Veggies and fruit for the week, under $60");
  await titled("💡House recommends Corner Fresh");
  await idle();
  out.steps.week1 = {
    title: text("task-title"),
    explanation: text("explanation"),
    headline: text("headline"),
    description: text("description"),
    choice_info: text("choice-info"),
    buy_button: text("btn-buy"),
    budget_label: byId("budget-label").textContent,
    memory: memory(),
    cards: catalogSnapshot(),
    chat_tail: lines().slice(-2),
  };

  // 4. Tap Buy (SD2 week/total) + V2a download receipt.
  byId("btn-buy").click();
  await titled("💡House ordered from Corner Fresh for $45");
  await idle();
  const week1Receipt = receiptSnapshot();
  byId("btn-download").click();
  const dl = downloads.pop();
  const dlText = dl?.blob ? await dl.blob.text() : null;
  out.steps.week1_bought = {
    title: text("task-title"),
    explanation: text("explanation"),
    receipt: week1Receipt,
    download: { filename: dl?.download ?? null, type: dl?.type ?? null, text: dlText, status: text("download-label") },
  };

  // 5. V2b: restart right after purchase (searched == "", product == "groceries") falls back to "groceries".
  const callsBeforePostBuyRestart = calls.length;
  byId("btn-restart").click();
  await until(() => (text("process-change") || "").startsWith("Restart"), "restart after purchase");
  await idle();
  out.steps.restart_after_buy = {
    title: text("task-title"),
    explanation: text("explanation"),
    ask_calls: calls.slice(callsBeforePostBuyRestart).filter((c) => c.path === "/api/ask").map((c) => c.body),
  };

  // 6. Teach organic rule permanently, open new conversation, run Week 2 8-item search.
  send("From now on, my groceries need to be organic.");
  await until(() => button("Make this a permanent rule"), "organic note");
  await idle();
  button("Make this a permanent rule").click();
  await until(() => button("Unpin"), "organic pin");
  await idle();
  byId("btn-new-chat").click();
  await until(() => lines().some((l) => l.includes("I remember:")), "grocery greeting");
  await idle();
  out.steps.greeting = { log: lines() };

  send("Same list, plus avocados. Under $60.");
  await titled("💡House recommends Greenleaf Market");
  await idle();
  out.steps.week2 = {
    title: text("task-title"),
    explanation: text("explanation"),
    budget_label: byId("budget-label").textContent,
    memory: memory(),
    cards: catalogSnapshot(),
    chat_tail: lines().slice(-2),
  };

  // 7. V2b: restart with active Week 2 narrowing preserves items, budget, line on /api/ask.
  const callsBeforeWeek2Restart = calls.length;
  byId("btn-restart").click();
  await until(() => calls.slice(callsBeforeWeek2Restart).some((c) => c.path === "/api/chat/resume"), "week2 restart resume");
  await idle();
  out.steps.restart_week2 = {
    ask_calls: calls.slice(callsBeforeWeek2Restart).filter((c) => c.path === "/api/ask").map((c) => c.body),
    title: text("task-title"),
    explanation: text("explanation"),
  };

  // 8. §18.3 voice challenge + confirm on Week 2 Greenleaf organic ($55) using real voice.js loop.
  const speak = async (utterance) => {
    fakeRec.onresult({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: utterance } }],
    });
  };
  byId("btn-voice").click();
  await until(() => byId("voice-state").dataset.state === "listening", "voice listening");
  const callsBeforeVoice = calls.length;
  await speak("yes");
  await until(() => calls.slice(callsBeforeVoice).some((c) => c.path === "/api/voice/challenge"), "voice challenge");
  await until(() => byId("voice-state").dataset.state === "listening", "voice listening after muted read-back");
  await speak("buy Greenleaf, organic, fifty five dollars");
  await titled("💡House ordered from Greenleaf Market for $55");
  await idle();
  byId("btn-voice").click();
  out.steps.voice_bought = {
    title: text("task-title"),
    explanation: text("explanation"),
    receipt: receiptSnapshot(),
    spoken: spokenLines,
    voice_calls: calls.slice(callsBeforeVoice).filter((c) => c.path.startsWith("/api/voice/")).map((c) => ({ path: c.path, body: c.body })),
    chat_tail: lines().slice(-3),
  };
}
out.calls = calls.filter((c) => c.method === "POST").map((c) => ({ path: c.path, body: c.body }));
console.log(JSON.stringify(out));
process.exit(0);
