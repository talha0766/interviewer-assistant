// Interviews: list, open, create, rename, delete, attached documents. refresh() reloads the open one.
import { api, getSession } from "../common/api.js";
import { $, busy, esc, toast } from "../common/dom.js";
import { renderAll, TYPED } from "./render.js";
import { watchUpload } from "./recording.js";
import { state } from "./state.js";
import { renderDecision } from "./hiring.js";

// The interview list, narrowed by the header's search box and filter. The open interview is listed only if it matches:
// it stays open in the workspace, and the placeholder says it's hidden by the filter.
const MARK = { shortlisted: " ★", rejected: " ✗" };
const FILTERS = {
  all: () => true, link: (s) => s.from_link, here: (s) => !s.from_link,
  progress: (s) => s.from_link && ["registered", "started"].includes(s.status), finished: (s) => s.status === "finished",
  undecided: (s) => (s.decision || "new") === "new", shortlisted: (s) => s.decision === "shortlisted",
  rejected: (s) => s.decision === "rejected",
};
let allList = [];
function visible(list) {
  const q = ($("#sessionSearch")?.value || "").trim().toLowerCase(), f = FILTERS[$("#sessionFilter")?.value] || FILTERS.all;
  const hay = (s) => [`#${s.id}`, s.candidate_name, s.role_title, s.company, ...(s.tags || [])].join(" ").toLowerCase();
  return list.filter((s) => f(s) && (!q || q.split(/\s+/).every((w) => hay(s).includes(w))));
}
const optionsHtml = (list) => {
  const shown = visible(list);
  const hidden = state.sid && !shown.some((s) => String(s.id) === String(state.sid)) ? " · open one not shown" : "";
  return `<option value="">${shown.length === list.length ? "— select interview —" : `— ${shown.length} of ${list.length} interviews${hidden} —`}</option>` +
    shown.map((s) => `<option value="${s.id}">#${s.id} ${esc(s.candidate_name)}${MARK[s.decision] || ""} — ${esc(s.role_title || "")} ${s.company ? "@ " + esc(s.company) : ""}${s.from_link ? ` · 🔗 ${esc(s.status || "link")}` : ""}${s.score != null ? ` · ${s.score}` : ""}</option>`).join("");
};
let shownList = "";          // the list as last drawn (to redraw only when it changed)
let knownIds = null;         // ids already seen (to tell the interviewer about new ones)

// Select an interview in the dropdown only if it's listed (else the placeholder, never a blank box).
function pick(sel, ...ids) {
  const id = ids.map((v) => (v == null ? "" : String(v))).find((v) => v && [...sel.options].some((o) => o.value === v));
  sel.value = id || "";
}

function redrawList() {      // after typing in the search box or changing the filter (no new request)
  const sel = $("#sessionSelect");
  sel.innerHTML = shownList = optionsHtml(allList);
  pick(sel, state.sid);
}

export async function loadSessions(select) {
  const list = allList = await api("/api/sessions");
  $("#sessionSelect").innerHTML = shownList = optionsHtml(list);
  knownIds = new Set(list.map((s) => s.id));
  // the interview to show: the one asked for, else the one already open, else the last one opened here
  let last = null;
  try { last = localStorage.getItem("lastSid"); } catch {}
  if (!select && !state.sid && last && list.some((s) => String(s.id) === last)) select = last;
  if (select) { openSession(select); pick($("#sessionSelect"), select); }
  else if (state.sid) pick($("#sessionSelect"), state.sid);    // list rebuilt (rename, edit): keep the open one shown
  else if (!list.length) showSetup(true);
  else if (list.length) { openSession(list[0].id); pick($("#sessionSelect"), list[0].id); }   // (never a blank page)
}

