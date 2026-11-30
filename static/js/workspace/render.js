// Draws each workspace panel from state.data. Pure output: the click handlers live in the other modules.
import { $, esc, li, mmss } from "../common/dom.js";
import { competencyTable, evalBlock, evidence, pointList, timingChip, verdictBox } from "../common/render.js";
import { state } from "./state.js";
import { renderIntegrity } from "../common/integrity_report.js";
import { problemHTML } from "../common/problem.js";

export const PROBE_LABEL = { what_if: "what if…", break_and_fix: "break & fix", trade_off: "trade-off", go_deeper: "go deeper",
                             specifics: "specifics", consistency: "consistency" };
const DOC_LABEL = { jd: "Job description", company: "Company", resume: "Resume", other: "Candidate material" };

export function renderAll() {
  // each panel on its own: one that fails (unexpected data) mustn't leave the others blank or out of date
  for (const f of [renderDocs, renderHistory, renderQuestions, renderTranscript, renderNotes, renderCoverage, renderClaims, renderSkills,
                   renderCoding, () => renderIntegrity($("#integrity"), state.sid), renderScorecard, renderSummary]) {
    try { f(); } catch (e) { console.error(`[workspace] ${f.name || "integrity"} failed:`, e); }
  }
}

// Text typed or pasted when the interview was created: shown and editable here.
export const TYPED = { job_description: "Job description", company_info: "About the company", resume_text: "Resume",
                       role: "Role & company" };

export function renderDocs() {
  const docs = state.data.documents || [], t = state.data.typed || {};
  const typed = ["job_description", "company_info", "resume_text"].filter((k) => k !== "resume_text" || t[k]);
  const n = docs.length + typed.filter((k) => t[k]).length;
  $("#docsSummary").textContent = `📎 Documents (${n})`;
  const preview = (x) => esc(x.replace(/\s+/g, " ").slice(0, 70)) + (x.length > 70 ? "…" : "");
  $("#typedList").innerHTML =
    `<div class="doc typed"><span class="chip">${TYPED.role}</span><span class="fname">${esc(t.role_title || "(no role title)")}${t.company ? " @ " + esc(t.company) : ""}</span>
      <button class="tiny ghost edit" data-field="role">Edit</button></div>` +
    typed.map((k) => `<div class="doc typed"><span class="chip">${TYPED[k]}</span>
      <span class="fname" title="typed or pasted text">${t[k] ? preview(t[k]) : '<i class="muted">none typed</i>'}</span>
      ${t[k] ? `<small>${Math.max(1, Math.round(t[k].length / 1000))}k chars</small>` : ""}
      <button class="tiny ghost edit" data-field="${k}">${t[k] ? "View / edit" : "Add text"}</button></div>`).join("");
  $("#docList").innerHTML = docs.map((d) => `<div class="doc"><span class="chip">${DOC_LABEL[d.kind] || d.kind}</span>
    <span class="fname">${esc(d.filename)}</span><small>${Math.round(d.chars / 1000)}k chars</small>
    <button class="tiny ghost del" data-id="${d.id}" title="remove">✕</button></div>`).join("")
    || '<p class="empty">No uploaded files (pasted text is still used).</p>';
}

// mock answers: pace + filler words of the latest spoken attempt
function deliveryChip(q) {
  const d = (q.attempts || []).at(-1)?.delivery;
  if (!d) return "";
  return `<span class="chip light" title="${esc((d.tips || []).join(" ") || "Clear, steady delivery")}">🗣 ${d.wpm ?? "?"} wpm · ${d.filler_count} filler${d.filler_count === 1 ? "" : "s"}</span>`;
}

// mock / link answers: play back each attempt's recording (kept for the days set on the Links page)
function clips(q) {
  const a = (q.attempts || []).map((x, i) => ({ ...x, n: i + 1 })).filter((x) => x.audio || x.audio_url);
  if (!a.length) return "";
  const one = (x) => x.audio_url
    ? `<span class="clip">${a.length > 1 ? `<small>Answer ${x.n}</small>` : ""}<audio controls preload="none" src="${x.audio_url}"></audio></span>`
    : `<small class="muted">Answer ${x.n}: recording deleted (past the keep time)</small>`;
  return `<div class="clips">🎧 ${a.map(one).join("")}</div>`;
}

