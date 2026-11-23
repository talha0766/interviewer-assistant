// Floating overlay (templates/overlay.html): current question, key points, live grade, follow-ups, transcript tail.
// Refreshes every 3 s. Runs in a Picture-in-Picture iframe, a popup, or the pywebview window (overlay.py).
import { getSession, gradeQuestion, markAsked } from "../common/api.js";
import { $, esc, pageSid, store } from "../common/dom.js";

const SID = pageSid();
let data = null;

// opacity (remembered per browser)
const setAlpha = (a) => { document.documentElement.style.setProperty("--a", a); $("#alpha").value = a; };
const savedAlpha = store.get("overlayAlpha");
if (savedAlpha) setAlpha(savedAlpha);
$("#alpha").oninput = (e) => { setAlpha(e.target.value); store.set("overlayAlpha", e.target.value); };

// close button only inside the desktop (pywebview) window
window.addEventListener("pywebviewready", () => { $("#close").classList.remove("hidden"); $("#close").onclick = () => window.pywebview.api.close(); });

const current = () => data.questions.filter((q) => q.asked_at).sort((a, b) => b.asked_at - a.asked_at)[0];

// Sets innerHTML (and the "muted" look when empty) only when it changed, so open <details> stay open.
function fill(sel, html, empty = "—") {
  const el = $(sel);
  el.className = html ? "" : "muted";
  const out = html || empty;
  if (el._html !== out) { el.innerHTML = out; el._html = out; }
}

function render() {
  $("#name").textContent = `${data.session.candidate_name} · ${data.session.role_title || ""}`;
  const q = current();
  fill("#cur", q ? `<div class="cur">${esc(q.question)}</div>
    ${q.key_points?.length ? `<ul>${q.key_points.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>` : ""}
    ${q.model_answer ? `<details><summary>model answer</summary><div class="model">${esc(q.model_answer)}</div></details>` : ""}` : "",
    "Click “Next” or “Ask now” on a question.");
  const ev = q?.evaluation;
  $("#eval").innerHTML = ev ? `<div class="eval v-${ev.verdict}"><b>${ev.score}/5 · ${esc(ev.verdict.replace("_", " "))}</b> — ${esc(ev.summary)}
    ${ev.missed_points.length ? `<div>✖ ${ev.missed_points.map(esc).join(" · ")}</div>` : ""}
    ${ev.inaccuracies.length ? `<div class="flag">⚠ ${ev.inaccuracies.map(esc).join(" · ")}</div>` : ""}</div>` : "";

  const t = q?.timing;
  $("#timing").innerHTML = t ? `<small class="muted">⏱ started answering after ${t.exact ? "" : "≈"}${t.latency} s · ${Math.floor(t.duration / 60)}:${String(t.duration % 60).padStart(2, "0")} so far</small>` : "";

  // coverage: job requirements not tested yet, musts first
  const cov = (data.coverage?.items || []).filter((c) => c.status !== "tested")
    .sort((a, b) => (a.importance !== "must") - (b.importance !== "must") || (a.status === "mentioned") - (b.status === "mentioned"));
  fill("#todo", cov.slice(0, 5).map((c) => `<span class="req ${c.status}" title="${esc(c.suggested_question)}">${esc(c.requirement)}${c.importance === "must" ? " *" : ""}</span>`).join(" · "),
       data.coverage ? "Everything on the job description has been tested." : "—");

  const fus = data.questions.filter((x) => x.kind === "followup" && !x.asked).slice(-3).reverse();
  fill("#fus", fus.map((f) => `<div class="fu" data-id="${f.id}" title="click to ask">${f.probe ? `<small class="probe">${esc(f.probe.replace(/_/g, " "))}</small> ` : ""}${esc(f.question)}</div>`).join(""));

  const n = data.notes || {};
  const flags = [...(n.red_flags || []).slice(-3).map((x) => `<li class="flag">${esc(x)}</li>`), ...(n.open_threads || []).slice(-2).map((x) => `<li>${esc(x)}</li>`)];
  fill("#flags", flags.length ? `<ul>${flags.join("")}</ul>` : "");

  fill("#tail", data.segments.slice(-5).map((s) => `<div class="seg ${s.speaker}"><b>${esc(s.speaker)}:</b> ${esc(s.text)}</div>`).join(""));
}

async function refresh() {
  try { data = await getSession(SID); render(); } catch {}
}
async function ask(id) { await markAsked(id).catch(() => {}); refresh(); }

$("#next").onclick = () => {
  const q = data?.questions.find((x) => x.kind === "generated" && !x.asked);
  if (q) ask(q.id);
};
$("#fus").onclick = (e) => { const f = e.target.closest(".fu"); if (f) ask(+f.dataset.id); };
$("#grade").onclick = async (e) => {
  const q = data && current(); if (!q) return;
  e.target.disabled = true; e.target.textContent = "Grading…";
  await gradeQuestion(q.id).catch(() => {}); await refresh();
  e.target.disabled = false; e.target.textContent = "Grade answer";
};

refresh(); setInterval(refresh, 3000);
