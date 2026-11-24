// The admin's Interview links page (templates/links.html): create a link with the job and the interview settings,
// copy it for a candidate, turn it off, and see who used it (server/routes/admin.py).
import { $, esc, store, toast } from "../common/dom.js";

const STATUS = { registered: "details given", started: "in the interview", finished: "finished", abandoned: "didn't finish" };
const base = () => ($("#base").value.trim() || location.origin).replace(/\/+$/, "");
const when = (t) => (t ? new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function render(links) {
  if (!links.length) { $("#list").innerHTML = '<p class="empty">No links yet.</p>'; return; }
  $("#list").innerHTML = links.map((l) => {
    const url = `${base()}/i/${l.token}`, s = l.settings || {};
    const used = `${l.uses.length}${l.max_uses ? ` of ${l.max_uses}` : ""} used`;
    return `<div class="lk" data-id="${l.id}">
      <div class="row"><span class="title">${esc(l.role_title || "Interview")}${l.company ? ` · ${esc(l.company)}` : ""}</span>
        ${l.problem ? `<span class="off">${esc(l.problem.replace("This interview link ", "").replace(/\.$/, ""))}</span>` : ""}
        <span class="meta">${used}${l.template ? ` · template "${esc(l.template)}"` : ""}${l.rubric?.length ? ` · rubric of ${l.rubric.length}` : ""}${l.questions?.length ? ` · ${l.questions.length} fixed` : ""} · ${s.sCount || "?"} questions${s.sSilence ? ` · ${s.sSilence} s pause` : ""}${s.sCoding ? " + coding" : ""}${s.sWarmup ? " · warm-up" : ""}${s.sRequireCamera ? " · camera" : ""}${s.sRequireFullscreen ? " · full screen" : ""}${l.expires ? ` · until ${esc(l.expires)}` : ""} · made ${when(l.created_at)}</span></div>
      <div class="row"><code>${esc(url)}</code>
        <button class="tiny copy" data-url="${esc(url)}">Copy link</button>
        <button class="tiny ghost toggle" data-on="${l.active ? 0 : 1}">${l.active ? "Turn off" : "Turn on"}</button>
        <button class="tiny ghost limits">Limits</button>
        <button class="tiny ghost danger del">Delete</button>
        ${l.uses.length ? `<a class="btn ghost tiny" href="/compare?role=${encodeURIComponent(l.role_title || "")}&company=${encodeURIComponent(l.company || "")}">Compare candidates</a>` : ""}</div>
      <div class="row limrow${editing === String(l.id) ? "" : " hidden"}">
        <label>Expires after <input type="date" class="lexp" value="${esc(l.expires || "")}"></label>
        <label>Number of candidates <input type="number" class="lmax" min="1" placeholder="no limit" value="${l.max_uses ?? ""}"></label>
        <button class="tiny lsave">Save limits</button><button class="tiny ghost lcancel">Cancel</button>
        <span class="hint">Leave empty for no limit. ${l.uses.length} already used it.</span></div>
      ${l.uses.length ? `<table><tr><th>Candidate</th><th>Email</th><th>Started</th><th>Status</th><th>Integrity</th><th></th></tr>
        ${l.uses.map((u) => `<tr><td>${esc(u.name)}</td><td>${esc(u.email) || '<span class="hint">—</span>'}</td><td>${when(u.at)}</td>
          <td>${STATUS[u.status] || esc(u.status)}</td>
          <td>${u.flags ? `<b class="off">${u.flags} flag${u.flags === 1 ? "" : "s"}</b>` : '<span class="hint">none</span>'}</td>
          <td><a href="/?sid=${u.sid}">Open</a></td></tr>`).join("")}</table>` : ""}
    </div>`;
  }).join("");
}

let editing = null;            // the link whose limits are being changed (the 30 s refresh leaves it alone)
async function refresh() {
  if (editing) return;
  try { render(await api("/api/links")); } catch (e) { toast("⚠ " + e.message, 8000); }
}

$("#base").value = store.get("linksBase", "") || store.get("mockSettings", {})?.botPublic || "";
$("#base").onchange = () => { store.set("linksBase", $("#base").value.trim()); refresh(); };
const show2d = () => document.querySelector(".links").classList.toggle("is2d", $("#lInterviewer").value === "2d");
$("#lInterviewer").onchange = show2d;

// The interviewer's look comes from this browser's mock page: lights and, per interviewer, turn / tilt / camera height.
const mock = store.get("mockSettings", {}) || {};
function mockDefaults() {
  for (const id of ["sInterviewer", "sView", "sBackground"]) {
    const el = document.querySelector(`[name=${id}]`);
    if (mock[id] && [...el.options].some((o) => o.value === mock[id])) el.value = mock[id];
  }
  show2d();
}

$("#linkForm").onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  fd.set("base", base());
  if (mock.sAvatarLight) fd.set("sAvatarLight", mock.sAvatarLight);
  if (mock.sRoomLight) fd.set("sRoomLight", mock.sRoomLight);
  const who = String(fd.get("sInterviewer") || "").replace("3d:", "");
  fd.set("facing", JSON.stringify((store.get("mockFacing", {}) || {})[who] || {}));
  $("#createBtn").disabled = true; $("#formMsg").textContent = "Creating…";
  try {
    const l = await api("/api/links", { method: "POST", body: fd });
    const url = `${base()}/i/${l.token}`;
    await navigator.clipboard.writeText(url).catch(() => {});
    $("#formMsg").textContent = `Created and copied: ${url}` + (l.warnings?.length ? ` (${l.warnings.join("; ")})` : "");
    e.target.reset(); mockDefaults();
    refresh();
  } catch (err) { $("#formMsg").textContent = "⚠ " + err.message; }
  finally { $("#createBtn").disabled = false; }
};

