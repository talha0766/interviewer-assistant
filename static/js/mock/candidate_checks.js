// Integrity checks on a candidate's own interview page (/interview/<sid>): the candidate answers here, so their
// camera and what they do in the browser can be checked directly (no camera link, no meeting). Flags go to the
// server like the other checks (server/services/integrity.py) and only the admin side sees them; nothing is shown
// to the candidate except their camera's self-view.
//
//   camera   face checks (integrity/face.js): no face, another person, looking away, glances, phone, camera dark,
//            with pictures and Gemini's second opinion. "Require a camera" on the link: no camera = can't start.
//   browser  leaving the page (another tab, app or window), copying (the question, usually to paste into an AI),
//            pasting, leaving full screen (if the link requires it), a second monitor, developer tools opened.
import { $ } from "../common/dom.js";
import { loadVision, reporter, watchFaces } from "../integrity/face.js";
import { S, SID } from "./state.js";

const set = JSON.parse(document.getElementById("candSettings")?.textContent || "{}");
const REQUIRE_CAMERA = !!set.sRequireCamera, REQUIRE_FULL = !!set.sRequireFullscreen;
const AWAY_MIN = 1;                 // s away from the page before it counts
const now = () => Date.now() / 1000;
const during = () => (S.running && S.qNo ? `during Q${S.qNo}` : S.running ? "during the introduction" : "before starting");

let stream = null, watcher = null, cam = null, cameraOk = false;
const browserEvents = [];           // queued for the browser reporter
const open = {};                    // kind -> {since, detail}: conditions going on now (left_page, fullscreen, devtools)
// what happened in the browser since the last graded answer (sent with the next answer: the server puts it next to
// the answer, so "copied the question, left the page, pasted an answer" is one flag, and Gemini's AI check knows)
let per = null, perFrom = 0;
const perReset = () => { per = { copied_question: 0, copied: 0, away_s: 0, away_n: 0, pasted: 0, pastes: 0 }; perFrom = now(); };
perReset();

// ---------------------------------------------------------------- camera
async function startCamera() {
  $("#camBlock").classList.add("hidden");
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: 15 } });
    if (!stream.getVideoTracks().length) throw Object.assign(new Error("no video"), { name: "NotFoundError" });
  } catch (e) {
    cameraOk = false;
    if (REQUIRE_CAMERA) {
      $("#camWhy").textContent = e.name === "NotAllowedError" ? "The camera was blocked for this page."
        : e.name === "NotFoundError" ? "No camera was found on this computer."
        : e.name === "NotReadableError" ? "The camera is in use by another app." : `The camera couldn't start (${e.message}).`;
      $("#camBlock").classList.remove("hidden");
      $("#startBtn").disabled = true;
    } else {
      browserEvents.push({ kind: "no_camera", at: now(), dur: 0, detail: e.name || "no camera" });
    }
    return;
  }
  cameraOk = true;
  $("#startBtn").disabled = false;
  $("#selfView").srcObject = stream; $("#selfView").classList.remove("hidden");
  const track = stream.getVideoTracks()[0];
  track.onended = () => {
    browserEvents.push({ kind: "camera_stopped", at: now(), dur: 0, detail: "the camera was turned off " + during() });
    $("#selfView").classList.add("hidden");
  };
  // (the reply asks for the camera debugger's frames when the server has INTEGRITY_FRAMES=1: testing only)
  cam = reporter(SID, "camera", () => watcher, () => ({}), (j) => { if (j?.frames && watcher?.record && !recording) {
    recording = true; watcher.record(j.frames, sendFrame); } });
  // the camera works but the face tracker may not load (blocked download, old browser, no WebGL): try twice, then
  // tell the interviewer, so a quiet camera report isn't mistaken for "nothing happened"
  for (let attempt = 1; attempt <= 2 && !watcher; attempt++) {
    try {
      await loadVision();
      watcher = await watchFaces(track, { source: "camera", onEvent: (e) => cam.add({ ...e, detail: [e.detail, during()].filter(Boolean).join("; ") }),
                                          onSnapshot: sendSnapshot });
    } catch (e) {
      console.warn("camera checks:", e);
      if (attempt === 2) cam.add({ kind: "checks_failed", at: now(), dur: 0, detail: `${e.message || e} ${during()}`.trim() });
      else await new Promise((r) => setTimeout(r, 3000));
    }
  }
}

let recording = false;
function sendFrame(blob, meta) {     // the camera debugger: one plain frame and what the checks made of it
  const fd = new FormData();
  fd.append("image", blob, "frame.jpg"); fd.append("meta", JSON.stringify(meta));
  fetch(`/api/integrity/${SID}/frame`, { method: "POST", body: fd }).catch(() => {});
}

function sendSnapshot(blob, { kind, score, clean }) {
  const fd = new FormData();
  if (clean) fd.append("clean", clean, "clean.jpg");   // (the same moment without circles: what Gemini looks at)
  fd.append("image", blob, kind + ".jpg"); fd.append("kind", kind); fd.append("score", String(score)); fd.append("src", "camera");
  fetch(`/api/integrity/${SID}/snapshot`, { method: "POST", body: fd }).catch(() => {});
}

// ---------------------------------------------------------------- browser
function begin(kind, detail = "") { if (!open[kind]) open[kind] = { since: now(), detail: detail || during() }; }
function finish(kind, min = 0) {
  const o = open[kind]; if (!o) return;
  delete open[kind];
  const dur = now() - o.since;
  if (kind === "left_page" && dur >= min && S.running) {
    per.away_s += now() - Math.max(o.since, perFrom);
    if (o.since >= perFrom) per.away_n++;
  }
  if (dur >= min) browserEvents.push({ kind, at: o.since, dur: +dur.toFixed(1), detail: o.detail });
}

