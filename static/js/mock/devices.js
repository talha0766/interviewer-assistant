// Running the mock interview inside a real meeting (Google Meet, Zoom, Teams in the browser), no bot:
//   Listen to "a meeting tab"  -> the candidate is heard through the meeting tab's audio (screen-share picker,
//                                 with "Share tab audio" ticked) instead of this computer's microphone.
//   Voice goes to <device>     -> the interviewer's voice plays into that output, e.g. BlackHole 2ch, which the
//                                 meeting then uses as its microphone.
//   🖥 Interviewer only        -> only the interviewer fills the tab: what the candidate sees when this tab is
//                                 presented in the meeting (or what OBS captures as a virtual camera).
import { $, store, toast } from "../common/dom.js";
import { av } from "./interviewer.js";

// ---------------------------------------------------------------- listening to a meeting tab
// -> MediaStream with just the tab's audio. Throws with a readable message if no audio was shared.
export async function openMeetingAudio() {
  const shared = await navigator.mediaDevices.getDisplayMedia({
    video: { frameRate: 5 },                       // Chrome needs video to offer tabs; also used to read the candidate's code
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    preferCurrentTab: false, selfBrowserSurface: "exclude", systemAudio: "exclude", surfaceSwitching: "exclude",
  });
  const audio = shared.getAudioTracks()[0];
  if (!audio) {
    shared.getTracks().forEach((t) => t.stop());
    throw new Error('no audio was shared. Pick the meeting tab under "Chrome Tab" and turn on "Also share tab audio".');
  }
  const stream = new MediaStream([audio]);
  stream._shared = shared;                         // keep the video with it (code reading); stop both together
  return stream;
}

export function closeStream(stream) {
  (stream?._shared || stream)?.getTracks().forEach((t) => t.stop());
}

// ---------------------------------------------------------------- where the interviewer's voice plays
const outputCtx = () => (av?.is3D ? av.head?.audioCtx : av?.ctx);

// Fills the "Voice goes to" list. Device names only show once the page may use a microphone, so `ask`
// (from a click) asks for that permission first.
export async function listOutputs(ask = false) {
  const sel = $("#sOutput");
  if (!sel || !navigator.mediaDevices?.enumerateDevices) return;
  let outs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audiooutput");
  if (ask && outs.some((d) => !d.label)) {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach((t) => t.stop());
      outs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audiooutput");
    } catch { toast("Allow the microphone once so Chrome can show the device names."); }
  }
  const want = store.get("mockSettings", {})?.sOutput || sel.value || "";
  sel.innerHTML = '<option value="">this computer (default)</option>' + outs
    .filter((d) => d.deviceId && d.deviceId !== "default" && d.deviceId !== "communications")
    .map((d, i) => `<option value="${d.deviceId}">${(d.label || `Output ${i + 1}`).replace(/</g, "&lt;")}</option>`).join("");
  sel.value = [...sel.options].some((o) => o.value === want) ? want : "";
  const named = outs.some((d) => d.label);
  $("#outputHint").textContent = named ? "" : "Click ↻ to see device names.";
}

// Sends the interviewer's voice to the chosen output. Call after the avatar's audio is unlocked.
export async function applyOutput() {
  const id = $("#sOutput")?.value || "", ctx = outputCtx();
  if (!ctx) return;
  if (!ctx.setSinkId) { if (id) toast("This browser can't pick a voice output. Use Chrome 110 or newer."); return; }
  try { if ((ctx.sinkId || "") !== id) await ctx.setSinkId(id); }
  catch (e) { toast(`⚠ Couldn't play the voice on that output (${e.message}). Using the default.`, 9000); }
}

// ---------------------------------------------------------------- camera view
export function toggleCameraView(on = !document.body.classList.contains("camview")) {
  document.body.classList.toggle("camview", on);
  window.dispatchEvent(new Event("resize"));     // the 3D view re-fits its canvas
  if (on && !document.body.classList.contains("meeting")) toast("Interviewer only. Esc to leave.", 3000);
}
