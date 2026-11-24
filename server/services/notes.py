"""Running notes, updated in the background as new transcript arrives (one update at a time per interview)."""
import threading
import traceback

from .. import ai, db
from . import coverage

_locks: dict[int, threading.Lock] = {}
_runs: dict[int, int] = {}


def update(sid, force=False):
    """Merge transcript segments that arrived since the last update into the notes.
    force=False skips if an update is already running (the next chunk will include these segments)."""
    lock = _locks.setdefault(sid, threading.Lock())
    if not lock.acquire(blocking=force):
        return
    try:
        s = db.get_session(sid)
        if not s:                                # deleted meanwhile
            return
        cursor = (db.get_artifact(sid, "notes_cursor") or {}).get("last_id", 0)
        new = db.get_segments(sid, since_id=cursor)
        if not new:
            return
        text = "\n".join(f"{x['speaker']}: {x['text']}" for x in new)
        notes = ai.update_notes(s, db.get_artifact(sid, "notes"), text)
        db.set_artifact(sid, "notes", notes)
        db.set_artifact(sid, "notes_cursor", {"last_id": max(x["id"] for x in new)})
        # refresh skills and coverage every 3rd notes update (the first one too), so they stay current cheaply
        _runs[sid] = _runs.get(sid, 0) + 1
        if _runs[sid] % 3 == 1:
            coverage.refresh_soon(sid)
        if _runs[sid] % 3 == 0:
            db.set_artifact(sid, "skills", ai.extract_skills(s, db.transcript_text(sid)))
    except ai.GeminiBusy as e:                   # busy: the notes catch up next time; one line, not a traceback
        print(f"[notes {sid}] not updated this time: {str(e).split(':')[0]}", flush=True)
    except Exception:
        traceback.print_exc()
    finally:
        lock.release()


def update_soon(sid):
    def run():
        with db.interview(sid):
            update(sid)
    threading.Thread(target=run, daemon=True).start()


def forget(sid):
    _locks.pop(sid, None)
    _runs.pop(sid, None)
