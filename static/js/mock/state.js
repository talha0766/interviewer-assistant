// Shared state of the mock interview page.
import { pageSid } from "../common/dom.js";

export const SID = pageSid();
// Server info for the 3D interviewers: { names: {avatarsdk: "Daniel", ...}, kokoro: true if the server has the voice }
export const AV3D = JSON.parse(document.getElementById("av3d").textContent);
export const BOT = document.body.dataset.bot === "1";   // this page is running inside the Attendee meeting bot
// a candidate's own interview (/interview/<sid>, from an interview link): settings come from the link, no admin parts
export const CANDIDATE = document.body.dataset.candidate === "1";

export const SILENCE_RMS = 0.015;    // mic level that counts as speech
export const MAX_ANSWER_SEC = 240;   // hard stop for one answer (coding problems: 30 minutes)
export const LEADS = ["", "Okay. ", "Thanks. ", "Got it. ", "Alright. ", "Thank you. "];
export const FOLLOW_LEADS = ["", "Follow-up on that: ", "Let me dig into that a little. "];

// data      = GET /api/sessions/<SID>          mic/micAn/micCtx = microphone stream, analyser, audio context
// t0        = transcript clock origin (ms)     running/stop/single = a run is going / asked to stop / one question only
// answered  = answers graded this run          n = question number shown on feedback cards
// finish    = ends the current answer (listen) choose = picks Next / Try again (feedback)
// hush      = bumped to cut speech off         ttsCache/ttsFails/warned3d = voice bookkeeping
export const S = { data: null, mic: null, micAn: null, micCtx: null, t0: 0, running: false, stop: false, single: false,
                   answered: 0, n: 0, finish: null, choose: null, ttsCache: new Map(), ttsFails: 0, warned3d: false, hush: 0,
                   preRoll: null,   // the recording started when they cut in (listen.js bargeIn)
                   qNo: 0 };        // questions asked so far, follow-ups and checks included (as the report numbers them)

export const clock = () => (Date.now() - S.t0) / 1000;
// continue the transcript clock after what's already there
export const continueClock = () => { S.t0 = Date.now() - Math.max(0, ...S.data.segments.map((s) => s.t_start + 5)) * 1000; };
