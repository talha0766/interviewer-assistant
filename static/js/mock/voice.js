// What the interviewer says, and in which voice.
//   2D cartoon: "kokoro:<id>" = Kokoro in a local worker (kokoro-worker.js); anything else = a Gemini voice via /api/tts.
//     Until Kokoro has loaded (or if it takes over KOKORO_TIMEOUT_MS on a sentence) the Gemini voice fills in,
//     so the interview never waits on it.
//   3D people: Kokoro on the server (/api/tts3d) with timed mouth shapes; Gemini (Charon / Kore) if that's unavailable.
// If those fail too, the browser's own voice is used. Text is spoken sentence by sentence: the first sentence plays
// while the rest are still being generated.
import { postRaw } from "../common/api.js";
import { toast } from "../common/dom.js";
import { av } from "./interviewer.js";
import { bargeIn } from "./listen.js";
import { cfg, is3D } from "./settings.js";
import { AV3D, BOT, S, SID } from "./state.js";
import { caption, load, setStatus } from "./ui.js";

const KOKORO_TIMEOUT_MS = 15000;
const MALE_3D = new Set(["avatarsdk"]);   // which Gemini voice stands in if the server's Kokoro isn't available

// Kokoro in a Web Worker (browser side). main -> worker {id, text, voice}; worker -> main {type, ...}
export const Kokoro = {
  worker: null, jobs: new Map(), nextId: 1, failed: false, ready: false,
  start() {
    if (this.worker || this.failed) return;
    try { this.worker = new Worker(new URL("./kokoro-worker.js", import.meta.url), { type: "module" }); }
    catch (e) { this.fail("can't start worker: " + e.message); return; }
    this.worker.onmessage = ({ data: m }) => {
      if (m.type === "progress" && /\.onnx$/.test(m.file || "")) {
        const msg = `Downloading the Kokoro voice (first time only)… ${Math.round(m.progress)}%`;
        S.running ? toast(msg + " Using the Gemini voice until it's ready.") : setStatus(msg);
      }
      else if (m.type === "ready") {
        this.ready = true; console.info("Kokoro ready on", m.device);
        if (!S.running) load().catch(() => {});
      }
      else if (m.type === "audio") { this.jobs.get(m.id)?.resolve(m.buf); this.jobs.delete(m.id); }
      else if (m.type === "error") {
        if (m.id === null) return this.fail(m.error);
        this.jobs.get(m.id)?.reject(new Error(m.error)); this.jobs.delete(m.id);
      }
    };
    this.worker.onerror = (e) => this.fail(e.message || "couldn't load it, maybe offline");
  },
  fail(msg) {
    this.failed = true; console.warn("Kokoro:", msg);
    toast(`Kokoro voice unavailable: ${msg}. Using Gemini instead.`, 9000);
    this.jobs.forEach((j) => j.reject(new Error(msg))); this.jobs.clear();
    this.worker?.terminate(); this.worker = null;
  },
  speak(text, voice) {
    this.start();
    if (this.failed) return Promise.reject(new Error("Kokoro unavailable"));
    return new Promise((resolve, reject) => {
      const id = this.nextId++;
      this.jobs.set(id, { resolve, reject });
      this.worker.postMessage({ id, text, voice });
    });
  },
};

const gemini = (text, voice) => postRaw("/api/tts", { text, voice }).then((r) => r.arrayBuffer());

function kokoro(text, voice) {
  Kokoro.start();
  if (!Kokoro.ready) return Promise.reject(new Error("Kokoro still loading"));
  return Promise.race([Kokoro.speak(text, voice),
    new Promise((_, rej) => setTimeout(() => rej(new Error("Kokoro too slow")), KOKORO_TIMEOUT_MS))]);
}

// 3D interviewers: Kokoro on the server, which also sends timed mouth shapes in X-Visemes.
async function tts3d(text, avatar) {
  if (!AV3D.kokoro) throw new Error("no Kokoro model on the server");
  const r = await postRaw("/api/tts3d", { text, avatar });
  let visemes = null;
  try { visemes = JSON.parse(r.headers.get("X-Visemes") || "null"); } catch {}
  return { audio: await r.arrayBuffer(), visemes };
}

// -> {audio: ArrayBuffer, visemes: {v,t,d} | null}. Cached per voice + text.
function fetchTTS(text) {
  const voice = is3D() ? cfg().interviewer : cfg().voice, key = voice + "|" + text;
  if (!S.ttsCache.has(key)) {
    const plain = (a) => ({ audio: a, visemes: null });
    let p;
    if (voice.startsWith("3d:")) {
      const id = voice.slice(3);
      p = tts3d(text, id).catch((e) => {
        if (!S.warned3d) { S.warned3d = true; toast(`Server voice unavailable (${e.message}). Using the Gemini voice.`, 9000); }
        return gemini(text, MALE_3D.has(id) ? "Charon" : "Kore").then(plain);
      });
    } else {
      const k = voice.startsWith("kokoro:") ? voice.slice(7) : "";
      // In the bot, Kokoro runs on the server, or not at all: the bot's browser is too slow for it and starts empty
      // each time (a ~90 MB download). Without the server model, the bot uses the Gemini voice.
      p = k && BOT
        ? (AV3D.kokoro ? tts3d(text, "voice:" + k).then((c) => c.audio) : Promise.reject(new Error("no server Kokoro")))
            .catch(() => gemini(text, "Kore")).then(plain)
        : (k ? kokoro(text, k).catch(() => gemini(text, "Kore")) : gemini(text, voice)).then(plain);
    }
    p.catch(() => S.ttsCache.delete(key));
    S.ttsCache.set(key, p);
  }
  return S.ttsCache.get(key);
}

