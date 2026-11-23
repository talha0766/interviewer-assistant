"""HTML pages: the workspace, the floating overlay, the mock interview."""
from flask import Blueprint, make_response, render_template, request

from .. import config, db, voice
from ..services import bot
from .common import need_session

bp = Blueprint("pages", __name__)


@bp.get("/")
def index():
    return render_template("index.html", accept=config.UPLOAD_ACCEPT)


@bp.get("/overlay/<int:sid>")
def overlay(sid):
    """Compact floating view: current question, key points, live grade, follow-ups, transcript tail."""
    need_session(sid)
    return render_template("overlay.html", sid=sid)


@bp.get("/mock/<int:sid>")
def mock(sid):
    """Mock interview: an AI avatar asks, you answer."""
    need_session(sid)
    db.set_artifact(sid, "practice", {"on": True})  # final scorecard is written as coaching for this interview
    av3d = {"names": voice.interviewer_names(), "kokoro": voice.kokoro_ready()}
    token = request.args.get("bot", "")
    is_bot = bool(token) and bot.sid_for_token(token) == sid     # opened by the Attendee bot (services/bot.py)
    resp = make_response(render_template("mock.html", sid=sid, av3d=av3d, bot=is_bot))
    if is_bot:   # the page's own calls (voice, answers) carry the token as a cookie
        resp.set_cookie("bot_token", token, httponly=True, samesite="Lax", secure=request.is_secure or bot.came_through_tunnel(request))
    return resp


@bp.get("/mock/<int:sid>/controls")
def mock_controls(sid):
    """Small window for the person running a mock interview in a meeting: the presented tab shows only the
    interviewer, so the buttons (Done, Skip, End, the candidate's code) live here, where the candidate can't see them."""
    need_session(sid)
    return render_template("mock_controls.html", sid=sid)
