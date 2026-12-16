// Turn-taking for Talk to Harbor, with mocked Web Speech APIs and a manual clock.
// Run: node --test tests/js/voice_loop.test.mjs (tests/test_voice_js.py runs it under pytest).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../../market/static/voice.js", import.meta.url), "utf8");

function loadVoice() {
  const sandbox = {};
  vm.runInNewContext(source, sandbox);  // the browser script, unchanged
  return sandbox.HarborVoice;
}

// A recognizer the test drives: start/abort as the browser would, and spoken results.
class FakeRecognition {
  static last = null;
  constructor() {
    FakeRecognition.last = this;
    this.running = false;
    this.starts = 0;
    this.aborts = 0;
    this.results = [];
  }
  start() {
    if (this.running) throw new Error("InvalidStateError");
    this.running = true;
    this.starts += 1;
    this.results = [];
  }
  abort() {
    this.aborts += 1;
    this.end();
  }
  end() {
    if (!this.running) return;
    this.running = false;
    this.onend?.();
  }
  hear(text, isFinal = true) {
    assert.ok(this.running, `the mic is off, so "${text}" can't be heard`);
    const last = this.results.at(-1);
    const index = last && !last.isFinal ? this.results.length - 1 : this.results.length;
    this.results[index] = Object.assign([{ transcript: text }], { isFinal });
    this.onresult?.({ resultIndex: index, results: this.results });
  }
}

class FakeUtterance {
  constructor(text) {
    this.text = text;
  }
}

function setup(overrides = {}) {
  const HarborVoice = loadVoice();
  let now = 0;
  let timers = [];
  const clock = {
    setTimer: (fn, ms) => {
      const id = Symbol("timer");
      timers.push({ id, at: now + ms, fn });
      return id;
    },
    clearTimer: (id) => {
      timers = timers.filter((t) => t.id !== id);
    },
    now: () => now,
  };
  const synth = {
    spoken: [],
    cancels: 0,
    current: null,
    speak(utterance) {
      this.current = utterance;
      this.spoken.push(utterance.text);
    },
    cancel() {
      this.cancels += 1;
      const utterance = this.current;
      this.current = null;
      utterance?.onerror?.({ error: "interrupted" });
    },
    finish() {
      const utterance = this.current;
      this.current = null;
      utterance?.onend?.();
    },
  };
  const log = { states: [], transcripts: [], turns: [], errors: [] };
  let reply = (text) => ({ text: `You said ${text}.` });
  const loop = HarborVoice.createLoop({
    Recognition: FakeRecognition,
    synth,
    Utterance: FakeUtterance,
    onTurn: (text) => {
      log.turns.push(text);
      return reply(text);
    },
    onState: (state, info) => log.states.push(info.muted ? `${state}:muted` : state),
    onTranscript: (text, final) => log.transcripts.push([text, final]),
    onError: (code) => log.errors.push(code),
    pauseMs: 1000,
    tailMs: 800,
    echoMs: 1500,
    ...clock,
    ...overrides,
  });
  const advance = async (ms) => {
    const until = now + ms;
    for (;;) {
      const due = timers.filter((t) => t.at <= until).sort((a, b) => a.at - b.at)[0];
      if (!due) break;
      now = due.at;
      timers = timers.filter((t) => t !== due);
      due.fn();
      await flush();
    }
    now = until;
    await flush();
  };
  const flush = () => new Promise((resolve) => setImmediate(resolve));
  return { HarborVoice, loop, synth, log, advance, flush, rec: () => FakeRecognition.last, setReply: (fn) => { reply = fn; } };
}

test("without speech recognition the loop reports unsupported and never starts", () => {
  const { loop, log } = setup({ Recognition: null });
  assert.equal(loop.state, "unsupported");
  assert.equal(loop.start(), false);
  assert.deepEqual(log.states, ["unsupported"]);
  assert.equal(loop.say("hello"), false);
});

test("listen, show the live transcript, send on a pause, think, speak, then listen again", async () => {
  const { loop, synth, log, advance, rec } = setup();
  assert.equal(loop.start(), true);
  assert.equal(loop.state, "listening");
  assert.equal(rec().starts, 1);
  rec().hear("captions with", false);
  rec().hear("captions with speaker names", true);
  assert.deepEqual(log.transcripts, [["captions with", false], ["captions with speaker names", false]]);
  await advance(999);
  assert.deepEqual(log.turns, []);  // still inside the pause
  await advance(1);
  assert.deepEqual(log.turns, ["captions with speaker names"]);
  assert.deepEqual(log.transcripts.at(-1), ["captions with speaker names", true]);
  assert.equal(loop.state, "speaking");
  assert.deepEqual(synth.spoken, ["You said captions with speaker names."]);
  assert.ok(rec().running, "the mic stays on while Harbor speaks, so the buyer can interrupt");
  synth.finish();
  assert.equal(loop.state, "listening");
  assert.deepEqual(log.states, ["listening", "thinking", "speaking", "listening"]);
});

