// Hiring side of the workspace: the interviewer's own call on a candidate (status, rating, tags, note; saved as
// you change it), the ⚖ Compare link for this role, and role templates in + New interview
// (server/routes/compare.py, server/routes/roles.py).
import { api } from "../common/api.js";
import { $, esc, toast } from "../common/dom.js";
import { state } from "./state.js";
import { refreshList } from "./sessions.js";

const STATUS = [["new", "Not decided"], ["shortlisted", "★ Shortlisted"], ["rejected", "✗ Rejected"]];

export function renderDecision() {
  const d = state.data?.decision || { status: "new", rating: 0, tags: [], note: "" };
  $("#compareBtn").href = `/compare?sid=${state.sid}`;
  const rub = state.data?.rubric;
  $("#decisionBar").innerHTML = `
    <select name="status" class="st-${d.status}" title="your decision (candidates never see it)">
      ${STATUS.map(([v, l]) => `<option value="${v}"${d.status === v ? " selected" : ""}>${l}</option>`).join("")}</select>
    <select name="rating" title="your own rating, 1-5">
      <option value="0">Your rating</option>${[1, 2, 3, 4, 5].map((n) => `<option value="${n}"${d.rating === n ? " selected" : ""}>${"★".repeat(n)}</option>`).join("")}</select>
    <input name="tags" value="${esc((d.tags || []).join(", "))}" placeholder="tags, comma-separated" title="e.g. strong python, relocate, 2nd round">
    <input name="note" value="${esc(d.note || "")}" placeholder="your note" class="note">
    <span class="saved hint"></span>
    ${rub?.items?.length ? `<span class="hint" title="${esc(rub.items.map((r) => `${r.name} (×${r.weight}): ${r.good}`).join("\n"))}">rubric: ${esc(rub.from || "role template")} (${rub.items.length})</span>` : ""}`;
}

let timer = null;
async function save(fields) {
  try {
    state.data.decision = await api(`/api/sessions/${state.sid}/decision`, { method: "PUT", json: fields });
    const s = $("#decisionBar .saved"); if (s) { s.textContent = "saved"; setTimeout(() => (s.textContent = ""), 1500); }
    $("#decisionBar select[name=status]").className = `st-${state.data.decision.status}`;
    refreshList();                                      // the list's ★ / ✗ marks and filter
  } catch (e) { toast("⚠ " + e.message, 8000); }
}

// ---- + New interview: start from a role template ----
let templates = [];
async function loadTemplates() {
  try { templates = await api("/api/roles"); } catch { templates = []; }
  $("#setupTpl").innerHTML = '<option value="">— none —</option>' +
    templates.map((t) => `<option value="${t.id}">${esc(t.name)}${t.rubric?.length ? ` · rubric of ${t.rubric.length}` : ""}${t.questions?.length ? ` · ${t.questions.length} fixed questions` : ""}</option>`).join("");
}

export function wireHiring() {
  const bar = $("#decisionBar");
  bar.addEventListener("change", (e) => {
    const el = e.target;
    if (el.name === "status" || el.name === "rating") save({ [el.name]: el.name === "rating" ? +el.value : el.value });
    else if (el.name === "tags" || el.name === "note") save({ [el.name]: el.value });
  });
  bar.addEventListener("input", (e) => {                // typing: saved a moment after you stop
    if (e.target.name !== "tags" && e.target.name !== "note") return;
    clearTimeout(timer); timer = setTimeout(() => save({ [e.target.name]: e.target.value }), 1200);
  });
  $("#newBtn").addEventListener("click", loadTemplates);
  $("#setupTpl").onchange = () => {
    const t = templates.find((x) => String(x.id) === $("#setupTpl").value); if (!t) return;
    const f = $("#setupForm").elements;
    for (const k of ["company", "role_title", "company_info", "job_description"]) if (t[k]) f.namedItem(k).value = t[k];
    toast(`Filled in from "${t.name}"` + (t.rubric?.length || t.questions?.length ? ": its rubric and fixed questions are added when you create the interview" : ""), 6000);
  };
}
