// The interview itself: intro, each question with answers / retries / follow-ups, coding problem, wrap-up.
import { toggleCameraView } from "./devices.js";
import { controlsClick, hooks, openControls, waitForStart } from "./remote.js";
import { api } from "../common/api.js";
import { $, pick, show, toast } from "../common/dom.js";
import { renderFinal, showFeedback } from "./feedback.js";
import { av, interviewerName } from "./interviewer.js";
import { choose, ensureMic, listen } from "./listen.js";
import { cfg, saveSettings } from "./settings.js";
import { CANDIDATE, FOLLOW_LEADS, LEADS, S, SID, clock, continueClock } from "./state.js";
import { allMain, caption, load, mainQueue, problemShown, renderQuestions, setStatus, showProblem } from "./ui.js";
import { prefetch, prefetchQuestion, say, voiceParams } from "./voice.js";
import { integrityEnd, integrityStart, integrityStop } from "./integrity.js";
import { answerSignals, cameraReady, resetAnswerSignals, stopCandidateChecks } from "./candidate_checks.js";

const newCodingProblem = () => api(`/api/mock/${SID}/coding`, { json: { difficulty: cfg().codingLevel, focus: cfg().focus } });

// A candidate's page, before Start: the intro's voice and the first question's are made while they get ready,
// so the interviewer speaks the moment they press Start.
export async function warmUp() {
  try {
    await load();
    prefetch(introText(cfg().count));
    if (cfg().warmup) prefetch(WARMUP_Q);
    for (let i = 0; i < 40 && !S.running; i++) {        // the first question is made when they agreed: wait for it
      const q = mainQueue().find((x) => !x.coding);
      if (q) return prefetchQuestion(q, "");
      await new Promise((r) => setTimeout(r, 2000));
      await load();
    }
  } catch {}
}

function introText(count) {
  const s = S.data.session, name = interviewerName(), role = (s.role_title || "").trim();
  return `Hi${name ? `, I'm ${name}` : ""}. Thanks for making the time today. I'll be interviewing you for the ${role ? role + (/\brole$/i.test(role) ? "" : " role") : "role"}` +
    `${s.company ? " at " + s.company : ""}. I have ${count} question${count > 1 ? "s" : ""} for you` +
    `${cfg().coding ? ", and then a short coding problem" : ""}. ` +
    (cfg().meeting
      ? `Take your time, and when you've finished an answer, just pause for a few seconds and I'll move on. Let's begin.`
      : `Take your time, and when you've finished an answer, ${cfg().silence ? "just pause, or" : ""} press Done. ` +
        `You can also type your answer in the box under me. Let's begin.`)
    + (cfg().warmup ? " First, a quick warm-up question. It isn't scored, it's just to get comfortable." : "");
}

// The warm-up: one easy question before the real ones. Not recorded, transcribed or graded; it lets the candidate
// get used to answering, and the page checks the microphone picks them up (the server only hears how it went).
const WARMUPS = ["How's your day going so far?", "What have you been working on lately, in a sentence or two?",
                 "Where are you joining from today?"];
const WARMUP_Q = pick(WARMUPS);
async function warmupQuestion() {
  const t0 = Date.now();
  let r = null, tries = 0, again = 0;
  await say(WARMUP_Q);
  while (!S.stop) {
    tries++;
    r = await listen(false);
    if (r.kind === "end") return;
    if (r.kind === "repeat" && again++ < 2) { tries--; await say(WARMUP_Q); continue; }
    if (r.spoke || r.typed || r.kind === "skip" || tries >= 2) break;
    await say(cfg().meeting ? "Hmm, I didn't hear anything. Could you check your microphone isn't muted, and say a few words?"
                            : "Hmm, I didn't hear anything. Could you check your microphone, and say a few words? You can also type in the box under me.");
  }
  $("#typed").value = "";
  if (CANDIDATE) resetAnswerSignals();                 // anything copied or pasted during it doesn't count against Q1
  api(`/api/mock/${SID}/warmup`, { json: { spoke: !!r?.spoke, typed: !!r?.typed, skipped: r?.kind === "skip", tries,
                                           seconds: (Date.now() - t0) / 1000 } }).catch(() => {});
  if (S.stop) return;
  await say(r?.spoke ? pick(["Thanks, I can hear you clearly.", "Great, that came through fine."]) + " Now, the first question."
          : r?.typed ? "Thanks, got that. Now, the first question."
          : r?.kind === "skip" ? "Sure. Let's go to the first question."
          : cfg().meeting ? "I still can't hear you, but let's carry on. Let me know if you'd like me to repeat anything."
          : "I still can't hear you. You can type your answers in the box under me instead. Now, the first question.");
}