test("the mic is off while Harbor thinks, so nothing heard then becomes a turn", async () => {
  const { loop, log, advance, rec, setReply } = setup();
  let answer;
  setReply(() => new Promise((resolve) => { answer = resolve; }));
  loop.start();
  rec().hear("not Oak");
  await advance(1000);
  assert.equal(loop.state, "thinking");
  assert.equal(rec().running, false);
  assert.equal(rec().aborts, 1);
  answer({ text: "Okay." });
  await advance(0);
  assert.equal(loop.state, "speaking");
  assert.deepEqual(log.turns, ["not Oak"]);
});

test("speaking over Harbor interrupts it and starts the buyer's turn", async () => {
  const { loop, synth, log, advance, rec } = setup();
  loop.start();
  rec().hear("captions");
  await advance(1000);
  assert.equal(loop.state, "speaking");
  rec().hear("actually make it a contract review");
  assert.equal(synth.cancels, 2);  // one before speaking, one for the interruption
  assert.equal(loop.state, "listening");
  synth.finish();  // a late end event from the cancelled line changes nothing
  assert.equal(loop.state, "listening");
  await advance(1000);
  assert.deepEqual(log.turns, ["captions", "actually make it a contract review"]);
});

test("Harbor's own words picked up by the mic are not a turn or an interruption", async () => {
  const { loop, synth, log, advance, rec, setReply } = setup();
  setReply(() => ({ text: "I found two sellers. Pine fits best at four credits. Should I buy it?" }));
  loop.start();
  rec().hear("captions");
  await advance(1000);
  rec().hear("Pine fits best at four credits");
  assert.equal(loop.state, "speaking");
  assert.equal(synth.cancels, 1);
  synth.finish();
  // Just after Harbor stops, its tail is still filtered...
  rec().hear("should I buy it");
  await advance(1000);
  assert.deepEqual(log.turns, ["captions"]);
  // ...but a short answer like “buy it” is the buyer's.
  rec().hear("yes buy it");
  await advance(1000);
  assert.deepEqual(log.turns, ["captions", "yes buy it"]);
});

test("a purchase read-back mutes the mic while Harbor speaks and for a tail after", async () => {
  const { loop, synth, log, advance, rec, setReply } = setup();
  setReply(() => ({ text: "To confirm, say: buy Pine, speaker names, four credits.", mute: true }));
  loop.start();
  rec().hear("yes");
  await advance(1000);
  assert.equal(loop.state, "speaking");
  assert.equal(loop.muted, true);
  assert.equal(rec().running, false, "no mic while Harbor reads back the purchase");
  assert.throws(() => rec().hear("buy Pine, speaker names, four credits"));
  synth.finish();
  assert.equal(loop.state, "speaking");
  assert.equal(rec().running, false, "still muted during the tail");
  await advance(799);
  assert.equal(rec().running, false);
  await advance(1);
  assert.equal(loop.state, "listening");
  assert.equal(loop.muted, false);
  assert.ok(rec().running);
  rec().hear("buy Pine, speaker names, four credits");
  await advance(1000);
  assert.deepEqual(log.turns, ["yes", "buy Pine, speaker names, four credits"]);
  assert.ok(log.states.includes("speaking:muted"));
});

test("saying stop listening ends the loop without sending a turn", async () => {
  const { loop, synth, log, advance, rec } = setup();
  loop.start();
  rec().hear("okay stop listening");
  await advance(1000);
  assert.equal(loop.state, "off");
  assert.deepEqual(log.turns, []);
  assert.equal(rec().running, false);
  assert.deepEqual(synth.spoken, ["Okay, I stopped listening."]);
  rec().onend?.();  // a late end event does not restart the mic
  assert.equal(rec().running, false);
});

test("a reply that arrives after the loop stopped is never spoken", async () => {
  const { loop, synth, advance, rec, setReply } = setup();
  let answer;
  setReply(() => new Promise((resolve) => { answer = resolve; }));
  loop.start();
  rec().hear("captions");
  await advance(1000);
  loop.stop();
  answer({ text: "I found two sellers." });
  await advance(0);
  assert.equal(loop.state, "off");
  assert.deepEqual(synth.spoken, []);
});

