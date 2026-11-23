// Mock interview page (templates/mock.html): an AI interviewer asks the questions out loud, you answer,
// Gemini grades each answer with coaching, then the interviewer follows up or moves on.
//   state.js        shared state + constants      settings.js   Settings panel (saved in this browser)
//   interviewer.js  2D / 3D avatar + its settings  avatar2d.js   the SVG cartoon
//   voice.js        speech (Kokoro / Gemini)       listen.js     mic, answer box, Next / Try again
//   flow.js         the interview itself           feedback.js   feedback cards + scorecard
//   ui.js           status, captions, question list, coding panel
import { $, store, toast } from "../common/dom.js";
import { addCoding, endInterview, practiseOne, reset, start, warmUp } from "./flow.js";
import { applyOutput, listOutputs, toggleCameraView } from "./devices.js";
import { av, changeInterviewer, wireInterviewerSettings } from "./interviewer.js";
import { dropInput } from "./listen.js";
import { openControls, wireRemote } from "./remote.js";
import { wireBot } from "./bot.js";
import { loadBotSettings, runBot } from "./botmode.js";
import { cfg, restoreSettings, saveSettings, showMeeting } from "./settings.js";
import { BOT, CANDIDATE, S, SID } from "./state.js";
import { wireCandidateChecks } from "./candidate_checks.js";
import { load, setStatus, showProblem } from "./ui.js";
import { Kokoro, warmBrowserVoice } from "./voice.js";

restoreSettings();
if (BOT) await loadBotSettings();      // inside the meeting bot: the settings of the page that sent it
if (CANDIDATE) {                       // a candidate's interview: the interview link's settings, nothing of their own
  const set = JSON.parse(document.getElementById("candSettings").textContent);
  for (const [id, v] of Object.entries(set)) {
    const el = document.getElementById(id);
    if (el) el[el.type === "checkbox" ? "checked" : "value"] = v;
  }
  const who = String(set.sInterviewer || "").replace("3d:", "");   // the pose the admin set for this interviewer
  if (set.facing && who) store.set("mockFacing", { ...(store.get("mockFacing", {}) || {}), [who]: set.facing });
}
showMeeting();
changeInterviewer();
warmBrowserVoice();

// for the browser console and the test scripts
window.mock = { S, showProblem, get av() { return av; } };

const fail = (e) => { toast("⚠ " + e.message, 9000); reset(); };

wireInterviewerSettings({ onChangeInterviewer: () => S.ttsCache.clear() });
$("#sVoice").onchange = () => { if (cfg().voice.startsWith("kokoro:")) Kokoro.start(); };
$("#sCaptions").onchange = () => { if (!$("#sCaptions").checked) $("#caption").textContent = ""; };

// running inside a meeting: what to listen to, where the voice goes, camera view
$("#sListen").onchange = () => {
  if (S.running) { toast("Change this between interviews."); return; }
  dropInput(); showMeeting(); saveSettings();
};
listOutputs().catch(() => {});
navigator.mediaDevices?.addEventListener?.("devicechange", () => listOutputs().catch(() => {}));
$("#outputsBtn").onclick = () => listOutputs(true).catch(() => {});
$("#sOutput").onchange = () => { saveSettings(); applyOutput(); };
$("#camBtn").onclick = () => toggleCameraView();
$("#camExit").onclick = () => toggleCameraView(false);
$("#controlsBtn").onclick = () => openControls(false, !!document.querySelector("#botLeave:not([disabled])"));
wireRemote();
wireBot();
if (BOT) runBot(start);                // waits until someone in the meeting speaks, then starts
if (CANDIDATE) { wireCandidateChecks(); warmUp(); }  // camera + browser checks; the first voices made ahead

$("#startBtn").onclick = () => start().catch(fail);
$("#endBtn").onclick = endInterview;
$("#codingBtn").onclick = (e) => addCoding(e.target);
$("#qrows").onclick = (e) => {
  const b = e.target.closest("button[data-id]");
  if (b) practiseOne(+b.dataset.id, +b.dataset.n).catch(fail);
};
$("#doneBtn").onclick = () => S.finish?.("done");
$("#skipBtn").onclick = () => S.finish?.("skip");
$("#repeatBtn").onclick = () => S.finish?.("repeat");
$("#nextBtn").onclick = () => S.choose?.("next");
$("#retryBtn").onclick = () => S.choose?.("retry");

// answer box: Ctrl/⌘+Enter submits, Tab indents instead of leaving the box
$("#typed").addEventListener("keydown", (e) => {
  const t = e.target;
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); S.finish?.("done"); }
  else if (e.key === "Tab" && !e.shiftKey) {
    e.preventDefault();
    t.setRangeText("    ", t.selectionStart, t.selectionEnd, "end");
  }
});
// Space = Done answering, Enter = Next question (outside text fields)
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && document.body.classList.contains("camview")) { toggleCameraView(false); return; }
  if (/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
  if (e.code === "Space" && S.finish) { e.preventDefault(); S.finish("done"); }
  else if (e.code === "Enter" && S.choose) { e.preventDefault(); S.choose("next"); }
});

// opened from the workspace tab: close this one so Chrome goes back to it (its Float overlay stays open)
$("#backLink").onclick = (e) => {
  if (window.opener && !window.opener.closed) {
    e.preventDefault(); endInterview();
    try { window.opener.postMessage({ type: "mock-done", sid: SID }, location.origin); window.opener.focus(); } catch {}
    window.close();
  }
};
window.addEventListener("beforeunload", dropInput);

load().catch((e) => setStatus("⚠ " + e.message));
