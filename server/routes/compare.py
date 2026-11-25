"""Hiring decisions and comparing candidates for a role (admin side).

    GET  /compare                      the comparison page (?sid=N opens the role of interview N)
    GET  /api/compare/roles            every role (role title + company) with how many interviews it has
    GET  /api/compare?role=&company=   one row per interview for that role: scores, rubric, flags, decision
    GET  /api/sessions/<sid>/decision  the interviewer's own call on a candidate
    PUT  /api/sessions/<sid>/decision  {status, rating, tags, note} (any of them)

A decision is the interviewer's, never the AI's: status (new / shortlisted / rejected), a 1-5 rating, tags and a
note. Candidates never see it (it isn't in anything their pages are allowed to receive).
"""
import time

from flask import Blueprint, jsonify, render_template, request

from .. import db
from ..services import integrity, roles
from .common import body, need_session

bp = Blueprint("compare", __name__)

STATUSES = ("new", "shortlisted", "rejected")
SERIOUS = {"phone": "phone", "other_person": "another person", "multiple_faces": "2+ faces", "left_page": "left page",
           "pasted_answer": "pasted answer", "outside_help": "outside help", "ai_like": "AI-written",
           "reading": "read out", "other_voice": "other voice", "checks_failed": "camera checks off",
           "devtools": "dev tools"}                                       # flags worth a look on their own (short names)
GLANCES = {"looking_away", "glance"}


def decision(sid):
    d = db.get_artifact(sid, "decision") or {}
    return {"status": d.get("status") if d.get("status") in STATUSES else "new", "rating": d.get("rating") or 0,
            "tags": d.get("tags") or [], "note": d.get("note") or "", "at": d.get("at")}


def _key(text):
    return " ".join((text or "").lower().split())


@bp.get("/compare")
def page():
    return render_template("compare.html")


@bp.get("/api/sessions/<int:sid>/decision")
def get_decision(sid):
    need_session(sid)
    return jsonify(decision(sid))


@bp.put("/api/sessions/<int:sid>/decision")
def put_decision(sid):
    need_session(sid)
    b, d = body(), decision(sid)
    if "status" in b:
        if b["status"] not in STATUSES:
            return jsonify({"error": f"status must be one of {', '.join(STATUSES)}"}), 400
        d["status"] = b["status"]
    if "rating" in b:
        try:
            d["rating"] = max(0, min(5, int(b["rating"] or 0)))
        except (TypeError, ValueError):
            return jsonify({"error": "rating must be 0-5"}), 400
    if "tags" in b:
        tags = b["tags"] if isinstance(b["tags"], list) else str(b["tags"]).split(",")
        d["tags"] = list(dict.fromkeys(t.strip()[:30] for t in tags if t and t.strip()))[:12]
    if "note" in b:
        d["note"] = str(b["note"] or "")[:2000]
    d["at"] = time.time()
    db.set_artifact(sid, "decision", d)
    return jsonify(d)


@bp.get("/api/compare/roles")
def list_roles():
    out = {}
    for s in db.list_sessions():
        k = (_key(s["role_title"]), _key(s["company"]))
        r = out.setdefault(k, {"role_title": s["role_title"] or "", "company": s["company"] or "", "n": 0})
        r["n"] += 1
    return jsonify(sorted(out.values(), key=lambda r: (-r["n"], r["role_title"].lower())))


def _row(s):
    sid = s["id"]
    card = db.get_artifact(sid, "scorecard") or {}
    cand = db.get_artifact(sid, "candidate") or {}
    qs = [q for q in db.get_questions(sid) if q.get("asked") and not q.get("parent_id")]
    grades = [(q.get("evaluation") or {}).get("score") for q in qs]
    grades = [g for g in grades if isinstance(g, (int, float))]
    _, ev = integrity.merged(sid, integrity.shown_rec(sid))
    kinds = integrity.counts(ev)
    flags = {SERIOUS[k]: n for k, n in kinds.items() if k in SERIOUS}
    ai_rows = [r for r in integrity.answers_report_rows(sid) if r.get("verdict") == "likely"]
    return {
        "id": sid, "name": s["candidate_name"], "created_at": s["created_at"],
        "source": "link" if cand else "here", "link_status": cand.get("status", ""),
        "decision": decision(sid),
        "overall": card.get("overall_score"), "recommendation": card.get("recommendation", ""),
        "confidence": card.get("confidence", ""), "scored_at": card.get("at"),
        "technical": (card.get("technical_competency") or {}).get("score"),
        "level": (card.get("technical_competency") or {}).get("estimated_level", ""),
        "competencies": {c["name"]: c.get("score") for c in card.get("competencies") or [] if c.get("name")},
        "rubric": card.get("rubric") or [],
        "answered": len(grades), "asked": len(qs), "avg_grade": round(sum(grades) / len(grades), 1) if grades else None,
        "flags": flags, "flag_total": sum(flags.values()), "glances": sum(n for k, n in kinds.items() if k in GLANCES),
        "ai_likely": len(ai_rows),
        "strengths": (card.get("strengths") or [])[:3], "weaknesses": (card.get("weaknesses") or [])[:3],
    }


@bp.get("/api/compare")
def compare():
    """?role=&company= (or ?sid= for that interview's role)."""
    a = request.args
    if a.get("sid", "").isdigit():
        s = need_session(int(a["sid"]))
        role, company = s["role_title"], s["company"]
    else:
        role, company = a.get("role", ""), a.get("company", "")
    rows = [_row(s) for s in db.list_sessions() if _key(s["role_title"]) == _key(role) and _key(s["company"]) == _key(company)]
    # columns: the rubric's competencies first (in its order), then any others the scorecards used
    order = []
    for r in rows:
        for n in r["rubric"]:
            if n not in order:
                order.append(n)
    for r in rows:
        for n in r["competencies"]:
            if n not in order:
                order.append(n)
    rubric = next((roles.rubric(r["id"]) for r in rows if roles.rubric(r["id"])), [])   # with what "strong" means
    return jsonify({"role_title": role, "company": company, "competencies": order, "rows": rows, "rubric": rubric})
