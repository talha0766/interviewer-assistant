"""Response timing: how long the candidate took to start answering each question, and how long they spoke.

Mock interview: measured exactly in the browser (from the end of the avatar's question to the first speech or
keystroke), stored with each attempt. Live interview: estimated from the transcript. Segments only have start
times, so the end of the interviewer's question is estimated from its length (about 2.6 words a second)."""
from .. import db
from .grading import answer_window

WORDS_PER_SEC = 2.6


def _spoken_for(seg):
    return len(seg["text"].split()) / WORDS_PER_SEC


def for_question(sid, q, segs=None, questions=None):
    """-> {latency: seconds before the answer started, duration: seconds of answer, exact: bool} or None."""
    a = (q.get("attempts") or [{}])[-1]
    if a.get("latency") is not None:
        return {"latency": round(a["latency"], 1), "duration": round(a.get("duration") or 0), "exact": True}
    if not q.get("asked_at") or q.get("asked_t") is None:
        return None
    window = answer_window(sid, q, segs, questions)
    cand = [s for s in window if s["speaker"] == "Candidate" and s["t_start"] >= q["asked_t"]]
    if not cand:
        return None
    first, last = cand[0], cand[-1]
    asking = [s for s in window if s["speaker"] == "Interviewer" and s["t_start"] <= first["t_start"]]
    question_end = max([q["asked_t"]] + [s["t_start"] + _spoken_for(s) for s in asking[-1:]])
    latency = max(0.0, first["t_start"] - question_end)
    duration = max(0.0, last["t_start"] + _spoken_for(last) - first["t_start"])
    return {"latency": round(latency, 1), "duration": round(duration), "exact": False}


def annotate(sid, questions, segs=None):
    """Adds q["timing"] to every asked question (in place) and returns the list."""
    segs = db.get_segments(sid) if segs is None else segs
    for q in questions:
        if q.get("asked_at"):
            q["timing"] = for_question(sid, q, segs, questions)
    return questions


def label(t):
    """{"latency": 3.2, "duration": 95, "exact": False} -> "≈3.2 s to start, 1:35 long"."""
    if not t:
        return ""
    return f"{'' if t['exact'] else '≈'}{t['latency']:g} s to start, {t['duration'] // 60}:{t['duration'] % 60:02d} long"
