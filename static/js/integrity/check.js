// The candidate's camera check page (/check/<sid>?c=<token>, templates/check.html). After they agree, their webcam is
// analysed here (face.js) and only flags go to the interviewer: no face, another person, looking away, glances,
// phone, camera covered, a second monitor, and the check being stopped.
import { loadVision, reporter, watchFaces } from "./face.js";

const $ = (s) => document.querySelector(s);
const SID = Number(document.body.dataset.sid);
const LABEL = { face_missing: "no face visible", multiple_faces: "more than one person", looking_away: "looking away",
                camera_covered: "camera dark", phone: "phone in view", other_person: "another person" };
let watcher = null, rep = null, stream = null;

function secondMonitor() { return window.screen.isExtended === true; }

$("#agree").onclick = async () => {
  $("#agree").disabled = true; $("#err").textContent = "";
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: 15 } });
  } catch (e) {
    $("#agree").disabled = false;
    $("#err").textContent = e.name === "NotReadableError"
      ? "The camera is busy in another app (on Windows, the Teams or Zoom app can hold it). Use the meeting in the browser, or close that app and try again."
      : "The camera couldn't start: " + e.message + ". Allow the camera for this page and try again.";
    return;
  }
  $("#consent").classList.add("hidden"); $("#running").classList.remove("hidden");
  $("#preview").srcObject = stream;
  $("#state").textContent = "Loading the check (first time can take a few seconds)…";
  const track = stream.getVideoTracks()[0];
  // closing the page: the interviewer sees it at once (registered before the reporter's own last send on pagehide)
  addEventListener("pagehide", () => {
    if (watcher) rep?.add({ kind: "camera_stopped", at: Date.now() / 1000, dur: 0, detail: "the page was closed" });
  });
  rep = reporter(SID, "camera", () => watcher, () => ({ second_monitor: secondMonitor(), agreed: true }),
                 (j) => j?.ended && stop("the interview ended", true));
  try {
    await loadVision();
    watcher = await watchFaces(track, { source: "camera", onEvent: (e) => rep.add(e), onSnapshot: sendSnapshot });
  } catch (e) {
    $("#state").textContent = "⚠ The check couldn't start: " + e.message; $("#state").className = "state bad";
    rep.add({ kind: "camera_stopped", at: Date.now() / 1000, dur: 0, detail: "couldn't load the check: " + e.message });
    rep.send();
    return;
  }
  $("#state").textContent = "✓ Camera check running"; $("#state").className = "state ok";
  if (secondMonitor()) rep.add({ kind: "second_monitor", at: Date.now() / 1000, dur: 0, detail: "more than one screen" });
  window.screen.addEventListener?.("change", () => {
    if (secondMonitor()) rep.add({ kind: "second_monitor", at: Date.now() / 1000, dur: 0, detail: "a screen was connected" });
  });
  track.onended = () => stop("the camera was turned off");
  rep.send();
  setInterval(() => {                                  // a gentle hint for the candidate, so nothing is hidden from them
    const a = watcher?.active() || [];
    $("#now").textContent = a.length ? "Noted now: " + a.map((x) => LABEL[x.kind] || x.kind).join(", ") : "";
  }, 1000);
};

// A phone, or another person, seemed to be in view: one picture of that moment goes to the interviewer (the consent
// text says so).
function sendSnapshot(blob, { kind, score, clean }) {
  const fd = new FormData();
  if (clean) fd.append("clean", clean, "clean.jpg");   // (the same moment without circles: what Gemini looks at)
  fd.append("image", blob, kind + ".jpg");
  fd.append("kind", kind); fd.append("score", String(score)); fd.append("at", String(Date.now() / 1000));
  fetch(`/api/integrity/${SID}/snapshot`, { method: "POST", body: fd }).catch(() => {});
}

// ended = the interview is over (the server said so): the camera turns off and nothing is flagged.
function stop(why, ended = false) {
  if (!watcher) return;
  watcher.stop(); watcher = null;
  if (!ended) rep.add({ kind: "camera_stopped", at: Date.now() / 1000, dur: 0, detail: why });
  rep.stop();
  stream?.getTracks().forEach((t) => t.stop());
  $("#state").textContent = ended ? "✓ The interview has ended and the camera is off. You can close this page."
                                  : "The check is stopped. The interviewer can see that it stopped.";
  $("#state").className = ended ? "state ok" : "state bad";
  $("#now").textContent = ""; $("#stop").classList.add("hidden");
}
$("#stop").onclick = () => stop("stopped by the candidate");