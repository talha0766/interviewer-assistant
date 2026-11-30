// Watches a candidate in a video track and reports flags: no face, more than one person, looking away (with the
// direction), short glances, a phone in view, camera dark or covered. Runs Google's MediaPipe (faces) and YOLOX
// (phones, see yolox.js) in this browser (files served from /mp/, see server/services/integrity.py); no video leaves the page.
//
//   const w = await watchFaces(track, { source: "camera", onEvent: (e) => ... });
//   w.active()   // what is going on right now: [{kind, dir, for}]
//   w.info()     // {faces, fps, yaw, pitch, gaze}
//   w.stop()     // ends it; flags still open are reported first
//
// source "meeting" = the meeting tab (other people's tiles may be in the picture, and it's blurrier): only faces at
// least 40% the size of the biggest count, and eye direction isn't used. source "camera" = the candidate's webcam.
// Flag: {kind, at (epoch s), dur (s), dir: left|right|up|down (the candidate's own left/right), detail}

import { yoloxDetector } from "./yolox.js";

const MP = "/mp";
const FPS = { camera: 8, meeting: 4 };               // face checks a second (the webcam: fast enough for short glances)
const PHONE_PER_S = 2;                               // phone checks a second (camera only)
const MIN = { face_missing: 3, multiple_faces: 2, looking_away: 3, camera_covered: 3, phone: 0, other_person: 0 };   // seconds before a flag (phone: see PHONE_HITS)
const PHONE_SCORE = 0.5;                             // how sure the detector must be that it's a phone
const PHONE_HITS = 2, PHONE_OF = 4;                  // ...in 2 of the last 4 checks, 2 s (a waved phone flickers)
const PHONE_SEEN = 0.25;                             // from here: a "maybe phone" picture for Gemini to judge (every MAYBE_EVERY s)
// A phone held to the ear or against the cheek is mostly hidden by the hand: it scored 23% (under PHONE_SEEN), while
// the headphones on their head scored 30% all interview. So a guess somewhere new (not where guesses keep coming
// from: headphones, glasses) counts from PHONE_FRESH; a guess where they keep coming from needs PHONE_SEEN as before.
const PHONE_FRESH = 0.15;
const STEADY_N = 30, STEADY_SHARE = 0.3, STEADY_NEAR = 0.25;   // last 30 checks; in 30% of them; within a quarter of
                                                               // the face area's size: a fixture, not a phone
// And a picture for Gemini as a long look-away or a hidden face starts (the call-like phone at the ear came with
// "Looking away (right) 3.9 s"): 1.5 s in, at most one every LOOK_SNAP_EVERY s.
const LOOK_SNAP = 1.5, LOOK_SNAP_EVERY = 8;
const DETECT_MIN = 0.1;                              // the detector returns guesses from here (the terminal shows the best)
const GLANCE = 0.6;                                  // a look away of 0.6 s up to MIN.looking_away = a glance
const RELEASE = 0.5;                                 // a condition has to be gone this long before it ends
const LIMITS = { yaw: 22, down: 18, up: 16, gaze: 0.35 };  // away from the candidate's own normal pose (below)
// Their normal pose: most people look a little down at the screen (the camera sits above it), and the meeting
// window may be off to one side. So "away" is measured from the median of the last minute of poses, not from
// straight at the camera. Nothing is flagged until BASE_MIN samples are in (about 5 s).
const BASE_N = 240, BASE_MIN = 20;
const ANCHOR_MS = 1200, ANCHOR_MIN = 8, ANCHOR_N = 160;   // looking at the page: ms after a click/key, samples
const RESETTLE = 20;                                 // s looking "away" without a break: that's their new normal pose
const median = (a) => { const s = [...a].sort((x, y) => x - y); return s.length ? s[s.length >> 1] : 0; };

