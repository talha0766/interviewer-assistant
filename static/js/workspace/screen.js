// Code review from the candidate's shared screen: grab one frame of the call tab, or paste/upload an image.
import { api } from "../common/api.js";
import { $, busy } from "../common/dom.js";
import { showTab } from "./questions.js";
import { refresh } from "./sessions.js";
import { state } from "./state.js";

async function grabFrame() {
  const track = state.display?.getVideoTracks()[0];
  if (!track || track.readyState !== "live") throw new Error("Start recording in 'Online call' mode first (the call tab is the capture source), or paste/upload an image.");
  const v = document.createElement("video");
  v.muted = true; v.srcObject = new MediaStream([track]);
  await v.play(); await new Promise((r) => setTimeout(r, 150));
  const c = document.createElement("canvas"); c.width = v.videoWidth; c.height = v.videoHeight;
  c.getContext("2d").drawImage(v, 0, 0); v.srcObject = null;
  return new Promise((r) => c.toBlob(r, "image/png"));
}

async function reviewImage(blob) {
  const fd = new FormData(); fd.append("image", blob, "screen.png");
  await api(`/api/sessions/${state.sid}/snapshot`, { method: "POST", body: fd });
  await refresh();
  showTab("c");
}

export function wireScreen() {
  $("#snapBtn").onclick = (e) => busy(e.target, async () => reviewImage(await grabFrame()));
  $("#snapUpload").onchange = async (e) => { const f = e.target.files[0]; if (f) await busy($("#snapBtn"), () => reviewImage(f)); e.target.value = ""; };
  document.addEventListener("paste", (e) => {
    const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
    if (item && state.sid) busy($("#snapBtn"), () => reviewImage(item.getAsFile()));
  });
}