$("#list").onclick = async (e) => {
  const lk = e.target.closest(".lk"); if (!lk) return;
  const id = lk.dataset.id;
  try {
    if (e.target.matches(".copy")) { await navigator.clipboard.writeText(e.target.dataset.url); toast("Link copied."); }
    else if (e.target.matches(".toggle")) {
      await api(`/api/links/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify({ active: e.target.dataset.on === "1" }) });
      refresh();
    } else if (e.target.matches(".limits")) {
      editing = editing === id ? null : id;
      document.querySelectorAll(".limrow").forEach((r) => r.classList.toggle("hidden", r.closest(".lk").dataset.id !== editing));
    } else if (e.target.matches(".lcancel")) {
      editing = null; refresh();
    } else if (e.target.matches(".lsave")) {
      await api(`/api/links/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify({ expires: lk.querySelector(".lexp").value, max_uses: lk.querySelector(".lmax").value }) });
      editing = null; toast("Limits saved."); refresh();
    } else if (e.target.matches(".del") && confirm("Delete this link? Interviews already taken with it stay.")) {
      await api(`/api/links/${id}`, { method: "DELETE" }); refresh();
    }
  } catch (err) { toast("⚠ " + err.message, 8000); }
};

// ---- role templates (server/routes/roles.py): a role saved once, picked to fill the form ----
let templates = [];
const form = () => $("#linkForm");
const field = (name) => form().elements.namedItem(name);

function renderTemplates() {
  $("#tplSelect").innerHTML = '<option value="">— none: fill it in below —</option>' +
    templates.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
  $("#tplList").innerHTML = templates.length ? templates.map((t) => `<div class="tp" data-id="${t.id}">
      <span class="title">${esc(t.name)}</span>
      <span class="meta">${esc(t.role_title || "")}${t.company ? ` · ${esc(t.company)}` : ""} ·
        ${t.rubric?.length ? `rubric of ${t.rubric.length}` : "no rubric"} ·
        ${t.questions?.length ? `${t.questions.length} fixed question${t.questions.length > 1 ? "s" : ""}` : "no fixed questions"}</span>
      <button class="tiny use">Use</button> <button class="tiny ghost danger del">Delete</button></div>`).join("")
    : '<p class="empty">No templates yet. Fill in the form and press "Save as role template".</p>';
}

