"""Earlier interviews with the same candidate, so a new interview (or practice session) builds on them.

Linked automatically when the candidate's name matches (case, spacing and punctuation ignored) and the other
interview was created earlier. If either of the two came through an interview link, the emails the candidates gave
must match too (two different people can share a name); without both emails, a same-name interview is only offered
("hold"), not used, until the interviewer ticks it. You can turn any of them off, or link a differently named interview, from the
workspace (stored in the "history" artifact: {"include": [ids], "exclude": [ids]}).

Used by: question generation, follow-ups, coverage, the coding round, the scorecard and the summary
(through ai.context, which adds an EARLIER INTERVIEWS block). Grading a single answer does not see it."""
import re
import time

from .. import db

MAX_PER_INTERVIEW = 2500   # characters of digest per earlier interview
MAX_TOTAL = 8000


def norm(name):
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (name or "").lower())).strip()


def _links(sid):
    h = db.get_artifact(sid, "history") or {}
    return set(h.get("include") or []), set(h.get("exclude") or [])


def _from_link(sid):
    """-> (came through an interview link, the email the candidate gave, normalised)."""
    c = db.get_artifact(sid, "candidate")
    return bool(c), ((c or {}).get("email") or "").strip().lower()


def same_person(a, b):
    """Two same-name interviews: the same candidate? Interviews you set up yourself: the name is enough. One that
    came through a link: only if both candidates gave an email and they match."""
    (la, ea), (lb, eb) = _from_link(a), _from_link(b)
    return not (la or lb) or (bool(ea) and ea == eb)


def options(sid):
    """Every other interview that could be linked, with whether it's used. Earlier same-name ones first.
    hold = same name and earlier, but not linked by itself (a link interview without matching emails)."""
    me = db.get_session(sid)
    inc, exc = _links(sid)
    out = []
    for x in db.list_sessions():
        if x["id"] == sid:
            continue
        same = norm(x["candidate_name"]) == norm(me["candidate_name"]) and norm(me["candidate_name"]) not in ("", "candidate")
        earlier = (x["created_at"] or 0) < (me["created_at"] or 0)
        match = same and earlier and same_person(sid, x["id"])
        auto, hold = match, same and earlier and not match
        used = (auto or x["id"] in inc) and x["id"] not in exc
        card = db.get_artifact(x["id"], "scorecard") or {}
        out.append({**x, "same_name": same, "earlier": earlier, "auto": auto, "hold": hold, "used": used,
                    "score": card.get("overall_score"), "recommendation": card.get("recommendation")})
    out.sort(key=lambda x: (not x["used"], not x["same_name"], -(x["created_at"] or 0)))
    return out


def linked(sid):
    """Ids of the earlier interviews to use, most recent first."""
    return [x["id"] for x in options(sid) if x["used"]]


def set_link(sid, other, use):
    inc, exc = _links(sid)
    auto = next((x["auto"] for x in options(sid) if x["id"] == other), False)
    inc.discard(other); exc.discard(other)
    if use and not auto:
        inc.add(other)
    if not use and auto:
        exc.add(other)
    db.set_artifact(sid, "history", {"include": sorted(inc), "exclude": sorted(exc)})


def digest(osid):
    """One earlier interview, compressed: what was asked, how it went, what was left open."""
    s = db.get_session(osid)
    when = time.strftime("%d %b %Y", time.localtime(s["created_at"] or 0))
    practice = (db.get_artifact(osid, "practice") or {}).get("on")
    L = [f"## {when}: {s['role_title'] or 'interview'}{' at ' + s['company'] if s['company'] else ''}"
         + (" (mock / practice interview)" if practice else "")]
    sm, card = db.get_artifact(osid, "summary"), db.get_artifact(osid, "scorecard")
    if sm:
        L += [f"Outcome: {sm['recommendation']}. {sm['overview']}",
              "Concerns: " + "; ".join(p["point"] for p in sm["concerns"]),
              "Open questions: " + "; ".join(sm["open_questions"]),
              "Next round focus: " + "; ".join(sm["next_round_focus"])]
    elif card:
        L += [f"Outcome: {card['recommendation']} ({card['overall_score']}/100). {card['summary']}",
              "Strengths: " + "; ".join(p["point"] for p in card["strengths"]),
              "Weaknesses: " + "; ".join(p["point"] for p in card["weaknesses"]),
              "Suggested next steps: " + "; ".join(card["suggested_next_steps"])]
    from .claims import open_lines   # (before the questions: the digest is cut at MAX_PER_INTERVIEW)
    # claims that interview didn't back up: test them this time
    cl = open_lines(osid)
    if cl:
        L.append("Claims not yet backed up (check them in this interview):")
        L += [f"- {c}" for c in cl]
    asked = sorted((q for q in db.get_questions(osid) if q.get("asked_at")), key=lambda q: q["asked_at"])
    if asked:
        L.append("Questions asked (grade):")
        L += [f"- [{(q.get('evaluation') or {}).get('score', '-')}/5] {q.get('title') or q['question'][:160]}".replace("\n", " ")
              for q in asked[:15]]
    cov = (db.get_artifact(osid, "coverage") or {}).get("items") or []
    open_reqs = [c["requirement"] for c in cov if c["status"] != "tested"]
    if open_reqs:
        L.append("Job requirements not covered: " + "; ".join(open_reqs))
    from .delivery import session_summary        # practice sessions: how they came across
    dl = session_summary(db.get_questions(osid))
    if dl and dl["tips"]:
        L.append("Delivery: " + " ".join(dl["tips"]))
    text = "\n".join(L)
    return text[:MAX_PER_INTERVIEW]


def text(sid):
    out, total = [], 0
    for osid in linked(sid):
        d = digest(osid)
        if total + len(d) > MAX_TOTAL:
            break
        out.append(d); total += len(d)
    return "\n\n".join(out)


def session(sid, with_rounds=True):
    """The interview, with its earlier mock rounds and earlier interviews as s["history"] (picked up by ai.context).
    with_rounds=False: not this interview's own rounds. For whatever covers the whole interview (re-scoring it, the
    summary): its transcript already holds every round, so they aren't "earlier", and a stored round's scorecard
    would have it compared with itself ("consistent with the previous mock interview")."""
    from . import rounds
    s = db.get_session(sid)
    if s:
        h = "\n\n".join(x for x in (rounds.digest(sid) if with_rounds else "", text(sid)) if x)
        if h:
            s["history"] = h
    return s


def past_coding_titles(sid):
    return [q.get("title") for osid in linked(sid) for q in db.get_questions(osid) if q.get("coding") and q.get("title")]
