"""Mock interview API: the avatar asks, the person practising answers (spoken and/or typed), coding problems.
The answer itself is handled in routes/mock_answer.py (registered here, so its endpoint is still "mock.answer")."""
import time

from flask import Blueprint, g, jsonify, request

from .. import ai, db
from ..services import access, coding_bank, console, coverage, history, mock, rounds, voice_ahead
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
    console.line(sid, "Interviewer", (body().get("text") or "")[:4000])
    return ("", 204)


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


@bp.post("/<int:sid>/next")
def next_question(sid):
    """The interviewer decides what to ask next from the coverage tracker. JSON {asked: [question ids asked in
    this run]} -> {question, requirement, reason} or {done: true}. Falls back to the next prepared question
    if coverage can't be worked out (e.g. Gemini busy)."""
    need_session(sid)
    asked = set((body().get("asked") or []))
    qs = db.get_questions(sid)
    try:
        items = coverage.current(sid)["items"]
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
    done = [q.get("title") for q in db.get_questions(sid) if q.get("coding")] + history.past_coding_titles(sid)
    try:
        p = ai.generate_coding_problem(s, done, b.get("difficulty") or "medium", b.get("focus") or "")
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


from . import mock_answer  # noqa: E402  (the answer handler, kept in its own file)
bp.add_url_rule("/<int:sid>/answer", "answer", mock_answer.answer, methods=["POST"])
