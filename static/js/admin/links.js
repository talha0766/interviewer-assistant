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
        <span class="meta">${used} · ${s.sCount || "?"} questions${s.sCoding ? " + coding" : ""}${s.sRequireCamera ? " · camera" : ""}${s.sRequireFullscreen ? " · full screen" : ""}${l.expires ? ` · until ${esc(l.expires)}` : ""} · made ${when(l.created_at)}</span></div>
      <div class="row"><code>${esc(url)}</code>
        <button class="tiny copy" data-url="${esc(url)}">Copy link</button>
        <button class="tiny ghost toggle" data-on="${l.active ? 0 : 1}">${l.active ? "Turn off" : "Turn on"}</button>
        <button class="tiny ghost danger del">Delete</button></div>
      ${l.uses.length ? `<table><tr><th>Candidate</th><th>Email</th><th>Started</th><th>Status</th><th>Integrity</th><th></th></tr>
        ${l.uses.map((u) => `<tr><td>${esc(u.name)}</td><td>${esc(u.email) || '<span class="hint">—</span>'}</td><td>${when(u.at)}</td>
          <td>${STATUS[u.status] || esc(u.status)}</td>
          <td>${u.flags ? `<b class="off">${u.flags} flag${u.flags === 1 ? "" : "s"}</b>` : '<span class="hint">none</span>'}</td>
          <td><a href="/?sid=${u.sid}">Open</a></td></tr>`).join("")}</table>` : ""}
    </div>`;
  }).join("");
}

async function refresh() {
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
    } else if (e.target.matches(".del") && confirm("Delete this link? Interviews already taken with it stay.")) {
      await api(`/api/links/${id}`, { method: "DELETE" }); refresh();
    }
  } catch (err) { toast("⚠ " + err.message, 8000); }
};

mockDefaults();
refresh();
setInterval(refresh, 30000);     // new candidates show up by themselves
