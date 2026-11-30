"""Integrity checks (services/integrity.py): the candidate's camera page, flags from both watchers, live view."""
import json
import os
import time

from flask import Blueprint, jsonify, make_response, render_template, request, send_file

from .. import config
from ..services import access, bot, integrity, integrity_frames
from .common import body, need_session

bp = Blueprint("integrity", __name__)


def _source(sid, src):
    """Which source a report or picture may count as, or None if this sender may not send one.
    A candidate's own interview page: its camera or its browser. A camera-check link: its camera. The admin's
    mock page: the meeting video (or anything, for tests)."""
    from flask import g
    if g.get("cand_sid") == sid:
        return src if src in ("camera", "browser") else None
    if integrity.sid_for_token(request.cookies.get("cand_token") or request.args.get("c")) == sid:
        return "camera"
    if access.is_admin():
        return src
    return None


def _local_only():
    return None if access.is_admin() else (jsonify({"error": "admin only"}), 403)


@bp.get("/mp/<name>")
def mp(name):
    """MediaPipe's code and models, downloaded from Google the first time and then served from models/mediapipe."""
    try:
        path = integrity.mp_file(name)
    except LookupError:
        return "not found", 404
    except Exception as e:
        return f"Couldn't download {name}: {e}", 502
    mime = {"mjs": "text/javascript", "js": "text/javascript", "wasm": "application/wasm"}.get(name.rsplit(".", 1)[-1],
                                                                                              "application/octet-stream")
    resp = send_file(path, mimetype=mime, max_age=86400 * 30)
    return resp


@bp.get("/check/<int:sid>")
def check_page(sid):
    """The candidate's camera check: they read what's checked, agree, and their webcam is analysed in their browser."""
    need_session(sid)
    token = request.args.get("c", "")
    if integrity.sid_for_token(token) != sid:
        return "This link isn't valid any more. Ask the interviewer for a new one.", 403
    resp = make_response(render_template("check.html", sid=sid))
    resp.set_cookie("cand_token", token, httponly=True, samesite="Lax",
                    secure=request.is_secure or bot.came_through_tunnel(request))
    return resp


@bp.post("/api/integrity/<int:sid>/link")
def link(sid):
    """JSON {public_url} -> {url}: the candidate's camera link (the same one each time for this interview)."""
    need_session(sid)
    if (deny := _local_only()):
        return deny
    try:
        return jsonify({"url": integrity.make_link(sid, body().get("public_url", ""))})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@bp.post("/api/integrity/<int:sid>/start")
def start(sid):
    """The interview started (mock page): clear earlier flags, count times from now."""
    need_session(sid)
    if not access.may_run(sid):
        return jsonify({"error": "not allowed"}), 403
    c = access.candidate(sid)
    if c and c.get("status") == "finished":          # a link interview that's over: its checks stay as they are
        print(f"[integrity {sid}] ignored a restart: this candidate's interview is finished", flush=True)
        return jsonify({"error": "this interview is finished"}), 409
    integrity.start(sid, body().get("t0") or time.time(), waiting=bool(body().get("waiting")))
    return jsonify({"ok": True})


# INTEGRITY_DEBUG=1 in .env: candidate pages also send their live state (phone scores, detector), for tuning the
# checks. Off by default: the candidate could watch those numbers in the developer tools.
DEBUG = os.getenv("INTEGRITY_DEBUG", "0") == "1"


@bp.post("/api/integrity/<int:sid>/report")
def report(sid):
    """From a watcher: {src: meeting|camera|browser, events: [...], active: [...], info: {...}}."""
    need_session(sid)
    b = body()
    src = _source(sid, b.get("src"))
    if not src:
        return jsonify({"error": "not allowed"}), 403
    if integrity.ended(sid):                 # the interview is over: tell the page to stop, keep nothing new
        return jsonify({"ok": True, "ended": True})
    try:
        integrity.report(sid, src, b.get("events") or [], b.get("active") or [], b.get("info") or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    # the reply says nothing about what was flagged; "more" asks a candidate page for its live state (tuning only);
    # "frames" asks the camera page for the camera debugger's frames (INTEGRITY_FRAMES=1, testing only)
    return jsonify({"ok": True, **({"more": True} if DEBUG and src != "meeting" else {}),
                    **({"frames": config.INTEGRITY_FRAMES_EVERY} if config.INTEGRITY_FRAMES and src == "camera" else {})})


@bp.post("/api/integrity/<int:sid>/frame")
def frame(sid):
    """The camera debugger (INTEGRITY_FRAMES=1): one plain frame (multipart image) and what the checks made of it
    (meta, JSON). From the candidate's camera page only."""
    need_session(sid)
    if _source(sid, "camera") != "camera":
        return jsonify({"error": "not allowed"}), 403
    if not config.INTEGRITY_FRAMES or integrity.ended(sid):
        return jsonify({"ok": True, "off": True})
    f = request.files.get("image")
    try:
        meta = json.loads(request.form.get("meta") or "{}")
    except ValueError:
        meta = {}
    try:
        integrity_frames.save_frame(sid, f.read() if f else b"", meta)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


@bp.post("/api/integrity/<int:sid>/end")
def end(sid):
    """The interview is over (mock page): the candidate's camera page stops at its next report."""
    need_session(sid)
    if not access.may_run(sid):
        return jsonify({"error": "not allowed"}), 403
    integrity.end(sid)
    return jsonify({"ok": True})


@bp.post("/api/integrity/<int:sid>/snapshot")
def snapshot(sid):
    """A picture of the moment a flag started (multipart: image, kind = phone | multiple_faces, score, src).
    From the candidate's page (through the tunnel: always "camera") or the mock page ("meeting")."""
    need_session(sid)
    src = _source(sid, request.form.get("src", "camera"))
    if not src:
        return jsonify({"error": "not allowed"}), 403
    f, cf = request.files.get("image"), request.files.get("clean")
    try:
        name = integrity.save_snapshot(sid, request.form.get("kind", ""), f.read() if f else b"",
                                       float(request.form.get("score") or 0), src, clean=cf.read() if cf else None)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, **({"name": name} if src == "meeting" or DEBUG else {})})


@bp.get("/api/integrity/snapshot/<name>")
def snapshot_file(name):
    """For the controls window (this computer only): a saved snapshot."""
    if (deny := _local_only()):
        return deny
    try:
        return send_file(integrity.snapshot_path(name), mimetype="image/jpeg")
    except LookupError:
        return "not found", 404


@bp.get("/api/integrity/<int:sid>/summary")
def summary(sid):
    """For the mock page's feedback: the integrity checks of the latest interview (this computer only)."""
    need_session(sid)
    if (deny := _local_only()):
        return deny
    return jsonify(integrity.summary(sid))


@bp.get("/api/integrity/<int:sid>")
def live(sid):
    """For the controls window: both sources' state, what they see now, the latest flags."""
    need_session(sid)
    if (deny := _local_only()):
        return deny
    integrity.note_camera_lost(sid)
    return jsonify(integrity.live(sid))