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
// Radio groups read through form.elements.namedItem(name).value.
const groups = {};
for (const m of html.matchAll(/<input type="radio" name="(\w+)"[^>]*value="(\w+)"([^>]*)>/g)) {
  groups[m[1]] ||= { value: "" };
  if (/\bchecked\b/.test(m[3])) groups[m[1]].value = m[2];
}
nodes.get("feedback-form").elements = { namedItem: (name) => groups[name] };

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
const memory = () => ({
  label: byId("style-label").textContent,
  style: text("style"),
  budget: text("budget"),
  source: text("source"),
  rule: text("rule"),
  change_hidden: byId("btn-change").hidden,
  testing_hidden: byId("testing").hidden,
  sources: byId("sources").textContent,
  excerpts: byId("excerpts").textContent,
});

if (scenario === "pins") {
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

if (scenario === "contract-teach") {
  byId("query").value = "contract review";
  byId("search-form").dispatch("submit");
  await titled("Harbor recommends");
  out.steps.search = { title: byId("task-title").textContent, pick: text("choice-info"), ...memory() };

  byId("btn-change").click();
  out.steps.form = {
    form_hidden: byId("feedback-form").hidden,
    depth_hidden: byId("review-depth").hidden,
    caption_style_hidden: byId("caption-style").hidden,
    depth_hint: text("depth-hint"),
    save_disabled: byId("btn-feedback").disabled,
    budget: byId("cap-input").value,
  };
  out.steps.form.cap_hint = text("cap-hint");
  groups.reviewDepth.value = "full";
  byId("review-depth").dispatch("change");
  out.steps.full = { depth_hint: text("depth-hint"), save_disabled: byId("btn-feedback").disabled, cap_hint: text("cap-hint") };

  byId("feedback-form").dispatch("submit");
  await titled("Harbor saved your preferences in Cognee");
  out.steps.saved = { explanation: text("explanation"), ...memory() };

  // Teach again: the new rule replaces the old one and the history grows.
  byId("btn-change").click();
  out.steps.again = { save_disabled: byId("btn-feedback").disabled, budget: byId("cap-input").value };
  groups.reviewDepth.value = "scan";
  byId("cap-input").value = "5";
  byId("cap-input").dispatch("input");
  byId("feedback-form").dispatch("submit");
  await until(() => (text("explanation") || "").startsWith("Version 2"), "the second saved version");
  out.steps.saved2 = { explanation: text("explanation"), ...memory() };

  byId("btn-restart").click();
  await titled("Harbor remembered your preferences");
  out.steps.restarted = { explanation: text("explanation"), process: text("process-change"), ...memory() };

  byId("btn-cutoff").click();
  await titled("Harbor’s memory is disconnected");
  out.steps.cut = { test_button: text("btn-test") };
  byId("btn-test").click();
  await titled("Harbor refused to buy");
  out.steps.refused = { explanation: text("explanation") };
  byId("btn-restore").click();
  await titled("Memory reconnected");
} else if (scenario === "caption-teach") {
  byId("query").value = "captions for a workshop";
  byId("search-form").dispatch("submit");
  await titled("Harbor recommends");
  out.steps.search = memory();
  byId("btn-change").click();
  out.steps.form = { depth_hidden: byId("review-depth").hidden, caption_style_hidden: byId("caption-style").hidden };
  groups.captionStyle.value = "speakers";
  byId("caption-style").dispatch("change");
  byId("feedback-form").dispatch("submit");
  await titled("Harbor saved your preferences in Cognee");
  out.steps.saved = { explanation: text("explanation"), ...memory() };
} else if (scenario === "pins") {
  const nodesOf = (node) => [node, ...(node.childNodes ?? []).flatMap((c) => (c instanceof El ? nodesOf(c) : []))];
  const button = (label) => nodesOf(byId("notes-list")).find((n) => n.tagName === "BUTTON" && n.textContent === label);
  const lines = () => byId("chat-log").childNodes.map((row) => row.childNodes.map((c) => c.textContent).join(" | "));
  const notes = () => byId("notes-list").childNodes.map((row) => row.childNodes.map((c) => c.textContent).join(" | "));
  const send = (message) => {
    byId("chat-input").value = message;
    byId("chat-form").dispatch("submit");
  };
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
