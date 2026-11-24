"""Interviews (sessions) and the documents attached to them."""
from flask import Blueprint, jsonify, request

from .. import db
from ..extract import guess_name
from ..services import answer_audio, delivery, history, notes, prepare, roles, rounds, timing
from . import compare
from .common import body, need_session, read_files

bp = Blueprint("sessions", __name__, url_prefix="/api")


@bp.post("/sessions")
def create_sessions():
    """Multipart form. Text: company, role_title, company_info, job_description, resume_text, candidate_name.
    Files (all multi-file): jd_files, company_files, resumes, other_files. One interview per resume;
    the JD, company and other files are attached to every one of them."""
    f = request.form
    jd_docs, w1 = read_files("jd_files", "jd_file")
    company_docs, w2 = read_files("company_files")
    other_docs, w3 = read_files("other_files")
    resumes, w4 = read_files("resumes")
    warnings = w1 + w2 + w3 + w4
    if not f.get("job_description", "").strip() and not jd_docs:
        return jsonify({"error": "Add a job description (paste it or upload a file).", "warnings": warnings}), 400

    common = dict(company=f.get("company", ""), company_info=f.get("company_info", ""),
                  role_title=f.get("role_title", ""), job_description=f.get("job_description", ""))
    shared = [("jd", d) for d in jd_docs] + [("company", d) for d in company_docs] + [("other", d) for d in other_docs]
    ids = []
    for filename, text in resumes:
        sid = db.create_session(**common, resume_text="", candidate_name=guess_name(filename, text))
        db.add_document(sid, "resume", filename, text)
        ids.append(sid)
    if f.get("resume_text", "").strip():
        ids.append(db.create_session(**common, resume_text=f["resume_text"],
                                     candidate_name=f.get("candidate_name") or "Candidate"))
    if not ids:
        return jsonify({"error": "Add at least one resume (upload or paste).", "warnings": warnings}), 400
    role = db.get_role(int(f["role_id"])) if f.get("role_id", "").isdigit() else None   # a role template picked
    for sid in ids:
        for kind, (filename, text) in shared:
            db.add_document(sid, kind, filename, text)
        if role:
            roles.apply(sid, role)                   # its rubric and must-ask questions
    return jsonify({"session_ids": ids, "warnings": warnings})


@bp.get("/sessions")
def sessions():
    """All interviews; from_link = taken by a candidate through an interview link."""
    out = db.list_sessions()
    for s in out:
        c = db.get_artifact(s["id"], "candidate")
        s["from_link"] = bool(c)
        if c:
            s["status"] = c.get("status", "")
        d = compare.decision(s["id"])                # the interviewer's call, for the list's filter
        s["decision"], s["rating"], s["tags"] = d["status"], d["rating"], d["tags"]
        s["score"] = (db.get_artifact(s["id"], "scorecard") or {}).get("overall_score")
    return jsonify(out)


