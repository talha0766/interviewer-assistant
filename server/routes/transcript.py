"""Transcript: live audio chunks, whole uploaded recordings, speaker corrections."""
import os
import tempfile

from flask import Blueprint, jsonify, request

from .. import ai, db
from ..services import notes, recording
from .common import body, err, need_session

bp = Blueprint("transcript", __name__, url_prefix="/api")

PLAIN_AUDIO = {".mp3": "audio/mp3", ".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg",
               ".aac": "audio/aac", ".aiff": "audio/aiff"}


@bp.post("/sessions/<int:sid>/audio")
def audio(sid):
    """One recorded chunk. Form: audio, source = mic | tab | room, offset = seconds since recording started."""
    s = need_session(sid)
    fs = request.files.get("audio")
    if not fs:
        return jsonify({"error": "no audio"}), 400
    source = request.form.get("source", "room")
    offset = float(request.form.get("offset", 0))
    raw = fs.read()
    try:
        ext = os.path.splitext(fs.filename or "")[1].lower() or ".webm"
        if ext in PLAIN_AUDIO:
            data, mime = raw, PLAIN_AUDIO[ext]
        else:  # webm/opus from the browser, m4a, mp4, etc.
            data, mime = ai.to_flac(raw, ext), "audio/flac"
        segs = ai.transcribe(s, data, mime, source, db.transcript_text(sid, last_n=12))
        rows = [{"speaker": x["speaker"], "text": x["text"].strip(), "t_start": offset + float(x.get("start_sec", 0))}
                for x in segs if x.get("text", "").strip()]
        db.add_segments(sid, rows, source)
        if any(r["speaker"] == "Candidate" for r in rows) or source == "room":
            notes.update_soon(sid)
        return jsonify({"segments": rows})
    except Exception as e:
        return err(e)


@bp.post("/sessions/<int:sid>/recording")
def upload_recording(sid):
    """Whole recording (audio or video, any length). Saved to disk, split into 10-minute parts and
    transcribed one after another in the background; progress is in the session state as 'upload_job'."""
    need_session(sid)
    fs = request.files.get("audio")
    if not fs or not fs.filename:
        return jsonify({"error": "no file"}), 400
    if recording.is_running(sid):
        return jsonify({"error": "A recording is already being transcribed for this interview."}), 409
    tmp = tempfile.mkdtemp(prefix="rec_")
    path = os.path.join(tmp, "upload" + (os.path.splitext(fs.filename)[1] or ".bin"))
    fs.save(path)  # streams to disk, never fully in memory
    recording.start(sid, path, tmp, fs.filename, float(request.form.get("offset", 0)))
    return jsonify({"ok": True})


@bp.patch("/segments/<int:seg_id>")
def relabel(seg_id):
    """Manual speaker correction from the UI."""
    db.set_speaker(seg_id, body().get("speaker", "Candidate"))
    return jsonify({"ok": True})
