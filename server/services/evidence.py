"""Everything besides the transcript that the scorecard should weigh, as one text block for its prompt:
each answer's grade (and how AI-written it seemed), job-requirement coverage, the integrity checks and the
delivery numbers. No Gemini call of its own (coverage is refreshed if it is behind the transcript)."""
import traceback

from .. import ai, db
from . import claims, code_check, coverage, delivery, integrity

MAX_INTEGRITY_CHARS = 3500


def _answers(sid, since):
    ig = {a.get("qid"): a for a in integrity.answers_report_rows(sid)}
    out = []
    for q in db.get_questions(sid):
        if not q.get("asked") or (since and (q.get("asked_at") or 0) < since):
            continue
        ev = q.get("evaluation") or {}
        att = (q.get("attempts") or [{}])[-1]
        text = " ".join((q.get("spoken") or q.get("question") or "").split())[:160]
        if not ev or ev.get("status") == "pending":
            out.append(f"- \"{text}\": not graded")
            continue
        a = ig.get(q["id"]) or {}
        pcts = ", ".join(f"{n} {a[k]}%" for k, n in (("ai_like", "AI-like"), ("reading", "read out")) if a.get(k) is not None)
        flag = (f" · integrity: {a['verdict']} AI-written/read out" + (f" ({pcts})" if pcts else "")
                + (f", {a['why'][:120]}" if a.get("why") else "")) if a.get("verdict") in ("likely", "possible") else ""
        if a.get("check"):                               # asked about their own answer: could they explain it?
            flag += (f" · asked to explain part of this answer: {a['check']['label']} ({a['check']['score']}/5)"
                     + (f", {a['check']['note'][:120]}" if a['check'].get("note") else ""))
        if q.get("check"):
            text = "(check question) " + text
        out.append(f"- \"{text}\": {ev.get('score', '?')}/5 {ev.get('verdict') or ev.get('status', '')}"
                   + (" (typed)" if att.get("typed") and not att.get("answer") else "")
                   + (f" · {ev['summary'][:200]}" if ev.get("summary") else "")
                   + (f" · missed: {'; '.join(ev['missed_points'][:3])[:160]}" if ev.get("missed_points") else "")
                   + (f" · {code_check.note(ev['code_problems'])}" if ev.get("code_problems") else "") + flag)
    return out


def _coverage(sid):
    try:
        with ai.hurry():                     # (the scorecard is waiting: the last saved coverage will do)
            items = (coverage.current(sid) or {}).get("items") or []
    except ai.GeminiBusy as e:
        print(f"[coverage {sid}] not updated for the scorecard: {str(e).split(':')[0]}; using the last one", flush=True)
        items = (db.get_artifact(sid, "coverage") or {}).get("items") or []
    except Exception:
        traceback.print_exc()
        items = (db.get_artifact(sid, "coverage") or {}).get("items") or []
    return [f"- {i['requirement']} ({i.get('importance', 'must')}): {i['status'].replace('_', ' ')}"
            + (f", {i['score']}/5" if i["status"] == "tested" else "") for i in items]


def for_scorecard(sid, since=None):
    """since = this round's start (a mock round): only its answers. -> text ("" if there is nothing)."""
    parts = []
    try:
        a = _answers(sid, since)
        if a:
            parts.append("PER-ANSWER GRADES (graded one at a time, right after each answer):\n" + "\n".join(a))
        c = _coverage(sid)
        if c:
            parts.append("JOB REQUIREMENT COVERAGE:\n" + "\n".join(c))
        cl = claims.for_scorecard(sid)
        if cl:
            parts.append("CLAIMS TRACKER (the candidate's claims and whether the interview backed them up):\n" + cl)
        ig = "\n".join(integrity.markdown(sid)).strip()
        if ig:
            parts.append("INTEGRITY CHECKS (flags for review, not verdicts):\n" + ig[:MAX_INTEGRITY_CHARS])
        d = delivery.session_summary([q for q in db.get_questions(sid) if not since or (q.get("asked_at") or 0) >= since])
        if d:
            parts.append(f"DELIVERY (spoken answers): {d['wpm']} words/min, {d['fillers_per_min']} fillers/min, "
                         f"{d['long_pauses']} long pauses" + (f", {d['latency']} s on average before answering" if d.get("latency") is not None else "")
                         + (f". Tips: {'; '.join(d['tips'])}" if d.get("tips") else ""))
    except Exception:
        traceback.print_exc()          # the scorecard still works from the transcript alone
    return "\n\n".join(parts)
