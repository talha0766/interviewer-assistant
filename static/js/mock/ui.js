// Page status, captions, the question list and the coding problem panel.
import { api } from "../common/api.js";
import { $, esc } from "../common/dom.js";
import { cfg } from "./settings.js";
import { CANDIDATE, S, SID } from "./state.js";
import { problemHTML } from "../common/problem.js";

export const setStatus = (s) => ($("#status").textContent = s);
export const caption = (s) => {
  const el = $("#caption");
  el.textContent = cfg().captions ? s : "";
  el.scrollTop = el.scrollHeight;          // a caption longer than its box: the sentence being said stays in view
};

export const mainQueue = () => S.data.questions.filter((q) => q.kind === "generated" && !q.asked);
export const allMain = () => S.data.questions.filter((q) => q.kind === "generated");

// Reloads the interview and redraws the header and question list.
export async function load() {
  S.data = await api(`/api/sessions/${SID}`);
  const s = S.data.session;
  $("#who").textContent = `${s.candidate_name} · ${s.role_title || ""}${s.company ? " @ " + s.company : ""}`;
  const left = mainQueue().length;
  if (!S.running && !CANDIDATE)                       // (the admin's practice page only: means nothing to a candidate)
    setStatus(left ? `${left} unasked question${left > 1 ? "s" : ""} ready.` : "New questions will be generated when you start.");
  renderQuestions();
}

// Every prepared question with its status; ▶ re-asks any of them (skipped, passed or already answered).
export function renderQuestions() {
  const qs = allMain();
  $("#codingBtn").disabled = S.running;
  $("#qcount").textContent = qs.length ? `(${qs.filter((q) => q.evaluation).length}/${qs.length} answered)` : "";
  const cov = S.data.coverage?.items || [];
  $("#covline").innerHTML = cov.length ? `Job requirements shown: <b>${cov.filter((c) => c.status === "tested").length} of ${cov.length}</b>` +
    (cov.some((c) => c.status !== "tested") ? ` · still open: ${cov.filter((c) => c.status !== "tested").map((c) => esc(c.requirement) + (c.importance === "must" ? "*" : "")).join(", ")}` : "") : "";
  $("#qrows").innerHTML = qs.map((q, i) => {
    const st = q.evaluation ? `<span class="st done">${q.evaluation.score}/5${q.attempts?.length > 1 ? ` ×${q.attempts.length}` : ""}</span>`
      : q.asked ? `<span class="st skip">skipped</span>` : `<span class="st">not asked</span>`;
    return `<div class="qrow">${st}<span class="qt">${i + 1}. ${q.requirement ? `<span class="tag" title="the interviewer added this to cover a job requirement">${esc(q.requirement)}</span>` : ""}${q.coding ? `<span class="tag">coding</span>${esc(q.title || "")}` : esc(q.question)}</span>
      <button class="ghost" data-id="${q.id}" data-n="${i + 1}" ${S.running ? "disabled" : ""}>▶ Answer</button></div>`;
  }).join("") || `<p class="empty">No questions yet. Start the interview to generate them.</p>`;
}

// The full text of a coding problem beside the avatar (null hides it).
export function showProblem(q) {
  $("#problem").innerHTML = q ? problemHTML(q.question) : "";   // (formatted: steps, examples, code)
  $("#problem").classList.toggle("hidden", !q);
  $(".stage").classList.toggle("coding", !!q);
}
export const problemShown = () => !$("#problem").classList.contains("hidden");
