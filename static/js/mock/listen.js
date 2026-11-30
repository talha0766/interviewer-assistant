// Taking an answer: the microphone, the answer box, and the Next / Try again choice.
import { $, mmss, show, toast } from "../common/dom.js";
import { OPUS, rms } from "../common/recorder.js";
import { applyOutput, closeStream, openMeetingAudio } from "./devices.js";
import { av, avReady } from "./interviewer.js";
import { cfg } from "./settings.js";
import { MAX_ANSWER_SEC, S, clock } from "./state.js";

// Speech detection that adapts to the room. The noise floor is the quiet end (10th percentile) of the last
// 30 seconds of mic level (even a long answer has breaths and gaps, so your own voice doesn't raise it): in a noisy room it rises, so background voices and hum stop counting as speech;
// only sound clearly above it does. Short sounds (a cough, a door, a click) don't break a pause either.
// Settings → Mic sensitivity scales it: low for noisy rooms, high for a quiet voice.
// The minimum is low, so the room's own noise floor sets the bar: a quiet voice or a headset mic far from the mouth
// (speech around 0.01) still counts in a quiet room, and a noisy room raises the bar by itself.
const SENS = { high: [0.004, 2.0], normal: [0.006, 2.5], low: [0.020, 3.5] };   // [minimum level, × noise floor]
const HISTORY = 300;                                                              // 30 s of 100 ms readings
const CODING_MIN = 0.015;      // while coding, keyboard noise is around: a higher bar for what counts as speech
const NEAR_SPEECH_MS = 2000;   // softer sound this soon after real speech still counts as talking (see listen)
const SOFT = 0.6;              // ...if it's above this share of the threshold
export function speechThreshold() {
  const [min, mul] = SENS[cfg().micSens] || SENS.normal;
  const h = S.levels || [];
  if (h.length < 10) return min;
  const sorted = [...h].sort((a, b) => a - b);
  return Math.max(min, sorted[Math.floor(sorted.length * 0.1)] * mul);
}
function remember(level) {
  (S.levels ||= []).push(level);
  if (S.levels.length > HISTORY) S.levels.shift();
}
import { setStatus } from "./ui.js";
import { mouthMoving } from "../integrity/face.js";

