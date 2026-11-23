"""Candidate answers that arrived while Gemini was busy: the interview goes on, and the answer is graded later.

On a candidate's interview a busy Gemini (503/429/timeouts, after the client's own retries) used to mean "could you
give that answer one more time?", or minutes of "Still thinking". Instead the answer route hands the request here
(the form fields and the recording, kept in memory), says "thanks" and moves to the next question; this module sends
the same request again every RETRY_EVERY seconds, as the admin, until Gemini takes it (or RETRY_FOR runs out).
The scorecard (the evaluate route) waits for an interview's kept answers first, so none are left out.

Kept in memory only: if the app restarts before they're graded, they're lost (the terminal says so when one is kept).
"""
import io
import threading
import time
import traceback

RETRY_EVERY = 30          # s between tries
RETRY_FOR = 20 * 60       # s before giving up on one answer
BUSY = (429, 500, 502, 503, 504)

_cv = threading.Condition()
_pending: dict[int, int] = {}          # sid -> answers waiting


def keep(app, sid, form, audio=None, filename="answer.webm"):
    """form = the answer request's fields (dict of str), audio = the recording's bytes (or None for typed-only)."""
    with _cv:
        _pending[sid] = _pending.get(sid, 0) + 1
    print(f"[mock {sid}] Gemini is busy: the answer is kept and will be graded in the background "
          f"({pending(sid)} waiting; lost if the app restarts before then)", flush=True)
    threading.Thread(target=_run, args=(app, sid, dict(form), audio, filename), daemon=True).start()


def pending(sid):
    with _cv:
        return _pending.get(sid, 0)


def wait(sid, timeout=RETRY_FOR):
    """Block until the interview's kept answers are graded (or given up on). -> True if none are left."""
    end = time.time() + timeout
    with _cv:
        while _pending.get(sid, 0) and time.time() < end:
            _cv.wait(timeout=min(5, max(0.1, end - time.time())))
        return not _pending.get(sid, 0)


def _run(app, sid, form, audio, filename):
    end, n = time.time() + RETRY_FOR, 0
    try:
        while time.time() < end:
            time.sleep(RETRY_EVERY)
            n += 1
            data = dict(form)
            if audio:
                data["audio"] = (io.BytesIO(audio), filename)
            with app.test_client() as c:
                with c.session_transaction() as sess:
                    sess["admin"] = True
                r = c.post(f"/api/mock/{sid}/answer", data=data, headers={"X-Replay": "1"},
                           content_type="multipart/form-data")
            if r.status_code == 200:
                print(f"[mock {sid}] a kept answer is graded now (try {n})", flush=True)
                return
            if r.status_code not in BUSY:
                print(f"[mock {sid}] a kept answer couldn't be graded ({r.status_code}): "
                      f"{(r.get_json(silent=True) or {}).get('error', '')}", flush=True)
                return
        print(f"[mock {sid}] gave up on a kept answer: Gemini was busy for {RETRY_FOR // 60} min", flush=True)
    except Exception:
        traceback.print_exc()
    finally:
        with _cv:
            _pending[sid] = max(0, _pending.get(sid, 0) - 1)
            _cv.notify_all()
