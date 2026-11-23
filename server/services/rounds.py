"""Mock-interview rounds: every full run on the mock page (▶ Start → scorecard) inside one interview is a round.

The next round builds on the earlier ones: new questions avoid what they asked, the interviewer chases what was
left open, and the round's scorecard says what changed ("Since your last practice"). Each round's scorecard is
written from that round's transcript only. Stored in the "rounds" artifact:
    {"started": time the current round began, "items": [{at, started, scorecard, question_ids}]}
Rounds run before this existed: the scorecard that was there when the first new round starts becomes round 1."""
import time

from .. import db


def _get(sid):
    return db.get_artifact(sid, "rounds") or {"started": None, "items": []}


def items(sid):
    return _get(sid)["items"]


def start(sid):
    """A mock round is starting. Turns an existing scorecard (from runs before rounds were recorded) into round 1."""
    r = _get(sid)
    now = time.time()
    card = db.get_artifact(sid, "scorecard")
    if not r["items"] and card:
        asked = [q for q in db.get_questions(sid) if q.get("asked_at")]
        r["items"].append({"at": max((q["asked_at"] for q in asked), default=now), "started": None,
                           "scorecard": card, "question_ids": [q["id"] for q in asked]})
    r["started"] = now
    db.set_artifact(sid, "rounds", r)
    return r


def current_start(sid):
    return _get(sid).get("started")


def transcript(sid):
    """This round's transcript (segments added since it started), "[#id mm:ss]" tagged; None if no round is running."""
    since = current_start(sid)
    if not since:
        return None
    segs = [s for s in db.get_segments(sid) if (s.get("created_at") or 0) >= since]
    return "\n".join(db.seg_line(s) for s in segs)


def finish(sid, card):
    """Store the finished round with its scorecard."""
    r = _get(sid)
    since = r.get("started") or 0
    ids = [q["id"] for q in db.get_questions(sid) if (q.get("asked_at") or 0) >= since]
    r["items"].append({"at": time.time(), "started": since, "scorecard": card, "question_ids": ids})
    r["started"] = None
    db.set_artifact(sid, "rounds", r)


def digest(sid):
    """Earlier rounds of this interview, most recent first, for the prompts (empty if none)."""
    rs = items(sid)
    if not rs:
        return ""
    qs = {q["id"]: q for q in db.get_questions(sid)}
    out = []
    for n, r in reversed(list(enumerate(rs, 1))):
        c = r["scorecard"]
        L = [f"## Practice round {n} of this interview ({time.strftime('%d %b %H:%M', time.localtime(r['at']))})",
             f"Outcome: {c['recommendation']} ({c['overall_score']}/100). {c['summary']}",
             "Strengths: " + "; ".join(p["point"] for p in c["strengths"]),
             "Weaknesses: " + "; ".join(p["point"] for p in c["weaknesses"]),
             "Practise next: " + "; ".join(c["suggested_next_steps"])]
        asked = [qs[i] for i in r["question_ids"] if i in qs]
        if asked:
            L.append("Questions (grade):")
            L += [f"- [{(q.get('evaluation') or {}).get('score', '-')}/5] {(q.get('title') or q['question'])[:160]}".replace("\n", " ")
                  for q in asked[:15]]
        out.append("\n".join(L)[:2500])
    return "\n\n".join(out[:4])
