// Small DOM and formatting helpers used by every page.
export const $ = (s) => document.querySelector(s);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const mmss = (t) => `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
export const li = (arr, cls = "") => (arr || []).map((x) => `<li class="${cls}">${esc(x)}</li>`).join("");
export const pick = (a) => a[Math.floor(Math.random() * a.length)];
export const dots = (n) => "●".repeat(n) + "○".repeat(5 - n);
export const show = (ids, on) => ids.forEach((id) => $("#" + id).classList.toggle("hidden", !on));

// The page's interview id, from <body data-sid="...">
export const pageSid = () => Number(document.body.dataset.sid);

// A short message in the header's #toast, cleared after ms.
export function toast(msg, ms = 3500) {
  const t = $("#toast"); if (!t) return;
  t.textContent = msg; clearTimeout(t._h); t._h = setTimeout(() => (t.textContent = ""), ms);
}

// Runs fn with the button disabled and showing "Working…"; errors become a toast.
export async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = "Working…";
  try { await fn(); } catch (e) { toast("⚠ " + e.message, 8000); } finally { btn.disabled = false; btn.textContent = label; }
}

// localStorage that never throws (private mode, blocked storage).
export const store = {
  get(key, fallback = null) { try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} },
};