@bp.get("/sessions/<int:sid>")
def session_state(sid):
    s = need_session(sid)
    segs = db.get_segments(sid)
    questions = timing.annotate(sid, db.get_questions(sid), segs)   # each asked one gets "timing"
    answer_audio.annotate(sid, questions)                           # and each kept recording a URL to play it
    return jsonify({
        "session": {k: s[k] for k in ("id", "candidate_name", "role_title", "company")},
        "typed": {k: db.get_session_row(sid)[k] or "" for k in db.PASTED_FIELDS},   # pasted text, editable
        "documents": db.list_documents(sid),
        "questions": questions,
        "segments": segs,
        "notes": db.get_artifact(sid, "notes"),
        "skills": db.get_artifact(sid, "skills"),
        "coding": db.get_artifact(sid, "coding"),
        "code_reviews": db.get_artifact(sid, "code_reviews") or [],
        "upload_job": db.get_artifact(sid, "upload_job"),
        "scorecard": db.get_artifact(sid, "scorecard"),
        "coverage": db.get_artifact(sid, "coverage"),
        "requirements": (db.get_artifact(sid, "requirements") or {}).get("items"),
        "summary": db.get_artifact(sid, "summary"),
        "decision": compare.decision(sid),                 # the interviewer's own call (status, rating, tags, note)
        "rubric": db.get_artifact(sid, "rubric"),          # from a role template: what the scorecard scores
        "warmup": db.get_artifact(sid, "warmup"),          # the unscored warm-up: did the microphone work
        "claims": db.get_artifact(sid, "claims"),          # the claims tracker (services/claims.py)
        "delivery": delivery.session_summary(questions),   # mock interviews: pace, fillers, pauses overall
        "history": history.options(sid),
        "rounds": [{"at": r["at"], "score": r["scorecard"].get("overall_score"), "recommendation": r["scorecard"].get("recommendation"),
                    "questions": len(r["question_ids"])} for r in rounds.items(sid)],   # mock rounds in this interview   # other interviews; "used" = earlier ones with this candidate that are taken into account
    })


@bp.delete("/sessions/<int:sid>")
def delete_session(sid):
    need_session(sid)
    db.delete_session(sid)
    notes.forget(sid)
    prepare.forget(sid)
    return jsonify({"ok": True})


@bp.patch("/sessions/<int:sid>")
def update(sid):
    """JSON with any of candidate_name, role_title, company, company_info, job_description, resume_text: the text
    typed or pasted when the interview was created. all_for_role = true also changes the role-wide fields
    (role_title, company, company_info, job_description) on every interview with the same role and company."""
    need_session(sid)
    b = body()
    fields = {k: (b[k] or "").strip() for k in db.PASTED_FIELDS if k in b}
    if "candidate_name" in fields and not fields["candidate_name"]:
        del fields["candidate_name"]          # a name can't be blank
    targets = [sid]
    if b.get("all_for_role"):
        me = db.get_session_row(sid)
        targets = [x["id"] for x in db.list_sessions() if x["role_title"] == me["role_title"] and x["company"] == me["company"]]
    role_wide = {k: v for k, v in fields.items() if k in ("role_title", "company", "company_info", "job_description")}
    for t in targets:
        db.update_session(t, **(fields if t == sid else role_wide))
    return jsonify({"ok": True, "interviews": len(targets)})


@bp.post("/sessions/<int:sid>/history")
def link_history(sid):
    """JSON {id, use: true|false}: take another interview into account as an earlier one with this candidate (or stop)."""
    need_session(sid)
    b = body()
    other = int(b.get("id") or 0)
    if not db.get_session(other) or other == sid:
        return jsonify({"error": "interview not found"}), 404
    history.set_link(sid, other, bool(b.get("use")))
    return jsonify(history.options(sid))


# ------------------------------------------------------------------ documents on an existing interview
@bp.post("/sessions/<int:sid>/documents")
def add_documents(sid):
    """Form: kind = jd | company | resume | other, files = one or more files.
    all_for_role=1 also attaches JD/company docs to every interview with the same role + company."""
    s = need_session(sid)
    kind = request.form.get("kind", "other")
    if kind not in db.DOC_FIELD:
        return jsonify({"error": f"kind must be one of {list(db.DOC_FIELD)}"}), 400
    docs, warnings = read_files("files")
    targets = [sid]
    if request.form.get("all_for_role") == "1" and kind in ("jd", "company"):
        targets = [x["id"] for x in db.list_sessions()
                   if x["role_title"] == s["role_title"] and x["company"] == s["company"]]
    for t in targets:
        for filename, text in docs:
            db.add_document(t, kind, filename, text)
    return jsonify({"documents": db.list_documents(sid), "added": len(docs), "interviews": len(targets),
                    "warnings": warnings})


@bp.delete("/documents/<int:doc_id>")
def delete_document(doc_id):
    db.delete_document(doc_id)
    return jsonify({"ok": True})
