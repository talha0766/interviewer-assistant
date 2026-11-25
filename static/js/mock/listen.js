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
export function listen(long = false, { patient = false } = {}) {
  return new Promise((resolve) => {
    av.setState("listening");
    setStatus(long ? "Listening… write your solution, talk me through it, and press Done when you're finished."
                   : "Listening… answer out loud, or type below.");
    show(ANSWER_CONTROLS, true);
    $("#typedBox").classList.toggle("code", long);
    const maxSec = long ? 1800 : MAX_ANSWER_SEC;
    const parts = [], offset = clock(), started = Date.now(), buf = new Float32Array(S.micAn.fftSize);
    let spoke = false, loudMs = 0, quietMs = 0, kind = null, firstAt = null, endAt = null;
    let burstMs = 0, burstChecked = false;   // coding: speech since the last long pause
    let loudRun = 0;                         // how long the level has been above the threshold, without a break
    let lastSpeechAt = 0;                    // when steady speech (or a syllable of it) was last heard
    let tickAt = Date.now();                 // (counted in real time: a busy page, e.g. the camera checks on a slow
                                             // computer, runs this less often than every 100 ms)
    const began = () => { firstAt ??= Date.now(); };
    $("#typed").addEventListener("input", began, { once: true });
    let typedAt = 0;                                     // (coding: a "remark" right after typing is the keyboard)
    const onType = () => { typedAt = Date.now(); };
    $("#typed").addEventListener("input", onType);
    const rec = new MediaRecorder(S.mic, { mimeType: OPUS });
    rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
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
    rec.start();
  });
}

// Shows Next / Try again under the feedback; resolves "next", "retry" or "end".
export function choose() {
  show(["nextRow"], true);
  return new Promise((resolve) => { S.choose = (c) => { S.choose = null; show(["nextRow"], false); resolve(c); }; });
}
