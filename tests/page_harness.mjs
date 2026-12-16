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
    this.attrs = {};
    this.listeners = {};
    this.className = "";
    this._classes = new Set();
  }
  get textContent() {
    return this._text + this.childNodes.map((c) => c.textContent).join(" ");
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
// What Harbor remembers, read-only: the rule, the buyer's words, the version history, the pins.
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
  await titled("Harbor recommends");
  await idle();
};

if (scenario === "pins" || scenario === "teach") {
  // The conversation id lives in this tab's sessionStorage.
  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
}
vm.runInThisContext(readFileSync(jsPath, "utf8"), { filename: "app.js" });
const out = { steps: {} };
await until(() => byId("memory-status").textContent === "Memory enabled", "page load");

if (scenario === "teach") {
  // Harbor is taught only in the chat: a note, then Make this a permanent rule.
  await search("contract review");
  out.steps.search = { title: byId("task-title").textContent, ...memory() };

  send("Quick risk scan of our NDA, up to 6 credits");
  await titled("Harbor recommends");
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
  await titled("Harbor’s memory is disconnected");
  out.steps.cut = { test_button: text("btn-test") };
  byId("btn-test").click();
  await titled("Harbor refused to buy");
  out.steps.refused = { explanation: text("explanation") };
  byId("btn-restore").click();
  await titled("Memory reconnected");
} else if (scenario === "pins") {
  out.steps.start = { log: lines(), notes_hidden: byId("notes").hidden };
  send("I need captions with speaker names for my workshop, max 5 credits");
  await titled("Harbor recommends");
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
}
out.calls = calls.filter((c) => c.method === "POST").map((c) => ({ path: c.path, body: c.body }));
console.log(JSON.stringify(out));
process.exit(0);
