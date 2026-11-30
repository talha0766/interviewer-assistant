"""Mock interview API: the avatar asks, the person practising answers (spoken and/or typed), coding problems.
The answer itself is handled in routes/mock_answer.py (registered here, so its endpoint is still "mock.answer")."""
import os
import re
import time

from flask import Blueprint, g, jsonify, request

from .. import ai, db
from ..services import turns as turn_step
from ..services import access, answer_checks, coding_bank, console, coverage, grading, history, mock, rounds, voice_ahead
from .common import body, err, need_session, own_question

bp = Blueprint("mock", __name__, url_prefix="/api/mock")


@bp.post("/<int:sid>/ask")
def ask(sid):
    """The avatar is about to ask a question. JSON: {question_id} for a prepared question, or
    {question, parent_id} for a follow-up it came up with. Also: t = seconds on the transcript clock,
    spoken = exactly what the avatar says (with any lead-in). Marks it asked and logs the Interviewer line."""
    need_session(sid)
    b = body()
    t = float(b.get("t") or 0)
    if b.get("question_id"):
        qid = int(b["question_id"])
        if not own_question(sid, qid):
            return jsonify({"error": "question not found"}), 404
    else:
        text = (b.get("question") or "").strip()
        if not text:
            return jsonify({"error": "no question"}), 400
        parent = own_question(sid, b.get("parent_id")) if b.get("parent_id") else None
        model, points = b.get("model_answer") or "", b.get("key_points") or []
        chk = ((parent or {}).get("evaluation") or {}).get("check") if b.get("check") else None
        if chk:                                         # the check question: graded on whether they explain their answer
            model, points = chk.get("look_for") or "", []
        elif not model and g.get("cand_sid") == sid:    # a candidate's page never receives model answers
            model, points = access.followup_answer_for(sid, text)
        fq = mock.followup_question(text, parent, model[:4000], [str(k)[:300] for k in points][:8])
        if chk:
            fq.update(check=True, category="check", check_reason=chk.get("why", ""), check_quote=chk.get("quote", ""))
        qid = db.add_questions(sid, "followup", [fq])[0]
    db.mark_asked(qid, True)
    q = db.get_question(qid)
    if "asked_at" not in q:
        db.update_question(qid, asked_at=time.time(), asked_t=t)
    db.update_question(qid, turns=[], partials=[])   # clarifications and thinking-aloud chunks for this asking (see answer)
    line = b.get("spoken") or ((b.get("lead") or "") + (q.get("spoken") or q["question"]))
    db.add_segments(sid, [{"speaker": "Interviewer", "text": line, "t_start": t}], "mock")
    return jsonify({**db.get_question(qid), "asked": True})


@bp.post("/<int:sid>/say")
def said(sid):
    """JSON {text}: what the interviewer is saying right now (sent by the page for every voice, including the 2D
    cartoon's in-browser one), printed in the terminal next to the candidate's answers."""
    b = body()
    if b.get("note"):                     # (the candidate cut in while she was speaking)
        print(f"[mock {sid}] {b.get('text')}", flush=True)
        return ("", 204)
    console.line(sid, "Interviewer", (b.get("text") or "")[:4000])
    return ("", 204)


SKIP_HOW = {"button": "pressed Skip", "silent": "said nothing, so the interviewer moved on",
            "said": "asked to skip it"}


