"""The downloadable Markdown report: summary, scorecard, coverage, questions with timing, skills, notes, integrity
checks, transcript."""
from .. import db
from . import delivery, export, integrity, timing


SKIPPED = {"button": "skipped (pressed Skip)", "silent": "skipped (said nothing)", "said": "skipped (asked to)",
           "dont_know": "0/5 (didn't know / understand)"}


def _grade(ev):
    """The Questions asked table's grade: 3/5, or how it was skipped; "not answered" if it never was."""
    if not ev:
        return "not answered"
    if ev.get("skipped") == "after_answer":    # answered, then pressed Skip: the grade of what they said
        return f"{ev.get('score', '')}/5 (then pressed Skip)"
    if ev.get("skipped"):
        return SKIPPED.get(ev["skipped"], "skipped")
    return f"{ev.get('score', '')}/5" if ev.get("status") != "pending" else "being graded"


def markdown(sid):
    s = db.get_session(sid)
    card = db.get_artifact(sid, "scorecard") or {}
    notes = db.get_artifact(sid, "notes") or {}
    sk = db.get_artifact(sid, "skills") or {}
    L = [f"# Interview report - {s['candidate_name']}", f"**Role:** {s['role_title']}  ", f"**Company:** {s['company']}", ""]
    if db.get_artifact(sid, "summary"):
        L += [export.summary_markdown(sid), ""]
    if card:
        L += [f"## Recommendation: {card['recommendation']} ({card['overall_score']}/100, confidence {card['confidence']})",
              card["summary"], "", "## Competencies", "| Competency | Score | Evidence |", "|---|---|---|"]
        L += [f"| {c['name']} | {c['score']}/5 | {c['evidence']} |" for c in card["competencies"]]
        tc = card["technical_competency"]
        L += ["", f"## Technical competency: {tc['score']}/5 ({tc['estimated_level']})", tc["assessment"],
              *([f"- Depth: {', '.join(tc['depth_areas'])}"] if tc.get("depth_areas") else []),   # (no empty lines)
              *([f"- Gaps: {', '.join(tc['gap_areas'])}"] if tc.get("gap_areas") else []),
              "", f"**Communication:** {card['communication_score']}/5", "", "## Strengths"]
        L += [f"- **{p['point']}** - {p['evidence']}" for p in card["strengths"]] or ["None noted."]
        L += ["", "## Weaknesses"] + ([f"- **{p['point']}** - {p['evidence']}" for p in card["weaknesses"]] or ["None noted."])
        L += ["", "## Feedback for the candidate", card["feedback_for_candidate"],
              "", "## Feedback for the hiring team", card["feedback_for_hiring_team"],
              "", "## Next steps"] + [f"- {x}" for x in card["suggested_next_steps"]]
        if card.get("progress"):
            L += ["", "## Compared with earlier interviews", card["progress"]]
    cov = (db.get_artifact(sid, "coverage") or {}).get("items")
    if cov:
        L += ["", "## Job requirements covered", "| Requirement | Status | Score | Evidence |", "|---|---|---|---|"]
        L += [f"| {c['requirement']}{' (must)' if c.get('importance') == 'must' else ''} | {c['status'].replace('_', ' ')} "
              f"| {c['score'] or ''} | {c['evidence']} |" for c in cov]
    asked = sorted((q for q in timing.annotate(sid, db.get_questions(sid)) if q.get("asked_at")), key=lambda q: q["asked_at"])
    if asked:
        L += ["", "## Questions asked", "| # | Question | Grade | Response timing |", "|---|---|---|---|"]
        L += [f"| {i} | {q['question'][:160].replace(chr(10), ' ')} | "
              f"{_grade(q.get('evaluation'))} | {timing.label(q.get('timing'))} |"
              for i, q in enumerate(asked, 1)]
    dl = delivery.session_summary(asked)
    if dl:
        L += ["", "## Delivery (spoken answers)",
              f"- Pace: {dl['wpm']} words a minute (comfortable: {delivery.PACE[0]}-{delivery.PACE[1]})",
              f"- Filler words: {dl['filler_count']} ({dl['fillers_per_min']} a minute)"
              + (": " + ", ".join(f"{k} x{v}" for k, v in dl["fillers"].items()) if dl["fillers"] else ""),
              f"- Long pauses: {dl['long_pauses']}"] + ([f"- Average time to start: {dl['latency']} s"] if dl["latency"] is not None else [])
        L += [f"- {t}" for t in dl["tips"]]
    if sk.get("skills"):
        L += ["", "## Skills", "| Skill | Level shown (0-5) | Source | In JD | Evidence |", "|---|---|---|---|---|"]
        L += [f"| {x['name']} | {x['demonstrated_level']} | {x['source']} | {'yes' if x['required_by_jd'] else ''} | {x['evidence']} |"
              for x in sk["skills"]]
    if notes:
        L += ["", "## Notes", notes.get("summary", "")] + [f"- **{a['topic']}** ({a['quality']}): {a['candidate_said']}"
                                                          for a in notes.get("answers", [])]
    from . import claims
    L += claims.markdown(sid)
    L += integrity.markdown(sid)
    L += ["", "## Transcript", "```", db.transcript_text(sid), "```"]
    return "\n".join(L)


def filename(sid):
    name = (db.get_session(sid)["candidate_name"] or "candidate").replace(" ", "_")
    return f"interview_{name}.md"
