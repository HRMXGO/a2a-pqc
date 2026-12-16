"use strict";

// Talk to Harbor: a hands-free turn-taking loop over the browser's own Web Speech APIs
// (SpeechRecognition to listen, speechSynthesis to speak). No external scripts, no keys.
// The loop knows nothing about buying: the page decides what each turn means, and the server
// enforces every guard on a voice purchase. Muting the mic while Harbor reads back a purchase
// (and for a short tail after) is the page's half of "Harbor cannot confirm itself".
(function (root) {
  const words = (text) => String(text || "").toLowerCase().replace(/’/g, "'").match(/[a-z0-9']+/g) || [];

  // Did the mic hear Harbor's own words? Most of what was heard must be in what Harbor said.
  // Two words or fewer ("buy it") count as the buyer: a stray echo there can only make Harbor
  // read a purchase back, never confirm one.
  function isEcho(heard, said) {
    const h = words(heard);
    const s = new Set(words(said));
    if (h.length < 3 || !s.size) return false;
    return h.filter((w) => s.has(w)).length / h.length >= 0.8;
  }

  const STOP_RE = /\b(?:stop listening|stop talking|voice off|turn off voice|end voice)\b/;
  const PERMANENT_RE = /\b(?:permanent|make (?:it|this|that) a rule)\b/;
  const YES_START = /^(?:yes|yeah|yep|yup|sure|ok|okay|please|go ahead|do it|buy|purchase|confirm|order it)\b/;
  const NO_START = /^(?:no|nope|nah|not now|don't|do not|cancel|never mind|nevermind)\b/;
  const FILLER = /^(?:(?:uh|um|well|so|oh|hmm),?\s+)+/;

  // What a spoken turn means to the conversation, before it goes anywhere.
  function classify(text) {
    const norm = words(text).join(" ").replace(FILLER, "");
    if (!norm) return "empty";
    if (STOP_RE.test(norm)) return "stop";
    if (PERMANENT_RE.test(norm)) return "permanent";
    const count = norm.split(" ").length;
    if (NO_START.test(norm) && count <= 4) return "no";
    if (YES_START.test(norm) && count <= 8) return "yes";
    return "other";
  }

  function recognitionCtor(win) {
    return (win && (win.SpeechRecognition || win.webkitSpeechRecognition)) || null;
  }

  // States: off, listening, thinking, speaking (muted while Harbor reads back a purchase).
  function createLoop(opts) {
    const {
      Recognition,
      synth,
      Utterance,
      onTurn,
      onState = () => {},
      onTranscript = () => {},
      onError = () => {},
      lang = "en-US",
      pauseMs = 1300,   // send the turn after this much quiet
      tailMs = 900,     // keep the mic muted this long after a muted line ends
      echoMs = 1500,    // ignore Harbor's own words this long after it stops speaking
      setTimer = (fn, ms) => setTimeout(fn, ms),
      clearTimer = (id) => clearTimeout(id),
      now = () => Date.now(),
    } = opts;
    let state = Recognition ? "off" : "unsupported";
    let muted = false;
    let rec = null;
    let recActive = false;
    let wantMic = false;
    let finals = "";
    let interim = "";
    let pauseTimer = null;
    let tailTimer = null;
    let saying = "";
    let lastSaid = "";
    let saidUntil = 0;
    let turnToken = 0;
    let speechToken = 0;

    const heard = () => `${finals} ${interim}`.replace(/\s+/g, " ").trim();
    const report = (extra = {}) => onState(state, { muted, ...extra });

    function setState(next, extra) {
      state = next;
      report(extra);
    }

    function micOn() {
      wantMic = true;
      if (recActive) return;
      try {
        rec.start();
        recActive = true;
      } catch {
        // Already starting: onend restarts it while wantMic is set.
      }
    }

    function micOff() {
      wantMic = false;
      if (!recActive) return;
      try {
        rec.abort();
      } catch {
        // Already stopped.
      }
    }

    function clearTurn() {
      finals = "";
      interim = "";
      clearTimer(pauseTimer);
      pauseTimer = null;
    }

    function listen() {
      clearTurn();
      muted = false;
      setState("listening");
      micOn();
    }

    function onResult(event) {
      if (state === "off" || state === "thinking" || muted) return;
      let fresh = "";
      interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (result.isFinal) fresh += ` ${result[0].transcript}`;
        else interim += ` ${result[0].transcript}`;
      }
      const candidate = `${finals} ${fresh} ${interim}`.trim();
      const echoOf = state === "speaking" ? saying : now() < saidUntil ? lastSaid : "";
      if (echoOf && isEcho(candidate, echoOf)) {
        interim = "";
        return;  // the mic heard Harbor, not the buyer
      }
      finals = `${finals} ${fresh}`.trim();
      if (state === "speaking") {
        // The buyer interrupted: stop speaking and take the turn.
        speechToken += 1;
        synth.cancel();
        saying = "";
        setState("listening", { interrupted: true });
      }
      onTranscript(heard(), false);
      clearTimer(pauseTimer);
      pauseTimer = setTimer(commit, pauseMs);
    }

    function commit() {
      pauseTimer = null;
      const text = heard();
      clearTurn();
      if (!text || state !== "listening") return;
      onTranscript(text, true);
      if (classify(text) === "stop") {
        stop("Okay, I stopped listening.");
        return;
      }
      setState("thinking");
      micOff();
      const token = ++turnToken;
      Promise.resolve()
        .then(() => onTurn(text))
        .catch(() => ({ text: "Sorry, something went wrong. Please try again." }))
        .then((reply) => {
          if (token === turnToken && state === "thinking") speak(reply);
        });
    }

    function speak(reply) {
      const text = reply && reply.text ? String(reply.text) : "";
      if (state === "off") return;
      if (!text) {
        listen();
        return;
      }
      clearTimer(tailTimer);
      clearTurn();
      muted = Boolean(reply.mute);
      // Muted: no mic at all while Harbor reads back a purchase. Otherwise the mic stays on
      // so the buyer can interrupt, and an echo filter drops Harbor's own words.
      if (muted) micOff();
      else micOn();
      saying = text;
      setState("speaking");
      const token = ++speechToken;
      const utterance = new Utterance(text);
      utterance.lang = lang;
      const done = () => {
        if (token !== speechToken || state !== "speaking") return;
        saying = "";
        if (!muted) {
          lastSaid = text;
          saidUntil = now() + echoMs;
          listen();
          return;
        }
        // The mic was off for the whole line and stays off for the tail, so no echo can follow.
        // The buyer's confirmation repeats Harbor's words on purpose: never filter it as an echo.
        lastSaid = "";
        saidUntil = 0;
        report({ tail: true });
        tailTimer = setTimer(() => {
          tailTimer = null;
          if (state === "speaking" && token === speechToken) listen();
        }, tailMs);
      };
      utterance.onend = done;
      utterance.onerror = done;
      synth.cancel();
      synth.speak(utterance);
    }

    function stop(farewell) {
      if (state === "off" || state === "unsupported") return;
      turnToken += 1;
      speechToken += 1;
      clearTurn();
      clearTimer(tailTimer);
      muted = false;
      micOff();
      synth.cancel();
      saying = "";
      setState("off");
      if (farewell) {
        const bye = new Utterance(farewell);
        bye.lang = lang;
        synth.speak(bye);
      }
    }

    function start() {
      if (!Recognition) {
        report();
        return false;
      }
      if (state !== "off") return true;
      if (!rec) {
        rec = new Recognition();
        rec.continuous = true;
        rec.interimResults = true;
        rec.lang = lang;
        rec.onresult = onResult;
        rec.onend = () => {
          recActive = false;
          // Browsers end recognition after a quiet spell; keep listening while the loop runs.
          if (wantMic && state !== "off") micOn();
        };
        rec.onerror = (event) => {
          const code = event && event.error;
          if (code === "no-speech" || code === "aborted") return;
          stop();
          onError(code || "unknown");
        };
      }
      listen();
      return true;
    }

    // Speak something the page started (a click's memory confirmation, a receipt).
    function say(text, options = {}) {
      if (!text || (state !== "listening" && state !== "speaking")) return false;
      speak({ text, mute: Boolean(options.mute) });
      return true;
    }

    return {
      start,
      stop,
      say,
      get state() {
        return state;
      },
      get muted() {
        return muted;
      },
    };
  }

  root.HarborVoice = { createLoop, classify, isEcho, recognitionCtor };
})(typeof window !== "undefined" ? window : globalThis);