// ▶ Start interview: the full run.
export async function start() {
  if (S.running || (CANDIDATE && !cameraReady())) return;   // a link that requires the camera: not without it
  $("#startBtn").disabled = true;
  if (!(await ensureMic())) { $("#startBtn").disabled = false; return; }
  if (cfg().meeting) {
    // Chrome's "choose what to share" window belongs to this tab, so the controls open only after it:
    // the click on Start is used up by then, so a fresh click opens them (pop-ups need one).
    // (The bot has no one at its page: its controls are opened on the mock page that sent it.)
    if (!cfg().bot && !openControls(true)) await controlsClick();
    toggleCameraView(true);                  // the candidate sees this tab when it is presented: interviewer only
    if (!cfg().bot) {                        // time to send the camera link and check they're ready
      integrityStart(true);                  // the meeting video check runs while waiting, so you can see it works
      setStatus("Ready. Send the candidate's camera link if you like, then press ▶ Start in the controls window.");
      const shareEnded = new Promise((r) => S.mic?.getAudioTracks()[0]?.addEventListener("ended", () => r("ended")));
      if ((await Promise.race([waitForStart(), shareEnded])) === "ended") {   // stopped sharing / meeting tab closed
        hooks.start = null; integrityStop();
        setStatus("Stopped: the meeting tab isn't shared any more. Press ▶ Start interview to begin again.");
        $("#startBtn").disabled = false;
        return;
      }
      setStatus("");
    }
  }
  beginRun(false);
  integrityStart();                          // integrity checks from now: the meeting tab's picture + the camera link
  api(`/api/mock/${SID}/round`, { json: {} }).catch(() => {});   // a new round: its scorecard compares with earlier ones
  if (cfg().feedback === "end") $("#feedback").classList.add("hidden");
  $("#feedback").innerHTML = "";

  // End interview (or the meeting tab closing) while getting ready: stop here instead of starting anyway
  const endedEarly = () => { if (!S.stop) return false; setStatus("Interview ended before it began."); reset(); return true; };
  await load();
  if (endedEarly()) return;
  continueClock();
  const talk = () => mainQueue().filter((q) => !q.coding);
  const count = cfg().count;
  // The interview begins at once: the intro is spoken while the first question is still being prepared (it
  // usually is ready by now: the server starts on it when the candidate agrees), and each later question is
  // fetched when it's needed, so a slow or busy Gemini never holds up the start.
  const used = new Set();
  const take = (q) => { if (q) used.add(q.id); return q || null; };
  const fresh = () => talk().find((q) => !used.has(q.id));
  async function nextQuestion(waitMsg) {               // the next unasked question, waiting for it if need be
    let q = fresh();
    if (!q) { await load().catch(() => {}); q = fresh(); }
    if (!q && !S.stop) {
      if (waitMsg) { av.setState("thinking"); setStatus(waitMsg); }
      try {
        await api(`/api/sessions/${SID}/questions`, { json: { count: Math.max(1, count - used.size), focus: cfg().focus, if_empty: true, exclude: [...used] } });
        await load(); q = fresh();
      } catch (e) { toast("⚠ " + e.message, 9000); }
    }
    return take(q);
  }
  const firstP = nextQuestion("");                     // (quietly: the intro is being spoken meanwhile)
  // coding problem last: reuse an unasked one, or have Gemini write one while the spoken questions run
  let codingQ = cfg().coding ? mainQueue().find((q) => q.coding) || null : null;
  const codingP = cfg().coding && !codingQ
    ? newCodingProblem().catch((e) => { toast("⚠ Couldn't prepare the coding problem: " + e.message, 9000); return null; })
    : null;
  const leads = Array.from({ length: count }, (_, i) => (i ? pick(LEADS) : ""));
  const spokenText = (q, lead) => lead + (q.spoken || q.question);
  const ahead = (p, i) => p.then((q) => { prefetchQuestion(q, leads[i]); return q; });   // its voice, made ahead
  const settle = async (p, msg, lines = HOLD_NEXT) => {   // the promise's value; a "one moment" only if it's slow
    const WAIT = {}, v = await Promise.race([p, new Promise((r) => setTimeout(() => r(WAIT), 300))]);
    if (v !== WAIT) return v;
    av.setState("thinking"); setStatus(msg);
    const stop = holdOn(lines, [1200, 20000]);         // said aloud too, not only on screen
    try { return await p; } finally { await stop(); }
  };
  av.react?.({ mood: "happy", gesture: "handup" });   // 3D: a friendly wave hello
  const introSpoken = say(introText(count));          // queues the intro's sentences first...
  [HOLD_FIRST[0], HOLD_NEXT[0], HOLD_CODING[0], HOLD_ANSWER[0], THEIRS_ASK].forEach((a) => prefetch(a));   // (short lines, ready for later)
  const first = ahead(firstP, 0);                      // ...then question 1 behind them
  await introSpoken;
  if (endedEarly()) return;
  if (cfg().warmup) { await warmupQuestion(); if (endedEarly()) return; }
  let q = await settle(first, "One moment, I'm getting the first question ready…", HOLD_FIRST);
  // not ready (the AI busy, a dropped connection): try again rather than ending the interview a few seconds in
  // (that also switched the candidate's camera checks off while the page seemed to carry on)
  for (let tries = 0; !q && tries < 3 && !S.stop; tries++) {
    await new Promise((ok) => setTimeout(ok, 8000));
    q = await settle(nextQuestion(""), "Still getting the first question ready…", HOLD_FIRST);
  }
  if (endedEarly()) return;
  if (!q) {
    await say("I'm sorry, I'm having trouble getting the questions ready. Please try again in a few minutes.").catch(() => {});
    toast("⚠ Couldn't prepare the questions. Please try again in a minute.", 9000); return reset();
  }

  if (cfg().cover) await coveredRun([q]);
  else {
    // exactly the number of questions the intro promised: one they couldn't answer still counts (an extra one in
    // its place made it "the fourth question" after "I have 3 questions for you")
    for (let i = 0; i < count && q && !S.stop; i++) {
      const nextP = i + 1 < count ? ahead(nextQuestion(""), i + 1) : null;   // the next one, while this one runs
      const out = await askThread(q, leads[i], 0);
      if (out === "unanswered" && nextP) leads[i + 1] = pick(["Here's a different one. ", "Let's try another one. "]);
      q = nextP && !S.stop ? await settle(nextP, "One moment…") : null;
    }
  }
  if (!S.stop && cfg().coding) {
    if (!codingQ && codingP) {
      av.setState("thinking"); setStatus("Preparing the coding problem…");
      const stop = holdOn(HOLD_CODING, [300, 20000]);
      codingQ = await codingP;
      if (!codingQ && !S.stop) codingQ = await newCodingProblem().catch(() => null);   // once more (the server has built-in ones)
      await stop();
    }
    const how = cfg().meeting ? "The problem is on my screen. Write your solution in your own editor and share your " +
      "screen, or paste your code into the chat, and talk me through it. Tell me when you're done. " : "";
    if (codingQ && !S.stop) await askThread(codingQ, "Now let's do a coding problem. " + how, 0);
  }
  await lateCheck();
  await wrapUp();
}