let visionP = null;
function vision() {
  visionP ||= (async () => {
    const mp = await import(`${MP}/vision_bundle.mjs`);
    const files = await mp.FilesetResolver.forVisionTasks(MP);
    const make = async (Cls, opts, delegates = ["GPU", "CPU"]) => {
      for (const delegate of delegates) {
        try { return await Cls.createFromOptions(files, { ...opts, baseOptions: { ...opts.baseOptions, delegate }, runningMode: "VIDEO" }); }
        catch (e) { if (delegate === "CPU") throw e; }
      }
    };
    const face = await make(mp.FaceLandmarker, { baseOptions: { modelAssetPath: `${MP}/face_landmarker.task` },
      numFaces: 4, outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true });
    // phones: YOLOX-Tiny (yolox.js: far fewer headphones and hands taken for phones); MediaPipe's EfficientDet-Lite2,
    // or the smaller Lite0, if it can't load
    let objects = null, objectsModel = "", objectsFile = "";
    const objOpts = (m) => ({ baseOptions: { modelAssetPath: `${MP}/${m}.tflite` },
                              scoreThreshold: DETECT_MIN, categoryAllowlist: ["cell phone", "person"] });
    try { objects = await yoloxDetector({ scoreThreshold: DETECT_MIN }); objectsModel = "YOLOX-Tiny"; objectsFile = "yolox"; }
    catch (e) { console.warn("phone check: YOLOX", e); }
    for (const m of objects ? [] : ["efficientdet_lite2", "efficientdet_lite0"]) {
      objects = await make(mp.ObjectDetector, objOpts(m)).catch((e) => { console.warn("phone check:", m, e); return null; });
      if (objects) { objectsModel = m === "efficientdet_lite2" ? "Lite2" : "Lite0"; objectsFile = m; break; }
    }
    // the same detector on the CPU: for when the GPU one gives nothing (another 3D scene on the page, e.g. the
    // interviewer's avatar, can leave it blind) or keeps failing
    const objectsOnCpu = () => objectsFile === "yolox" ? yoloxDetector({ device: "wasm", scoreThreshold: DETECT_MIN })
                                                       : make(mp.ObjectDetector, objOpts(objectsFile), ["CPU"]);
    return { face, objects, objectsModel, objectsOnCpu };
  })();
  visionP.catch(() => { visionP = null; });
  return visionP;
}
export const loadVision = vision;

// A second face finder for single pictures (the interviewer's own avatar, see mock/integrity.js).
let imageP = null;
export function imageFaces() {
  imageP ||= (async () => {
    const mp = await import(`${MP}/vision_bundle.mjs`);
    const files = await mp.FilesetResolver.forVisionTasks(MP);
    return mp.FaceLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: `${MP}/face_landmarker.task` },
      runningMode: "IMAGE", numFaces: 1 });
  })();
  imageP.catch(() => { imageP = null; });
  return imageP;
}

// A tiny colour picture of one face (12x12, normalised): enough to tell the interviewer's own avatar, shown in the
// meeting as the presentation, from the candidate. similarity(a, b): 1 = the same picture, ~0 = unrelated.
const SIG = 12;
const sigCanvas = document.createElement("canvas"); sigCanvas.width = sigCanvas.height = SIG;
const sigCtx = sigCanvas.getContext("2d", { willReadFrequently: true });
export function faceSignature(img, lms) {
  const W = img.videoWidth || img.width, H = img.videoHeight || img.height;
  let x0 = 1, x1 = 0, y0 = 1, y1 = 0;
  for (const p of lms) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
  const px = (x1 - x0) * 0.1, py = (y1 - y0) * 0.1;
  x0 = Math.max(0, x0 - px); y0 = Math.max(0, y0 - py); x1 = Math.min(1, x1 + px); y1 = Math.min(1, y1 + py);
  sigCtx.drawImage(img, x0 * W, y0 * H, Math.max(1, (x1 - x0) * W), Math.max(1, (y1 - y0) * H), 0, 0, SIG, SIG);
  const d = sigCtx.getImageData(0, 0, SIG, SIG).data, v = new Float32Array(SIG * SIG * 3);
  let mean = 0;
  for (let i = 0, j = 0; i < d.length; i += 4) { v[j++] = d[i]; v[j++] = d[i + 1]; v[j++] = d[i + 2]; }
  for (const x of v) mean += x; mean /= v.length;
  let norm = 0; for (let i = 0; i < v.length; i++) { v[i] -= mean; norm += v[i] * v[i]; }
  norm = Math.sqrt(norm) || 1; for (let i = 0; i < v.length; i++) v[i] /= norm;
  return v;
}
export function similarity(a, b) { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s; }

// A timer that keeps ticking in a background tab (the candidate switches to the meeting): timers in workers aren't
// slowed down the way the page's own are.
function ticker(ms, fn) {
  try {
    const w = new Worker(URL.createObjectURL(new Blob([`setInterval(() => postMessage(0), ${ms});`], { type: "text/javascript" })));
    w.onmessage = fn;
    return () => w.terminate();
  } catch { const t = setInterval(fn, ms); return () => clearInterval(t); }
}

// Frames straight from the track (works while the tab is hidden); a <video> if ImageCapture isn't available.
function frameSource(track) {
  if ("ImageCapture" in window) {
    const cap = new ImageCapture(track);
    return { grab: () => cap.grabFrame(), close() {} };
  }
  const v = document.createElement("video");
  v.muted = true; v.playsInline = true; v.srcObject = new MediaStream([track]); v.play().catch(() => {});
  return { grab: async () => (v.readyState >= 2 ? v : null), close() { v.pause(); v.srcObject = null; } };
}