// Interrupting the interviewer: while she speaks, real speech from the candidate calls onSpeech() once, and she
// stops to listen. Not in the first BARGE_GRACE ms of a line (her own voice starting can leak into a laptop mic
// before echo cancellation settles). -> stop(): stops watching.
// The bar for "they're talking": half their own speaking level (learned from their answers, S.voiceLv), never
// under the background noise, nor under 2.5x what the mic picks up while she talks (her voice leaking in), and at
// most BARGE_MAX. A fixed 0.02 was above a normal voice over headphones (0.017-0.021) and Chrome turns the mic down
// while she talks, so nobody could cut in. Before any answer: BARGE_FIRST.
// Cutting in = BARGE_NEED of the last BARGE_WIN readings (40 ms each, ~0.5 s) over the bar: the gaps between
// syllables don't start it over (the old "450 ms without a break, quiet counts double" almost never filled up).
const BARGE_WIN = 12, BARGE_NEED = 8, BARGE_GRACE = 600, BARGE_MAX = 0.02, BARGE_FIRST = 0.012, BARGE_VOICE = 0.5;
const BARGE_CODING_NEED = 10;             // coding: keyboard clatter is spiky, so more of the window
const MOUTH_MS = 800;                     // the camera: their mouth moved in the last 0.8 s (face.js mouthMoving)
const LEAK_MS = 3000;                     // the mic's level while she talks: its quieter fifth over the last 3 s
export function bargeBar(leak = 0) {
  const base = Math.max(speechThreshold(), leak * 2.5);
  const want = S.voiceLv ? S.voiceLv * BARGE_VOICE : BARGE_FIRST;
  return Math.max(base, Math.min(BARGE_MAX, want));
}
// noteVoice(level): a reading during steady speech in an answer (listen) -> their speaking level
export function noteVoice(level) {
  S.voiceLv = S.voiceLv ? 0.97 * S.voiceLv + 0.03 * level : level;
}
export function bargeIn(onSpeech, { coding = false } = {}) {
  if (!S.micAn) return () => {};
  const buf = new Float32Array(S.micAn.fftSize), t0 = performance.now();
  let off = false, cut = false, pre = null, quietFor = 0, last = t0, heldBack = false;
  const win = [], heard = [];             // the last readings: over the bar or not; all of them (for the leak)
  // The first words: a recording starts the moment their voice rises (not when she stops), and if they really cut
  // in, listen() carries on with that same recording, so "Actually I meant..." keeps its start.
  const startPre = () => {
    try {
      const rec = new MediaRecorder(S.mic, { mimeType: OPUS }), parts = [];
      rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
      rec.start();
      pre = { rec, parts, at: Date.now() };
    } catch { pre = null; }
  };
  const dropPre = () => { if (pre) { try { pre.rec.ondataavailable = null; pre.rec.stop(); } catch {} } pre = null; };
  const need = coding ? BARGE_CODING_NEED : BARGE_NEED;
  const id = setInterval(() => {
    const t = performance.now(), dt = t - last; last = t;
    if (off || !S.micAn) return;
    const level = rms(S.micAn, buf);
    heard.push(level); if (heard.length > LEAK_MS / 40) heard.shift();
    if (t - t0 < BARGE_GRACE) return;
    const leak = heard.length >= 10 ? [...heard].sort((a, b) => a - b)[Math.floor(heard.length * 0.2)] : 0;
    const over = level > bargeBar(leak);
    win.push(over); if (win.length > BARGE_WIN) win.shift();
    if (over) { quietFor = 0; if (!pre && S.mic) startPre(); }
    else {
      quietFor += dt;
      if (pre && quietFor > PRE_DROP_MS) dropPre();     // (it wasn't them cutting in: start afresh next time)
    }
    if (win.filter(Boolean).length >= need) {
      const mouth = mouthMoving(MOUTH_MS);
      if (mouth === false) {                           // a voice, but their mouth isn't moving: someone else in the
        if (!heldBack) console.info("cut-in: a voice, but the candidate's mouth isn't moving (background voice?)");
        heldBack = true; win.length = 0; dropPre(); return;   // room, a TV. Not a cut-in (a fresh start next time)
      }
      off = cut = true; clearInterval(id);
      if (pre) S.preRoll = pre;                          // listen() picks it up
      pre = null;
      onSpeech();
    }
  }, 40);
  return () => { off = true; clearInterval(id); if (!cut) dropPre(); };
}

// listen(): the recording bargeIn started, if they cut in just now -> {rec, parts, at} or null
const PRE_DROP_MS = 1200, PRE_MAX_AGE = 5000;
function takePreRoll() {
  const p = S.preRoll;
  S.preRoll = null;
  if (!p) return null;
  if (Date.now() - p.at > PRE_MAX_AGE || p.rec.state !== "recording") {
    try { p.rec.ondataavailable = null; p.rec.stop(); } catch {}
    return null;
  }
  return p;
}

const ANSWER_CONTROLS = ["doneBtn", "repeatBtn", "skipBtn", "typedBox"];

// Waits for the interviewer to load, unlocks audio (needs a click) and opens the input once: this computer's mic,
// or a meeting tab's audio (Settings → Listen to). -> true if ready.
export async function ensureMic() {
  const from = cfg().listen;
  try {
    await avReady;
    if (av.ready) { setStatus("Loading the interviewer…"); await av.ready.catch(() => {}); }   // 3D model still downloading
    await av.unlock();
    await applyOutput();               // Settings → Voice goes to
    S.micCtx ||= new AudioContext();   // the input's own audio context, so it works with either kind of avatar
    await S.micCtx.resume();
    if (S.mic && S.micFrom !== from) dropInput();
    if (!S.mic) {
      if (from === "tab") {
        setStatus('Pick the meeting tab under Chrome Tab, turn on "Also share tab audio", then Share…');
        S.mic = await openMeetingAudio();
        S.mic.getAudioTracks()[0].onended = () => {   // "Stop sharing" pressed in Chrome
          dropInput();
          toast("Stopped listening to the meeting tab. Start again to share it.", 9000);
          if (S.running) { S.stop = true; S.hush++; av.stop(); S.finish?.("end"); S.choose?.("end"); }   // = End interview
        };
      } else {
        const sup = navigator.mediaDevices.getSupportedConstraints?.() || {};
        S.mic = await navigator.mediaDevices.getUserMedia({ audio: {
          echoCancellation: true, noiseSuppression: true,
          autoGainControl: false,                         // auto-gain turns the room up whenever you're quiet
          ...(sup.voiceIsolation ? { voiceIsolation: true } : {}),   // newer Chrome: keep only the main voice
        } });
      }
      S.micFrom = from;
      S.micAn = S.micCtx.createAnalyser(); S.micAn.fftSize = 1024;
      S.micCtx.createMediaStreamSource(S.mic).connect(S.micAn);  // measured only, never played back
    }
    return true;
  } catch (e) {
    toast(from === "tab" ? `⚠ Couldn't listen to the meeting tab: ${e.message}`
                         : "⚠ Microphone access is needed for the mock interview: " + e.message, 9000);
    return false;
  }
}

