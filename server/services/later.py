"""Answers graded after the reply: the interviewer goes on to the follow-up (or the next question) as soon as the
answer is heard, and the full grade, delivery and integrity numbers are written here in the background. The
scorecard, the report and the results page wait for these first (wait())."""
import threading
import time
import traceback

from .. import ai, db

_running: dict[int, list[threading.Thread]] = {}
_lock = threading.Lock()
RETRY_S = (15, 30, 60)          # Gemini busy: the grade is tried again after these pauses


def run(sid, finish):
    """finish() writes the grade (and returns the reply the page would have had, unused here)."""
    def go():
        t0 = time.time()
        with db.interview(sid):
            for n in range(len(RETRY_S) + 1):
                try:
                    finish()
                    print(f"[mock {sid}] graded in the background in {time.time() - t0:.1f} s", flush=True)
                    return
                except ai.GeminiBusy as e:            # (nothing is saved before the grade itself, so try it again)
                    if n == len(RETRY_S):
                        print(f"[mock {sid}] couldn't grade an answer in the background ({str(e)[:100]})", flush=True)
                        return
                    time.sleep(RETRY_S[n])
                except Exception:
                    traceback.print_exc()
                    return
    th = threading.Thread(target=go, daemon=True)
    with _lock:
        _running.setdefault(sid, []).append(th)
    th.start()


def pending(sid):
    with _lock:
        _running[sid] = [t for t in _running.get(sid, []) if t.is_alive()]
        return len(_running[sid])


def wait(sid, timeout=120):
    """Waits for this interview's background grades (at most timeout s in all). -> how many are still running."""
    end = time.time() + timeout
    with _lock:
        ths = list(_running.get(sid, []))
    for t in ths:
        t.join(max(0, end - time.time()))
    return pending(sid)
