// Everything the workspace page knows right now. One shared object, imported by every workspace module.
export const state = {
  sid: null,          // open interview id
  data: null,         // GET /api/sessions/<sid>: session, documents, questions, segments, notes, skills, ...
  currentQ: null,     // question id last marked "Ask now"
  lastFollowup: 0,    // ms timestamp of the last follow-up generation (auto follow-ups wait 30 s)
  recorders: [], streams: [], display: null, t0: 0, timer: null, poll: null, pending: 0, uploadPoll: null,
};