@bp.post("/<int:sid>/skipped")
def skipped(sid):
    """JSON {question_id, how: button|silent|said, t, typed?}: the candidate moved on without answering (the Skip
    button, or silence after two nudges, which never reach /answer). Recorded like a spoken "skip": graded as not
    answered (0/5) and marked skipped for the report, plus a transcript line, so the notes and the scorecard know.
    Anything typed in the box so far is kept with it. Not over an answer already graded."""
    need_session(sid)
    b = body()
    q = own_question(sid, b.get("question_id"))
    if not q:
        return jsonify({"error": "question not found"}), 404
    if q.get("evaluation"):
        return jsonify({"kept": True})
    how = b.get("how") if b.get("how") in SKIP_HOW else "button"
    typed = (b.get("typed") or "").strip()[:20000]
    what = "coding problem" if q.get("coding") else "question"
    ev = {"status": "not_answered", "score": 0, "verdict": "not_answered", "skipped": how,
          "summary": f"Skipped the {what}: {SKIP_HOW[how]}, without answering."
                     + (" Something was typed in the answer box first (kept with the question)." if typed else ""),
          "covered_points": [], "missed_points": [], "inaccuracies": [], "depth_signals": [],
          "suggested_followup": "", "followup_model_answer": "", "followup_key_points": [], "evidence_ids": [],
          "coaching": [], "better_answer": ""}
    # pressed Skip after already answering it ("I didn't have latency issues, but I'd use dense embeddings", then
    # "go on", then Skip): what they said is graded, not a 0
    said = [t["said"] for t in q.get("turns") or [] if t.get("kind") in turn_step.ANSWERISH
            and len(re.findall(r"[A-Za-z]{3,}", t.get("said") or "")) >= 10]
    if said and not q.get("coding"):
        try:
            got = ai.evaluate_answer(history.session(sid), q, "What the candidate said on this question:\n" + "\n".join(said)
                                     + "\n(They then moved on with the Skip button: grade what they said.)", True,
                                     practice=True, thread=grading.thread(sid, q))
            if got:
                ev = {**got, "skipped": "after_answer"}
        except Exception as e:
            print(f"[mock {sid}] couldn't grade what was said before Skip ({str(e)[:80]}): recorded as skipped", flush=True)
    t = float(b.get("t") or 0)
    db.add_segments(sid, [{"speaker": "Candidate", "text": f"[skipped the {what}: {SKIP_HOW[how]}]"
                                                         + (f"\n[typed before skipping]\n{typed}" if typed else ""),
                           "t_start": t}], "mock")
    db.update_question(qid := q["id"], evaluation=ev,
                       attempts=(q.get("attempts") or []) + [{"at": time.time(), "answer": "", "typed": typed,
                                                              "evaluation": ev, "skipped": how}])
    print(f"[mock {sid}] Candidate skipped the {what} ({SKIP_HOW[how]})" + (", with something typed" if typed else ""), flush=True)
    return jsonify({"evaluation": ev, "question_id": qid})


THEIRS_MAX = 3            # questions from the candidate at the end, at most


# "No", "I'm good", "that's all, thanks": no more questions (not "No, but what about...?")
NO_MORE = re.compile(r"^\W*(no|nope|nah|nothing|not really|none|i'?m good|i'?m fine|i'?m all set|i think i'?m good|"
                     r"that'?s (all|it)|all good)\b(?!.*\b(but|what|how|why|when|where|who|which|can|could|is|are|do|does)\b)[^?]*$", re.I)


