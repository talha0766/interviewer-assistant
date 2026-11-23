// Feedback cards: one per graded answer, and the final practice scorecard.
import { $, esc, li } from "../common/dom.js";
import { competencyTable, pointList, timingChip, verdictBox } from "../common/render.js";
import { CANDIDATE, S, SID } from "./state.js";

export function showFeedback(q, res, depth) {
  if (CANDIDATE) return;                       // a candidate sees their feedback at the end, on their results page
  const ev = res.evaluation;
  const el = document.createElement("div");
  el.className = `q fb v-${ev.verdict}`;
  el.innerHTML = `
    <div class="qhead"><span class="chip">Q${S.n}${depth ? " · follow-up" : ""}</span>${res.attempt > 1 ? `<span class="chip light">attempt ${res.attempt}</span>` : ""}${timingChip(res.timing && { ...res.timing, duration: Math.round(res.timing.duration) })}
      <span class="score">${ev.score}/5 · ${esc(ev.verdict.replace("_", " "))}</span></div>
    <div class="qtext">${esc(q.question)}</div>
    <p>${esc(ev.summary)}</p>
    ${ev.coaching?.length ? `<h4>How to improve</h4><ul>${li(ev.coaching)}</ul>` : ""}
    ${ev.covered_points.length ? `<div class="pos">✔ ${ev.covered_points.map(esc).join(" · ")}</div>` : ""}
    ${ev.missed_points.length ? `<div class="neg">✖ missed: ${ev.missed_points.map(esc).join(" · ")}</div>` : ""}
    ${ev.inaccuracies.length ? `<div>⚠ ${ev.inaccuracies.map(esc).join(" · ")}</div>` : ""}
    ${ev.better_answer ? `<details><summary>A stronger answer</summary><pre class="model">${esc(ev.better_answer)}</pre></details>` : ""}
    ${q.model_answer ? `<details><summary>Reference answer</summary><pre class="model">${esc(q.model_answer)}</pre></details>` : ""}
    ${res.typed ? `<details><summary>What you typed</summary><pre>${esc(res.typed)}</pre></details>` : ""}
    ${deliveryBlock(res.delivery)}
    ${res.answer ? `<details><summary>What you said</summary><p>${esc(res.answer)}</p></details>` : ""}`;
  $("#feedback").prepend(el);
}

// Delivery: pace, filler words, pauses (spoken answers only), with short tips.
const PACE = [110, 170];
function deliveryBlock(d, title = "Delivery") {
  if (!d) return "";
  const pace = d.wpm ? `<span class="chip ${d.wpm < PACE[0] || d.wpm > PACE[1] ? "warn" : "ok"}" title="comfortable: ${PACE[0]}-${PACE[1]} words a minute">🗣 ${d.wpm} words/min</span>` : "";
  const fill = `<span class="chip ${d.fillers_per_min > 4 ? "warn" : d.fillers_per_min > 2 ? "meh" : "ok"}" title="${d.fillers_per_min} a minute">` +
    (d.filler_count ? `${d.filler_count} filler${d.filler_count > 1 ? "s" : ""}: ${Object.entries(d.fillers).map(([k, v]) => `“${esc(k)}”×${v}`).join(" ")}` : "no filler words") + "</span>";
  const pauses = `<span class="chip ${d.long_pauses >= 2 ? "warn" : "ok"}">${d.long_pauses ? `${d.long_pauses} long pause${d.long_pauses > 1 ? "s" : ""}` + (d.longest_pause ? ` (longest ${d.longest_pause} s)` : "") : "no long pauses"}</span>`;
  return `<div class="delivery r-${d.rating || "ok"}"><h4>${title}</h4>${pace} ${fill} ${pauses}
    ${d.tips?.length ? `<ul>${li(d.tips)}</ul>` : `<div class="pos">Clear, steady delivery.</div>`}</div>`;
}

// Job requirements this session didn't get to (or you only mentioned): what to practise next time.
function uncovered() {
  const open = (S.data?.coverage?.items || []).filter((i) => i.status !== "tested");
  return open.length ? `<h4>Not covered yet</h4><ul>${open.map((i) => `<li>${esc(i.requirement)}${i.importance === "must" ? " (must)" : ""}` +
    `${i.status === "mentioned" ? " · only mentioned" : ""}</li>`).join("")}</ul>` : "";
}

export function renderFinal(c) {
  const el = document.createElement("div");
  el.className = "q final";
  el.innerHTML = `<h4>Your scorecard</h4>
    ${verdictBox(c, (x) => `A real panel would likely say <b>${esc(x.recommendation)}</b>`)}
    <p>${esc(c.summary)}</p>
    ${competencyTable(c)}
    <h4>Coaching</h4><p>${esc(c.feedback_for_candidate)}</p>
    ${c.progress ? `<h4>Since your last practice</h4><p>${esc(c.progress)}</p>` : ""}
    ${c.feedback_for_hiring_team ? `<details class="hiring"><summary>For the hiring team</summary><p>${esc(c.feedback_for_hiring_team)}</p></details>` : ""}
    <h4>Strengths</h4>${pointList(c.strengths, "pos")}
    <h4>To work on</h4>${pointList(c.weaknesses, "neg")}
    ${deliveryBlock(S.data?.delivery && { ...S.data.delivery, longest_pause: 0 }, "Your delivery overall")}
    ${uncovered()}
    <h4>Practise next</h4><ul>${li(c.suggested_next_steps)}</ul>
    <div class="row"><a class="ghost btn" href="/api/sessions/${SID}/report.md">Download report</a></div>`;
  $("#feedback").prepend(el);
}