const deg = (r) => (r * 180) / Math.PI;
const clamp1 = (x) => Math.max(-1, Math.min(1, x));
function headPose(m) {                                 // 4x4 column-major -> yaw/pitch in degrees
  const d = m.data, R = (i, j) => d[j * 4 + i];
  return { yaw: deg(Math.asin(clamp1(R(0, 2)))), pitch: deg(Math.asin(clamp1(-R(1, 2)))) };
}
function gazeX(shapes) {                               // eye direction from the blendshapes: + = the candidate's left
  const s = Object.fromEntries((shapes?.categories || []).map((c) => [c.categoryName, c.score]));
  return ((s.eyeLookOutLeft || 0) - (s.eyeLookInLeft || 0) - (s.eyeLookOutRight || 0) + (s.eyeLookInRight || 0)) / 2;
}
// The candidate's mouth, from the camera (the face checks, 8 a second): is it moving? A voice in the background
// (someone else in the room, a TV) shouldn't cut the interviewer off, and their mouth doesn't move with it.
const MOUTH = [];                                      // [performance.now(), jawOpen] of the candidate's face
const MOUTH_KEEP_MS = 3000, MOUTH_MOVE = 0.06;
export function noteMouth(shapes) {             // (exported for tests)
  const jaw = (shapes?.categories || []).find((c) => c.categoryName === "jawOpen")?.score;
  if (jaw === undefined) return;
  const t = performance.now();
  MOUTH.push([t, jaw]);
  while (MOUTH.length && t - MOUTH[0][0] > MOUTH_KEEP_MS) MOUTH.shift();
}
// -> true (the mouth moved in the last ms), false (it didn't), or null (no recent camera reading of their face:
// no camera, the face out of view, the checks paused). Moving = jawOpen changing by MOUTH_MOVE or more.
export function mouthMoving(ms = 800) {
  const t = performance.now(), xs = MOUTH.filter(([at]) => t - at <= ms).map(([, j]) => j);
  if (xs.length < 3) return null;
  return Math.max(...xs) - Math.min(...xs) >= MOUTH_MOVE;
}
function area(lms) {
  let x0 = 1, x1 = 0, y0 = 1, y1 = 0;
  for (const p of lms) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
  return (x1 - x0) * (y1 - y0);
}

// A picture of the moment a flag started, with what caused it circled -> Promise<Blob> (JPEG). For debugging:
// the detectors can mistake hands or mugs for phones, or a poster or a presented avatar for a person.
// marks: [{x, y, w, h (pixels in img), label, color}]
function snapshot(img, marks) {
  const w0 = img.videoWidth || img.width, h0 = img.videoHeight || img.height, k = Math.min(1, 960 / w0);
  const c = document.createElement("canvas"); c.width = Math.round(w0 * k); c.height = Math.round(h0 * k);
  const g = c.getContext("2d");
  g.drawImage(img, 0, 0, c.width, c.height);
  g.lineWidth = 4; g.font = "bold 18px system-ui, sans-serif";
  for (const m of marks) {
    g.strokeStyle = g.fillStyle = m.color || "#ff2d2d";
    const cx = (m.x + m.w / 2) * k, cy = (m.y + m.h / 2) * k, rx = (m.w / 2) * k * 1.25 + 6, ry = (m.h / 2) * k * 1.25 + 6;
    g.beginPath(); g.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2); g.stroke();
    g.fillText(m.label, Math.max(4, cx - rx), Math.max(20, cy - ry - 6));
  }
  return new Promise((r) => c.toBlob(r, "image/jpeg", 0.85));
}
const phoneMarks = (dets, maybe = false) => dets.map((d) => ({ x: d.boundingBox.originX, y: d.boundingBox.originY,
  w: d.boundingBox.width, h: d.boundingBox.height, color: maybe ? "#f5a623" : undefined,
  label: `${maybe ? "maybe phone" : "phone"} ${Math.round((d.categories?.[0]?.score || 0) * 100)}%` }));
const MAYBE_SOONEST = 3;                       // s: a much better look at it may follow this soon
const MAYBE_EVERY = 10;                        // (each one is shown to Gemini: a yes there is a phone flag)
const SPOT_EVERY = 20;                         // s between plain pictures for Gemini to look for a phone the detector
                                               // didn't notice at all (camera only; kept only if it sees one)