// said aloud while something slow runs (the first line, then the second if it's still slow), so the interviewer
// doesn't sit in silence
const HOLD_FIRST = ["Give me just a moment to pull up the first question.", "Sorry, this is taking a little longer than usual. Thanks for bearing with me."];
const HOLD_NEXT = ["One moment.", "Sorry, just a little longer."];
const HOLD_CODING = ["Give me a moment to pull up the coding problem.", "Sorry, it's taking a little longer than usual. Nearly there."];
const PROBE_REPLY = new Set(["clarify", "repeat", "dont_know", "meta", "check"]);   // remarks mid-coding worth answering
const HOLD_RETRY = ["Sorry, the connection seems a bit slow. Bear with me a moment.",
                    "Still working on it. Thanks for your patience.", "Almost there, just a little longer."];
const HOLD_ANSWER = ["Give me a second.", "Sorry, this is taking me a little longer than usual."];
// Only when hearing an answer is really slow (8 s): a quick "Okay." / "Right." on every reply played before she
// knew what she'd say ("Okay." then "Please continue.", "Right." then a rewording) and sounded mechanical.
const holdAnswer = () => holdOn(HOLD_ANSWER, [8000, 20000]);
// Something said right before listening: the candidate can cut in (cfg().interrupt), and she stops to listen.
// Not while a coding problem is on screen (keyboard noise; they're writing).
// (during a coding problem too: the bar is higher there, for the keyboard; see listen.js bargeIn)
const ask = (text) => say(text, { interruptible: true, coding: problemShown() });

// Says lines[i] after at[i] ms unless stopped first. -> stop(): cancels the rest and waits for a line in progress.
function holdOn(lines, at) {
  let speaking = null;
  const timers = at.map((ms, i) => setTimeout(() => { if (!S.stop && lines[i]) speaking = say(lines[i]); }, ms));
  return async () => { timers.forEach(clearTimeout); if (speaking) await speaking.catch(() => {}); };
}
// (not naming the requirement: its wording is the job post's, "I'd also like to hear about Strong programming skills")
const REQ_LEADS = [() => "Next question. ", () => "Let's switch to something different. ", () => "Okay, moving on. "];

