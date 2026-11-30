"""After (or during) the interview: notes, skills, scorecard, coding round, screen code review, report."""
import threading
import re
import time

from flask import Blueprint, Response, jsonify, request

from .. import ai, coding_sources, db
from ..services import claims, coverage, deferred, later, evidence, export, grading, history, notes, report, roles, rounds, summary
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


WAIT_FOR_KEPT = 20        # s the scorecard waits for answers kept while Gemini was busy, before saying "not yet"
_eval_locks: dict[int, threading.Lock] = {}
_eval_locks_guard = threading.Lock()


def _basis(sid):
    """What a scorecard was made from: the transcript's length and the graded answers. The same -> nothing new to
    score (Finish & build report keeps the scorecard instead of making a different one from the same interview)."""
    graded = [[q["id"], (q.get("evaluation") or {}).get("score")] for q in db.get_questions(sid) if q.get("evaluation")]
    segs = db.get_segments(sid)
    return {"segments": len(segs), "last": segs[-1]["id"] if segs else 0, "graded": sorted(graded)}


LINE_REF = re.compile(r"\s*\((?:see |at |in )?(?:lines?|segments?|#)\s*#?\d+(?:\s*(?:,|and|-|–)\s*#?\d+)*\)"
                      r"|\s*\b(?:in|at|on|from)\s+(?:lines?|segments?)\s*#?\d+(?:\s*(?:,|and|-|–)\s*#?\d+)*"
                      r"|\s*\[#\d+(?:\s+\d+:\d+)?\]", re.I)


def no_line_refs(text):
    """Drop transcript line numbers from text people read ("in line 640", "(line 644)", "[#12 03:15]")."""
    return re.sub(r"\s+([,.;:])", r"\1", LINE_REF.sub("", text or "")).strip()


@bp.post("/sessions/<int:sid>/evaluate")
def evaluate(sid):
    """The scorecard. If answers kept while Gemini was busy are still being graded (services/deferred.py), it waits
    WAIT_FOR_KEPT s at most, then answers 202 {waiting: n, retry_in} without a scorecard: the page shows "finishing
    up" and asks again, and deferred.py makes the scorecard itself once they're done (so it's ready even if the
    page was closed). {"anyway": true} skips the wait. Only one scorecard per interview is made at a time; a second
    request meanwhile gets that one."""
    need_session(sid)
    b = request.get_json(silent=True) or {}
    if deferred.pending(sid) and not b.get("anyway"):
        print(f"[mock {sid}] waiting for {deferred.pending(sid)} kept answer(s) before the scorecard", flush=True)
        if not deferred.wait(sid, WAIT_FOR_KEPT):
            db.set_artifact(sid, "scorecard_waiting", {"round": bool(b.get("round")), "at": time.time()})
            return jsonify({"waiting": deferred.pending(sid), "retry_in": 15}), 202
    if later.pending(sid):                     # answers graded after the reply (services/later.py): their grades first
        print(f"[mock {sid}] waiting for {later.pending(sid)} answer grade(s) before the scorecard", flush=True)
        if later.wait(sid, 90):
            print(f"[mock {sid}] {later.pending(sid)} grade(s) still not written: the scorecard goes without them", flush=True)
    basis = _basis(sid)
    old = db.get_artifact(sid, "scorecard")
    if b.get("if_stale") and old and old.get("basis") == basis:   # nothing new since it was made: the same scorecard
        print(f"[scorecard {sid}] nothing new since the last one: kept it ({old.get('overall_score')}/100)", flush=True)
        return jsonify(old)
    with _eval_locks_guard:
        lock = _eval_locks.setdefault(sid, threading.Lock())
    if not lock.acquire(blocking=False):      # being made right now (e.g. by deferred.py): wait for it, return it
        lock.acquire()
        card = db.get_artifact(sid, "scorecard")
        if card and time.time() - card.get("at", 0) < 120:
            lock.release()
            return jsonify(card)
    try:
        is_round = bool(b.get("round")) and rounds.current_start(sid)   # end of a mock round
        # + earlier interviews with this candidate; the earlier rounds of this one only when scoring a new round
        # (re-scoring the whole interview covers them all: it isn't compared with its own earlier scorecard)
        s = history.session(sid, with_rounds=bool(is_round))
        with ai.hurry():               # make sure notes include the tail of the interview (not worth a long wait)
            notes.update(sid, force=True)
        sk_before = db.get_artifact(sid, "skills")   # the skills report is refreshed by the scorecard call itself
        practice = bool((db.get_artifact(sid, "practice") or {}).get("on"))  # set by the mock-interview page
        if is_round:
            coverage.refresh_soon(sid)   # mocks skip it per answer (unless coverage-driven): once now, alongside the scorecard
        scored = (rounds.transcript(sid) if is_round else None) or db.transcript_text(sid, ids=True)
        ev = evidence.for_scorecard(sid, rounds.current_start(sid) if is_round else None)   # grades, coverage, integrity
        rub = roles.rubric(sid)                                   # the role template's competencies, if any
        card = ai.groq_backup(lambda: ai.evaluate(                # (Gemini busy: Groq, if it fits)
            s, scored, db.get_artifact(sid, "notes"), sk_before, practice=practice, with_skills=True,
            **({"evidence": ev} if ev else {}), **({"rubric": roles.scorecard_block(rub)} if rub else {})), "scorecard")
        if rub:                                                   # in the rubric's order (Gemini sometimes reorders)
            order = {r["name"].lower(): i for i, r in enumerate(rub)}
            card["competencies"] = sorted(card.get("competencies") or [], key=lambda c: order.get(c.get("name", "").lower(), 99))
            card["rubric"] = [r["name"] for r in rub]
        for k in ("feedback_for_candidate", "feedback_for_hiring_team", "recommendation_rationale", "summary"):
            if isinstance(card.get(k), str):              # (the transcript's line numbers mean nothing to a reader:
                card[k] = no_line_refs(card[k])           #  "when asked about TF-IDF in line 640")
        sk = card.pop("skills_report", None)
        if sk:
            db.set_artifact(sid, "skills", sk)
        card["at"] = time.time()
        card["basis"] = basis
        card["weighed"] = [n for h, n in (("PER-ANSWER", "answer grades"), ("JOB REQUIREMENT", "coverage"),
                                          ("INTEGRITY", "integrity checks"), ("DELIVERY", "delivery"),
                                          ("CLAIMS", "claims")) if h in ev]
        print(f"[scorecard {sid}] weighed the transcript" + "".join(f", {n}" for n in card["weighed"])
              + f" -> {card.get('overall_score')}/100, {card.get('recommendation')}, confidence {card.get('confidence')}",
              flush=True)
        db.set_artifact(sid, "scorecard", card)
        db.delete_artifact(sid, "scorecard_waiting")
        if is_round:
            rounds.finish(sid, card)
        claims.refresh_soon(sid)          # the claims tracker, in the background (skipped if nothing new was said)
        return jsonify(card)
    except Exception as e:
        return err(e)
    finally:
        lock.release()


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


@bp.post("/sessions/<int:sid>/claims")
def refresh_claims(sid):
    """The claims tracker, built again now: resume and interview claims, supported or not (services/claims.py)."""
    need_session(sid)
    try:
        return jsonify(claims.refresh(sid))
    except Exception as e:
        return err(e)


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
