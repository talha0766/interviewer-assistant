"""Answer recordings (services/answer_audio.py): play one back, and how long they're kept. Admin side only."""
from flask import Blueprint, jsonify, send_file

from ..services import answer_audio
from .common import body, need_session

bp = Blueprint("recordings", __name__, url_prefix="/api")
MIME = {".webm": "audio/webm", ".ogg": "audio/ogg", ".mp4": "audio/mp4", ".m4a": "audio/mp4", ".wav": "audio/wav",
        ".mp3": "audio/mpeg", ".flac": "audio/flac"}


@bp.get("/sessions/<int:sid>/audio/<name>")
def play(sid, name):
    """One answer's recording (seekable). 404 once it's past the keep time."""
    need_session(sid)
    p = answer_audio.path(sid, name)
    if not p:
        return jsonify({"error": "recording not kept"}), 404
    return send_file(p, mimetype=MIME.get(p.suffix, "application/octet-stream"), conditional=True, max_age=0)


@bp.get("/settings/recordings")
def get_keep():
    return jsonify({"days": answer_audio.keep_days(), "choices": answer_audio.CHOICES, **answer_audio.usage()})


@bp.put("/settings/recordings")
def set_keep():
    try:
        days = answer_audio.set_keep_days(body().get("days"))
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"days": days, "choices": answer_audio.CHOICES, **answer_audio.usage()})