// Other people: a face can be missed (turned away, looking down, small in the background), so bodies count too:
// the same detector finds "person". The candidate is one; another at PERSON_SCORE in 2 of the last 4 checks = flag.
const PERSON_SCORE = 0.5;
const cat = (x) => x.categories?.[0]?.categoryName || "";
const score = (x) => x.categories?.[0]?.score || 0;                              // s between "maybe a phone" pictures (below PHONE_SCORE, for tuning)
function faceMark(img, lms, label, color) {
  const W = img.videoWidth || img.width, H = img.videoHeight || img.height;
  let x0 = 1, x1 = 0, y0 = 1, y1 = 0;
  for (const p of lms) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
  return { x: x0 * W, y: y0 * H, w: (x1 - x0) * W, h: (y1 - y0) * H, label, color };
}
// The area a phone held up to the face or beside it would be in: the face box, 3x as wide and 2.4x as tall (from a
// little above the eyebrows down past the chin), in pixels.
function focusBox(img, lms) {
  const W = img.videoWidth || img.width, H = img.videoHeight || img.height;
  let x0 = 1, x1 = 0, y0 = 1, y1 = 0;
  for (const p of lms) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
  const fw = (x1 - x0) * W, fh = (y1 - y0) * H, cx = ((x0 + x1) / 2) * W;
  const w = fw * 3, h = fh * 2.4, x = Math.max(0, cx - w / 2), y = Math.max(0, y0 * H - fh * 0.5);
  return { x, y, w: Math.min(W - x, w), h: Math.min(H - y, h) };
}
const phoneSnapshot = (img, dets) => snapshot(img, phoneMarks(dets));   // (kept for the tests)
// The circled picture (saved, for people) and the same moment without circles or labels (for Gemini: labelled
// circles drawn over a white phone were read as "a headphone earcup and a pen"). Both drawn now, before img closes.
const withClean = (img, marks) => Promise.all([snapshot(img, marks), snapshot(img, [])]);

