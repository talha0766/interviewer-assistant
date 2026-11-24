// Interview Assistant workspace page (templates/index.html). Wires each part, then opens the interview list.
//   state.js      shared page state            render.js    panels drawn from state.data
//   sessions.js   interviews + documents       questions.js questions, follow-ups, AI buttons, speaker fixes
//   recording.js  live recording + uploads     screen.js    screen-capture code review
//   windows.js    overlay + mock interview tab
//   hiring.js     your decision, rating, tags; ⚖ Compare; role templates in + New interview
//   finish.js     ✓ Finish & build report
import { toast } from "../common/dom.js";
import { loadSessions, openSession, refresh, refreshList, wireSessions } from "./sessions.js";
import { state } from "./state.js";
import { wireQuestions } from "./questions.js";
import { wireRecording } from "./recording.js";
import { wireScreen } from "./screen.js";
import { wireWindows } from "./windows.js";
import { wireHiring } from "./hiring.js";
import { wireFinish } from "./finish.js";

// tabs: a .tabs row of button[data-tab] switches the [data-pane] siblings in the same column
document.querySelectorAll(".tabs").forEach((tabs) => {
  tabs.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]"); if (!b) return;
    tabs.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    tabs.parentElement.querySelectorAll("[data-pane]").forEach((p) => p.classList.toggle("hidden", p.dataset.pane !== b.dataset.tab));
  });
});

wireSessions(); wireQuestions(); wireRecording(); wireScreen(); wireWindows(); wireHiring(); wireFinish();

// evidence links (📍): scroll the transcript to the lines a grade / score / summary point is based on and flash them
document.addEventListener("click", (e) => {
  const b = e.target.closest("button.ev"); if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const lines = b.dataset.ids.split(",").map((id) => document.getElementById("seg-" + id)).filter(Boolean);
  if (!lines.length) return toast("Those transcript lines aren't there any more");
  document.querySelectorAll(".seg.hit").forEach((x) => x.classList.remove("hit"));
  lines.forEach((x) => x.classList.add("hit"));
  lines[0].scrollIntoView({ behavior: "smooth", block: "center" });
  setTimeout(() => lines.forEach((x) => x.classList.remove("hit")), 4000);
});

// Coming back from the mock interview: its "← Workspace" button sends "mock-done" before closing its tab, and any
// time this tab becomes visible again it reloads the open interview (answers, grades, scorecard written meanwhile).
window.addEventListener("message", (e) => {
  if (e.origin !== location.origin || e.data?.type !== "mock-done") return;
  if (state.sid === e.data.sid || state.recorders.length) refresh();
  else { document.getElementById("sessionSelect").value = e.data.sid; openSession(e.data.sid); }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  refreshList();                                   // new candidates from links, status changes
  if (state.sid) refresh().catch(() => {});
});

// /?sid=N (from the mock page's Workspace link) reopens that interview
const sidParam = new URLSearchParams(location.search).get("sid");
if (sidParam) history.replaceState(null, "", "/");
loadSessions(sidParam || undefined);
