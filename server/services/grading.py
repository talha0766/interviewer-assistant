"""Grade one question's answer: find the transcript between its ask mark and the next question's, then ask Gemini."""
import threading
import time
import traceback

from .. import ai, db


def question_session(qid):
    with db._conn() as c:
        return c.execute("SELECT session_id FROM questions WHERE id=?", (qid,)).fetchone()["session_id"]


def last_asked(sid):
    marked = [q for q in db.get_questions(sid) if q.get("asked_at")]
    return max(marked, key=lambda q: q["asked_at"]) if marked else None


def answer_window(sid, q, segs=None, questions=None):
    """The transcript segments that belong to q's answer: from its ask mark to the next asked question's mark."""
    segs = db.get_segments(sid) if segs is None else segs
    questions = db.get_questions(sid) if questions is None else questions
    later = [x for x in questions if (x.get("asked_at") or 0) > q["asked_at"]]
    nxt = min(later, key=lambda x: x["asked_at"]) if later else None
    out = []
    for s in segs:
        if q.get("asked_t") is not None:
            if s["t_start"] < q["asked_t"] - 2 or (nxt and nxt.get("asked_t") is not None and s["t_start"] >= nxt["asked_t"]):
                continue
        else:
            if s["id"] <= q["asked_seg"] or (nxt and s["id"] > nxt["asked_seg"]):
                continue
        out.append(s)
    return out


def answer_transcript(sid, q):
    """Transcript slice between this question's ask mark and the next asked question's mark."""
    if not q.get("asked_at"):
        return db.transcript_text(sid, ids=True), False  # e.g. uploaded recording: let Gemini locate the answer
    # "[#id mm:ss] Speaker: text": the ids let the grade link to its evidence
    out = [db.seg_line(s) for s in answer_window(sid, q)]
    return "\n".join(out), True


def answer_text(sid, q):
    """What the candidate said (and typed) for one question: the latest mock attempt, else its transcript slice."""
    if q.get("attempts"):
        a = q["attempts"][-1]
        return "\n".join(filter(None, [a.get("answer"), a.get("typed") and f"[typed]\n{a['typed']}"]))
    if not q.get("asked_at"):
        return ""
    text, _ = answer_transcript(sid, q)
    return text


def thread(sid, q):
    """The line of questioning before q: its root question and the follow-ups on it asked earlier,
    as [(question, answer)]. Empty for a root question."""
    root_id = q.get("parent_id")
    if not root_id:
        return []
    root = db.get_question(root_id)
    if not root:
        return []
    before = q.get("asked_at") or float("inf")
    earlier = sorted((x for x in db.get_questions(sid)
                      if x.get("parent_id") == root_id and x["id"] != q["id"] and x.get("asked_at")
                      and x["asked_at"] < before), key=lambda x: x["asked_at"])
    return [(x["question"], answer_text(sid, x)) for x in [root, *earlier]]


def followup_context(sid, q):
    """Everything generate_followups needs about q: (answer, thread, evaluation, already asked/suggested)."""
    root_id = q.get("parent_id") or q["id"]
    already = [x["question"] for x in db.get_questions(sid) if x.get("parent_id") == root_id and x["id"] != q["id"]]
    return answer_text(sid, q), thread(sid, q), q.get("evaluation"), already


def grade(sid, qid):
    q = db.get_question(qid)
    text, located = answer_transcript(sid, q)
    ev = ai.evaluate_answer(db.get_session(sid), q, text, located, thread=thread(sid, q))
    db.update_question(qid, evaluation=ev)
    return ev


def grade_later(sid, qid, delay):
    """Background: wait for the last audio chunk of the answer to land, then grade it."""
    def run():
        time.sleep(delay)
        try:
            grade(sid, qid)
        except Exception:
            traceback.print_exc()
    threading.Thread(target=run, daemon=True).start()


def verdict_fits(ev):
    """The verdict word follows the score (two answers both 2/5, one "weak" and one "adequate", read as a mistake):
    4-5 strong, 3 adequate, 0-2 weak. "incorrect" and "not_answered" stay. -> ev (changed in place)."""
    if isinstance(ev, dict) and isinstance(ev.get("score"), (int, float)) and ev.get("verdict") in ("strong", "adequate", "weak"):
        ev["verdict"] = "strong" if ev["score"] >= 4 else "adequate" if ev["score"] >= 3 else "weak"
    return ev