// "Follow the job requirements" on: after each question (and its follow-ups) the interviewer asks the server what
// to ask next. The server checks the coverage tracker: an untested must-have requirement first (a prepared
// question that tests it, or a new one written for it), otherwise the next prepared question.
async function coveredRun(queue) {
  const asked = [];
  let replacing = false;
  for (let i = 0; i < cfg().count && !S.stop; i++) {
    let next = { question: queue[0] };                 // the first question: nothing answered yet, use the plan
    if (i || replacing) {
      av.setState("thinking"); setStatus("Deciding what to ask next…"); caption("");
      const stop = holdOn(HOLD_NEXT, [1500, 20000]);
      next = await api(`/api/mock/${SID}/next`, { json: { asked } })
        .catch(() => ({ question: mainQueue().find((q) => !q.coding && !asked.includes(q.id)) }));   // fall back to the plan
      await stop();
      if (replacing && (!next?.question || next.done)) next = { question: await anotherQuestion(asked) };
    }
    if (S.stop || !next?.question || next.done) break;
    asked.push(next.question.id);
    const lead = replacing ? pick(["Here's a different one. ", "Let's try another one. "])
      : (i ? pick(LEADS) : "") + (next.new && next.requirement ? pick(REQ_LEADS)(next.requirement) : "");
    replacing = false;
    const out = await askThread(next.question, lead, 0);
    load().catch(() => {});                            // refresh the question list + coverage line
    replacing = out === "unanswered";                  // (the next one is "a different one"; it still counts: no extras)
  }
}

// One more question that isn't in `asked` (prepared ones first, else Gemini writes one). -> question or null
async function anotherQuestion(asked) {
  await load().catch(() => {});
  let q = mainQueue().find((x) => !x.coding && !asked.includes(x.id));
  if (q) return q;
  try {
    await api(`/api/sessions/${SID}/questions`, { json: { count: 1, focus: cfg().focus, if_empty: true, exclude: asked } });
    await load();
    q = mainQueue().find((x) => !x.coding && !asked.includes(x.id));
  } catch (e) { toast("⚠ " + e.message, 9000); }
  return q || null;
}

function beginRun(single) {
  saveSettings();
  Object.assign(S, { running: true, stop: false, answered: 0, n: 0, qNo: 0, single });
  $("#settings").open = false;
  show(["startBtn"], false); show(["endBtn"], true); $("#startBtn").disabled = false;
  $("#endBtn").textContent = single ? "Stop" : "End interview";
  $("#nextBtn").firstChild.textContent = single ? "Finish " : "Next question →";
  renderQuestions();
}

// ▶ Answer in the Questions list: just that question (plus follow-ups), feedback, no intro or scorecard.
export async function practiseOne(id, n) {
  if (S.running) return;
  const q = S.data.questions.find((x) => x.id === id);
  if (!q || !(await ensureMic())) return;
  beginRun(true);
  $("#feedback").classList.remove("hidden");
  $("#feedback").querySelector(".empty")?.remove();
  continueClock();
  S.n = n - 1;  // askThread counts it, so the feedback card says Q<n>
  await askThread(q, "", 0);
  show(["doneBtn", "repeatBtn", "skipBtn", "nextRow"], false);
  setStatus(S.answered ? "Done. Pick another question, or start the full interview." : "Stopped.");
  reset();
}

// Sends one answer for grading. -> the server's {answer, typed, evaluation, attempt}
// A short remark while the answer is still being recorded: judged only (nothing stored). -> {turn, said} or null
function peekRemark(stored, blob, offset) {
  const fd = new FormData();
  fd.append("question_id", stored.id); fd.append("partial", "1"); fd.append("peek", "1");
  fd.append("offset", offset ?? clock());
  fd.append("audio", blob, "answer.webm");
  const vp = voiceParams();
  if (vp) fd.append("voice", JSON.stringify(vp));
  return api(`/api/mock/${SID}/answer`, { method: "POST", body: fd });
}