// The unscored warm-up question of a mock / link interview: did the microphone pick them up?
function warmupLine() {
  const w = state.data.warmup;
  if (!w) return "";
  const how = w.spoke ? "they spoke and the microphone picked them up" : w.typed ? "they typed a reply (no speech heard)"
            : w.skipped ? "they skipped it" : "nothing heard: their microphone may not have worked";
  return `<p class="hint warmline">Warm-up question (not scored): ${how}${w.tries > 1 ? `, after ${w.tries} tries` : ""}.</p>`;
}

// Earlier interviews: ticked = taken into account (same name + earlier = ticked automatically).
export function renderHistory() {
  const h = state.data.history || [];
  const used = h.filter((x) => x.used);
  $("#histSummary").textContent = `🕘 Earlier interviews with this candidate (${used.length})`;
  const row = (x) => `<label class="hist"><input type="checkbox" data-id="${x.id}" ${x.used ? "checked" : ""}>
    #${x.id} ${esc(x.candidate_name)} · ${esc(x.role_title || "")}${x.company ? " @ " + esc(x.company) : ""}
    <small>${new Date((x.created_at || 0) * 1000).toLocaleDateString()}${x.recommendation ? ` · ${esc(x.recommendation)} (${x.score})` : ""}
    ${x.auto ? " · same name" : ""}${x.hold && !x.used ? " · same name, not linked: from an interview link without the same email (tick it if it's the same person)" : ""}${!x.earlier ? " · newer than this one" : ""}</small></label>`;
  const same = h.filter((x) => x.same_name || x.used), others = h.filter((x) => !x.same_name && !x.used);
  const rounds = state.data.rounds || [];
  $("#histSummary").textContent = `🕘 Earlier interviews with this candidate (${used.length})` + (rounds.length ? ` · ${rounds.length} mock round${rounds.length > 1 ? "s" : ""} in this one` : "");
  $("#histList").innerHTML = (rounds.length ? `<div class="rounds"><b>Mock rounds in this interview</b> (each new round is compared with the ones before it; re-scoring the whole interview isn't)
      ${rounds.map((r, i) => `<div class="hist">Round ${i + 1} · ${new Date(r.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })} · ${esc(r.recommendation || "")} (${r.score ?? "-"}) · ${r.questions} question${r.questions === 1 ? "" : "s"}</div>`).join("")}</div>` : "") +
    (same.map(row).join("") || '<p class="empty">No other interviews with this candidate.</p>') +
    (others.length ? `<details><summary><small>Link a different interview (${others.length})</small></summary>${others.map(row).join("")}</details>` : "");
}

