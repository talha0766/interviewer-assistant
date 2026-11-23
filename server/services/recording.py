"""Whole uploaded recordings: split into 10-minute parts and transcribe them one by one in the background.
Progress is kept in the interview's 'upload_job' artifact."""
import os
import shutil
import threading
import traceback

from .. import ai, db
from . import notes


def is_running(sid):
    return (db.get_artifact(sid, "upload_job") or {}).get("status") == "running"


def start(sid, path, tmp, filename, offset):
    db.set_artifact(sid, "upload_job", {"status": "running", "file": filename, "done": 0, "total": 0})
    threading.Thread(target=_run, args=(sid, path, tmp, filename, offset), daemon=True).start()


def _run(sid, path, tmp, filename, offset):
    job = {"status": "running", "file": filename, "done": 0, "total": 0}
    try:
        parts = ai.split_audio(path, tmp)
        os.remove(path)
        job["total"] = len(parts)
        db.set_artifact(sid, "upload_job", job)
        for start_sec, part in parts:
            with open(part, "rb") as f:
                data = f.read()
            segs = ai.transcribe(db.get_session(sid), data, "audio/flac", "room", db.transcript_text(sid, last_n=12))
            db.add_segments(sid, [{"speaker": x["speaker"], "text": x["text"].strip(),
                                   "t_start": offset + start_sec + float(x.get("start_sec", 0))}
                                  for x in segs if x.get("text", "").strip()], "upload")
            notes.update(sid, force=True)
            job["done"] += 1
            db.set_artifact(sid, "upload_job", job)
        job["status"] = "done"
    except Exception as e:
        traceback.print_exc()
        job.update(status="error", error=f"{type(e).__name__}: {e}")
    finally:
        db.set_artifact(sid, "upload_job", job)
        shutil.rmtree(tmp, ignore_errors=True)
