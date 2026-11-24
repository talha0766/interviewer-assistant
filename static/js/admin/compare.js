// The Compare candidates page (templates/compare.html): every interview for one role in a table, sortable, with the
// interviewer's decision and rating editable in place (server/routes/compare.py).
import { $, esc, toast } from "../common/dom.js";

const REC = { "Strong Hire": 6, "Hire": 5, "Lean Hire": 4, "Lean No Hire": 3, "No Hire": 2, "Insufficient Evidence": 1 };
const STATUS = [["new", "Not decided"], ["shortlisted", "★ Shortlisted"], ["rejected", "✗ Rejected"]];
const LINK = { registered: "details given", started: "in progress", finished: "finished", abandoned: "didn't finish" };
let data = null, sort = { key: "overall", asc: false };

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

const params = new URLSearchParams(location.search);
const roleKey = (r) => JSON.stringify([r.role_title || "", r.company || ""]);

async function loadRoles() {
  const roles = await api("/api/compare/roles");
  $("#role").innerHTML = roles.map((r) => `<option value='${esc(roleKey(r))}'>${esc(r.role_title || "(no role)")}${r.company ? " · " + esc(r.company) : ""} (${r.n})</option>`).join("");
  return roles;
}

async function load(q) {
  data = await api("/api/compare?" + new URLSearchParams(q));
  $("#role").value = roleKey(data);
  history.replaceState(null, "", "/compare?" + new URLSearchParams({ role: data.role_title, company: data.company }));
  $("#rubric").innerHTML = data.rubric.length
    ? "Rubric: " + data.rubric.map((r) => `<span title="strong = ${esc(r.good)}"><b>${esc(r.name)}</b> ×${r.weight}</span>`).join(" · ")
    : "No rubric for this role: each scorecard chose its own competencies.";
  draw();
}

const val = (row, key) => {
  if (key === "name") return row.name.toLowerCase();
  if (key === "recommendation") return REC[row.recommendation] || 0;
  if (key === "status") return { shortlisted: 2, new: 1, rejected: 0 }[row.decision.status];
  if (key === "rating") return row.decision.rating || 0;
  if (key.startsWith("c:")) return row.competencies[key.slice(2)] ?? -1;
  if (key === "flag_total") return row.flag_total + row.ai_likely;
  const v = row[key]; return v == null ? -1 : v;
};