function submitAnswer(stored, r, partial = false, depth = 0) {
  const fd = new FormData();
  if (r.spoke || (!r.typed && r.blob?.size)) fd.append("audio", r.blob, "answer.webm");   // (meter missed a quiet voice: still sent)
  if (r.typed && !partial) fd.append("typed", r.typed);   // code in progress stays in the box until Done
  if (partial) fd.append("partial", "1");
  fd.append("question_id", stored.id); fd.append("offset", r.offset);
  if (cfg().cover) fd.append("cover", "1");              // coverage-driven: refresh coverage after each answer
  if (r.latency !== undefined) { fd.append("latency", r.latency.toFixed(1)); fd.append("duration", r.duration.toFixed(1)); }
  if (CANDIDATE && !partial) fd.append("browser", JSON.stringify(answerSignals()));
  const vp = voiceParams();                              // the server starts the reply's / follow-up's voice
  if (vp) fd.append("voice", JSON.stringify(vp));        // as soon as it's written
  if (depth < cfg().follow) fd.append("follow_ok", "1");
  // a screening (feedback comes at the end): the reply comes as soon as the answer is heard, graded afterwards
  if (CANDIDATE && !partial) fd.append("fast", "1");
  if (!S.single) fd.append("plan", JSON.stringify({ n: S.n, of: cfg().count, coding: !!cfg().coding, now_coding: !!stored.coding }));
  return api(`/api/mock/${SID}/answer`, { method: "POST", body: fd }).then((res) => {
    if (CANDIDATE && res?.evaluation) resetAnswerSignals();   // graded: the next answer starts afresh
    return res;
  });
}

// 3D: the interviewer's reaction to an answer. The model that heard it picks one (res.emote: nod, smile, thinking,
// thumbup...); a screening never shows one that gives the grade away (avatar_th.js emote). With none picked: in
// practice, a thumbs-up for a strong answer; in a screening, nothing.
function reactTo(ev, emote) {
  if (emote && av.emote) { av.emote(emote, { screening: CANDIDATE }); return; }
  if (!av.react) return;
  if (CANDIDATE) return;                // a screening: no thumbs-up or mood that gives the grade away
  av.react(ev.score >= 4 ? { mood: "happy", gesture: pick(["thumbup", "ok"]) } : ev.score <= 2 ? { mood: "neutral" } : { mood: "happy" });
  av.calm(5000);
}
const emoteFor = (t) => t?.emote && av.emote?.(t.emote, { screening: CANDIDATE });   // a reply's reaction, as it's said

// Asks one question, takes answers (retries included), then any follow-ups, recursively.
// The check question: when an answer looks pasted in or read out, the server sends one question about what they
// submitted (res.check). It's asked right after, whatever the follow-up setting (it isn't one of them), with pasting
// off for its answer, and gets no follow-ups of its own; then the normal follow-ups carry on.
async function askCheck(stored, chk, depth) {
  S.noPaste = true;
  try { await askThread({ question: chk.question, parent_id: stored.id, check: true }, chk.lead || "", depth, true); }
  finally { S.noPaste = false; }
}
const noPaste = (e) => {
  if (!S.noPaste || e.target?.id !== "typed") return;
  e.preventDefault();
  toast("Please answer this one in your own words: pasting is off for this question.", 5000);
};
document.addEventListener("paste", noPaste, true);
document.addEventListener("drop", noPaste, true);

// Moved on without an answer that reached the server (the Skip button, silence after the nudges, "skip" said while
// coding): recorded as skipped, so the report and the scorecard know (a skipped coding problem showed no grade at
// all, and the notes guessed they had started coding). Whatever was typed so far goes with it. Never blocks.
function noteSkip(stored, how) {
  S.lastSkipped = true;
  if (!stored?.id) return;
  api(`/api/mock/${SID}/skipped`, { json: { question_id: stored.id, how, t: clock(), typed: $("#typed").value || "" } })
    .catch((e) => console.warn("skip not recorded:", e.message));
}

// An earlier answer that sounded read out once Gemini listened to it (after the reply): its check question now,
// before the next main question or the wrap-up.
async function lateCheck() {
  if (!CANDIDATE || S.stop) return;
  const r = await api(`/api/mock/${SID}/late_check`, { json: { voice: voiceParams() ? JSON.stringify(voiceParams()) : "" } }).catch(() => null);
  if (r?.check?.question) await askCheck({ id: r.question_id }, r.check, 0);
}

