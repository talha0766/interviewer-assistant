"""Integrity checks, shared state: the stored record (the "integrity" artifact), the one-writer lock, what each source
reported last (live), and the terminal lines. Used by the other integrity_* modules; services/integrity.py is the
entry point the rest of the app uses."""
import functools
import threading

from .. import db

LOST_AFTER = 12                     # seconds without a heartbeat from the link camera = it stopped
_live: dict[int, dict] = {}         # sid -> {src: {"at": t, "active": [...], "info": {...}}}

# One writer at a time: the camera's and the browser's reports, Gemini's answers and the answer flags arrive on
# different threads, and each reads the record, changes it and writes it back (without this, one write could
# drop the flags another had just added).
_rw = threading.RLock()


def locked(fn):
    @functools.wraps(fn)
    def run(*a, **k):
        with _rw:
            return fn(*a, **k)
    return run


def rec(sid):
    return db.get_artifact(sid, "integrity") or {"t0": None, "events": []}


def say(sid, text):
    print(f"[integrity {sid}] {text}", flush=True)


def mmss(t):
    t = int(max(0, t))
    return f"{t // 60:02d}:{t % 60:02d}"


def ended(sid):
    return bool(rec(sid).get("ended"))