function draw() {
  const show = $("#show").value;
  const rows = data.rows.filter((r) => show === "all" || (show === "open" ? r.decision.status !== "rejected" : r.decision.status === show));
  rows.sort((a, b) => { const x = val(a, sort.key), y = val(b, sort.key); return (x < y ? -1 : x > y ? 1 : 0) * (sort.asc ? 1 : -1); });
  $("#count").textContent = `${rows.length} of ${data.rows.length} candidates`;
  const comps = data.competencies;
  const best = {};                                       // the top value per numeric column (bold)
  for (const k of ["overall", "technical", "avg_grade", ...comps.map((c) => "c:" + c)]) {
    const vals = rows.map((r) => val(r, k)).filter((v) => v >= 0);
    if (vals.length > 1) best[k] = Math.max(...vals);
  }
  const th = (key, label, title = "") => `<th data-key="${esc(key)}" title="${esc(title)}" class="${sort.key === key ? "sorted" + (sort.asc ? " asc" : "") : ""}">${esc(label)}</th>`;
  const num = (key, v, extra = "") => `<td class="num${best[key] != null && v === best[key] ? " best" : ""}">${v == null || v < 0 ? '<span class="muted">—</span>' : esc(v) + extra}</td>`;
  $("#grid").innerHTML = `<tr>${th("name", "Candidate")}${th("status", "Decision")}${th("rating", "Yours", "your own rating")}
      ${th("overall", "Overall", "scorecard, 0-100")}${th("recommendation", "Recommendation")}${th("technical", "Technical", "1-5, with the estimated level")}
      ${comps.map((c) => th("c:" + c, c, data.rubric.find((r) => r.name === c)?.good || "")).join("")}
      ${th("avg_grade", "Answers", "average grade of the main answers (1-5), answered of asked")}${th("flag_total", "Integrity", "flags worth a look")}<th>Tags · note</th></tr>` +
    rows.map((r) => `<tr class="${r.decision.status}" data-id="${r.id}">
      <td><a href="/?sid=${r.id}" title="${esc([...r.strengths.map((s) => "+ " + s), ...r.weaknesses.map((w) => "− " + w)].join("\n"))}">${esc(r.name)}</a>
        <div class="muted">#${r.id} · ${r.source === "link" ? "🔗 " + esc(LINK[r.link_status] || r.link_status) : "added here"} · ${new Date(r.created_at * 1000).toLocaleDateString()}</div></td>
      <td><select name="status">${STATUS.map(([v, l]) => `<option value="${v}"${r.decision.status === v ? " selected" : ""}>${l}</option>`).join("")}</select></td>
      <td><select name="rating"><option value="0">—</option>${[1, 2, 3, 4, 5].map((n) => `<option value="${n}"${r.decision.rating === n ? " selected" : ""}>${"★".repeat(n)}</option>`).join("")}</select></td>
      ${r.overall == null ? '<td class="num muted" colspan="2">not scored yet</td>' : num("overall", r.overall) + `<td>${esc(r.recommendation)}<div class="muted">${esc(r.confidence)} confidence</div></td>`}
      ${num("technical", r.technical, r.level ? ` <span class="muted">${esc(r.level)}</span>` : "")}
      ${comps.map((c) => num("c:" + c, r.competencies[c] ?? -1)).join("")}
      ${num("avg_grade", r.avg_grade, ` <span class="muted">${r.answered}/${r.asked}</span>`)}
      <td>${r.flag_total || r.ai_likely ? `<span class="flags">${[...Object.entries(r.flags).map(([k, n]) => `${esc(k)} ${n}`), r.ai_likely ? `${r.ai_likely} answer${r.ai_likely > 1 ? "s" : ""} likely AI` : ""].filter(Boolean).join(", ")}</span>` : '<span class="muted">none</span>'}
        ${r.glances ? `<div class="muted">${r.glances} glance${r.glances > 1 ? "s" : ""}</div>` : ""}</td>
      <td><span class="tags">${r.decision.tags.map((t) => `<span>${esc(t)}</span>`).join("")}</span>${r.decision.note ? `<div class="muted">${esc(r.decision.note)}</div>` : ""}</td>
    </tr>`).join("");
}

$("#grid").addEventListener("click", (e) => {
  const h = e.target.closest("th[data-key]"); if (!h) return;
  sort = { key: h.dataset.key, asc: sort.key === h.dataset.key ? !sort.asc : h.dataset.key === "name" };
  draw();
});
$("#grid").addEventListener("change", async (e) => {
  const el = e.target, tr = el.closest("tr[data-id]"); if (!tr || !el.name) return;
  const row = data.rows.find((r) => String(r.id) === tr.dataset.id);
  try {
    row.decision = await api(`/api/sessions/${row.id}/decision`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [el.name]: el.name === "rating" ? +el.value : el.value }) });
    draw(); toast("Saved.");
  } catch (err) { toast("⚠ " + err.message, 8000); }
});
$("#show").onchange = draw;
$("#role").onchange = () => { const [role, company] = JSON.parse($("#role").value); load({ role, company }).catch((e) => toast("⚠ " + e.message, 8000)); };

(async () => {
  try {
    const roles = await loadRoles();
    if (params.get("sid")) await load({ sid: params.get("sid") });
    else if (params.has("role")) await load({ role: params.get("role"), company: params.get("company") || "" });
    else if (roles.length) await load({ role: roles[0].role_title, company: roles[0].company });
    else $("#grid").innerHTML = '<tr><td class="muted">No interviews yet.</td></tr>';
  } catch (e) { toast("⚠ " + e.message, 8000); }
})();
