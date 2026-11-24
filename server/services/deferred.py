"""Candidate answers that arrived while Gemini was busy: the interview goes on, and the answer is graded later.

On a candidate's interview a busy Gemini (503/429/timeouts, after the client's own retries) used to mean "could you
give that answer one more time?", or minutes of "Still thinking". Instead the answer route hands the request here,
says "thanks" and moves to the next question; this module sends the same request again every RETRY_EVERY seconds, as
the admin, until Gemini takes it (or RETRY_FOR runs out).

Kept on disk, so a restart doesn't lose them: the form fields go in the database (table "kept"), the recording in
config.KEPT_DIR. resume() (called when the app starts) picks up whatever was still waiting. Both are deleted once the
answer is graded, or given up on.

The scorecard waits for an interview's kept answers, but only for a short while (the evaluate route): if some are still
waiting, it says so (the candidate's page shows "finishing up" and asks again) and leaves a note ("scorecard_waiting");
when the last kept answer is graded, the scorecard is made here, so it's ready even if the candidate closed the page.
"""
import io
import os
import threading
import time
import traceback
import uuid

from .. import config, db

RETRY_EVERY = 30          # s between tries
RETRY_FOR = 20 * 60       # s before giving up on one answer (counted from when it was kept, across restarts)
BUSY = (429, 500, 502, 503, 504)

_cv = threading.Condition()     # notified whenever a kept answer is done
_resumed = False


def keep(app, sid, form, audio=None, filename="answer.webm"):
    """form = the answer request's fields (dict of str), audio = the recording's bytes (or None for typed-only)."""
    path = ""
    if audio:
        os.makedirs(config.KEPT_DIR, exist_ok=True)
        path = str(config.KEPT_DIR / f"{sid}_{uuid.uuid4().hex}{os.path.splitext(filename)[1] or '.webm'}")
        with open(path, "wb") as f:
            f.write(audio)
    kid = db.add_kept(sid, dict(form), path, filename)
    print(f"[mock {sid}] Gemini is busy: the answer is kept and will be graded in the background "
          f"({pending(sid)} waiting; saved, so a restart won't lose it)", flush=True)
    threading.Thread(target=_run, args=(app, kid), daemon=True).start()


def resume(app):
    """At start-up: carry on with answers that were still waiting when the app last stopped. Once per process."""
    global _resumed
    if _resumed:
        return
    _resumed = True
    left = db.get_kept()
    if left:
        print(f"[deferred] {len(left)} answer(s) kept while Gemini was busy are still waiting: grading them now",
              flush=True)
    for k in left:
        threading.Thread(target=_run, args=(app, k["id"], 5), daemon=True).start()


def pending(sid):
    return db.count_kept(sid)


def wait(sid, timeout):
    """Wait up to timeout s for the interview's kept answers to be graded. -> True if none are left."""
    end = time.time() + timeout
    while pending(sid) and time.time() < end:
        with _cv:
            _cv.wait(timeout=min(2, max(0.1, end - time.time())))
    return not pending(sid)


def _post(app, path, **kw):
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["admin"] = True
        return c.post(path, **kw)


def _run(app, kid, first_wait=RETRY_EVERY):
    k = db.get_kept(kid)
    if not k:
        return
    sid, end, n = k["session_id"], k["created_at"] + RETRY_FOR, 0
    with db.interview(sid):                 # (deleted meanwhile and its number reused: nothing lands in the new one)
        _replay(app, k, kid, sid, end, n, first_wait)


def _replay(app, k, kid, sid, end, n, first_wait):
    try:
        wait_s = first_wait
        while True:
            time.sleep(wait_s)
            wait_s = RETRY_EVERY
            if not db.get_kept(kid) or not db.get_session(sid):      # the interview was deleted meanwhile
                return
            n += 1
            data = dict(k["form"])
            if k["audio_path"]:
                with open(k["audio_path"], "rb") as f:
                    data["audio"] = (io.BytesIO(f.read()), k["filename"])
            r = _post(app, f"/api/mock/{sid}/answer", data=data, headers={"X-Replay": "1"},
                      content_type="multipart/form-data")
            if r.status_code == 200:
                print(f"[mock {sid}] a kept answer is graded now (try {n})", flush=True)
                return
            if r.status_code not in BUSY:
                print(f"[mock {sid}] a kept answer couldn't be graded ({r.status_code}): "
                      f"{(r.get_json(silent=True) or {}).get('error', '')}", flush=True)
                return
            if time.time() >= end:          # (after a restart past the deadline it still gets this one try)
                print(f"[mock {sid}] gave up on a kept answer: Gemini was busy for {RETRY_FOR // 60} min", flush=True)
                return
    except FileNotFoundError:
        print(f"[mock {sid}] a kept answer's recording is missing; it can't be graded", flush=True)
    except Exception:
        traceback.print_exc()
    finally:
        _done(app, k)


def _done(app, k):
    """The answer is graded or given up on: forget it, and make the scorecard if one is waiting for it."""
    sid = k["session_id"]
    db.delete_kept(k["id"])
    if k["audio_path"]:
        try:
            os.remove(k["audio_path"])
        except OSError:
            pass
    with _cv:
        _cv.notify_all()
    want = db.get_artifact(sid, "scorecard_waiting")
    if want and not pending(sid) and db.get_session(sid):
        print(f"[mock {sid}] all kept answers are done: making the scorecard", flush=True)
        try:
            r = _post(app, f"/api/sessions/{sid}/evaluate", json={"round": bool(want.get("round"))})
            if r.status_code == 200:
                from . import access                # (access imports routes' helpers; imported late)
                if access.candidate(sid):
                    access.set_status(sid, "finished")
            else:
                print(f"[mock {sid}] the scorecard failed ({r.status_code}); use Evaluate in the workspace", flush=True)
        except Exception:
            traceback.print_exc()