async function loadTemplates() {
  try { templates = await api("/api/roles"); renderTemplates(); } catch (e) { toast("⚠ templates: " + e.message, 8000); }
}

function useTemplate(t) {                       // fill the form from a template (settings too)
  const set = (name, v) => { const el = field(name); if (el && v != null) el.value = v; };
  set("role_title", t.role_title); set("company", t.company); set("job_description", t.job_description);
  set("company_info", t.company_info); set("rubric", t.rubric_text); set("questions", t.questions_text);
  set("template_name", t.name);
  for (const [k, v] of Object.entries(t.settings || {})) {
    const el = field(k);
    if (!el || k === "facing") continue;
    if (el.type === "checkbox") el.checked = !!v; else el.value = v;
  }
  if (t.company_info) form().querySelector("details").open = true;
  $("#tplSelect").value = String(t.id);
  show2d();
  $("#formMsg").textContent = `Filled in from "${t.name}". Change anything, then Create link.`;
}

$("#tplSelect").onchange = () => {
  const t = templates.find((x) => String(x.id) === $("#tplSelect").value);
  if (t) useTemplate(t);
};

$("#saveTpl").onclick = async () => {
  const fd = new FormData(form());
  if (!String(fd.get("template_name") || "").trim()) fd.set("template_name", String(fd.get("role_title") || "").trim());
  for (const k of ["jd_files", "expires", "max_uses"]) fd.delete(k);          // (files and limits aren't part of it)
  try {
    const t = await api("/api/roles", { method: "POST", body: fd });
    toast(t.replaced ? `Updated template "${t.name}".` : `Saved template "${t.name}".`);
    await loadTemplates(); $("#tplSelect").value = String(t.id);
  } catch (err) { toast("⚠ " + err.message, 9000); }
};

$("#tplList").onclick = async (e) => {
  const row = e.target.closest(".tp"); if (!row) return;
  const t = templates.find((x) => String(x.id) === row.dataset.id);
  if (e.target.matches(".use") && t) { useTemplate(t); form().scrollIntoView({ behavior: "smooth" }); }
  else if (e.target.matches(".del") && t && confirm(`Delete the template "${t.name}"? Links and interviews made from it keep their copy.`)) {
    try { await api(`/api/roles/${t.id}`, { method: "DELETE" }); loadTemplates(); } catch (err) { toast("⚠ " + err.message, 8000); }
  }
};

// How long answer recordings are kept (services/answer_audio.py).
let keep = null;
function showKeep(k) {
  keep = k;
  $("#keepDays").value = String(k.days);
  $("#keepUse").textContent = k.days ? `${k.files} kept now (${k.mb} MB).` : "Not recorded: answers can't be played back.";
}
async function loadKeep() { try { showKeep(await api("/api/settings/recordings")); } catch {} }
$("#keepDays").onchange = async (e) => {
  const days = +e.target.value;
  if (keep && days < keep.days && keep.files &&
      !confirm(days ? `Recordings older than ${days} day${days > 1 ? "s" : ""} will be deleted now. Go ahead?`
                    : `Stop keeping recordings, and delete the ${keep.files} kept so far?`)) return showKeep(keep);
  try {
    showKeep(await api("/api/settings/recordings", { method: "PUT", headers: { "Content-Type": "application/json" },
                                                     body: JSON.stringify({ days }) }));
    toast("Saved.");
  } catch (err) { toast("⚠ " + err.message, 8000); loadKeep(); }
};

mockDefaults();
refresh();
loadTemplates();
loadKeep();
setInterval(refresh, 30000);     // new candidates show up by themselves