async function askThread(q, lead, depth, check = false) {
  if (!depth && !check) await lateCheck();
  const local = q.spoken || q.question;            // coding problems have a short spoken intro; full text is on screen
  let stored;
  try {   // (a candidate's page doesn't have the text of a question until it's asked: the server adds the lead then)
    stored = await api(`/api/mock/${SID}/ask`, { json: q.id ? { question_id: q.id, t: clock(), spoken: local ? lead + local : "", lead }
                                                            : { question: q.question, parent_id: q.parent_id, model_answer: q.model_answer,
                                                                key_points: q.key_points, t: clock(), spoken: lead + local,
                                                                ...(check ? { check: true } : {}) } });
  } catch (e) { toast("⚠ " + e.message, 8000); return; }
  const spoken = lead + (stored.spoken || stored.question);
  S.qNo++;                                          // (as the report numbers them: follow-ups and checks too)
  if (check) $("#typed").value = "";                // a check: a fresh answer (a coding problem stays on screen)
  else if (!depth) { S.n++; $("#typed").value = ""; showProblem(stored.coding ? stored : null); }  // follow-ups keep code + problem
  await ask(spoken);
  S.lastSkipped = false;
  let ev = null, errors = 0, nudges = 0, patient = false, fuLead, chk = null;
  while (!S.stop) {
    let peeked = null;                                  // a short question to her, seen while still listening
    const onPeek = async (blob, offset, spokeSince) => {
      const res = await peekRemark(stored, blob, offset).catch(() => null);
      const t = res?.turn;
      if (!t || !PROBE_REPLY.has(t.kind) || !t.reply || spokeSince() || !S.finish) return;   // the start of an answer
      peeked = t; S.finish("peeked");
      api(`/api/mock/${SID}/turn_note`, { json: { question_id: stored.id, kind: t.kind, said: res.said, reply: t.reply,
                                                  t: offset + 0.1 } }).catch(() => {});
    };
    const r = await listen(problemShown(), { patient, onPeek: problemShown() ? null : onPeek });  // coding problem (or its follow-up) on screen
    if (r.kind === "peeked" && peeked) {                // "which vectorization?": answered now, then listening again
      emoteFor(peeked);
      if (peeked.kind === "repeat") await ask(stored.spoken || stored.question); else await ask(peeked.reply);
      patient = false; continue;
    }
    patient = false;
    if (r.kind === "end") return;
    if (r.kind === "repeat") { await ask(stored.spoken || stored.question); continue; }
    if (r.kind === "skip") { noteSkip(stored, "button"); return "unanswered"; }
    if (r.kind === "silent") {                          // nothing said for a while: check in, like a person would
      if (++nudges <= 2) {
        await ask(nudges === 1 ? "Take your time. Would you like me to repeat the question?"
                               : "No rush. Whenever you're ready. Or say skip, and we'll move on.");
        patient = true; continue;
      }
      noteSkip(stored, "silent");
      await say("Let's move on to the next one."); return "unanswered";
    }
    if (r.kind === "probe") {                           // coding: a short remark mid-problem, checked on its own
      let res = null;
      setStatus("…");
      try { res = await submitAnswer(stored, r, true); } catch (e) { toast("⚠ " + e.message, 6000); }
      const t = res?.turn;
      emoteFor(t);
      if (t?.kind === "skip") { noteSkip(stored, "said"); await say(t.reply || "Sure, let's move on."); return "unanswered"; }
      // only a real request gets a reply (a question about the problem, "repeat that", "I don't know", a meta
      // question). Thinking aloud, mumbling, keyboard noise heard as words: no reply, they keep coding undisturbed
      if (t && PROBE_REPLY.has(t.kind) && t.reply) await say(t.reply);
      continue;                                         // thinking aloud is kept for grading; keep listening
    }
    // (Done pressed but the level meter never counted speech: a quiet voice or a headset mic can stay under its
    // threshold. The recording is sent anyway; if there really are no words, the server says so and they're asked
    // again. Never thrown away and moved on from.)

    av.setState("thinking"); setStatus("Thinking about your answer…"); caption("");
    let res;
    // a short line if the reply takes a moment, so the silence doesn't feel like lag (made at the start)
    const holding = holdAnswer();                     // "Okay." while it's heard; longer lines only if it's slow
    try {
      // Gemini busy (503): the answer is kept and sent again after a pause, rather than asking for it again
      for (let busy = 0; ; busy++) {
        try { res = await submitAnswer(stored, r, false, check ? 99 : depth); break; }   // (a check: no follow-up)
        catch (e) {
          // busy, rate-limited, timed out, or the connection dropped (no status, or the upload arrived without its
          // audio: a 400 that says so): the same answer, after a pause, saying so out loud
          const broken = e.status === 400 && /need question_id/.test(e.message || "");
          if (!([undefined, 429, 502, 503, 504].includes(e.status) || broken) || busy >= 3 || S.stop) throw e;
          setStatus("Still thinking about your answer…");
          await holding();                                 // (the "give me a second" lines have had their turn)
          await say(HOLD_RETRY[Math.min(busy, HOLD_RETRY.length - 1)]).catch(() => {});
          await new Promise((ok) => setTimeout(ok, 10000 * (busy + 1)));
        }
      }
    }
    catch (e) {
      await holding();
      toast("⚠ " + e.message, 9000);
      if (++errors >= 2 || S.stop) { av.setState("idle"); return; }
      await ask("Sorry, something went wrong on my side. Could you give that answer one more time?");
      continue;
    }
    await holding();
    if (!res.evaluation) {
      const t = res.turn;                               // not an answer: reply, then keep listening (turn step)
      if (t?.clear_typed) { $("#typed").value = ""; }   // "repeat that" typed in the box isn't part of the answer
      emoteFor(t);
      // (withdrawn: the question repeated an earlier one, as they said; not their skip)
      if (t?.kind === "skip") { S.lastSkipped = !t.withdrawn; await say(t.reply || "Sure, let's move on."); return "unanswered"; }
      if (t?.kind === "repeat") { await ask(t.reply || stored.spoken || stored.question); continue; }
      if (t?.kind === "think") { await ask(t.reply || "Sure, take your time."); patient = true; continue; }
      if (t?.kind === "unfinished") { await ask(t.reply || "Please go on."); patient = true; continue; }   // cut off mid-thought
      await ask(t?.reply || "Sorry, I didn't catch that. Could you say it again?");
      continue;
    }
    if (res.deferred) {                                 // Gemini busy: kept and graded in the background; go on
      S.answered++;
      await say(pick(["Thank you. Let's keep going.", "Thanks, that's noted. Let's move on."]));
      return;
    }
    S.answered++; ev = res.evaluation; fuLead = res.followup_lead; chk = res.check || null;
    showFeedback(stored, res, depth);
    if (res.turn?.kind === "skip") {                   // skipped: recorded as not answered; no follow-ups or retries
      if (res.turn.clear_typed) $("#typed").value = "";
      emoteFor({ emote: res.emote });
      S.lastSkipped = true;
      await say(res.turn.reply || "Sure, let's move on.");
      return "unanswered";
    }
    reactTo(ev, res.emote);
    if (S.stop) return;
    if (res.aside) await ask(res.aside);             // they asked her something along the way: answered first
    if (cfg().feedback === "each") {
      av.setState("idle"); setStatus("Read the feedback, then continue.");
      const c = await choose();
      if (c === "end") return;
      if (c === "retry") { await ask(pick(["Sure, take another go.", "Of course. Go ahead whenever you're ready."])); continue; }  // typed text stays, to fix
    }
    break;
  }
  $("#typed").value = "";                              // what was typed went in with that answer: not into the next one
  if (stored.coding && !depth) {                       // the solution is in: the problem and the code leave the screen,
    showProblem(null); $("#typed").value = "";         // the interviewer is full size again, and the follow-ups are a
  }                                                    // conversation (a pause ends an answer, as with any question)
  if (check) return;                                   // a check question gets no follow-ups of its own
  if (chk && !S.stop) await askCheck(stored, chk, depth);   // outside the follow-up count
  if (ev?.status === "not_answered" && depth === 0) return "unanswered";
  const fu = (ev?.suggested_followup || "").trim();
  if (!S.stop && depth < cfg().follow && fu && ev.status !== "not_answered")
    await askThread({ question: fu, parent_id: stored.parent_id || stored.id,             // with its model answer
                      model_answer: ev.followup_model_answer || "", key_points: ev.followup_key_points || [] },
                    fuLead ?? pick(FOLLOW_LEADS), depth + 1);   // (the server's lead: it made that voice already)
}

