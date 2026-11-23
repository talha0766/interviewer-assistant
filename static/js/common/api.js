// Calls to the Flask API. api(path, {json}) POSTs JSON (or use method/body yourself); returns parsed JSON,
// throws Error(server's "error" message) on a non-2xx reply.
export async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { "Content-Type": "application/json" }; o.method ||= "POST"; delete o.json; }
  const r = await fetch(path, o);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.error || r.statusText), { status: r.status });
  return body;
}

// POST JSON, get the raw Response back (audio endpoints). Throws on a non-2xx reply.
export async function postRaw(path, json) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(json) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r;
}

export const getSession = (sid) => api(`/api/sessions/${sid}`);
export const markAsked = (qid, asked = true) => api(`/api/questions/${qid}/asked`, { json: { asked } });
export const gradeQuestion = (qid) => api(`/api/questions/${qid}/evaluate`, { json: {} });