// onSnapshot(blob, {kind, score}): called once each time a "phone" or "multiple_faces" flag starts, with a picture.
// ignoreFace(signature) -> true to leave a face out (the interviewer's own avatar in the meeting picture).
export async function watchFaces(track, { source = "camera", onEvent = () => {}, onSnapshot = null, ignoreFace = null } = {}) {
  let { face, objects, objectsModel, objectsOnCpu } = await vision();
  let objDelegate = objects?.delegate || "GPU", objErrors = 0, objErr = "", objChecks = 0, objBlind = 0, personChecks = 0;
  const recent = [];                                   // [time, best phone score] of the last 30 s of phone checks
  const toCpu = async (why) => {                       // once: rebuild the phone/person detector on the CPU
    if (objDelegate === "CPU") return;
    objDelegate = "CPU";
    console.warn("phone check: switching to the CPU:", why);
    try { const o = await objectsOnCpu(); if (o) objects = o; } catch (e) { objErr = "CPU detector: " + e.message; }
  };
  const src = frameSource(track), meeting = source === "meeting", rate = FPS[source] || 4;
  const thumb = document.createElement("canvas"); thumb.width = 32; thumb.height = 24;
  const tctx = thumb.getContext("2d", { willReadFrequently: true });
  const conds = {};                                    // kind -> {since, last, dir, dirs}
  let restUntil = 0;                                   // a slow computer: rest as long as a check took, so the
                                                       // checks never take more than about half of the page's time
  let ts = 0, n = 0, busy = false, last = {}, frames = 0, fpsAt = performance.now(), fps = 0, phoneScore = 0, maybeAt = -1e9, maybeScore = 0,
      spotAt = performance.now() / 1000;
  const personSeen = [];                               // the last PHONE_OF checks: true = more than one person
  const phoneSeen = [];                                // the last PHONE_OF checks: true = a phone at PHONE_SCORE or more
  let focus = null;                                    // pixels around their face, where a held-up phone would be
  const guesses = [];                                  // the last STEADY_N checks: phone guesses [{x, y}], face-relative
  let recEvery = 0, recSend = null, recAt = -1e9;      // the camera debugger (INTEGRITY_FRAMES=1): a frame every recEvery s
  let lookSnapAt = -1e9;
  const poses = [];                                    // recent {yaw, pitch, gz}: the candidate's normal pose
  // Where they look when they're surely looking at the interview page: just as they click or type on it (atPage()).
  // When there are enough of these, they ARE the normal pose: otherwise the normal pose is simply where they
  // looked most, which is wrong if they spent the first minute looking at something else (another window).
  const anchor = [];
  let anchorUntil = 0;

  // condition bookkeeping: on(kind, true/false, dir, where) once per frame. where = {h, v}: where they looked, in
  // degrees (h: + = their left, head turn plus eye direction; v: + = down), averaged over the look-away, so the
  // server can tell repeated glances to the same spot (a note, a second screen) from looking around.
  function on(kind, yes, dir = "", where = null) {
    const now = performance.now() / 1000, c = conds[kind];
    if (yes) {
      const cc = c || (conds[kind] = { since: now, last: now, dirs: {}, w: {} });
      cc.last = now;
      if (dir) cc.dirs[dir] = (cc.dirs[dir] || 0) + 1;
      if (where && dir) {                              // per direction, so a sweep left-then-right doesn't average to 0
        const w = cc.w[dir] ||= { n: 0, h: 0, v: 0 };
        w.n++; w.h += where.h; w.v += where.v;
      }
    } else if (c && now - c.last >= RELEASE) end(kind);
  }
  function end(kind) {
    const c = conds[kind]; delete conds[kind];
    if (!c) return;
    const dur = c.last - c.since, dir = Object.entries(c.dirs).sort((a, b) => b[1] - a[1])[0]?.[0] || "";
    const at = Date.now() / 1000 - (performance.now() / 1000 - c.since);
    const w = c.w?.[dir], where = w?.n ? { h: Math.round(w.h / w.n), v: Math.round(w.v / w.n) } : {};
    if (dur >= MIN[kind]) onEvent({ kind, at, dur: +dur.toFixed(1), dir, ...where });
    else if (kind === "looking_away" && dur >= GLANCE) onEvent({ kind: "glance", at, dur: +dur.toFixed(1), dir, ...where });
  }

  async function tick() {
    if (busy || track.readyState !== "live" || performance.now() < restUntil) return;
    busy = true;
    const t0 = performance.now();
    try {
      const img = await src.grab();
      if (!img) return;
      ts = Math.max(ts + 1, Math.round(performance.now()));
      const r = face.detectForVideo(img, ts);
      const all = r.faceLandmarks || [];
      const keep = all.map((_, i) => i).filter((i) => !ignoreFace?.(faceSignature(img, all[i])));
      const areas = all.map((f, i) => (keep.includes(i) ? area(f) : 0)), big = Math.max(0, ...areas);
      const main = big ? areas.indexOf(big) : -1;
      const count = areas.filter((a) => a >= big * (meeting ? 0.4 : 0.06) && a > 0.001).length;
      on("face_missing", count === 0);
      on("multiple_faces", count > 1);
      const mf = conds.multiple_faces;                 // the moment the flag starts: one picture, every face circled
      if (mf && !mf.snapped && onSnapshot && performance.now() / 1000 - mf.since >= MIN.multiple_faces) {
        mf.snapped = true;
        const marks = all.map((f, i) => (keep.includes(i)
          ? (areas[i] >= big * (meeting ? 0.4 : 0.06) && areas[i] > 0.001 ? (i === main ? faceMark(img, f, meeting ? "candidate?" : "candidate", "#8a8f98") : faceMark(img, f, "another person")) : faceMark(img, f, "too small, not counted", "#f5a623"))
          : faceMark(img, f, "interviewer (ignored)", "#8a8f98")));
        snapshot(img, marks).then((b) => b && onSnapshot(b, { kind: "multiple_faces", score: count })).catch(() => {});
      }
      last = { faces: count, ignored: all.length - keep.length };
      if (main >= 0 && !meeting) focus = focusBox(img, all[main]);   // (kept while a phone hides the face)
      if (count) {
        const pose = headPose(r.facialTransformationMatrixes[main]);
        const gz0 = meeting ? 0 : gazeX(r.faceBlendshapes?.[main]);
        if (!meeting) noteMouth(r.faceBlendshapes?.[main]);
        const base0 = poses.length >= BASE_MIN && { yaw: median(poses.map((p) => p.yaw)), pitch: median(poses.map((p) => p.pitch)) };
        const offNormal = base0 && (Math.abs(pose.yaw - base0.yaw) > LIMITS.yaw || pose.pitch - base0.pitch > LIMITS.down
                                    || base0.pitch - pose.pitch > LIMITS.up);
        const settled = conds.looking_away && performance.now() / 1000 - conds.looking_away.since > RESETTLE;
        if (!offNormal || settled)                       // looks away don't become the "normal" pose, unless they
          poses.push({ yaw: pose.yaw, pitch: pose.pitch, gz: gz0 });   // stay that way (they moved the laptop)
        if (poses.length > BASE_N) poses.shift();
        if (settled) anchor.length = 0;                  // 20 s "away" without a break: they moved; start over
        if (performance.now() < anchorUntil) { anchor.push({ yaw: pose.yaw, pitch: pose.pitch, gz: gz0 }); if (anchor.length > ANCHOR_N) anchor.shift(); }
        const ref = anchor.length >= ANCHOR_MIN ? anchor : poses;
        const base = { yaw: median(ref.map((p) => p.yaw)), pitch: median(ref.map((p) => p.pitch)), gz: median(ref.map((p) => p.gz)) };
        const yaw = pose.yaw - base.yaw, pitch = pose.pitch - base.pitch, gz = gz0 - base.gz;   // relative to normal
        Object.assign(last, { yaw: Math.round(yaw), pitch: Math.round(pitch), gaze: +gz.toFixed(2),
                              normal: { yaw: Math.round(base.yaw), pitch: Math.round(base.pitch) } });
        let dir = "";
        if (poses.length >= BASE_MIN) {
          if (Math.abs(yaw) > LIMITS.yaw) dir = yaw > 0 ? "left" : "right";   // (checked: + = their own left)
          else if (pitch > LIMITS.down) dir = "down";
          else if (pitch < -LIMITS.up) dir = "up";
          else if (Math.abs(gz) > LIMITS.gaze) dir = gz > 0 ? "left" : "right";
        }
        on("looking_away", !!dir, dir, { h: yaw + gz * 30, v: pitch });   // eye direction: about ±30° at most
      } else on("looking_away", false);
      n++;
      if (n % rate === 0) {                            // once a second: dark picture
        tctx.drawImage(img, 0, 0, 32, 24);
        const px = tctx.getImageData(0, 0, 32, 24).data;
        let sum = 0; for (let i = 0; i < px.length; i += 4) sum += px[i] * 0.3 + px[i + 1] * 0.59 + px[i + 2] * 0.11;
        if (!meeting) on("camera_covered", sum / (px.length / 4) < 14);
      }
      if (objects && !meeting && n % Math.max(1, Math.round(rate / PHONE_PER_S)) === 0) {
        // phones and other people's bodies (not in the meeting picture: too small, and the presented avatar is a person)
        let all = [];
        try {                                          // (YOLOX: async, and a closer look around the face)
          all = (await (objectsModel.startsWith("YOLOX") ? objects.detectForVideo(img, ts, focus, { corners: !meeting }) : objects.detectForVideo(img, ts))).detections || [];
          objErrors = 0; objChecks++;
        }
        catch (e) {
          objErr = e.message || String(e);
          if (++objErrors >= 3) toCpu("it failed 3 times: " + objErr);
        }
        // a face is in view, so the detector should see a person too: none at all in 10 checks = it's blind
        if (count && objErrors === 0) {
          const person = all.some((x) => cat(x) === "person");
          if (person) { personChecks++; objBlind = 0; } else if (++objBlind >= 10 && !personChecks) toCpu("it saw no person in 10 checks while a face was in view");
        }
        recent.push([performance.now() / 1000, Math.max(0, ...all.filter((x) => cat(x) === "cell phone").map(score))]);
        while (recent.length && recent[0][0] < performance.now() / 1000 - 30) recent.shift();
        // other people (bodies): more than one person at PERSON_SCORE
        // the candidate = the biggest person box; a second box that mostly sits inside it is the candidate again
        // (a second guess at their head or arm), not another person
        const boxes = all.filter((x) => cat(x) === "person" && score(x) >= PERSON_SCORE)
          .map((x) => ({ x: x.boundingBox.originX, y: x.boundingBox.originY, w: x.boundingBox.width, h: x.boundingBox.height, s: score(x) }))
          .sort((a, b) => b.w * b.h - a.w * a.h);
        const inside = (a, b) => {                     // share of a that lies inside b
          const w = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x));
          const h = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
          return (w * h) / Math.max(1, a.w * a.h);
        };
        const me = boxes[0], others = boxes.slice(1).filter((b) => inside(b, me) < 0.7);
        const people = me ? [me, ...others] : [];
        personSeen.push(others.length > 0); if (personSeen.length > PHONE_OF) personSeen.shift();
        const other = personSeen.filter(Boolean).length >= PHONE_HITS, otherStarts = other && !conds.other_person;
        on("other_person", other);
        if (otherStarts) {
          conds.other_person.since -= (PHONE_OF - 1) / PHONE_PER_S;
          if (onSnapshot) snapshot(img, [{ ...me, label: "candidate", color: "#8a8f98" },
              ...others.map((b) => ({ ...b, label: `another person ${Math.round(b.s * 100)}%` }))])
            .then((b) => b && onSnapshot(b, { kind: "multiple_faces", score: people.length })).catch(() => {});
        }
        const d = { detections: all.filter((x) => cat(x) === "cell phone") };   // phones
        const sure = d.detections.filter((x) => score(x) >= PHONE_SCORE);
        phoneScore = Math.max(0, ...d.detections.map(score));
        // where each guess is, relative to the face area (it moves with the head, as headphones do)
        const W = img.videoWidth || img.width, H = img.videoHeight || img.height;
        const rel = (x) => {
          const b = x.boundingBox, cx = b.originX + b.width / 2, cy = b.originY + b.height / 2;
          return focus ? { x: (cx - focus.x) / focus.w, y: (cy - focus.y) / focus.h } : { x: cx / W, y: cy / H };
        };
        const here = d.detections.map((x) => ({ ...rel(x), s: score(x) }));
        const steady = (g) => guesses.filter((c) => c.some((o) => Math.hypot(o.x - g.x, o.y - g.y) < STEADY_NEAR)).length
                              >= STEADY_N * STEADY_SHARE;
        const fresh = Math.max(0, ...here.filter((g) => !steady(g)).map((g) => g.s));
        guesses.push(here); if (guesses.length > STEADY_N) guesses.shift();
        const seen = phoneScore >= PHONE_SEEN || fresh >= PHONE_FRESH;
        phoneSeen.push(sure.length > 0); if (phoneSeen.length > PHONE_OF) phoneSeen.shift();
        const phone = phoneSeen.filter(Boolean).length >= PHONE_HITS, starting = phone && !conds.phone;
        on("phone", phone);
        const tNow = performance.now() / 1000;
        // a long look-away or a hidden face starting (a phone at the ear, or looked at below the camera)
        const la = conds.looking_away, fm = conds.face_missing, lookFor = (c) => c ? tNow - c.since : 0;
        const turn = [la, fm].find((c) => c && !c.snapPhone && lookFor(c) >= LOOK_SNAP);
        if (!phone && turn && onSnapshot && tNow - lookSnapAt >= LOOK_SNAP_EVERY) {
          turn.snapPhone = true; lookSnapAt = tNow; spotAt = tNow;
          snapshot(img, []).then((b) => b && onSnapshot(b, { kind: "phone_spot", score: phoneScore })).catch(() => {});
        }
        else if (!phone && !sure.length && !seen && onSnapshot && tNow - spotAt >= SPOT_EVERY) {
          spotAt = tNow;                               // nothing like a phone for the detector: let Gemini look anyway
          snapshot(img, []).then((b) => b && onSnapshot(b, { kind: "phone_spot", score: phoneScore })).catch(() => {});
        }
        // what it half-thinks (or, for a moment, fully thinks) is a phone, but no flag: a picture for Gemini. A phone
        // held up for a second or two scores high in one check and never makes "2 of the last 4", so a sure score
        // without a flag gets a picture too (it got none: 3 of 4 phones shown were missed); and a clearly better look
        // at it (15 points more) is sent even inside the MAYBE_EVERY gap, 3 s apart at the closest
        // A sure score (PHONE_SCORE) after only unsure ones goes at once, whatever the gap: a 53% look a moment after
        // a 31% picture of headphones got no picture, and the phone was missed again.
        const better = (phoneScore >= maybeScore + 0.15 && tNow - maybeAt >= MAYBE_SOONEST)
                    || (phoneScore >= PHONE_SCORE && maybeScore < PHONE_SCORE);
        if (!phone && seen && onSnapshot && (tNow - maybeAt >= MAYBE_EVERY || better)) {
          maybeAt = tNow; spotAt = tNow; maybeScore = phoneScore;
          const sc = Math.max(phoneScore >= PHONE_SEEN ? phoneScore : 0, fresh);
          withClean(img, phoneMarks(d.detections.filter((x) => score(x) >= DETECT_MIN), true))
            .then(([b, clean]) => b && onSnapshot(b, { kind: "phone_maybe", score: sc, clean })).catch(() => {});
        }
        if (starting) {
          conds.phone.since -= (PHONE_OF - 1) / PHONE_PER_S;   // it was there for the checks that led up to the flag
          if (onSnapshot && sure.length) {              // the moment the flag starts: one picture
            const score = phoneScore;
            withClean(img, phoneMarks(sure)).then(([b, clean]) => b && onSnapshot(b, { kind: "phone", score, clean })).catch(() => {});
          }
        }
        // the camera debugger: the plain frame and what the checks made of it (phone and person guesses as boxes)
        if (recSend && tNow - recAt >= recEvery) {
          recAt = tNow;
          const bx = (x) => [Math.round(x.boundingBox.originX), Math.round(x.boundingBox.originY),
                             Math.round(x.boundingBox.width), Math.round(x.boundingBox.height), +score(x).toFixed(2)];
          const meta = { w: W, h: H, phone: +phoneScore.toFixed(2), fresh: +fresh.toFixed(2), flag: phone,
                         faces: last.faces ?? null, yaw: last.yaw ?? null, pitch: last.pitch ?? null,
                         looks: Object.keys(conds), phones: d.detections.filter((x) => score(x) >= DETECT_MIN).map(bx),
                         people: all.filter((x) => cat(x) === "person" && score(x) >= DETECT_MIN).map(bx),
                         steady: d.detections.filter((x) => steady(rel(x))).length };
          snapshot(img, []).then((b) => b && recSend(b, meta)).catch(() => {});
        }
      }
      img.close?.();
      frames++;
      const now = performance.now();
      if (now - fpsAt > 3000) { fps = +(frames / ((now - fpsAt) / 1000)).toFixed(1); frames = 0; fpsAt = now; }
    } catch (e) { console.warn("face check:", e); }
    finally {
      busy = false;
      const took = performance.now() - t0;
      if (took > 500 / rate) restUntil = performance.now() + took;
    }
  }

  const stopTick = ticker(1000 / rate, tick);
  return {
    active: () => Object.entries(conds).map(([kind, c]) => ({ kind, for: +(performance.now() / 1000 - c.since).toFixed(1),
      dir: Object.entries(c.dirs).sort((a, b) => b[1] - a[1])[0]?.[0] || "" }))
      .filter((a) => a.for >= (MIN[a.kind] || 0)),
    info: () => ({ ...last, fps, ...(objects && !meeting ? { phone: +phoneScore.toFixed(2), phoneModel: objectsModel,
                                                            phoneDelegate: objDelegate, phoneChecks: objChecks,
                                                            phoneBest30: +Math.max(0, ...recent.map((r) => r[1])).toFixed(2),
                                                            phoneN30: recent.length, personChecks, phoneErr: objErr } : {}) }),
    stop() { stopTick(); Object.keys(conds).forEach(end); src.close(); },
    atPage() { anchorUntil = performance.now() + ANCHOR_MS; },   // they're clicking or typing on the interview page
    // the camera debugger (testing only: the server asks for it with INTEGRITY_FRAMES=1): send(blob, meta) a frame
    // every `every` s; 0 stops it
    record(every, send) { recEvery = Math.max(0.5, +every || 0); recSend = every ? send : null; },
  };
}