function watchAway() {               // another tab, app or window (document hidden, or the page lost the focus)
  const away = document.hidden || !document.hasFocus();
  if (away) begin("left_page", (document.hidden ? "another tab or minimised" : "another app or window") + ", " + during());
  else finish("left_page", AWAY_MIN);
}

function where(node) {
  const el = node?.nodeType === 1 ? node : node?.parentElement;
  return el?.closest("#typed") ? "their answer box" : el?.closest("#problem") ? "the coding problem"
    : el?.closest("#caption") ? "the question (captions)" : "the page";
}

function watchDevtools() {           // best effort: a docked developer-tools panel makes the window much bigger than the page
  const open_ = window.outerWidth - window.innerWidth > 200 || window.outerHeight - window.innerHeight > 250;
  if (open_) begin("devtools", during()); else finish("devtools");
}

function watchScreens() {
  if (window.screen.isExtended === true && !watchScreens.said) {
    watchScreens.said = true;
    browserEvents.push({ kind: "second_monitor", at: now(), dur: 0, detail: "more than one screen connected" });
  }
}

export function wireCandidateChecks() {
  let br = null;
  addEventListener("pagehide", () => {   // (before the reporters' own last send on pagehide, so this goes with it)
    for (const k of Object.keys(open)) finish(k);
    while (br && browserEvents.length) br.add(browserEvents.shift());
    if (watcher) cam?.add({ kind: "camera_stopped", at: now(), dur: 0, detail: "the interview page was closed" });
  });
  // flags only count from ▶ Start (the server clears earlier ones), but the checks run from the start so the
  // camera self-view and the "needs a camera" notice show right away
  startCamera();
  $("#camRetry").onclick = () => startCamera();
  br = brRep = reporter(SID, "browser", () => ({ active: () => Object.entries(open).map(([kind, o]) => ({ kind, for: +(now() - o.since).toFixed(1) })),
                                                 info: () => ({ camera: cameraOk, fullscreen: !!document.fullscreenElement }) }));
  setInterval(() => { while (!stopped && browserEvents.length) br.add(browserEvents.shift()); }, 1000);
  setInterval(watchAway, 500);
  setInterval(watchDevtools, 2000);
  watchScreens(); window.screen.addEventListener?.("change", () => { watchScreens.said = false; watchScreens(); });
  document.addEventListener("visibilitychange", watchAway);
  window.addEventListener("blur", watchAway); window.addEventListener("focus", watchAway);
  document.addEventListener("copy", () => {
    const sel = String(document.getSelection() || "");
    if (S.running) {
      per.copied += sel.length;
      if (/question|problem/.test(where(document.getSelection()?.anchorNode))) per.copied_question += sel.length;
    }
    browserEvents.push({ kind: "copied", at: now(), dur: 0, detail: `${sel.length} characters from ${where(document.getSelection()?.anchorNode)}, ${during()}` });
  });
  document.addEventListener("paste", (e) => {
    const text = e.clipboardData?.getData("text") || "";
    if (e.defaultPrevented) {          // refused (the check question: flow.js): an attempt, nothing went in
      browserEvents.push({ kind: "pasted", at: now(), dur: 0,
                           detail: `tried to paste ${text.length} characters into ${where(e.target)} where pasting is off, ${during()}` });
      return;
    }
    if (S.running && where(e.target) === "their answer box") { per.pasted += text.length; per.pastes++; }
    browserEvents.push({ kind: "pasted", at: now(), dur: 0, detail: `${text.length} characters into ${where(e.target)}, ${during()}` });
  });
  if (REQUIRE_FULL) {
    // ▶ Start (a click, so the browser allows it) goes full screen; leaving it is flagged, with a button back
    $("#startBtn").addEventListener("click", () => document.documentElement.requestFullscreen?.().catch(() => {}), true);
    $("#fullBtn").onclick = () => document.documentElement.requestFullscreen?.().catch(() => {});
    document.addEventListener("fullscreenchange", () => {
      if (document.fullscreenElement) { finish("left_fullscreen"); $("#fullBtn").classList.add("hidden"); }
      else if (S.running) { begin("left_fullscreen", during()); $("#fullBtn").classList.remove("hidden"); }
    });
  }
}

export const cameraReady = () => cameraOk || !REQUIRE_CAMERA;

// A click or a key on the interview page: they're looking at it, so where they look now is their normal pose
// (face.js atPage). Without this, someone who looked at another window more than at the page would have that window
// taken as "normal", and their looks at the page reported as glances away.
for (const t of ["pointerdown", "keydown"]) addEventListener(t, () => watcher?.atPage?.(), true);

// For the answer being sent: what the browser saw since the last graded answer (away time includes a leave still
// going on). resetAnswerSignals() once an answer has been graded.
export function answerSignals() {
  const o = open.left_page, extra = o ? now() - Math.max(o.since, perFrom) : 0;
  return { ...per, away_s: +(per.away_s + extra).toFixed(1), away_n: per.away_n + (o && o.since >= perFrom ? 1 : 0) };
}
export function resetAnswerSignals() { perReset(); }

// The interview is over: what is still going on (looking away, away from the page...) is counted up to now and
// sent before the server closes the checks; the camera turns off.
let brRep = null, stopped = false;
export async function stopCandidateChecks() {
  if (stopped) return; stopped = true;
  for (const k of Object.keys(open)) finish(k);
  watcher?.stop(); watcher = null;                 // ends its open conditions -> cam.add
  while (brRep && browserEvents.length) brRep.add(browserEvents.shift());
  await Promise.all([cam?.stop(), brRep?.stop()].filter(Boolean)).catch(() => {});
  stream?.getTracks().forEach((t) => t.stop()); $("#selfView").classList.add("hidden");
}