function qCard(q) {
  const cur = state.currentQ === q.id ? " current-q" : "";
  return `<div class="q${q.asked ? " asked" : ""}${cur}" data-id="${q.id}">
    <div class="qhead">${q.from_role ? '<span class="chip role" title="asked of every candidate for this role (role template)">role template</span>'
                                     : `<span class="chip ${q.category}">${esc(q.category?.replace(/_/g, " "))}</span>`}
      ${q.skill ? `<span class="chip">${esc(q.skill)}</span>` : ""}${q.difficulty ? `<span class="chip diff-${q.difficulty}">${esc(q.difficulty)}</span>` : ""}${q.probe ? `<span class="chip probe" title="kind of follow-up">${esc(PROBE_LABEL[q.probe] || q.probe)}</span>` : ""}${timingChip(q.timing)}${deliveryChip(q)}</div>
    <div class="qtext${q.coding ? " problem-text" : ""}">${q.coding ? problemHTML(q.question) : esc(q.question)}</div>
    ${clips(q)}
    ${q.model_answer ? `<details><summary>model answer · key points</summary>
      <p class="model">${esc(q.model_answer)}</p>
      <ul>${(q.key_points || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : ""}
    <details><summary>why · what good looks like</summary>
      <p>${esc(q.rationale)}</p>
      <ul>${(q.good_answer_signals || []).map((x) => `<li>✔ ${esc(x)}</li>`).join("")}${(q.red_flags || []).map((x) => `<li>✖ ${esc(x)}</li>`).join("")}</ul>
    </details>
    ${evalBlock(q.evaluation)}
    <div class="row"><button class="tiny ask">${q.asked ? "Asked ✓" : "Ask now"}</button><button class="tiny ghost fu">Follow-ups</button>
      <button class="tiny ghost grade">${q.evaluation ? "Re-grade" : "Grade answer"}</button>
      <button class="tiny ghost danger qdel" title="delete this question">✕</button></div>
  </div>`;
}

export function renderQuestions() {
  const qs = state.data.questions;
  $("#qList").innerHTML = warmupLine() + (qs.filter((q) => q.kind === "generated").map(qCard).join("") || '<p class="empty">Generate questions from the JD, company and resume.</p>');
  $("#fList").innerHTML = qs.filter((q) => q.kind === "followup").reverse().map(qCard).join("") || '<p class="empty">Follow-ups appear here as the candidate answers.</p>';
  const cur = qs.find((q) => q.id === state.currentQ);
  $("#current").classList.toggle("hidden", !cur);
  if (cur) $("#current").innerHTML = `<b>Current question:</b> ${esc(cur.question)}`;
}

// A typed answer keeps its lines (code is unreadable run together): "[typed answer]" as a label, the text below in a
// code box. A chatbot code block's language label stuck to the code when copied ("PYTHONdef ...") goes on its own line.
const CODE_LABEL = /^(PYTHON|Python|python|JAVASCRIPT|JavaScript|javascript|TYPESCRIPT|TypeScript|JAVA|Java|C\+\+|CPP|cpp|GO|Go|SQL|sql|Copy code)(?=(def|class|import|from|function|const|let|var|public|private|#include|SELECT|func|package|for|while|if)\b)/gm;
function segText(text) {
  const m = /^\[typed answer\]\s*\n?([\s\S]*)$/.exec(text || "");
  if (!m) return esc(text);
  return `<span class="typed-label">typed answer</span><pre class="typed-code">${esc(m[1].replace(CODE_LABEL, "$1\n"))}</pre>`;
}

export function renderTranscript() {
  const el = $("#transcript");
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  el.innerHTML = state.data.segments.map((s) =>
    `<div class="seg ${s.speaker}" id="seg-${s.id}"><span class="t">${mmss(s.t_start)}</span>
     <button class="spk" data-id="${s.id}" title="click to change speaker">${esc(s.speaker)}</button>
     <span class="txt">${segText(s.text)}</span></div>`).join("") || '<p class="empty">Transcript will appear here.</p>';
  if (atBottom) el.scrollTop = el.scrollHeight;
}

export function renderNotes() {
  const n = state.data.notes;
  if (!n) { $("#notes").innerHTML = '<p class="empty">Notes are written automatically while the candidate talks.</p>'; return; }
  $("#notes").innerHTML = `<p>${esc(n.summary)}</p>
    <h4>Answers</h4>${(n.answers || []).map((a) => `<div class="ans q-${a.quality}"><b>${esc(a.topic)}</b> <span class="chip">${a.quality}</span><div>${esc(a.candidate_said)}</div>${a.note ? `<small>${esc(a.note)}</small>` : ""}</div>`).join("")}
    <h4>Positives</h4><ul>${li(n.positives, "pos")}</ul>
    <h4>Red flags</h4><ul>${li(n.red_flags, "neg")}</ul>
    <h4>Claims to verify</h4><ul>${li(n.claims_to_verify)}</ul>
    <h4>Open threads</h4><ul>${li(n.open_threads)}</ul>`;
}

export function renderSkills() {
  const s = state.data.skills;
  if (!s) { $("#skills").innerHTML = '<p class="empty">Click Analyze skills (also refreshes automatically during the interview).</p>'; return; }
  const bar = (n) => `<span class="bar"><i style="width:${n * 20}%"></i></span>`;
  $("#skills").innerHTML = `<table><tr><th>Skill</th><th>Shown</th><th>Src</th><th>JD</th></tr>
    ${s.skills.sort((a, b) => b.required_by_jd - a.required_by_jd || b.demonstrated_level - a.demonstrated_level).map((x) =>
      `<tr title="${esc(x.evidence)}"><td>${esc(x.name)}<br><small>${esc(x.category)}</small></td><td>${bar(x.demonstrated_level)} ${x.demonstrated_level}</td><td>${x.source}</td><td>${x.required_by_jd ? "★" : ""}</td></tr>`).join("")}
    </table>
    <h4>JD requirements matched</h4><ul>${li(s.jd_requirements_matched, "pos")}</ul>
    <h4>Missing / unverified</h4><ul>${li(s.jd_requirements_missing, "neg")}</ul>`;
}

export function renderCoding() {
  const c = state.data.coding;
  $("#reviews").innerHTML = state.data.code_reviews.slice().reverse().map((r) => `<div class="q review">
    <div class="qhead"><span class="chip src">📸 ${new Date(r.at * 1000).toLocaleTimeString()}</span>
      <span class="chip">${esc(r.correctness.replace("_", " "))}</span><span class="chip">${r.score}/5</span>
      <span class="chip light">${esc(r.time_complexity)} time · ${esc(r.space_complexity)} space</span></div>
    <div>${esc(r.summary)}</div>
    ${r.bugs.length ? `<div class="neg">🐞 ${r.bugs.map(esc).join(" · ")}</div>` : ""}
    ${r.edge_cases_missed.length ? `<div>⚠ edge cases: ${r.edge_cases_missed.map(esc).join(" · ")}</div>` : ""}
    ${r.suggested_followup ? `<div>→ <i>${esc(r.suggested_followup)}</i></div>` : ""}
    <details><summary>what was on screen</summary><pre>${esc(r.transcribed_content)}</pre></details></div>`).join("");
  $("#cList").innerHTML = (c || []).map((p) => `<div class="q">
    <div class="qhead"><span class="chip src">${esc(p.source)}</span>${p.difficulty ? `<span class="chip">${esc(p.difficulty)}</span>` : ""}${(p.tags || []).map((t) => `<span class="chip light">${esc(t)}</span>`).join("")}</div>
    <div class="qtext"><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a></div>
    <small>${esc(p.why)}${p.meta ? " · " + esc(p.meta) : ""}</small></div>`).join("") || '<p class="empty">Builds a coding round from the JD + skills.</p>';
}

export function renderScorecard() {
  const c = state.data.scorecard;
  if (!c) { $("#scorecard").innerHTML = '<p class="empty">Run after (or during) the interview.</p>'; return; }
  const tc = c.technical_competency;
  $("#scorecard").innerHTML = `
    ${verdictBox(c, (x) => `<b>${esc(x.recommendation)}</b>`)}
    <p class="sc-made"><small>Made ${c.at ? new Date(c.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "earlier"}
      · weighed: transcript${(c.weighed || []).map((w) => ", " + esc(w)).join("")}</small></p>
    <p>${esc(c.summary)}</p>
    ${competencyTable(c, true)}
    <h4>Technical competency — ${tc.score}/5 · ${esc(tc.estimated_level)} ${evidence(tc.evidence_ids)}</h4><p>${esc(tc.assessment)}</p>
    <p><small><b>Depth:</b> ${esc(tc.depth_areas.join(", "))}<br><b>Gaps:</b> ${esc(tc.gap_areas.join(", "))}</small></p>
    <h4>Strengths</h4>${pointList(c.strengths, "pos", true)}
    <h4>Weaknesses</h4>${pointList(c.weaknesses, "neg", true)}
    <h4>Feedback for candidate</h4><p>${esc(c.feedback_for_candidate)}</p>
    <h4>Feedback for hiring team</h4><p>${esc(c.feedback_for_hiring_team)}</p>
    <h4>Next steps</h4><ul>${li(c.suggested_next_steps)}</ul>
    ${c.progress ? `<h4>Compared with earlier interviews</h4><p>${esc(c.progress)}</p>` : ""}`;
}

// Coverage tracker: each job requirement, tested or not, with a question to ask for the ones still open.
const COV_LABEL = { tested: "tested", mentioned: "mentioned only", not_tested: "not tested yet" };
export function renderCoverage() {
  const cov = state.data.coverage?.items;
  const items = cov || (state.data.requirements || []).map((r) => ({ ...r, status: "not_tested", score: 0, evidence: "", evidence_ids: [], suggested_question: "" }));
  if (!items.length) {
    $("#coverage").innerHTML = '<p class="empty">Shows which of the job\'s requirements you have tested. Click Refresh coverage; it also updates by itself as the candidate talks.</p>';
    return;
  }
  const n = (st) => items.filter((i) => i.status === st).length;
  const pct = Math.round((100 * n("tested")) / items.length);
  const order = { not_tested: 0, mentioned: 1, tested: 2 };
  const sorted = [...items].sort((a, b) => order[a.status] - order[b.status] || (a.importance !== "must") - (b.importance !== "must"));
  $("#coverage").innerHTML = `
    <div class="covsum"><span class="bar"><i style="width:${pct}%"></i></span>
      <b>${n("tested")} of ${items.length}</b> tested · ${n("mentioned")} mentioned only · ${n("not_tested")} not yet
      ${state.data.coverage?.at ? `<small>(updated ${new Date(state.data.coverage.at * 1000).toLocaleTimeString()})</small>` : ""}</div>
    ${sorted.map((i, k) => `<div class="cov s-${i.status}">
      <div><span class="dot" title="${COV_LABEL[i.status]}"></span><b>${esc(i.requirement)}</b>
        ${i.importance === "must" ? '<span class="chip">must</span>' : '<span class="chip light">nice to have</span>'}
        <small>${COV_LABEL[i.status]}${i.status === "tested" ? ` · ${i.score}/5` : ""}</small> ${evidence(i.evidence_ids)}</div>
      ${i.evidence ? `<small>${esc(i.evidence)}</small>` : ""}
      ${i.suggested_question ? `<div class="sugg">→ <i>${esc(i.suggested_question)}</i>
        <button class="tiny ghost addq" data-k="${k}">Add</button><button class="tiny addq ask" data-k="${k}">Ask now</button></div>` : ""}
    </div>`).join("")}`;
  $("#coverage")._items = sorted;   // for the Add / Ask now buttons
}

// Claims tracker: the candidate's claims (resume and interview) and whether the interview backed them up, with a
// question to check the ones it didn't (services/claims.py).
const CLAIM = { contradicted: "contradicted", vague: "vague", unchecked: "not checked yet", supported: "supported" };
export function renderClaims() {
  const cl = state.data.claims, items = cl?.items || [];
  if (!items.length) {
    $("#claims").innerHTML = '<p class="empty">The candidate\'s concrete claims (numbers, what they personally did, scale, ' +
      'key skills) from the resume and the interview, and whether the interview backed each one up. Built at the end of ' +
      'an interview and by Finish &amp; build report; click Check claims to build it now.</p>';
    return;
  }
  const n = (st) => items.filter((c) => c.status === st).length;
  $("#claims").innerHTML = `
    <div class="covsum"><b>${n("supported")} of ${items.length}</b> supported · ${n("vague")} vague ·
      <span class="${n("contradicted") ? "off" : ""}">${n("contradicted")} contradicted</span> · ${n("unchecked")} not checked yet
      ${cl.at ? `<small>(checked ${new Date(cl.at * 1000).toLocaleTimeString()})</small>` : ""}</div>
    ${items.map((c, k) => `<div class="cov claim c-${c.status}">
      <div><span class="dot" title="${CLAIM[c.status] || c.status}"></span><b>${esc(c.claim)}</b>
        <span class="chip light">${esc(c.kind || "")}</span><small>${CLAIM[c.status] || c.status} · from ${esc(c.source === "both" ? "resume and interview" : c.source || "")}</small>
        ${evidence(c.evidence_ids)}</div>
      ${c.evidence ? `<small>${esc(c.evidence)}</small>` : ""}
      ${c.check_next ? `<div class="sugg">→ <i>${esc(c.check_next)}</i>
        <button class="tiny ghost addc" data-k="${k}">Add</button><button class="tiny addc ask" data-k="${k}">Ask now</button></div>` : ""}
    </div>`).join("")}`;
  $("#claims")._items = items;   // for the Add / Ask now buttons
}

// The structured one-page summary.
export function renderSummary() {
  const sm = state.data.summary;
  if (!sm) { $("#summary").innerHTML = '<p class="empty">A one-page summary for someone who wasn\'t in the interview: each answer, strengths, concerns, open questions and a recommendation.</p>'; return; }
  $("#summary").innerHTML = `
    <div class="verdict rec-${sm.recommendation.replace(/\s/g, "")}"><div><b>${esc(sm.recommendation)}</b><br><small>${esc(sm.rationale)}</small></div></div>
    <p>${esc(sm.overview)}</p>
    <p><small><b>Candidate:</b> ${esc(sm.background)}</small></p>
    <h4>Questions and answers</h4>
    <ol class="qa">${sm.questions.map((q) => `<li><b>${esc(q.question)}</b> <span class="chip v-${q.verdict}">${q.score}/5</span> ${evidence(q.evidence_ids)}
      <div>${esc(q.answer_summary)}</div></li>`).join("")}</ol>
    <h4>Strengths</h4>${pointList(sm.strengths, "pos", true)}
    <h4>Concerns</h4>${pointList(sm.concerns, "neg", true)}
    <h4>Open questions</h4><ul>${li(sm.open_questions)}</ul>
    <h4>Focus for the next round</h4><ul>${li(sm.next_round_focus)}</ul>
    ${sm.progress ? `<h4>Compared with earlier interviews</h4><p>${esc(sm.progress)}</p>` : ""}
    <small>Written ${new Date(sm.at * 1000).toLocaleString()}</small>`;
}