@bp.post("/<int:sid>/their_question")
def their_question(sid):
    """Multipart audio and/or typed text: what the candidate said when asked "do you have any questions for me?",
    and n (how many they've asked). -> {done, reply, said}. Answered from the job description and company
    information (ai.answer_their_question); in the transcript, not graded. done once they have no more, or after
    THEIRS_MAX."""
    s = need_session(sid)
    fs, typed = request.files.get("audio"), (request.form.get("typed") or "").strip()[:2000]
    n = int(request.form.get("n") or 0)
    t = float(request.form.get("offset") or 0)
    said = typed
    if fs and not said:
        raw = fs.read()
        ext = os.path.splitext(fs.filename or "")[1].lower() or ".webm"
        try:
            segs = ai.transcribe(s, ai.to_flac(raw, ext), "audio/flac", "candidate", db.transcript_text(sid, last_n=4))
            said = " ".join(x["text"].strip() for x in segs if x.get("text")).strip()
        except Exception as e:
            print(f"[mock {sid}] couldn't hear their question ({str(e)[:100]})", flush=True)
            return jsonify({"done": False, "reply": "Sorry, I didn't catch that. Could you say it again?", "said": ""})
    if not said:
        return jsonify({"done": False, "reply": "Sorry, I didn't catch that. Could you say it again?", "said": ""})
    if NO_MORE.match(turn_step.straight(said)) and len(said.split()) <= 8:   # "No. I'm good.": no model call, no wait
        db.add_segments(sid, [{"speaker": "Candidate", "text": said, "t_start": t}], "mock")
        print(f"[mock {sid}] Candidate's question: {said[:120]} (none)", flush=True)
        return jsonify({"done": True, "reply": "", "said": said})
    so_far = "\n".join(f"{x['speaker']}: {x['text']}" for x in db.get_segments(sid)[-2 * THEIRS_MAX:]
                       if x.get("t_start", 0) >= float(request.form.get("since") or 0)) if n else ""
    try:
        out = ai.answer_their_question(s, said, so_far, request.form.get("interviewer") or "Emma")
    except Exception as e:
        print(f"[mock {sid}] couldn't answer their question ({str(e)[:100]})", flush=True)
        out = {"done": False, "reply": "That's a good question for the hiring team. They'll follow up with you on it."}
    done = out["done"] or n + 1 >= THEIRS_MAX
    reply = out["reply"]
    if n + 1 >= THEIRS_MAX and not out["done"]:      # the last one: answer it, then close
        reply = re.sub(r"\s*(anything else|is there anything else|what else)[^.?!]*\?\s*$", "", reply, flags=re.I).strip()
    rows = [{"speaker": "Candidate", "text": said, "t_start": t}]
    if reply:
        rows.append({"speaker": "Interviewer", "text": reply, "t_start": t + 1})
    db.add_segments(sid, rows, "mock")
    print(f"[mock {sid}] Candidate's question: {said[:120]}", flush=True)   # (her reply: logged when she says it)
    return jsonify({"done": done, "reply": reply, "said": said})


@bp.post("/<int:sid>/warmup")
def warmup(sid):
    """JSON {spoke, typed, seconds, tries}: how the unscored warm-up question went (the page only says whether the
    microphone picked up speech; nothing is recorded, transcribed or graded). Kept for the interviewer to see."""
    need_session(sid)
    b = body()
    rec = {"at": time.time(), "spoke": bool(b.get("spoke")), "typed": bool(b.get("typed")),
           "skipped": bool(b.get("skipped")),
           "seconds": round(min(600.0, max(0.0, float(b.get("seconds") or 0))), 1), "tries": min(5, int(b.get("tries") or 1))}
    db.set_artifact(sid, "warmup", rec)
    print(f"[mock {sid}] warm-up (not scored): " + ("heard them speak, microphone works" if rec["spoke"] else
                 "typed a reply" if rec["typed"] else "skipped it" if rec["skipped"] else "heard nothing (microphone?)") + f" ({rec['tries']} tr{'y' if rec['tries'] == 1 else 'ies'})", flush=True)
    return ("", 204)


@bp.post("/<int:sid>/prefetch")
def prefetch_voice(sid):
    """JSON {qid, lead, avatar | voice}: make the interviewer's voice for a question ahead of time, in the background,
    so it plays at once when the question is asked (the candidate's page isn't told the question until then, so it
    can't do this itself). avatar = a 3D interviewer's id (Kokoro on the server), voice = a Gemini voice name.
    Returns nothing about the question."""
    need_session(sid)
    b = body()
    q = db.get_question(int(b.get("qid") or 0))
    if not q or q.get("session_id") != sid or q.get("asked"):
        return "", 204
    voice_ahead.make(sid, b, (b.get("lead") or "")[:80] + (q.get("spoken") or q.get("question") or ""))
    return "", 204


@bp.post("/<int:sid>/round")
def start_round(sid):
    """▶ Start interview: a new round begins (its scorecard will cover this round and compare with earlier ones)."""
    need_session(sid)
    r = rounds.start(sid)
    return jsonify({"rounds": len(r["items"])})


NEXT_WAIT_S = 3


