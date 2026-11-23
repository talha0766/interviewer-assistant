// The controls window's "Integrity checks" panel: whether the meeting video and the candidate's camera link are being
// watched, what they see right now, and the latest flags (server/services/integrity.py merges the two).
import { $, esc, mmss, store } from "../common/dom.js";

const LABEL = {
  face_missing: "No face", multiple_faces: "More than one person", looking_away: "Looking away", glance: "Glance",
  camera_covered: "Camera dark", phone: "Phone in view", other_person: "Another person (body)", second_monitor: "Second monitor", camera_stopped: "Camera link stopped",
  meeting_video_off: "Not visible in the meeting (camera still sees them)", camera_elsewhere: "Camera link sees no one (meeting does)",
  phone_not: "Not a phone (Gemini checked)", people_not: "Not another person (Gemini checked)",
  left_page: "Left the page", copied: "Copied text", pasted: "Pasted text", left_fullscreen: "Left full screen",
  devtools: "Developer tools", no_camera: "No camera", pasted_answer: "Answer pasted in", outside_help: "Likely outside help",
  other_voice: "Another voice / whispering", typing: "Typing while answering", reading: "Sounds read out", ai_like: "Sounds AI-written",
};
const SRC = { meeting: "meeting", camera: "camera", audio: "voice", browser: "page", answer: "answer" };
const label = (k, dir) => (LABEL[k] || k) + (dir ? ` (${dir})` : "");

function pill(el, text, cls) { el.textContent = text; el.className = "pill " + (cls || ""); }

function render(d) {
  const m = d.sources.meeting, c = d.sources.camera;
  pill($("#igMeet"), m.state === "on" ? `meeting video ✓${m.info.faces !== undefined ? ` · ${m.info.faces} face${m.info.faces === 1 ? "" : "s"}` : ""}${m.info.ignored ? " (+ interviewer, ignored)" : ""}`
                   : m.state === "lost" ? "meeting video stopped" : "meeting video: not watched", m.state === "on" ? "live" : "");
  pill($("#igCam"), c.state === "on" ? `camera link ✓${c.info.second_monitor ? " · 2 screens" : ""}${c.info.phone >= 0.3 ? ` · phone? ${Math.round(c.info.phone * 100)}%` : ""}`
                   : d.ended && c.state !== "off" ? "camera link: off (interview ended)"
                   : c.state === "lost" ? "⚠ camera link stopped" : d.link ? "camera link: not opened yet" : "camera link: not sent",
       c.state === "on" ? "live" : c.state === "lost" ? "warn" : "");
  const now = [...m.active.map((a) => ({ ...a, src: "meeting" })), ...c.active.map((a) => ({ ...a, src: "camera" }))];
  $("#igNow").innerHTML = now.length ? "Now: " + now.map((a) => `<b>${esc(label(a.kind, a.dir))}</b> ${Math.round(a.for)} s · ${SRC[a.src]}`).join(" &nbsp; ") : "";
  $("#igSnaps").innerHTML = (d.snapshots || []).slice().reverse().map((x) =>
    `<a href="/api/integrity/snapshot/${encodeURIComponent(x.name)}" target="_blank" title="${mmss(x.t)} · ${x.kind === "phone" ? `phone ${Math.round(x.score * 100)}% sure` : x.kind === "phone_maybe" ? `maybe a phone, ${Math.round(x.score * 100)}% (not flagged)` : `${x.score} people`} · ${x.src || "camera"}${x.checked === false ? ` · Gemini: not so (${x.what || ""})` : x.checked ? " · Gemini: yes" : ""}">`
    + `<img src="/api/integrity/snapshot/${encodeURIComponent(x.name)}" alt="${x.kind} snapshot"${x.checked === false ? ' class="rejected"' : ""}></a>`).join("");
  const g = d.counts.glance || 0;
  $("#igList").innerHTML = (d.spots || []).map((x) => `<li><b class="ig-both">👁 ${x.n}× to the same spot</b> ${esc(x.text)}`
      + ` <span class="hint">· ${SRC[x.src]}</span></li>`).join("") +
    (g ? `<li class="hint">${g} short glance${g === 1 ? "" : "s"} away so far</li>` : "") +
    d.recent.slice().reverse().map((e) => `<li><span class="hint">${mmss(e.t)}</span> ${esc(label(e.kind, e.dir))}`
      + ` <span class="hint">· ${SRC[e.src]}${e.dur ? ` · ${e.dur} s` : ""}</span>${e.confirmed ? ' <b class="ig-both">✓ both</b>' : ""}</li>`).join("");
}

export function startIntegrityPanel(sid) {
  const pub = $("#igPublic");
  pub.value = store.get("mockSettings", {})?.botPublic || "";
  $("#igLink").onclick = async () => {
    $("#igNote").textContent = "";
    try {
      const r = await fetch(`/api/integrity/${sid}/link`, { method: "POST", headers: { "Content-Type": "application/json" },
                                                           body: JSON.stringify({ public_url: pub.value.trim() }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.statusText);
      await navigator.clipboard.writeText(j.url).catch(() => {});
      $("#igNote").innerHTML = `Copied. Paste it in the meeting chat or the invite. The candidate sees what is checked and agrees first.<br><code>${esc(j.url)}</code>`;
    } catch (e) { $("#igNote").textContent = "⚠ " + e.message; }
  };
  // every 2 s while something is being watched, every 15 s otherwise
  let busy = false;
  const poll = async () => {
    try {
      const r = await fetch(`/api/integrity/${sid}`);
      if (r.ok) { const d = await r.json(); render(d); busy = Object.values(d.sources).some((s) => s.state !== "off"); }
    } catch {}
    setTimeout(poll, busy ? 2000 : 15000);
  };
  poll();
}