// Candidates start interviews from links while this page is open: the list is re-read every LIST_EVERY ms (and when
// the tab comes back into view), so new ones and status changes (started -> finished) show without a reload.
const LIST_EVERY = 15000;
// Not while the dropdown is open (redrawing it would close it under the mouse). A page can't see whether a
// dropdown is open, and Chrome leaves the focus on it after a pick, so "picking" = a click or key on it in the last
// PICK_MS, ended by choosing or clicking away (then the list catches up at once).
const PICK_MS = 8000;
let pickingUntil = 0;
export async function refreshList() {
  const sel = $("#sessionSelect");
  if (document.hidden || Date.now() < pickingUntil) return;
  let list;
  try { list = allList = await api("/api/sessions"); } catch { return; }
  const html = optionsHtml(list);
  if (html === shownList) return;
  sel.innerHTML = shownList = html;
  pick(sel, state.sid);
  const fresh = knownIds ? list.filter((s) => !knownIds.has(s.id)) : [];
  knownIds = new Set(list.map((s) => s.id));
  if (fresh.length) toast(fresh.length === 1 ? `New interview: ${fresh[0].candidate_name}${fresh[0].from_link ? " (from a link)" : ""}`
                                             : `${fresh.length} new interviews`, 8000);
}
setInterval(refreshList, LIST_EVERY);

export async function openSession(id) {
  if (!id) return;
  if (state.recorders.length) { toast("Stop recording before switching interviews"); pick($("#sessionSelect"), state.sid); return; }
  state.sid = Number(id); state.currentQ = null;
  redrawList();                                        // (the placeholder's "open one not shown" note)
  try { localStorage.setItem("lastSid", String(id)); } catch {}
  showSetup(false); $("#workspace").classList.remove("hidden");
  $("#dl").href = $("#dlI").href = `/api/sessions/${state.sid}/report.md`;
  document.querySelectorAll(".exports a[data-fmt]").forEach((a) => (a.href = `/api/sessions/${state.sid}/transcript.${a.dataset.fmt}`));
  $("#dlSumMd").href = `/api/sessions/${state.sid}/summary.md`;
  $("#dlSumDocx").href = `/api/sessions/${state.sid}/summary.docx`;
  await refresh();
}

export async function refresh() {
  if (!state.sid) return;
  state.data = await getSession(state.sid);
  renderHeader();
  renderAll();
  renderDecision();                                   // the interviewer's call on this candidate (hiring.js)
  if (state.data.upload_job?.status === "running" && !state.uploadPoll) watchUpload(); // e.g. after a page reload
}

function showSetup(on) { $("#setup").classList.toggle("hidden", !on); if (on) $("#workspace").classList.add("hidden"); }

// Candidate name + rename / delete buttons.
function renderHeader() {
  const d = state.data;
  $("#candTitle").innerHTML = `${esc(d.session.candidate_name)} <small contenteditable="false">${esc(d.session.role_title || "")}</small> <button class="ghost tiny" id="renameBtn">rename</button> <button class="ghost tiny danger" id="deleteBtn">delete</button>`;
  $("#renameBtn").onclick = async () => {
    const n = prompt("Candidate name", d.session.candidate_name); if (!n) return;
    await api(`/api/sessions/${state.sid}`, { method: "PATCH", json: { candidate_name: n } }); refresh(); loadSessions();
  };
  $("#deleteBtn").onclick = async () => {
    if (state.recorders.length) return toast("Stop recording first");
    if (!confirm(`Delete the interview with ${d.session.candidate_name}? This permanently removes its documents, transcript, notes and scorecard.`)) return;
    await api(`/api/sessions/${state.sid}`, { method: "DELETE" });
    state.sid = null; state.data = null;
    $("#workspace").classList.add("hidden");
    toast("Interview deleted");
    loadSessions();
  };
}

