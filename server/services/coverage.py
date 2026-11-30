"""Coverage tracker: which of the job's requirements the interview has tested so far, how well, and what to ask next.

The requirement list is read from the JD once and kept until the JD or company documents change."""
import hashlib
import threading
import time
import traceback

from .. import ai, db
from . import history

_locks: dict[int, threading.Lock] = {}


def _docs_key(session):
    return hashlib.sha1((session.get("job_description", "") + "\n" + session.get("company_info", "")).encode()).hexdigest()


def requirements(sid):
    """The JD's requirement checklist, extracted once (again if the JD changes)."""
    s = db.get_session(sid)
    if not s:                                  # deleted
        return []
    key = _docs_key(s)
    saved = db.get_artifact(sid, "requirements") or {}
    if saved.get("key") != key or not saved.get("items"):
        saved = {"key": key, "items": ai.extract_requirements(s)}
        db.set_artifact(sid, "requirements", saved)
    return saved["items"]


def refresh(sid, wait=True):
    """Recompute coverage. wait=False skips if a refresh is already running for this interview."""
    lock = _locks.setdefault(sid, threading.Lock())
    if not lock.acquire(blocking=wait):
        return db.get_artifact(sid, "coverage")
    try:
        saved = db.get_artifact(sid, "coverage") or {}
        if not wait and saved.get("items") and saved.get("seg_max") == _seg_max(sid):
            return saved                       # nothing new said since the last refresh: skip the call
        if not db.get_session(sid):            # deleted meanwhile
            return None
        reqs = requirements(sid)
        qs = [{"id": q["id"], "question": q["question"][:300], "skill": q.get("skill", ""),
               "grade": (q.get("evaluation") or {}).get("score"), "asked": bool(q.get("asked"))}
              for q in db.get_questions(sid)]
        s = history.session(sid)
        if not s:                              # deleted meanwhile
            return None
        items = ai.coverage(s, reqs, qs, db.transcript_text(sid, ids=True))
        imp = {r["requirement"]: r for r in reqs}
        for it in items:                       # keep importance / area next to each item
            r = imp.get(it["requirement"], {})
            it["importance"], it["area"] = r.get("importance", "must"), r.get("area", "other")
        out = {"items": items, "at": time.time(), "seg_max": _seg_max(sid)}
        db.set_artifact(sid, "coverage", out)
        return out
    finally:
        lock.release()


def _seg_max(sid):
    segs = db.get_segments(sid)
    return max((x["id"] for x in segs), default=0)


def current(sid, at_most=None):
    """Coverage that includes everything said so far: reuses the saved one if no transcript was added since.
    at_most = seconds to wait for it (the next question, live): after that, the last saved one, a step behind
    (pick_next doesn't chase what was just asked anyway), while the refresh finishes in the background."""
    cov = db.get_artifact(sid, "coverage")
    if cov and cov.get("seg_max") == _seg_max(sid):
        return cov
    lock = _locks.setdefault(sid, threading.Lock())
    if at_most is not None and cov and cov.get("items"):
        if lock.acquire(timeout=at_most):
            lock.release()
        newer = db.get_artifact(sid, "coverage")
        if newer and newer.get("seg_max") == _seg_max(sid):
            return newer
        if lock.locked():
            print(f"[coverage {sid}] still being updated: the next question goes by the last one", flush=True)
            return newer or cov
        refresh_soon(sid)
        return newer or cov
    with lock:              # a refresh already running (e.g. started right after the answer): wait for it
        pass
    cov = db.get_artifact(sid, "coverage")
    if cov and cov.get("seg_max") == _seg_max(sid):
        return cov
    return refresh(sid)


def refresh_soon(sid):
    def run():
        try:
            with db.interview(sid):
                refresh(sid, wait=False)
        except ai.GeminiBusy as e:               # busy: the coverage stays as it was; one line, not a traceback
            print(f"[coverage {sid}] not updated this time: {str(e).split(':')[0]}", flush=True)
        except Exception:
            traceback.print_exc()
    threading.Thread(target=run, daemon=True).start()


def untested(sid, limit=4):
    """Requirement names not tested yet, musts first (for the overlay)."""
    items = (db.get_artifact(sid, "coverage") or {}).get("items") or []
    todo = [i for i in items if i["status"] != "tested"]
    todo.sort(key=lambda i: (i.get("importance") != "must", i["status"] == "mentioned"))
    return [i["requirement"] for i in todo[:limit]]