// Sends flags to the server. -> {add(event), send(), stop()}. On page close, what's left goes out with sendBeacon.
// onReply(json): the server's answer to each report ({ended: true} once the interview is over).
// The candidate's own browser (camera, browser checks) sends only finished flags, at once (FLAG_DELAY_MS), and an
// empty heartbeat every HEARTBEAT_MS: no live scores or detector state that could be watched in the developer tools
// to learn how the checks react. The server asks for the full state (more: true) only with INTEGRITY_DEBUG=1, for
// tuning. The interviewer's own mock page ("meeting") always sends it, every 2 s, for the controls window.
const HEARTBEAT_MS = 5000, FLAG_DELAY_MS = 300;      // (the server counts a source as stopped after 12 s of silence)
export function reporter(sid, src, watcher, extraInfo = () => ({}), onReply = null) {
  const queue = [];
  const url = `/api/integrity/${sid}/report`;
  let full = src === "meeting", soon = null;
  const payload = () => JSON.stringify(full ? { src, events: queue.splice(0), active: watcher()?.active() || [],
                                                info: { ...(watcher()?.info() || {}), ...extraInfo() } }
                                            : { src, events: queue.splice(0) });
  let gone = false;
  const send = () => gone ? Promise.resolve() : fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                                       body: payload(), keepalive: true })
    .then((r) => {
      // not allowed (this browser has since started another interview) or no such interview: it never will be, so
      // stop instead of asking every few seconds forever (an old tab left open did, for hours)
      if (r.status === 403 || r.status === 404) { gone = true; stopTick(); removeEventListener("pagehide", flush); return null; }
      return r.ok ? r.json().then((j) => { if (j?.more) full = true; onReply?.(j); }) : null;
    }).catch(() => {});
  const stopTick = ticker(full ? 2000 : HEARTBEAT_MS, send);
  const flush = () => navigator.sendBeacon?.(url, new Blob([payload()], { type: "application/json" }));
  addEventListener("pagehide", flush);
  const add = (e) => { queue.push(e); if (!soon) soon = setTimeout(() => { soon = null; send(); }, FLAG_DELAY_MS); };
  return { add, send, stop() { stopTick(); clearTimeout(soon); removeEventListener("pagehide", flush); return send(); } };
}
export { phoneSnapshot };   // for tests