// Live recording (15 s chunks -> /audio) and uploading a whole recording (-> /recording, polled until done).
import { api } from "../common/api.js";
import { $, mmss, toast } from "../common/dom.js";
import { ChunkRecorder } from "../common/recorder.js";
import { genFollowups } from "./questions.js";
import { refresh } from "./sessions.js";
import { state } from "./state.js";

const CHUNK_SEC = 15;
const SILENCE_RMS = 0.012;
const elapsed = () => (Date.now() - state.t0) / 1000;
const transcriptEnd = () => Math.max(0, ...state.data.segments.map((s) => s.t_start + 5));  // continue after it

async function upload(blob, source, offset) {
  state.pending++; recStatus();
  const fd = new FormData();
  fd.append("audio", blob, "chunk.webm"); fd.append("source", source); fd.append("offset", offset);
  try {
    const r = await api(`/api/sessions/${state.sid}/audio`, { method: "POST", body: fd });
    await refresh();
    const candidateSpoke = r.segments.some((s) => s.speaker === "Candidate");
    if (candidateSpoke && $("#autoF").checked && state.currentQ && Date.now() - state.lastFollowup > 30000) genFollowups().catch(() => {});
  } catch (e) { toast("⚠ transcription: " + e.message, 8000); }
  finally { state.pending--; recStatus(); }
}

function recStatus() {
  const on = state.recorders.length > 0;
  $("#recStatus").textContent = `${on ? "● REC " + mmss(elapsed()) : ""}${state.pending ? `  · transcribing ${state.pending}…` : ""}`;
}

const recorder = (stream, source) => new ChunkRecorder(stream, source, { chunkSec: CHUNK_SEC, silence: SILENCE_RMS, clock: elapsed, onChunk: upload });

async function startRecording() {
  if (!$("#consent").checked) { toast("Confirm the candidate has consented to recording first."); return; }
  const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  state.streams = [mic];
  state.t0 = Date.now() - transcriptEnd() * 1000;
  if ($("#mode").value === "online") {
    toast("Pick the Meet/Zoom/Teams tab and tick “Share tab audio”.", 6000);
    const disp = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
    const tracks = disp.getAudioTracks();
    if (!tracks.length) { disp.getTracks().forEach((t) => t.stop()); mic.getTracks().forEach((t) => t.stop()); toast("No tab audio shared — choose a browser tab and enable 'Share tab audio'.", 8000); return; }
    state.streams.push(disp);
    state.display = disp; // its video track is used for "Capture screen"
    state.recorders = [recorder(mic, "mic"), recorder(new MediaStream(tracks), "tab")];
    tracks[0].onended = stopRecording;
  } else {
    state.recorders = [recorder(mic, "room")];
  }
  state.recorders.forEach((r) => r.start());
  api(`/api/sessions/${state.sid}/clock`, { json: { t0: state.t0 / 1000, recording: true } }).catch(() => {});
  state.timer = setInterval(recStatus, 1000);
  state.poll = setInterval(refresh, 5000); // picks up auto-notes/skills written in the background
  $("#recBtn").textContent = "■ Stop"; $("#recBtn").classList.add("on");
}

function stopRecording() {
  state.recorders.forEach((r) => r.stop());
  state.streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
  state.recorders = []; state.streams = []; state.display = null;
  api(`/api/sessions/${state.sid}/clock`, { json: { recording: false } }).catch(() => {});
  clearInterval(state.timer); clearInterval(state.poll);
  $("#recBtn").textContent = "● Start recording"; $("#recBtn").classList.remove("on"); recStatus();
  setTimeout(refresh, 4000);
}

// Polls while an uploaded recording is transcribed part by part; the transcript fills in as it goes.
export function watchUpload() {
  clearInterval(state.uploadPoll);
  state.uploadPoll = setInterval(async () => {
    await refresh();
    const j = state.data.upload_job;
    if (!j || j.status !== "running") {
      clearInterval(state.uploadPoll); state.uploadPoll = null; recStatus();
      if (j?.status === "done") toast(`Transcribed ${j.file}`);
      if (j?.status === "error") toast("⚠ " + j.error, 10000);
      return;
    }
    $("#recStatus").textContent = j.total ? `Transcribing ${j.file}: part ${j.done + 1} of ${j.total} (10 min each)…`
                                          : `Preparing ${j.file}…`;
  }, 4000);
}

export function wireRecording() {
  $("#recBtn").onclick = () => (state.recorders.length ? stopRecording() : startRecording().catch((e) => toast("⚠ " + e.message, 8000)));
  $("#uploadRec").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    if (!$("#consent").checked) { toast("Confirm the candidate consented to being recorded first."); e.target.value = ""; return; }
    const fd = new FormData();
    fd.append("audio", f, f.name); fd.append("offset", transcriptEnd());
    $("#recStatus").textContent = `Uploading ${(f.size / 1e6).toFixed(0)} MB…`;
    try {
      await api(`/api/sessions/${state.sid}/recording`, { method: "POST", body: fd });
      watchUpload();
    } catch (err) { toast("⚠ " + err.message, 8000); recStatus(); }
    e.target.value = "";
  };
}
