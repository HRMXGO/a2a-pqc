# #2 Full-duplex voice with a natural voice

Status: design only, 2026-12-16. Nothing here is built. Requested by the user, after trying voice on Luxor demo4:

> I launched luxor, and started the voice command with 💡House, and because 💡House also talks the conversation input
> gets contaminated with 💡House voice messages.

> taking turns won't feel natural conversation with latency issues. Is there a way to "mute" the voice of 💡House from
> the recording? Meaning the user can talk with their agents without the agent voice interrupting the conversation or
> pausing? Also the voice is cringy.

## Goal

The buyer and 💡House talk like two people. The buyer can speak at any time, including over 💡House. 💡House's own voice
never reaches the conversation as buyer input, and nothing pauses to take turns. 💡House sounds natural.

Non-goals:
- Weakening any voice-purchase guard: exact read-back, one-time challenge, the 10-credit voice cap, the receipt.
- Storing audio. Transcripts are kept as they are today.
- Half-duplex turn-taking, in which the mic is off while 💡House talks. The user rejected it: it feels unnatural and adds
  latency.

## Why the input is contaminated today

`market/static/voice.js` uses the browser's Web Speech APIs: `SpeechRecognition` to listen and `speechSynthesis` to speak.

1. The mic stays on while 💡House speaks, so the buyer can interrupt. It is off only during a purchase read-back.
2. The only protection is a word-overlap filter (`isEcho`). It drops what is heard only if at least 80% of the heard words
   appear in the line 💡House is saying. The recognizer mishears playback: "LightHouse" comes back as "light house",
   "4" as "four". Overlap then falls under 80%. The loop treats the echo as the buyer interrupting: it cancels the speech
   and sends 💡House's own words as a buyer turn.
3. The filter lasts 1.5 s after 💡House stops (`echoMs`). Chrome often delivers the last final results later than that.
4. `SpeechRecognition` takes no audio stream and no capture settings. The page cannot ask for echo cancellation. Browser
   synthesis is played by the operating system, outside any echo canceller's reference.
5. The voice is the operating system's built-in synthesis voice, which is why it sounds robotic.

No filter on text can fix this reliably. The fix belongs in the audio itself.

## Design

### 1. Remove 💡House's voice from the mic signal: acoustic echo cancellation

- Capture the mic with `getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })`.
- Play 💡House's voice through the page (Web Audio), not `speechSynthesis`. The browser's echo canceller can then use
  that playback as its reference and subtract it from the mic. This is the mechanism browser video calls rely on to let
  both people talk at once on laptop speakers.
- Keep the current text filter only as a last safety net, not as the main defense.

### 2. A realtime voice service instead of the Web Speech APIs

The Web Speech APIs cannot do step 1, so speech in and out moves to a streaming service. The recommended option is the
**Gemini Live API with native audio**. The project already runs on Google with Gemini Decision 2.

- One bidirectional stream: mic audio up, 💡House's voice down, with transcripts both ways.
- Built-in voice activity detection and barge-in. When the buyer starts speaking, the service cancels the rest of
  💡House's reply and keeps listening. There is no fixed 1.3 s pause timer (`pauseMs` today), so the latency the user
  objected to goes away.
- Natural, selectable voices. This answers "the voice is cringy".
- The browser never holds the Gemini key. It gets a short-lived ephemeral token from our server, or the server proxies
  the stream.
- Google does not document echo cancellation inside the Live API. A developer forum report shows self-interruption when
  the model's output loops back into its input. Step 1 is therefore required, not optional.

### 3. The buying logic does not move

- The Live session only talks and transcribes. Every decision still goes through the existing chat pipeline: Decision 2
  intent, Cognee memory, notes, rules and scoring. It is called by function calling, or by passing the buyer's final
  transcript to `/api/chat`. The server answers, and 💡House speaks the answer.
- Voice purchase keeps every server-side guard: read-back, challenge, cap and receipt. The mic stays muted only during the
  few seconds of a purchase read-back, so 💡House can never confirm its own purchase. This is the one deliberate pause.
  It needs a user decision (below).

### 4. Fallbacks

- If the browser has no usable echo cancellation or the service is unreachable, fall back to the current Web Speech
  loop. Suggest headphones.
- Keep a visible "listening" and "speaking" state, and a stop control.

## Measure

| Metric | Today | Target |
|---|---|---|
| 💡House words leaking into buyer turns, 20 scripted turns on laptop speakers, Chrome | Contaminated in the user's Luxor test | 0 |
| Buyer stops speaking → 💡House starts speaking | at least the 1.3 s pause timer, plus chat and synthesis | under 1 s, measured |
| Buyer speaks over 💡House → 💡House stops | Only if the echo filter guesses right | under 300 ms, measured |

Start with a short spike: a test page with Chrome and Safari on laptop speakers, measuring leakage and the barge-in rate,
before any plan is written.

## Cost and security

- The Live API is billed per audio minute. Enabling it needs the user's go, a per-run cap, and a demo budget.
- The Gemini key stays server-side, never printed and never committed, like the Decision 2 key today.
- No audio is stored. Transcripts follow today's rules.
- Microphone permission is asked only when the buyer turns voice on.

## Open questions for the user

1. Provider: Gemini Live API (recommended, same vendor as Decision 2), or another realtime voice service?
2. Which voice for 💡House? A short list of samples to choose from.
3. The purchase read-back pause: keep it, which is safest, or rely on echo cancellation plus the server challenge alone?
4. Budget cap for voice minutes on demos.