export function wireSessions() {
  const sel = $("#sessionSelect");
  const picking = () => { pickingUntil = Date.now() + PICK_MS; };
  const picked = () => { pickingUntil = 0; setTimeout(refreshList, 300); };
  sel.addEventListener("mousedown", picking);
  sel.addEventListener("keydown", picking);
  sel.addEventListener("blur", picked);
  sel.onchange = (e) => { picked(); openSession(e.target.value); };
  $("#sessionSearch").oninput = redrawList;
  $("#sessionFilter").onchange = redrawList;
  $("#newBtn").onclick = () => showSetup(true);
  $("#cancelSetup").onclick = () => { showSetup(false); if (state.sid) $("#workspace").classList.remove("hidden"); };
  $("#setupForm").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button[type=submit]");
    await busy(btn, async () => {
      toast("Reading documents… scanned files and images take a little longer.", 15000);
      const r = await api("/api/sessions", { method: "POST", body: new FormData(e.target) });
      e.target.reset();
      toast(`Created ${r.session_ids.length} interview(s)` + (r.warnings?.length ? ` · ⚠ ${r.warnings.join("; ")}` : ""), r.warnings?.length ? 12000 : 3500);
      await loadSessions(r.session_ids[0]);
    });
  };

  // typed / pasted text (job description, company info, resume, role & company): view and edit in place
  $("#typedList").addEventListener("click", async (e) => {
    const b = e.target.closest("button.edit"); if (!b) return;
    const field = b.dataset.field, t = state.data.typed, row = b.closest(".doc");
    const roleWide = field === "role" || field === "job_description" || field === "company_info";
    row.outerHTML = `<form class="typed-edit" data-field="${field}">
      ${field === "role"
        ? `<label>Role title <input name="role_title" value="${esc(t.role_title)}"></label><label>Company <input name="company" value="${esc(t.company)}"></label>`
        : `<label>${TYPED[field]}<textarea name="${field}" rows="12">${esc(t[field])}</textarea></label>`}
      <div class="row">${roleWide ? '<label class="inline"><input type="checkbox" name="all_for_role"> all candidates for this role</label>' : ""}
        <button type="submit" class="tiny">Save</button><button type="button" class="tiny ghost cancel">Cancel</button></div></form>`;
  });
  $("#typedList").addEventListener("click", (e) => { if (e.target.closest(".cancel")) refresh(); });
  $("#typedList").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, data = Object.fromEntries(new FormData(f));
    const all = !!data.all_for_role; delete data.all_for_role;
    const r = await api(`/api/sessions/${state.sid}`, { method: "PATCH", json: { ...data, all_for_role: all } });
    toast(`Saved${r.interviews > 1 ? ` on ${r.interviews} interviews` : ""}.` +
      (f.dataset.field === "role" ? "" : " Generate questions again to use it."), 6000);
    await refresh(); loadSessions();   // the interview list shows the role
  });

  // earlier interviews: tick / untick
  $("#histList").addEventListener("change", async (e) => {
    const cb = e.target.closest("input[data-id]"); if (!cb) return;
    await api(`/api/sessions/${state.sid}/history`, { json: { id: +cb.dataset.id, use: cb.checked } });
    toast(cb.checked ? "Taken into account from now on: regenerate questions to use it" : "No longer taken into account");
    refresh();
  });

  // documents on the open interview
  $("#docList").addEventListener("click", async (e) => {
    const b = e.target.closest(".del"); if (!b) return;
    if (!confirm("Remove this document from the interview?")) return;
    await api(`/api/documents/${b.dataset.id}`, { method: "DELETE" }); refresh();
  });
  $("#docForm").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    await busy(btn, async () => {
      const r = await api(`/api/sessions/${state.sid}/documents`, { method: "POST", body: new FormData(e.target) });
      e.target.reset();
      toast(`Added ${r.added} file(s)` + (r.interviews > 1 ? ` to ${r.interviews} interviews` : "") +
        (r.warnings.length ? ` · ⚠ ${r.warnings.join("; ")}` : "") + ". Regenerate questions to use them.", 9000);
      await refresh();
    });
  };
}