// "Okay. Question 2: ..." -> ["Okay. Question 2: ...", ...]; tiny pieces are joined to the next sentence.
function sentences(text) {
  const raw = text.match(/[^.!?]+(?:[.!?]+["')\]]*\s*|$)/g) || [text];
  const out = [];
  for (const s of raw.map((x) => x.trim()).filter(Boolean)) {
    if (out.length && out[out.length - 1].length < 25) out[out.length - 1] += " " + s; else out.push(s);
  }
  return out;
}

// Start generating speech now so it's ready when it's needed.
export const prefetch = (text) => sentences(text).forEach((s) => fetchTTS(s).catch(() => {}));

// A question's voice, ahead of time. On a candidate's page the question's text isn't known until it's asked, so the
// server makes the voice ahead instead (and serves it at once when this page then asks for the same sentences).
const askedAhead = new Set();
// Which voice the server should make ahead: {avatar} (a 3D interviewer, Kokoro on the server) or {voice} (Gemini);
// null for Kokoro in the browser, which the server can't make.
export function voiceParams() {
  const v = is3D() ? cfg().interviewer : cfg().voice;
  return v.startsWith("3d:") ? (AV3D.kokoro ? { avatar: v.slice(3) } : { voice: MALE_3D.has(v.slice(3)) ? "Charon" : "Kore" })
    : v.startsWith("kokoro:") ? null : { voice: v };
}
export function prefetchQuestion(q, lead = "") {
  if (!q) return;
  if (q.spoken || q.question) return prefetch(lead + (q.spoken || q.question));
  if (askedAhead.has(q.id + "|" + lead)) return;
  askedAhead.add(q.id + "|" + lead);
  const json = voiceParams();
  if (json) fetch(`/api/mock/${SID}/prefetch`, { method: "POST", headers: { "Content-Type": "application/json" },
                                                 body: JSON.stringify({ qid: q.id, lead, ...json }) }).catch(() => {});
}

// Runs fn once, at the moment the interviewer starts making sound (both avatars switch to "speaking" right as
// playback begins, after the voice has been generated and decoded). -> undo, for when it never starts.
function whenSpeaking(fn) {
  const a = av, own = Object.prototype.hasOwnProperty.call(a, "setState"), orig = a.setState;
  const undo = () => { if (own) a.setState = orig; else delete a.setState; };
  a.setState = function (st, ...rest) {
    if (st === "speaking") { undo(); fn(); }
    return orig.call(this, st, ...rest);
  };
  return undo;
}

// Speaks text; resolves when finished, or as soon as S.hush changes (End interview).
// Captions follow the voice: each sentence appears when the interviewer starts saying it, not before.
// interruptible: the candidate can cut in (listen.js bargeIn); she stops mid-sentence and the caller goes on to
// listen. -> {interrupted}.
export async function say(text, { interruptible = false, coding = false } = {}) {
  if (S.preRoll) {                       // (a cut-in recording nobody picked up: not part of what comes after this line)
    try { S.preRoll.rec.ondataavailable = null; S.preRoll.rec.stop(); } catch {}
    S.preRoll = null;
  }
  caption("");
  let cut = false;
  const unwatch = interruptible && cfg().interrupt !== false && S.micAn
    ? bargeIn(() => { cut = true; av.stop(); }, { coding }) : () => {};
  try { await sayInner(text, () => cut); } finally { unwatch(); }
  if (cut) {
    fetch(`/api/mock/${SID}/say`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: "[the candidate cut in]", note: true }), keepalive: true }).catch(() => {});
  }
  return { interrupted: cut };
}

async function sayInner(text, isCut) {
  fetch(`/api/mock/${SID}/say`, {           // printed in the app's terminal next to the candidate's answers
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }), keepalive: true,
  }).catch(() => {});
  const hush = S.hush, parts = sentences(text), done = new Set();
  const bufs = parts.map((p, i) => { const b = fetchTTS(p); b.then(() => done.add(i), () => {}); return b; });
  for (let i = 0; i < parts.length && S.hush === hush && !isCut(); i++) {
    try {
      if (S.ttsFails >= 2) throw new Error("skip");
      if (!done.has(i)) { av.setState("thinking"); setStatus("Preparing voice…"); }
      const clip = await bufs[i];
      if (S.hush !== hush || isCut()) break;
      setStatus("Speaking…");
      const undo = whenSpeaking(() => caption(parts.slice(0, i + 1).join(" ")));
      try { await av.speakAudio(clip.audio, clip.visemes, parts[i]); } finally { undo(); }   // 2D only uses the audio
      S.ttsFails = 0;
    } catch (e) {
      if (S.hush !== hush || isCut()) break;
      if (e.message !== "skip") {
        S.ttsFails++; console.warn("TTS:", e);
        toast(`Voice unavailable (${e.message}). Using the browser voice.`, 8000);
      }
      setStatus("Speaking…");
      const undo = whenSpeaking(() => caption(parts.slice(0, i + 1).join(" ")));
      try { await av.speakText(parts[i]); } finally { undo(); }
    }
  }
}

// The 2D cartoon's Kokoro voice: start downloading the model early (while you read the settings).
// Not in the meeting bot: there the 2D voice comes from the server (see fetchTTS), and the bot's browser starts
// empty each time, so it would download the ~90 MB model for nothing.
export function warmBrowserVoice() {
  if (BOT) return;
  if (!is3D() && cfg().voice.startsWith("kokoro:")) Kokoro.start();
}