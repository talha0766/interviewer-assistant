"""The structured summary: one page for someone who wasn't in the interview."""
import time

from .. import ai, db
from . import history, timing


def build(sid):
    qs = timing.annotate(sid, db.get_questions(sid))
    asked = [{"id": q["id"], "question": q["question"][:600], "kind": q["kind"],
              "grade": {k: (q.get("evaluation") or {}).get(k) for k in ("score", "verdict", "summary")} if q.get("evaluation") else None,
              "timing": timing.label(q.get("timing"))}
             for q in sorted((q for q in qs if q.get("asked_at")), key=lambda q: q["asked_at"])]
    # with_rounds=False: the summary covers the whole interview, so it isn't compared with its own stored rounds
    out = ai.summarize(history.session(sid, with_rounds=False), asked, db.transcript_text(sid, ids=True),
                       db.get_artifact(sid, "notes"), db.get_artifact(sid, "scorecard"))
    out["at"] = time.time()
    db.set_artifact(sid, "summary", out)
    return out
