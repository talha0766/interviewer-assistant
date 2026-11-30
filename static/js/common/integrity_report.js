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
  // Answers and flags as compact lists, not tables: the workspace's right-hand panel is narrow (~340 px).
  const V = { likely: '<span class="igv igv-bad">likely</span>', possible: '<span class="igv igv-warn">possible</span>',
              unlikely: '<span class="igv">unlikely</span>' };
  const pc = (x, name) => (x === null || x === undefined ? "" : `<span class="igp">${name} <b>${x}%</b></span>`);
  const answers = (d.answers || []).length ? `<h4>AI-written or read-out answers</h4><p><b>${esc((d.answers_line || "").replace(/^AI-written or read-out answers: /, ""))}</b></p>
    <div class="ig-list">
      ${d.answers.map((a) => `<div class="ig-item">
        <div class="ig-q">${a.is_check ? '<span class="hint">(check)</span> ' : ""}${esc(a.question)}…${a.typed ? ' <span class="hint">(typed)</span>' : ""}</div>
        <div class="ig-meta">${V[a.verdict] || ""}${pc(a.ai_like, "AI-like")}${pc(a.reading, "read out")}${a.check ? `<span class="igp">asked about it: ${checkCell(a.check)}</span>` : ""}</div>
        ${a.why ? `<div class="ig-why" title="click to show all">${esc(a.why)}</div>` : ""}
      </div>`).join("")}
    </div>
    <p class="hint">From Gemini listening to each answer (how scripted or AI-phrased it sounds, compared with an
      AI-written answer to the same question) and what the browser saw while it was given (copying the question,
      leaving the page, pasting). Likely = 60% or more, or the question copied and an answer pasted back.</p>` : "";
  el.onclick = (ev) => { const w = ev.target.closest(".ig-why"); if (w) w.classList.toggle("open"); };   // long reasons: click for all
  el.innerHTML = `<div class="integrity-report"><p><b>Sources:</b> ${d.sources.map((s) => SRC[s] || s).join(", ")}</p>
    <p class="hint">Flags for you to review, not verdicts: people look away while thinking, lighting or glasses confuse the
      face tracking, and well-prepared people can sound polished.</p>
    <ul>
      ${d.spots.map((x) => `<li><b>${x.n}× glances to the same spot</b> (${esc(x.text)}) · ${SRC[x.src] || x.src}
        · at ${x.times.map(mmss).join(", ")}</li>`).join("")}
      ${d.counts.map((c) => `<li>${esc(c.label)}: ${c.n}</li>`).join("")}
      ${d.sides.map((x) => `<li>Repeated glances or look-aways ${["left", "right"].includes(x.dir) ? "to the " : ""}${esc(x.dir)}: ${x.n}</li>`).join("")}
      ${d.both ? `<li>Seen by both the meeting video and the camera link: ${d.both}</li>` : ""}
    </ul>
    ${answers}
    ${d.snapshots.length ? `<div class="ig-snaps">${d.snapshots.map((x) => `<a href="/api/integrity/snapshot/${encodeURIComponent(x.name)}" target="_blank"
        title="${mmss(x.t)} · ${x.kind === "phone" ? "phone" : "more than one person"}${x.checked === false ? ` · Gemini: not so (${esc(x.what || "")})` : x.checked ? " · Gemini: yes" : ""}"><img src="/api/integrity/snapshot/${encodeURIComponent(x.name)}" alt="snapshot"${x.checked === false ? ' class="rejected"' : ""}></a>`).join("")}</div>` : ""}
    ${d.timeline.length ? `<h4>Timeline</h4><div class="ig-list ig-tl">
      ${d.timeline.map((e) => `<div class="ig-item">
        <div class="ig-row"><span class="ig-t">${mmss(e.t)}</span><b>${esc(e.label)}</b>
          <span class="hint">${SRC[e.src] || e.src}${e.dur ? ` · ${e.dur} s` : ""}</span>${e.confirmed ? ' <b class="igv igv-bad">✓ both</b>' : ""}</div>
        ${e.detail && !e.confirmed ? `<div class="ig-why ig-sub">${esc(e.detail)}</div>` : ""}
      </div>`).join("")}
    </div>` : ""}
    </div>`;
}
