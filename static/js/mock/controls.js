// The interviewer's controls window for a mock interview run in a meeting. Talks to the mock tab over a
// BroadcastChannel (see remote.js): shows what is happening there and sends Done / Skip / End, the view, and the
// candidate's code.
import { $, pageSid } from "../common/dom.js";
import { startIntegrityPanel } from "./controls_integrity.js";

const SID = pageSid();
const chan = new BroadcastChannel(`mock-${SID}`);
// ?remote=1: the interview runs in the meeting bot (another browser), so state and commands go through the server
const REMOTE = new URLSearchParams(location.search).has("remote");
function send(type, extra = {}) {
  // remote: only the bot. The interviewer's own mock tab is usually open in this browser too and must not react.
  if (!REMOTE) chan.postMessage({ type, ...extra });
  else fetch(`/api/mock/${SID}/remote/cmd`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type, ...extra }),
  }).then(async (r) => { if (!r.ok) $("#codeNote").textContent = "⚠ " + ((await r.json()).error || r.statusText); })
    .catch(() => {});
}
let alive = 0, editing = false;

function render(s) {
  alive = Date.now();
  $("#link").textContent = s.running ? "● interview running" : s.waiting ? (s.bot ? "bot waiting in the meeting" : "ready: press Start") : "connected";
  $("#link").className = "pill " + (s.running ? "live" : "");
  $("#question").textContent = s.question + (s.coding ? " · coding problem" : "");
  $("#status").textContent = s.status || (s.running ? "" : "Not started. Press Start interview on the mock tab.");
  $("#caption").textContent = s.caption;
  $("#timer").textContent = s.listening && s.timer ? `answering ${s.timer}` : "";
  for (const id of ["done", "repeat", "skip"]) $("#" + id).disabled = !s.listening;
  $("#done").textContent = s.coding ? "✓ Done (code submitted)" : "✓ Done answering";
  $("#next").classList.toggle("hidden", !s.choosing);
  $("#retry").classList.toggle("hidden", !s.choosing);
  $("#end").disabled = !s.running;
  $("#startNow").classList.toggle("hidden", !s.waiting);
  $("#view").checked = s.view;
  $("#readScreen").disabled = !s.screen;
  if (!editing && $("#code").value !== s.typed) $("#code").value = s.typed;
  $("#codeBox").classList.toggle("emph", s.coding);
}

chan.onmessage = ({ data: m }) => {
  if (REMOTE) return;                  // the local mock tab isn't the one running the interview
  if (m.type === "state") render(m.state);
  else if (m.type === "closed") { $("#link").textContent = "mock tab closed"; $("#link").className = "pill"; }
  else if (m.type === "reading") $("#codeNote").textContent = "reading the screen…";
  else if (m.type === "read") $("#codeNote").textContent = m.error ? `⚠ ${m.error}` : "✓ read from the meeting. Check it, then Done.";
};

$("#done").onclick = () => send("done");
$("#startNow").onclick = () => send("start");
$("#repeat").onclick = () => send("repeat");
$("#skip").onclick = () => send("skip");
$("#next").onclick = () => send("next");
$("#retry").onclick = () => send("retry");
$("#end").onclick = () => { if (confirm("End the interview now? The scorecard is written from the answers so far.")) send("end"); };
$("#view").onchange = (e) => send("view", { on: e.target.checked });
$("#readScreen").onclick = () => send("readScreen");

// typing or pasting code here mirrors it into the mock tab's answer box (sent with the answer on Done)
let t = null;
$("#code").addEventListener("focus", () => { editing = true; });
$("#code").addEventListener("blur", () => { editing = false; });
$("#code").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => send("typed", { text: $("#code").value }), 250); });

// a pasted screenshot (of the chat, or the candidate's screen) is read into code by the mock tab
document.addEventListener("paste", (e) => {
  const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
  if (!item || REMOTE) return;
  e.preventDefault();
  send("readScreen", { image: item.getAsFile() });
});

setInterval(() => {
  if (alive && Date.now() - alive > 6000) { $("#link").textContent = "mock tab not responding"; $("#link").className = "pill"; }
}, 1000);
send("hello");
if (REMOTE) {   // the bot's page reports to the server about once a second
  $("#status").textContent = "Waiting for the bot to join and open the interview…";
  // the bot sees the meeting through Attendee, not a shared tab, and always shows only the interviewer
  $("#readRow").classList.add("hidden");
  $("#viewRow").classList.add("hidden");
  setInterval(async () => {
    try {
      const r = await (await fetch(`/api/mock/${SID}/remote/state`)).json();
      if (r.state && r.age !== null && r.age < 5) render(r.state);
    } catch {}
  }, 1000);
}

startIntegrityPanel(SID);   // integrity checks: meeting video + the candidate's camera link