async function wrapUp() {
  try { await wrapUpInner(); }
  finally {   // the bot leaves the meeting once it has said goodbye and the scorecard is written
    if (cfg().bot) fetch(`/api/mock/${SID}/bot/done`, { method: "POST", keepalive: true }).catch(() => {});
  }
}

// "Do you have any questions for me?": like a real interview's last few minutes. Up to 3 questions, answered from
// the job description and company information (the server: /their_question); in the transcript, not graded.
const THEIRS_ASK = "Before we finish, do you have any questions for me about the role or the company?";
async function theirQuestions() {
  showProblem(null);
  const since = clock();
  await say(THEIRS_ASK, { interruptible: true });
  for (let n = 0; n < 3 && !S.stop; n++) {
    const r = await listen(false);
    if (["end", "skip"].includes(r.kind)) break;
    if (r.kind === "silent") { if (n) break; await say("No worries if not.", { interruptible: true }); break; }
    av.setState("thinking"); setStatus("…"); caption("");
    const holding = holdOn(["One moment."], [7000]);   // (no "good question" line: it was said to "No, I am good" too)
    let res = null;
    try {
      const f = new FormData();
      if (r.blob?.size) f.append("audio", r.blob, "q.webm");
      if (r.typed) f.append("typed", r.typed);
      f.append("n", n); f.append("offset", r.offset ?? clock()); f.append("since", since);
      f.append("interviewer", interviewerName() || "Emma");
      res = await api(`/api/mock/${SID}/their_question`, { method: "POST", body: f });
    } catch (e) { console.warn("their question:", e.message); }
    await holding();
    $("#typed").value = "";
    if (!res) break;
    if (res.reply) await say(res.reply, { interruptible: !res.done });
    if (res.done) break;
  }
  show(["doneBtn", "repeatBtn", "skipBtn"], false);
}