test("a failed turn is said plainly, then Harbor listens again", async () => {
  const { loop, synth, advance, rec, setReply } = setup();
  setReply(() => Promise.reject(new Error("network")));
  loop.start();
  rec().hear("captions");
  await advance(1000);
  assert.deepEqual(synth.spoken, ["Sorry, something went wrong. Please try again."]);
  synth.finish();
  assert.equal(loop.state, "listening");
});

test("an empty reply goes straight back to listening", async () => {
  const { loop, synth, advance, rec, setReply } = setup();
  setReply(() => ({ text: "" }));
  loop.start();
  rec().hear("captions");
  await advance(1000);
  assert.equal(loop.state, "listening");
  assert.deepEqual(synth.spoken, []);
  assert.ok(rec().running);
});

test("the browser ending recognition on its own keeps the loop listening, and finals add up", async () => {
  const { loop, log, advance, rec } = setup();
  loop.start();
  rec().hear("captions with speaker names");
  rec().end();  // Chrome stops after a quiet spell
  assert.ok(rec().running);
  assert.equal(rec().starts, 2);
  rec().hear("max five credits");
  await advance(1000);
  assert.deepEqual(log.turns, ["captions with speaker names max five credits"]);
});

test("a denied microphone stops the loop and reports why; no-speech is ignored", () => {
  const { loop, log, rec } = setup();
  loop.start();
  rec().onerror({ error: "no-speech" });
  assert.equal(loop.state, "listening");
  rec().onerror({ error: "not-allowed" });
  assert.equal(loop.state, "off");
  assert.deepEqual(log.errors, ["not-allowed"]);
});

test("the page can make Harbor speak while listening, muted when it asks", async () => {
  const { loop, synth, advance, rec } = setup();
  assert.equal(loop.say("hello"), false);  // off
  loop.start();
  assert.equal(loop.say(""), false);
  assert.equal(loop.say("Saved to Harbor's long-term memory."), true);
  assert.equal(loop.state, "speaking");
  synth.finish();
  assert.equal(loop.say("To confirm, say: buy Pine, speaker names, four credits.", { mute: true }), true);
  assert.equal(rec().running, false);
  synth.finish();
  await advance(800);
  assert.equal(loop.state, "listening");
});

test("classify reads short answers, stop and permanent; longer requests go to the chat", () => {
  const { HarborVoice } = setup();
  const cases = {
    "yes": "yes", "Yeah, buy it.": "yes", "Sure, go ahead": "yes", "um yes please": "yes",
    "LightHouse, yes": "yes", "Hey Light House, no": "no", "light house, stop listening": "stop",
    "LightHouse, make it permanent": "permanent", "LightHouse, captions under four credits": "other",
    "LightHouse, no, don't buy it": "no",
    "buy Pine, speaker names, four credits": "yes",
    "no": "no", "No thanks": "no", "not now": "no", "cancel": "no",
    "no, I want a contract review under four credits instead": "other",
    "stop listening": "stop", "Okay, stop listening please": "stop",
    "make it permanent": "permanent", "make this a rule": "permanent",
    "under 4 credits please, and not Oak": "other", "": "empty",
  };
  for (const [text, kind] of Object.entries(cases)) assert.equal(HarborVoice.classify(text), kind, text);
});

test("a spoken address survives the turn and replies and farewells use the spoken name", async () => {
  const { loop, rec, synth, log, advance } = setup();
  loop.start();
  rec().hear("LightHouse, I need captions.");
  await advance(1100);
  assert.deepEqual(log.turns, ["LightHouse, I need captions."]);
  synth.finish();
  loop.say("💡House saved a rule in Harbor’s memory.");
  assert.equal(synth.spoken.at(-1), "LightHouse saved a rule in LightHouse’s memory.");
  loop.stop("💡House stopped listening.");
  assert.equal(synth.spoken.at(-1), "LightHouse stopped listening.");
});

test("isEcho needs most heard words in Harbor's line and at least three words", () => {
  const { HarborVoice } = setup();
  const said = "I found two sellers. Pine fits best at four credits. Should I buy it?";
  assert.equal(HarborVoice.isEcho("Pine fits best", said), true);
  assert.equal(HarborVoice.isEcho("buy it", said), false);
  assert.equal(HarborVoice.isEcho("show me a contract review", said), false);
  assert.equal(HarborVoice.isEcho("anything", ""), false);
  assert.equal(HarborVoice.recognitionCtor({ webkitSpeechRecognition: FakeRecognition }), FakeRecognition);
  assert.equal(HarborVoice.recognitionCtor({}), null);
});
