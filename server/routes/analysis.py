"""After (or during) the interview: notes, skills, scorecard, coding round, screen code review, report."""
import time

from flask import Blueprint, Response, jsonify, request

from .. import ai, coding_sources, db
from ..services import coverage, deferred, evidence, export, grading, history, notes, report, rounds, summary
from .common import err, need_session

bp = Blueprint("analysis", __name__, url_prefix="/api")


@bp.post("/sessions/<int:sid>/notes")
def refresh_notes(sid):
    need_session(sid)
    notes.update(sid, force=True)
    return jsonify(db.get_artifact(sid, "notes") or {})


@bp.post("/sessions/<int:sid>/skills")
def skills(sid):
    s = need_session(sid)
    try:
        result = ai.extract_skills(s, db.transcript_text(sid))
        db.set_artifact(sid, "skills", result)
        return jsonify(result)
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/evaluate")
def evaluate(sid):
    need_session(sid)
    if deferred.pending(sid):      # answers kept while Gemini was busy: grade them first, so none are left out
        print(f"[mock {sid}] waiting for {deferred.pending(sid)} kept answer(s) before the scorecard", flush=True)
        deferred.wait(sid, timeout=600)
    s = history.session(sid)   # + earlier interviews with this candidate
    try:
        notes.update(sid, force=True)  # make sure notes include the tail of the interview
        sk_before = db.get_artifact(sid, "skills")   # the skills report is refreshed by the scorecard call itself
        practice = bool((db.get_artifact(sid, "practice") or {}).get("on"))  # set by the mock-interview page
        is_round = bool((request.json or {}).get("round")) and rounds.current_start(sid)   # end of a mock round
        if is_round:
            coverage.refresh_soon(sid)   # mocks skip it per answer (unless coverage-driven): once now, alongside the scorecard
        scored = (rounds.transcript(sid) if is_round else None) or db.transcript_text(sid, ids=True)
        ev = evidence.for_scorecard(sid, rounds.current_start(sid) if is_round else None)   # grades, coverage, integrity
        card = ai.evaluate(s, scored, db.get_artifact(sid, "notes"), sk_before, practice=practice, with_skills=True,
                           **({"evidence": ev} if ev else {}))
        sk = card.pop("skills_report", None)
        if sk:
            db.set_artifact(sid, "skills", sk)
        card["at"] = time.time()
        card["weighed"] = [n for h, n in (("PER-ANSWER", "answer grades"), ("JOB REQUIREMENT", "coverage"),
                                          ("INTEGRITY", "integrity checks"), ("DELIVERY", "delivery")) if h in ev]
        print(f"[scorecard {sid}] weighed the transcript" + "".join(f", {n}" for n in card["weighed"])
              + f" -> {card.get('overall_score')}/100, {card.get('recommendation')}, confidence {card.get('confidence')}",
              flush=True)
        db.set_artifact(sid, "scorecard", card)
        if is_round:
            rounds.finish(sid, card)
        return jsonify(card)
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/coding")
def coding(sid):
    need_session(sid)
    s = history.session(sid)   # + earlier interviews with this candidate
    try:
        sk = db.get_artifact(sid, "skills") or ai.extract_skills(s, db.transcript_text(sid))
        db.set_artifact(sid, "skills", sk)
        items = coding_sources.build_coding_round(ai.plan_coding_questions(s, sk))
        db.set_artifact(sid, "coding", items)
        return jsonify(items)
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/snapshot")
def snapshot(sid):
    """Frame grabbed from the candidate's shared screen (or an uploaded/pasted image) -> Gemini code review."""
    s = need_session(sid)
    img = request.files.get("image")
    if not img:
        return jsonify({"error": "no image"}), 400
    context = request.form.get("context") or (grading.last_asked(sid) or {}).get("question", "")
    try:
        review = ai.review_snapshot(s, img.read(), img.mimetype or "image/png", context)
        review.update(at=time.time(), question=context)
        db.set_artifact(sid, "code_reviews", (db.get_artifact(sid, "code_reviews") or []) + [review])
        return jsonify(review)
    except Exception as e:
        return err(e)


@bp.get("/sessions/<int:sid>/report.md")
def report_md(sid):
    need_session(sid)
    return Response(report.markdown(sid), mimetype="text/markdown",
                    headers={"Content-Disposition": f"attachment; filename={report.filename(sid)}"})


@bp.post("/sessions/<int:sid>/coverage")
def refresh_coverage(sid):
    """Which job requirements the interview has tested so far (also refreshed automatically with the notes)."""
    need_session(sid)
    try:
        return jsonify(coverage.refresh(sid))
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/summary")
def write_summary(sid):
    """The structured one-page summary of the interview."""
    need_session(sid)
    try:
        return jsonify(summary.build(sid))
    except Exception as e:
        return err(e)


def _download(data, name, mime):
    return Response(data, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.get("/sessions/<int:sid>/transcript.<fmt>")
def transcript_file(sid, fmt):
    """The transcript as txt, md, srt or vtt (subtitles with timestamps) or docx (Word)."""
    need_session(sid)
    if fmt not in export.TRANSCRIPT_TYPES:
        return jsonify({"error": f"format must be one of {list(export.TRANSCRIPT_TYPES)}"}), 400
    data, name = export.transcript(sid, fmt)
    return _download(data, name, export.TRANSCRIPT_TYPES[fmt])


@bp.get("/sessions/<int:sid>/summary.<fmt>")
def summary_file(sid, fmt):
    need_session(sid)
    if fmt not in export.SUMMARY_TYPES:
        return jsonify({"error": f"format must be one of {list(export.SUMMARY_TYPES)}"}), 400
    out = export.summary(sid, fmt)
    if not out:
        return jsonify({"error": "No summary yet: click Summarize first."}), 404
    return _download(*out, export.SUMMARY_TYPES[fmt])
