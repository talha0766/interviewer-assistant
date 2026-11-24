"""Questions: generate, follow-ups, mark asked (with the transcript clock), grade one answer."""
import contextlib
import time

from flask import Blueprint, jsonify

from .. import ai, db
from ..services import grading, history, prepare
from .common import body, err, need_session, own_question

bp = Blueprint("questions", __name__, url_prefix="/api")


@bp.post("/sessions/<int:sid>/questions")
def generate(sid):
    """JSON {count, focus, if_empty, exclude}. if_empty (the mock page when it has nothing left to ask): first wait
    for questions being prepared in the background (services/prepare.py) until one is ready that isn't in exclude
    (ids the page already has in hand), so the interview can begin with the first while the rest are made; only
    generate if there still are none."""
    need_session(sid)
    b = body()
    try:
        if b.get("if_empty"):
            if prepare.wait_for(sid, {int(x) for x in b.get("exclude") or []}, timeout=300):
                return jsonify(db.get_questions(sid))
        n = int(b.get("count", 12))
        with ai.live() if b.get("if_empty") and n <= 2 else contextlib.nullcontext():   # the interview is waiting
            prepare.generate(sid, n, b.get("focus", ""))
        return jsonify(db.get_questions(sid))
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/questions/custom")
def add_custom(sid):
    """JSON {question, skill?, category?, rationale?}: your own question (e.g. one the coverage tracker suggests)."""
    need_session(sid)
    b = body()
    text = (b.get("question") or "").strip()
    if not text:
        return jsonify({"error": "no question"}), 400
    qid = db.add_questions(sid, "generated", [{
        "question": text, "category": b.get("category") or "technical", "skill": b.get("skill") or "",
        "difficulty": "medium", "rationale": b.get("rationale") or "Added by the interviewer",
        "model_answer": b.get("model_answer") or "", "key_points": b.get("key_points") or [], "good_answer_signals": []}])[0]
    return jsonify(db.get_question(qid))


@bp.delete("/questions/<int:qid>")
def delete(qid):
    db.delete_question(qid)
    return jsonify({"ok": True})


@bp.post("/sessions/<int:sid>/questions/clear")
def clear(sid):
    """Body: kind = generated | followup, keep_asked = true (default) | false."""
    need_session(sid)
    b = body()
    kind = b.get("kind", "generated")
    if kind not in ("generated", "followup"):
        return jsonify({"error": "kind must be generated or followup"}), 400
    return jsonify({"removed": db.clear_questions(sid, kind, b.get("keep_asked", True))})


@bp.post("/questions/<int:qid>/asked")
def asked(qid):
    """Marks the moment a question is asked, so its answer = transcript from here until the next question.
    Also grades the previously asked question in the background (after a delay, so its last audio chunk lands)."""
    q = db.get_question(qid)
    if not q:
        return jsonify({"error": "question not found"}), 404
    sid = grading.question_session(qid)
    db.mark_asked(qid, body().get("asked", True))
    if "asked_at" not in q:
        prev = grading.last_asked(sid)
        clock = db.get_artifact(sid, "clock") or {}
        segs = db.get_segments(sid)
        db.update_question(
            qid, asked_at=time.time(),
            asked_t=(time.time() - clock["t0"]) if clock.get("recording") else None,
            asked_seg=max((s["id"] for s in segs), default=0),
        )
        if prev and not prev.get("evaluation"):
            grading.grade_later(sid, prev["id"], 25)
    return jsonify({"ok": True})


@bp.post("/sessions/<int:sid>/clock")
def clock(sid):
    """The recording page reports its timeline origin so 'Ask now' clicks (from any window) map to transcript time."""
    need_session(sid)
    b = body()
    db.set_artifact(sid, "clock", {"t0": b.get("t0"), "recording": bool(b.get("recording"))})
    return jsonify({"ok": True})


@bp.post("/questions/<int:qid>/evaluate")
def evaluate_answer(qid):
    if not db.get_question(qid):
        return jsonify({"error": "question not found"}), 404
    try:
        return jsonify(grading.grade(grading.question_session(qid), qid))
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/followups")
def followups(sid):
    """Follow-ups built from the candidate's answer to a question (question_id), its grade and the follow-ups
    already asked on it. Without a question: from the last part of the transcript."""
    need_session(sid)
    s = history.session(sid)   # + earlier interviews with this candidate
    b = body()
    q = own_question(sid, b["question_id"]) if b.get("question_id") else None
    try:
        if q:
            answer, thread, ev, already = grading.followup_context(sid, q)
            qs = ai.generate_followups(s, q["question"], answer or db.transcript_text(sid, last_n=30),
                                       thread=thread, evaluation=ev, already=already)
        else:
            qs = ai.generate_followups(s, b.get("question", ""), db.transcript_text(sid, last_n=30))
        for item in qs:
            item["parent_id"] = (q.get("parent_id") or q["id"]) if q else None   # one line of questioning per topic
        db.add_questions(sid, "followup", qs)
        return jsonify(db.get_questions(sid))
    except Exception as e:
        return err(e)