@bp.post("/<int:sid>/next")
def next_question(sid):
    """The interviewer decides what to ask next from the coverage tracker. JSON {asked: [question ids asked in
    this run]} -> {question, requirement, reason} or {done: true}. Falls back to the next prepared question
    if coverage can't be worked out (e.g. Gemini busy)."""
    need_session(sid)
    asked = set((body().get("asked") or []))
    qs = db.get_questions(sid)
    try:
        items = coverage.current(sid, at_most=NEXT_WAIT_S)["items"]   # (live: not 10 s of "One moment.")
    except Exception as e:
        print(f"[mock] coverage unavailable ({e}); using the prepared order", flush=True)
        items = []
    kind, q, item = mock.pick_next(qs, items, asked)
    if not kind:
        return jsonify({"done": True})
    if kind == "new":
        q = db.get_question(db.add_questions(sid, "generated", [q])[0])
    tested = sum(i["status"] == "tested" for i in items)
    return jsonify({"question": q, "requirement": item and item["requirement"], "new": kind == "new",
                    "coverage": {"tested": tested, "total": len(items)}})


@bp.post("/<int:sid>/coding")
def coding(sid):
    """JSON {difficulty?, focus?} -> a new self-contained coding problem, stored as a question the avatar can ask."""
    need_session(sid)
    s = history.session(sid)
    b = body()
    have = db.get_questions(sid)
    done = [q.get("title") for q in have if q.get("coding")] + history.past_coding_titles(sid)
    spoken = [q["question"] for q in have if not q.get("coding")]     # (not the same task as a spoken question)
    try:
        p = ai.generate_coding_problem(s, done, b.get("difficulty") or "medium", b.get("focus") or "", spoken)
    except Exception as e:                           # the AI is busy: a built-in problem, so the round still happens
        p = coding_bank.pick(b.get("difficulty") or "medium", done)
        if not p:
            return err(e)
        print(f"[mock {sid}] couldn't write a coding problem ({str(e)[:100]}); using the built-in \"{p['title']}\"", flush=True)
    qid = db.add_questions(sid, "generated", [mock.coding_question(p)])[0]
    return jsonify(db.get_question(qid))


@bp.post("/<int:sid>/screen-code")
def screen_code(sid):
    """Image (a frame of the meeting tab, or a pasted screenshot) -> {code} the candidate is showing."""
    need_session(sid)
    f = request.files.get("image")
    if not f:
        return jsonify(error="no image"), 400
    try:
        return jsonify(code=ai.read_code(f.read(), f.mimetype or "image/png"))
    except Exception as e:
        return err(e)


@bp.post("/<int:sid>/turn_note")
def turn_note(sid):
    """JSON {question_id, kind, said, reply, t}: a short question to her, seen while the answer was still being
    recorded (flow.js onPeek) and answered at once: into the transcript and the question's turns, like any reply."""
    need_session(sid)
    b = body()
    q = own_question(sid, b.get("question_id"))
    said, reply = (b.get("said") or "").strip()[:2000], (b.get("reply") or "").strip()[:1000]
    if not q or not said:
        return jsonify({"error": "need question_id and said"}), 400
    t = float(b.get("t") or 0)
    db.add_segments(sid, [{"speaker": "Candidate", "text": said, "t_start": t},
                          *([{"speaker": "Interviewer", "text": reply, "t_start": t + 1}] if reply else [])], "mock")
    db.update_question(q["id"], turns=(q.get("turns") or []) + [{"kind": b.get("kind") or "clarify", "said": said,
                                                                 "reply": reply, "at": time.time()}])
    return jsonify({"ok": True})


@bp.post("/<int:sid>/late_check")
def late_check(sid):
    """A check question found after the reply (the answer sounded read out when Gemini listened): asked before the
    next main question. -> {check: {question, lead}, question_id} or {}"""
    need_session(sid)
    lc = answer_checks.take_late_check(sid)
    if not lc:
        return jsonify({})
    voice_ahead.make(sid, (body() or {}).get("voice"), lc["lead"] + lc["question"])
    return jsonify({"check": {"question": lc["question"], "lead": lc["lead"]}, "question_id": lc["qid"]})


from . import mock_answer  # noqa: E402  (the answer handler, kept in its own file)
bp.add_url_rule("/<int:sid>/answer", "answer", mock_answer.answer, methods=["POST"])