async function wrapUpInner() {
  show(["doneBtn", "repeatBtn", "skipBtn", "nextRow"], false);
  showProblem(null);                                   // the coding problem is over: off the screen, interviewer full size
  $("#typed").value = "";
  $("#feedback").classList.remove("hidden");
  if (!S.answered) {                                   // nothing could be scored: still end like a person would
    if (!S.stop) await say("That's all for today. Thanks for your time.");
    if (CANDIDATE) { await stopCandidateChecks(); integrityEnd(); location.href = `/interview/${SID}/results`; return; }
    setStatus("Interview ended. No answers were given, so there's no scorecard this time.");
    return reset();
  }
  const ended = S.stop;                                // (End interview pressed: no "any questions?")
  S.stop = false;
  if (CANDIDATE) await stopCandidateChecks();          // the checks cover the questions, not the wrap-up
  if (!ended && cfg().theirQuestions !== false) await theirQuestions();
  // ("that was great" right after they skipped the last one sounded off)
  await say(S.lastSkipped ? "Okay, let's wrap up there. Thanks for your time. I'll put your feedback together now."
            : pick(["That's all my questions. Thank you, that was great. Give me a moment to put your feedback together.",
                    "Okay, let's wrap up there. Thanks for your time. I'll put your feedback together now."]));
  av.setState("thinking"); setStatus("Writing your scorecard…"); caption("");
  try {
    const card = await scorecardWhenReady();             // scores this round
    if (CANDIDATE) { integrityEnd(); location.href = `/interview/${SID}/results`; return; }   // their results page
    await load().catch(() => {});                       // latest coverage + overall delivery for the scorecard
    renderFinal(card); setStatus("Done. Your scorecard is at the top of the feedback.");
  }
  catch (e) { toast("⚠ scorecard: " + e.message, 9000); setStatus("Couldn't write the scorecard. Use Evaluate in the workspace."); }
  reset();
}

// The round's scorecard. If answers kept while Gemini was busy are still being graded, the server says so (202
// {waiting}) instead of hanging: show "finishing up" and ask again. After KEPT_MAX it scores what's there anyway
// (the server gives up on a kept answer after 20 min). The server also makes the scorecard by itself once the kept
// answers are done, so a candidate who closes the page still gets their results.
const KEPT_MAX = 22 * 60 * 1000;
async function scorecardWhenReady() {
  const t0 = Date.now();
  let told = false;
  for (;;) {
    const anyway = Date.now() - t0 > KEPT_MAX;
    const r = await api(`/api/sessions/${SID}/evaluate`, { json: { round: true, ...(anyway ? { anyway: true } : {}) } });
    if (!r.waiting) return r;
    const n = r.waiting;
    setStatus(`Finishing up: ${n} answer${n > 1 ? "s are" : " is"} still being graded (Gemini was busy). This can take a few minutes…`);
    if (!told) {                                       // said once (the screen keeps showing it)
      told = true;
      await say(CANDIDATE ? "Almost done. I'm still going through your last answers. Please keep this page open."
                          : "Almost done. Some answers are still being graded. This can take a few minutes.").catch(() => {});
    }
    if (CANDIDATE) caption("Almost done. I'm still going through your last answers. Please keep this page open.");
    await new Promise((res) => setTimeout(res, (r.retry_in || 15) * 1000));
  }
}

// Back to the ready state after a run (or on an error).
export function reset() {
  integrityEnd();                            // the candidate's camera page stops too
  S.running = false; S.stop = false; av.stop(); av.setState("idle");
  show(["endBtn", "doneBtn", "repeatBtn", "skipBtn", "nextRow", "typedBox"], false); show(["startBtn"], true);
  showProblem(null); $("#startBtn").disabled = false;
  const keep = $("#status").textContent;
  load().then(() => {
    $("#startBtn").textContent = mainQueue().length ? "▶ Continue interview" : "▶ Start a new round";
    if (keep) setStatus(keep);
  }).catch(() => {});
}

export function endInterview() {
  S.stop = true; S.hush++; av.stop();
  S.finish?.("end"); S.choose?.("end");
}

// "+ Coding problem": Gemini writes one for this role, then the avatar asks it right away.
export async function addCoding(btn) {
  if (S.running) return;
  btn.disabled = true; av.setState("thinking"); setStatus("Writing a coding problem for this role…");
  try {
    const q = await newCodingProblem();
    await load();
    await practiseOne(q.id, allMain().findIndex((x) => x.id === q.id) + 1);
  } catch (e) { toast("⚠ " + e.message, 9000); av.setState("idle"); setStatus(""); }
  finally { btn.disabled = false; }
}