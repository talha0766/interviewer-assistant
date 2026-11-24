// Questions and follow-ups: generate, Ask now, grade, delete, clear; plus the other AI buttons.
import { api, gradeQuestion, markAsked } from "../common/api.js";
import { $, busy, toast } from "../common/dom.js";
import { refresh } from "./sessions.js";
import { state } from "./state.js";
import { renderIntegrity } from "../common/integrity_report.js";

const showTab = (tab) => document.querySelector(`[data-group=left] [data-tab=${tab}]`).click();

export async function genFollowups() {
  state.lastFollowup = Date.now();
  await api(`/api/sessions/${state.sid}/followups`, { json: { question_id: state.currentQ } });
  await refresh();
  showTab("f");
}

async function clearQuestions(kind, label) {
  const unasked = state.data.questions.filter((q) => q.kind === kind && !q.asked).length;
  if (!unasked) return toast(`No unasked ${label} to clear`);
  if (!confirm(`Delete ${unasked} unasked ${label}? Questions you've already asked (and their grades) are kept.`)) return;
  const r = await api(`/api/sessions/${state.sid}/questions/clear`, { json: { kind, keep_asked: true } });
  if (!state.data.questions.some((q) => q.id === state.currentQ && q.asked)) state.currentQ = null;
  toast(`Removed ${r.removed} ${label}`);
  await refresh();
}

// A button that POSTs to /api/sessions/<sid>/<path> and reloads.
const action = (path, json = {}) => (e) => busy(e.target, async () => {
  await api(`/api/sessions/${state.sid}/${path}`, { json: typeof json === "function" ? json() : json });
  await refresh();
});

export function wireQuestions() {
  ["#qList", "#fList"].forEach((sel) => $(sel).addEventListener("click", async (e) => {
    const card = e.target.closest(".q"); if (!card) return;
    const id = Number(card.dataset.id);
    const is = (cls) => e.target.classList.contains(cls);
    if (is("ask")) {
      state.currentQ = id;
      await markAsked(id);
      await refresh();
    } else if (is("fu")) {
      state.currentQ = id;
      await busy(e.target, () => genFollowups());
    } else if (is("qdel")) {
      if (card.querySelector(".eval") && !confirm("This question has a grade. Delete it anyway?")) return;
      await api(`/api/questions/${id}`, { method: "DELETE" });
      if (state.currentQ === id) state.currentQ = null;
      await refresh();
    } else if (is("grade")) {
      await busy(e.target, async () => { await gradeQuestion(id); await refresh(); });
    }
  }));

  $("#genQ").onclick = action("questions", () => ({ count: +$("#qcount").value, focus: $("#focus").value }));
  $("#genF").onclick = (e) => busy(e.target, genFollowups);
  $("#clearQ").onclick = () => clearQuestions("generated", "questions");
  $("#clearF").onclick = () => clearQuestions("followup", "follow-ups");
  $("#refreshN").onclick = action("notes");
  $("#genS").onclick = action("skills");
  $("#genE").onclick = (e) => busy(e.target, async () => {         // the scorecard (may have to wait, see below)
    const r = await api(`/api/sessions/${state.sid}/evaluate`, { json: {} });
    if (r.waiting) toast(`${r.waiting} answer${r.waiting > 1 ? "s" : ""} kept while Gemini was busy ${r.waiting > 1 ? "are" : "is"} still being graded. `
                         + "The scorecard will be made automatically once they're done.", 9000);
    await refresh();
  });
  $("#genC").onclick = action("coding");
  $("#genV").onclick = action("coverage");
  $("#genK").onclick = action("claims");
  $("#refreshI").onclick = () => renderIntegrity($("#integrity"), state.sid);
  $("#genM").onclick = action("summary");
  $("#dlSumMd").onclick = $("#dlSumDocx").onclick = (e) => { if (!state.data?.summary) { e.preventDefault(); toast("Click Summarize first"); } };

  // coverage tracker: put a suggested question in the list, or ask it straight away
  $("#coverage").addEventListener("click", async (e) => {
    const b = e.target.closest(".addq"); if (!b) return;
    const it = $("#coverage")._items[+b.dataset.k];
    await busy(b, async () => {
      const q = await api(`/api/sessions/${state.sid}/questions/custom`, { json: {
        question: it.suggested_question, model_answer: it.suggested_model_answer || "", key_points: it.suggested_key_points || [],
        skill: it.requirement, category: it.area === "behavioral" ? "behavioral" : it.area === "system_design" ? "system_design" : "technical",
        rationale: `Tests the job requirement “${it.requirement}” (coverage tracker)` } });
      if (b.classList.contains("ask")) { state.currentQ = q.id; await markAsked(q.id); }
      await refresh();
      toast(b.classList.contains("ask") ? "Asked: it's the current question now" : "Added to Questions");
    });
  });

  // claims tracker: put the question that would check a claim in the list, or ask it straight away
  $("#claims").addEventListener("click", async (e) => {
    const b = e.target.closest(".addc"); if (!b) return;
    const c = $("#claims")._items[+b.dataset.k];
    await busy(b, async () => {
      const q = await api(`/api/sessions/${state.sid}/questions/custom`, { json: {
        question: c.check_next, skill: c.kind === "skill" ? c.claim.slice(0, 60) : "", category: "resume",
        rationale: `Checks the claim “${c.claim}” (${c.status}; claims tracker)` } });
      if (b.classList.contains("ask")) { state.currentQ = q.id; await markAsked(q.id); }
      await refresh();
      toast(b.classList.contains("ask") ? "Asked: it's the current question now" : "Added to Questions");
    });
  });

  // speaker labels in the transcript: click to cycle Interviewer -> Candidate -> Other
  $("#transcript").addEventListener("click", async (e) => {
    const b = e.target.closest(".spk"); if (!b) return;
    const order = ["Interviewer", "Candidate", "Other"];
    const next = order[(order.indexOf(b.textContent) + 1) % order.length];
    await api(`/api/segments/${b.dataset.id}`, { method: "PATCH", json: { speaker: next } });
    refresh();
  });
}

export { showTab };
