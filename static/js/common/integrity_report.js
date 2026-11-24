// The interview's integrity checks, for the workspace's Integrity tab: the same as the report's section
// (server/services/integrity.py summary()): counts, glances to the same spot, a timeline, snapshots.
// Flags for the interviewer to review, not verdicts.
import { esc, mmss } from "./dom.js";

const SRC = { meeting: "meeting video", camera: "camera", audio: "voice", browser: "browser", answer: "answer" };

const EMPTY = '<p class="empty">Integrity checks from the mock interview show here: the meeting video, the candidate\'s ' +
  "camera link and their voice (another voice, typing, read-out or AI-sounding answers). Nothing flagged yet.</p>";

// Fills el with the checks of interview sid (the latest round).
export async function renderIntegrity(el, sid) {
  if (!el) return;
  if (!sid) { el.innerHTML = EMPTY; return; }
  let d;
  try { const r = await fetch(`/api/integrity/${sid}/summary`); if (!r.ok) throw new Error(r.statusText); d = await r.json(); }
  catch { el.innerHTML = '<p class="empty">Couldn\'t load the integrity checks.</p>'; return; }
  // asked about their own answer (the check question): could they explain it?
  const CK = { explained: "ok", partly: "warn", not_explained: "bad" };
  const checkCell = (c) => c ? `<span class="ck ck-${CK[c.verdict] || ""}" title="${esc(c.question + (c.note ? "\n\n" + c.note : ""))}">${esc(c.label)} (${c.score}/5)</span>` : "";
  if (!d.timeline.length && !d.counts.length && !d.snapshots.length && !(d.answers || []).length) { el.innerHTML = EMPTY; return; }
  const V = { likely: '<b class="off">likely</b>', possible: "<b>possible</b>", unlikely: '<span class="hint">unlikely</span>' };
  const pc = (x) => (x === null || x === undefined ? "" : x + "%");
  const answers = (d.answers || []).length ? `<h4>AI-written or read-out answers</h4><p><b>${esc(d.answers_line)}</b></p>
    <table class="ig-table ig-answers"><tr><th>Answer to</th><th>AI-like</th><th>Read out</th><th></th><th>Asked about it</th></tr>
      ${d.answers.map((a) => `<tr class="main"><td>${a.is_check ? "<span class=\"hint\">(check)</span> " : ""}${esc(a.question)}…${a.typed ? " <span class=\"hint\">(typed)</span>" : ""}</td>
        <td>${pc(a.ai_like)}</td><td>${pc(a.reading)}</td><td>${V[a.verdict] || ""}</td><td>${checkCell(a.check)}</td></tr>
        ${a.why ? `<tr class="why"><td colspan="5">${esc(a.why)}</td></tr>` : ""}`).join("")}</table>
    <p class="hint">From Gemini listening to each answer (how scripted or AI-phrased it sounds, compared with an
      AI-written answer to the same question) and what the browser saw while it was given (copying the question,
      leaving the page, pasting). Likely = 60% or more, or the question copied and an answer pasted back.</p>` : "";
  el.innerHTML = `<div class="integrity-report"><p><b>Sources:</b> ${d.sources.map((s) => SRC[s] || s).join(", ")}</p>
    <p class="hint">Flags for you to review, not verdicts: people look away while thinking, lighting or glasses confuse the
      face tracking, and well-prepared people can sound polished.</p>
    <ul>
      ${d.spots.map((x) => `<li><b>${x.n}× glances to the same spot</b> (${esc(x.text)}) · ${SRC[x.src] || x.src}
        · at ${x.times.map(mmss).join(", ")}</li>`).join("")}
      ${d.counts.map((c) => `<li>${esc(c.label)}: ${c.n}</li>`).join("")}
      ${d.sides.map((x) => `<li>Repeated glances or look-aways to the ${esc(x.dir)}: ${x.n}</li>`).join("")}
      ${d.both ? `<li>Seen by both the meeting video and the camera link: ${d.both}</li>` : ""}
    </ul>
    ${answers}
    ${d.snapshots.length ? `<div class="ig-snaps">${d.snapshots.map((x) => `<a href="/api/integrity/snapshot/${encodeURIComponent(x.name)}" target="_blank"
        title="${mmss(x.t)} · ${x.kind === "phone" ? "phone" : "more than one person"}${x.checked === false ? ` · Gemini: not so (${esc(x.what || "")})` : x.checked ? " · Gemini: yes" : ""}"><img src="/api/integrity/snapshot/${encodeURIComponent(x.name)}" alt="snapshot"${x.checked === false ? ' class="rejected"' : ""}></a>`).join("")}</div>` : ""}
    ${d.timeline.length ? `<table class="ig-table"><tr><th>Time</th><th>Flag</th><th>Source</th><th>Length</th><th></th></tr>
      ${d.timeline.map((e) => `<tr><td>${mmss(e.t)}</td><td>${esc(e.label)}</td><td>${SRC[e.src] || e.src}</td>
        <td>${e.dur ? e.dur + " s" : ""}</td><td>${e.confirmed ? "<b>✓ both</b>" : esc(e.detail)}</td></tr>`).join("")}</table>` : ""}
    </div>`;
}
