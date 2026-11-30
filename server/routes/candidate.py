"""The candidate's side (services/access.py): an interview link -> their details and resume -> the interview with
the virtual interviewer -> their results (scores, strengths, what to improve, overall feedback; nothing else)."""
import re
import threading
import time

from flask import Blueprint, abort, g, make_response, redirect, render_template, request

from .. import config, db, voice
from ..extract import guess_name
from ..services import access, prepare, roles
from .common import need_session, read_files

bp = Blueprint("candidate", __name__)

FORCED = {"sListen": "mic", "sFeedback": "end", "sFocus": "", "sOutput": ""}   # not up to a link
DEFAULTS = {"sSilence": "8"}                      # for links made before the link form had it


DOUBLE_SUBMIT_S = 30
_start_lock = threading.Lock()
_just_started = {}     # (link id, name, email) -> (when, interview id, cookie): a second submit within 30 s reuses it


def _cookie(resp, token):
    resp.set_cookie("cand", token, httponly=True, samesite="Lax", max_age=7 * 24 * 3600,
                    secure=request.is_secure or bool(request.headers.get("X-Forwarded-For")))
    return resp


@bp.route("/i/<token>", methods=["GET", "POST"])
def link(token):
    """GET: the welcome page with the form. POST (multipart: name, email (optional), resume, consent): starts the interview."""
    lk = db.get_link(token=token)
    problem = access.link_problem(lk) if lk else "This interview link doesn't exist."
    if problem:
        return render_template("candidate_message.html", title="Interview link", message=problem), 404 if not lk else 410
    if request.method == "GET":
        return render_template("candidate_start.html", link=lk, accept=config.UPLOAD_ACCEPT, error="", form={})
    f = request.form
    name, email = f.get("name", "").strip()[:120], f.get("email", "").strip()[:200]
    resumes, warnings = read_files("resume")
    error = ("Please enter your name." if not name else
             "Please enter a valid email address, or leave it empty." if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) else
             "Please upload your resume." + (f" ({'; '.join(warnings)})" if warnings else "") if not resumes else
             "Please agree to how the interview works." if f.get("consent") != "1" else "")
    if error:
        return render_template("candidate_start.html", link=lk, accept=config.UPLOAD_ACCEPT, error=error, form=f), 400
    filename, text = resumes[0]
    key = (lk["id"], name.lower(), email.lower())
    with _start_lock:
        again = _just_started.get(key)
        if again and time.time() - again[0] < DOUBLE_SUBMIT_S and not db.get_segments(again[1]):
            # the form sent twice (a double click), and that interview hasn't begun: the same interview
            return _cookie(redirect(f"/interview/{again[1]}"), again[2])
        sid, cand = access.start_candidate(lk, name or guess_name(filename, text), email, filename, text)
        _just_started[key] = (time.time(), sid, cand)
    fixed = roles.apply(sid, lk)                     # the role template's rubric and must-ask questions, if any
    more = int((lk.get("settings") or {}).get("sCount") or 8) - fixed
    if more > 0:
        prepare.start(sid, more)                     # the rest generated, ready by the time they press Start
    print(f"[candidate] {name} started interview {sid} from link {lk['id']} ({lk.get('role_title', '')})", flush=True)
    return _cookie(redirect(f"/interview/{sid}"), cand)


@bp.get("/interview/<int:sid>")
def interview(sid):
    """The interview itself: the mock page in candidate mode (no settings, no hiring parts)."""
    need_session(sid)
    c = access.candidate(sid) or abort(404)
    if c.get("status") == "finished":
        return redirect(f"/interview/{sid}/results")
    lk = db.get_link(link_id=c.get("link_id")) or {}
    access.set_status(sid, "started")
    db.set_artifact(sid, "practice", {"on": True})     # the scorecard's feedback is written to the candidate
    av3d = {"names": voice.interviewer_names(), "kokoro": voice.kokoro_ready()}
    settings = {**DEFAULTS, **(lk.get("settings") or {}), **FORCED}
    return render_template("mock.html", sid=sid, av3d=av3d, bot=False, candidate=True, cand_settings=settings)


@bp.get("/interview/<int:sid>/results")
def results(sid):
    """Their results: scores, strengths, what to improve, overall feedback, suggested next steps."""
    s = need_session(sid)
    c = access.candidate(sid) or abort(404)
    card = db.get_artifact(sid, "scorecard")
    waiting = not card and bool(db.get_artifact(sid, "scorecard_waiting"))   # answers kept while Gemini was busy
    return render_template("candidate_results.html", s=s, name=c.get("name", ""),
                           card=access.candidate_card(card) if card else None, waiting=waiting)
