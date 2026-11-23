// Integrity checks from the mock page: when the interview listens to a meeting tab, that tab's picture (shared with
// its audio) is watched too: pin the candidate large in the meeting. Flags go to the server, where they are merged
// with the candidate's own camera link if they opened it (server/services/integrity.py). Not in the bot: it has no
// picture of the meeting.
import { toast } from "../common/dom.js";
import { faceSignature, imageFaces, reporter, similarity, watchFaces } from "../integrity/face.js";
import { BOT, S, SID } from "./state.js";

let watcher = null, rep = null, clone = null, gen = 0;

// ---------------------------------------------------------------- the interviewer's own avatar
// When the mock tab is presented, the meeting picture contains the interviewer's own face (2D cartoon or 3D person)
// next to the candidate's. Every few seconds the avatar on this page is photographed and its face kept as a small
// colour signature; faces in the meeting picture that match it are left out (not "more than one person", and never
// taken for the candidate).
const SAME_AVATAR = 0.77;                // signature similarity that counts as the interviewer's avatar
const AVATAR_EVERY_MS = 4000;
let avatarSigs = [], avatarTimer = null, avatarTrack = null;

async function avatarFrame() {
  const el = document.getElementById("avatar");
  const cv = el?.querySelector("canvas");
  if (cv) {                                            // 3D: frames from the canvas (works without redrawing it)
    if (!avatarTrack || avatarTrack.readyState !== "live") avatarTrack = cv.captureStream(2).getVideoTracks()[0];
    return new ImageCapture(avatarTrack).grabFrame();
  }
  const svg = el?.querySelector("svg");
  if (!svg) return null;                               // 2D cartoon (or the bot's name card): drawn as a picture
  const vb = svg.viewBox.baseVal, copy = svg.cloneNode(true);
  copy.setAttribute("width", vb.width * 2); copy.setAttribute("height", vb.height * 2);
  const img = new Image();
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
  await img.decode();
  return img;
}

async function learnAvatar() {
  try {
    const lm = await imageFaces(), frame = await avatarFrame();
    if (!frame) return;
    const f = lm.detect(frame).faceLandmarks?.[0];
    if (f) { avatarSigs.push(faceSignature(frame, f)); avatarSigs = avatarSigs.slice(-6); }   // a few poses / mouths
    frame.close?.();
  } catch (e) { console.warn("integrity: avatar", e); }
}
const isAvatar = (sig) => avatarSigs.some((a) => similarity(a, sig) >= SAME_AVATAR);

// At the start of an interview: new flags count from now; watch the meeting tab if there is one.
// waiting = true: the checks run while waiting for ▶ Start (the times are reset again when it's pressed).
export async function integrityStart(waiting = false) {
  integrityStop();
  fetch(`/api/integrity/${SID}/start`, { method: "POST", headers: { "Content-Type": "application/json" },
                                         body: JSON.stringify({ t0: Date.now() / 1000, waiting }) }).catch(() => {});
  const track = S.mic?._shared?.getVideoTracks()[0];
  if (BOT || !track || track.readyState !== "live") return;
  const my = ++gen;                                    // a newer start (or a stop) wins over this one
  clone = track.clone();                               // the original is also used to read code from the screen
  rep = reporter(SID, "meeting", () => watcher);
  const r = rep;
  try {
    avatarSigs = []; learnAvatar(); avatarTimer = setInterval(learnAvatar, AVATAR_EVERY_MS);
    const w = await watchFaces(clone, { source: "meeting", onEvent: (e) => r.add(e), ignoreFace: isAvatar, onSnapshot: sendSnapshot });
    if (my !== gen) { w.stop(); return; }
    watcher = w;
  } catch (e) {
    if (my !== gen) return;
    console.warn("integrity:", e);
    toast("⚠ The meeting video check couldn't start: " + e.message, 9000);
    integrityStop();
  }
}

// More than one person in the meeting picture: a picture of that moment, saved for you (debug/integrity/).
function sendSnapshot(blob, { kind, score }) {
  const fd = new FormData();
  fd.append("image", blob, kind + ".jpg"); fd.append("kind", kind); fd.append("score", String(score)); fd.append("src", "meeting");
  fetch(`/api/integrity/${SID}/snapshot`, { method: "POST", body: fd }).catch(() => {});
}

export function integrityStop() {
  gen++;
  clearInterval(avatarTimer); avatarTimer = null;
  watcher?.stop(); watcher = null;
  rep?.stop(); rep = null;
  clone?.stop(); clone = null;
}

// The interview is over: the candidate's camera page is told to stop (its camera turns off).
export function integrityEnd() {
  integrityStop();
  fetch(`/api/integrity/${SID}/end`, { method: "POST" }).catch(() => {});
}