// Closes the current input (mic or meeting tab); the next ensureMic opens the one Settings asks for.
export function dropInput() {
  closeStream(S.mic);
  S.levels = [];                       // a different input: learn its background noise again
  S.mic = S.micAn = S.micFrom = null;
}

// Resolves {kind: done|skip|repeat|end, blob, offset, spoke, typed, latency, duration}. Ends on Done/Space, a pause,
// Skip, Repeat or End. latency = seconds from the end of the question to the first speech or keystroke;
// duration = seconds from then until the answer ended (response timing).
// Also takes typed text from the answer box. long = coding problem (30-minute cap, code-styled box).
// patient = the candidate asked for time to think: wait twice as long on a pause, and longer before a nudge.
// Ends with kind "silent" if nothing is said or typed for a while (not for coding), so the interviewer can nudge.
// Coding (long): the answer doesn't end on a pause (people go quiet while they write), but a short remark followed
// by a pause ends with kind "probe": it's checked on its own (a question? "can you repeat that?") and listening
// carries on. Long thinking aloud isn't cut up; it stays in one recording.
// onPeek(blob, offset): spoken questions only. A short remark ("which vectorization?") followed by PEEK_PAUSE_MS of
// quiet is sent for a look while the recording carries on (the full pause before an answer ends is 6-8 s, and they
// gave up waiting). The caller ends the listen with S.finish("peeked") only if it was a question for her.
const PEEK_PAUSE_MS = 1500, PEEK_MAX_SPEECH_MS = 4000;
export function listen(long = false, { patient = false, onPeek = null } = {}) {
  return new Promise((resolve) => {
    av.setState("listening");
    setStatus(long ? "Listening… write your solution, talk me through it, and press Done when you're finished."
                   : "Listening… answer out loud, or type below.");
    show(ANSWER_CONTROLS, true);
    $("#typedBox").classList.toggle("code", long);
    const maxSec = long ? 1800 : MAX_ANSWER_SEC;
    const pre = takePreRoll();                           // they cut in: the recording already has their first words
    const parts = pre ? pre.parts : [], started = Date.now(), buf = new Float32Array(S.micAn.fftSize);
    const offset = clock() - (pre ? (started - pre.at) / 1000 : 0);
    let spoke = !!pre, loudMs = 0, quietMs = 0, kind = null, firstAt = pre ? pre.at : null, endAt = null;
    let burstMs = 0, burstChecked = false;   // coding: speech since the last long pause
    let peekedAt = -1;                       // loudMs when the last peek went (one per stretch of speech)
    let mouthYes = false, mouthNo = false;   // the camera: their mouth moved with the speech / stayed still
    let loudRun = 0;                         // how long the level has been above the threshold, without a break
    let lastSpeechAt = pre ? Date.now() : 0;                   // when steady speech (or a syllable of it) was last heard
    let tickAt = Date.now();                 // (counted in real time: a busy page, e.g. the camera checks on a slow
                                             // computer, runs this less often than every 100 ms)
    const began = () => { firstAt ??= Date.now(); };
    $("#typed").addEventListener("input", began, { once: true });
    let typedAt = 0;                                     // (coding: a "remark" right after typing is the keyboard)
    const onType = () => { typedAt = Date.now(); };
    $("#typed").addEventListener("input", onType);
    const rec = pre ? pre.rec : new MediaRecorder(S.mic, { mimeType: OPUS });
    if (!pre) rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
    rec.onstop = () => {
      const timing = firstAt ? { latency: Math.max(0, (firstAt - started) / 1000), duration: Math.max(0, (endAt - firstAt) / 1000) } : {};
      resolve({ kind, offset, spoke, typed: $("#typed").value.trim(), blob: new Blob(parts, { type: "audio/webm" }), ...timing });
    };
    const meter = setInterval(() => {
      const t = Date.now(), dt = Math.min(1000, Math.max(0, t - tickAt)); tickAt = t;
      const level = rms(S.micAn, buf), thr = long ? Math.max(speechThreshold(), CODING_MIN) : speechThreshold();
      remember(level);
      $("#level").style.width = Math.min(100, level * 900) + "%";
      $("#thr").style.left = Math.min(100, thr * 900) + "%";
      // Once they're talking, softer sound right after real speech is still them (quiet syllables, the end of a
      // word, a soft voice that dips under the threshold between words): it doesn't count toward the pause. Only
      // within NEAR_SPEECH_MS of real speech, so background noise after they've stopped can't hold the answer open.
      const nearSpeech = spoke && t - lastSpeechAt < NEAR_SPEECH_MS;
      if (level > thr) {
        const was = loudRun; loudRun += dt;
        if (loudRun >= 300) {                 // 0.3 s of steady sound: speech, not a click or a cough
          const add = was < 300 ? loudRun : dt;   // count the start of it too
          loudMs += add; quietMs = 0; burstMs += add; burstChecked = false; lastSpeechAt = t;
          const m = mouthMoving(MOUTH_MS);
          if (m === true) mouthYes = true; else if (m === false) mouthNo = true;
          if (!long && m !== false) noteVoice(level);   // their speaking level (the bar for cutting in: bargeBar)
          if (!spoke) { spoke = true; firstAt ??= Date.now() - 300; }   // speech began ~300 ms ago
        } else if (nearSpeech) { quietMs = 0; lastSpeechAt = t; }       // a short loud bit mid-answer: a syllable
        else quietMs += dt;
      } else if (nearSpeech && level > thr * SOFT) { loudRun = 0; quietMs = 0; }
      else { loudRun = 0; quietMs += dt; }
      const secs = (Date.now() - started) / 1000;
      $("#timer").textContent = mmss(secs);
      const pause = patient ? Math.max(cfg().silence * 2, 12) : cfg().silence;
      const nudgeAt = long ? 0 : patient ? 45 : 25;
      const typing = $("#typed").value.trim().length > 0;  // typing is quiet: never end on a pause then
      const coding = long;                                // coding never ends on a pause (people go quiet while they
                                                          // write); Done ends it, short remarks are checked (probe)
      if (pause && spoke && !typing && !coding && quietMs >= pause * 1000) { pauseEnded = true; finish("done"); }
      if (nudgeAt && !spoke && !typing && secs >= nudgeAt) finish("silent");
      if (onPeek && !long && spoke && !typing && !kind && loudMs <= PEEK_MAX_SPEECH_MS && loudMs > peekedAt
          && !(mouthNo && !mouthYes)                     // (a voice in the background, their mouth still: not them)
          && quietMs >= PEEK_PAUSE_MS) {
        peekedAt = loudMs;
        try { rec.requestData(); } catch {}
        setTimeout(() => { if (!kind) onPeek(new Blob(parts, { type: "audio/webm" }), offset, () => loudMs > peekedAt); }, 60);
      }
      if (long && spoke && !burstChecked && quietMs >= (cfg().silence || 5) * 1000) {
        burstChecked = true;
        if (burstMs >= 300 && burstMs <= 6000 && Date.now() - typedAt > 4000 + quietMs) finish("probe");   // a short
                                                                   // remark, then quiet, not while typing: check it
        burstMs = 0;                                               // long thinking aloud: keep recording
      }
      if (secs >= maxSec) { toast(`That's the ${maxSec / 60}-minute limit for one answer.`); finish("done"); }
    }, 100);
    let pauseEnded = false;
    const finish = (k) => {
      if (kind) return;
      kind = k; S.finish = null; clearInterval(meter);
      endAt = Date.now() - (k === "done" && pauseEnded ? quietMs : 0);   // ended on a pause: the answer ended when it began
      $("#typed").removeEventListener("input", began); $("#typed").removeEventListener("input", onType);
      $("#level").style.width = "0"; $("#timer").textContent = "";
      show(ANSWER_CONTROLS, false);
      rec.stop();
    };
    S.finish = finish;
    if (!pre) rec.start();
  });
}

// Shows Next / Try again under the feedback; resolves "next", "retry" or "end".
export function choose() {
  show(["nextRow"], true);
  return new Promise((resolve) => { S.choose = (c) => { S.choose = null; show(["nextRow"], false); resolve(c); }; });
}