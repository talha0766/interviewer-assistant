// "✓ Finish & build report": everything an interview's report needs, brought up to date in one go, then the report
// downloaded. Each step shows ✓ / ✗ as it goes; a failed step doesn't stop the others (the scorecard and summary
// still use whatever notes, coverage and claims there are).
import { api } from "../common/api.js";
import { $, esc } from "../common/dom.js";
import { refresh } from "./sessions.js";
import { state } from "./state.js";

const STEPS = [
  ["notes", "Notes"],
  ["coverage", "Coverage"],
  ["claims", "Claims"],                  // before the scorecard, so it weighs them
  ["evaluate", "Scorecard"],
  ["summary", "Summary"],
];

function draw(status) {
  $("#finishLog").innerHTML = STEPS.map(([k, label]) => {
    const st = status[k] || {};
    const icon = st.ok === true ? "✓" : st.ok === false ? "✗" : st.running ? "…" : "·";
    return `<span class="step ${st.ok === false ? "bad" : st.ok ? "good" : ""}" title="${esc(st.msg || "")}">${icon} ${label}</span>`;
  }).join("") + (status.report ? `<span class="step good">✓ Report downloaded</span>` : "") +
    (status.note ? `<div class="hint">${esc(status.note)}</div>` : "");
}

async function finish(btn) {
  const sid = state.sid, status = {};
  btn.disabled = true; $("#finishLog").classList.remove("hidden");
  try {
    for (const [k] of STEPS) {
      status[k] = { running: true }; draw(status);
      try {
        const r = await api(`/api/sessions/${sid}/${k}`, { json: k === "evaluate" ? { if_stale: true } : {} });   // (the scorecard: only if something new happened since it was made)
        if (k === "evaluate" && r.waiting) {            // answers kept while Gemini was busy (services/deferred.py)
          status[k] = { ok: false, msg: "still grading kept answers" };
          status.note = `${r.waiting} answer${r.waiting > 1 ? "s" : ""} kept while Gemini was busy ${r.waiting > 1 ? "are" : "is"} still being graded. ` +
            "The scorecard will be made by itself once they're done; press Finish again then for the summary and report.";
          draw(status); await refresh(); return;
        }
        status[k] = { ok: true };
      } catch (e) {
        status[k] = { ok: false, msg: e.message };
      }
      draw(status);
    }
    await refresh();
    if (status.evaluate?.ok) {                           // the report (it reads the scorecard, summary, integrity…)
      const a = Object.assign(document.createElement("a"), { href: `/api/sessions/${sid}/report.md`, download: "" });
      document.body.appendChild(a); a.click(); a.remove();
      status.report = true;
    } else status.note = "The scorecard failed (hover the ✗ for why), so no report was downloaded. Try again in a minute.";
    draw(status);
    document.querySelector('.tabs[data-group="right"] button[data-tab="e"]')?.click();   // show the scorecard
  } finally { btn.disabled = false; }
}

export function wireFinish() {
  $("#finishBtn").onclick = (e) => finish(e.currentTarget);
}
