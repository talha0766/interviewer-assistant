// HTML pieces shared by the workspace, the overlay and the mock page.
import { dots, esc, li } from "./dom.js";

// Evidence link: a 📍 button that jumps to (and highlights) the transcript lines a judgement rests on.
// Only drawn where a transcript is on the page (links = true); the workspace handles the click (main.js).
export const evidence = (ids, links = true) => (links && ids?.length
  ? `<button class="ev" data-ids="${ids.join(",")}" title="show the transcript line${ids.length > 1 ? "s" : ""} this is based on">📍${ids.length > 1 ? ids.length : ""}</button>`
  : "");

// Response timing: {latency, duration, exact} -> "⏱ 3.2 s · 1:35" chip (≈ when estimated from the transcript).
export function timingChip(t) {
  if (!t) return "";
  const len = `${Math.floor(t.duration / 60)}:${String(t.duration % 60).padStart(2, "0")}`;
  const tip = `${t.latency} s before the answer started, ${len} long` + (t.exact ? "" : " (estimated from the transcript)");
  return `<span class="chip light timing" title="${tip}">⏱ ${t.exact ? "" : "≈"}${t.latency} s · ${len}</span>`;
}

// One answer's grade with expandable details (workspace question cards).
export function evalBlock(ev, links = true) {
  if (!ev) return "";
  return `<div class="eval v-${ev.verdict}"><b>${ev.score}/5 · ${esc(ev.verdict.replace("_", " "))}</b> ${evidence(ev.evidence_ids, links)} — ${esc(ev.summary)}
    <details><summary>details</summary>
      ${ev.covered_points.length ? `<div>✔ ${ev.covered_points.map(esc).join(" · ")}</div>` : ""}
      ${ev.missed_points.length ? `<div>✖ missed: ${ev.missed_points.map(esc).join(" · ")}</div>` : ""}
      ${ev.inaccuracies.length ? `<div>⚠ ${ev.inaccuracies.map(esc).join(" · ")}</div>` : ""}
      ${ev.depth_signals.length ? `<div>◆ ${ev.depth_signals.map(esc).join(" · ")}</div>` : ""}
      ${ev.suggested_followup ? `<div>→ <i>${esc(ev.suggested_followup)}</i></div>` : ""}
    </details></div>`;
}

// Big score + recommendation box.
export const verdictBox = (c, label) => `<div class="verdict rec-${c.recommendation.replace(/\s/g, "")}"><div class="score">${c.overall_score}</div>
  <div>${label(c)}<br><small>confidence: ${esc(c.confidence)}</small></div></div>`;

// Competency dots table, with communication as the last row.
export const competencyTable = (c, links = false) => `<table>${c.competencies.map((x) =>
  `<tr title="${esc(x.evidence)}"><td>${esc(x.name)} ${evidence(x.evidence_ids, links)}</td><td class="dots">${dots(x.score)}</td></tr>`).join("")}
  ${c.communication_score && !c.competencies.some((x) => /^communication$/i.test(x.name || ""))   // (unless a rubric has it)
    ? `<tr><td>Communication</td><td class="dots">${dots(c.communication_score)}</td></tr>` : ""}</table>`;

export const pointList = (points, cls, links = false) => `<ul>${points.map((p) =>
  `<li class="${cls}"><b>${esc(p.point)}</b> ${evidence(p.evidence_ids, links)} — ${esc(p.evidence)}</li>`).join("")}</ul>`;
export { li };
