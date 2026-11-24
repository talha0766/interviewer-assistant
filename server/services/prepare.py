"""Questions for an interview, made in the background as soon as a candidate agrees (routes/candidate.py), so the
interview can begin right away when they press Start. generate() is also what the Generate button / the mock
page's "no questions yet" call use (routes/questions.py); wait() lets that call wait for a background run instead of
making a second set."""
import difflib
import re
import threading
import time
import traceback

from .. import ai, db
from . import history

_jobs: dict[int, threading.Event] = {}
BUSY_TRIES, BUSY_WAIT = 3, 20      # Gemini busy while preparing: tries, seconds between them


def generate(sid, count=12, focus=""):
    """Generate count new questions (avoiding the ones it already has) and store them."""
    s = history.session(sid)   # + earlier interviews with this candidate
    existing = [{"question": q["question"], "asked": bool(q.get("asked")), "grade": (q.get("evaluation") or {}).get("score")}
                for q in db.get_questions(sid) if not q.get("coding")]
    open_reqs = [c["requirement"] for c in (db.get_artifact(sid, "coverage") or {}).get("items") or [] if c["status"] != "tested"]
    for _ in range(2):                 # (the first question is made on its own: the next batch can repeat it)
        qs = [q for q in ai.generate_questions(s, count, focus, existing, open_reqs)
              if not any(_same(q.get("question"), e["question"]) for e in existing)]
        if qs:
            break
    db.add_questions(sid, "generated", qs)


def _same(a, b):
    """Nearly the same question (a repeat Gemini wrote despite being shown the ones already made)."""
    n = lambda t: re.sub(r"[^a-z0-9 ]+", "", (t or "").lower()).strip()
    return bool(n(a)) and difflib.SequenceMatcher(None, n(a), n(b)).ratio() > 0.8


def start(sid, count):
    """Begin preparing the questions in the background (once per interview): the first one on its own (a small,
    quick call, so it's ready by the time they press Start), then the rest while the interview begins."""
    if sid in _jobs:
        return
    done = _jobs[sid] = threading.Event()

    def batch(n, what):
        for attempt in range(BUSY_TRIES):
            try:
                generate(sid, n)
                print(f"[prepare] interview {sid}: {what} ready", flush=True)
                return True
            except ai.GeminiBusy as e:            # busy: wait and try again
                print(f"[prepare] interview {sid}: {what}: {e} (try {attempt + 1} of {BUSY_TRIES})", flush=True)
                if attempt + 1 < BUSY_TRIES:
                    time.sleep(BUSY_WAIT)
        return False

    def run():
        try:
            with ai.live():                           # the candidate is about to start: Groq, if set up
                first = batch(1, "the first question")
            if first and count > 1:
                batch(count - 1, f"the other {count - 1} question{'s' if count > 2 else ''}")
        except Exception:
            traceback.print_exc()
        finally:
            done.set()
    threading.Thread(target=run, daemon=True).start()


def wait_for(sid, exclude=(), timeout=300):
    """Wait until an unasked question (not in exclude) is ready, or the background run is over (or timeout).
    -> how many such questions there are."""
    end, ev = time.time() + timeout, _jobs.get(sid)
    while True:
        n = sum(q["id"] not in exclude for q in unasked(sid))
        if n or not ev or ev.is_set() or time.time() >= end:
            return n
        ev.wait(0.5)


def forget(sid):
    """The interview was deleted: its number may be reused, and the new one must get its own questions."""
    _jobs.pop(sid, None)


def wait(sid, timeout=180):
    """If questions are being prepared in the background, wait for them (up to timeout seconds)."""
    ev = _jobs.get(sid)
    if ev:
        ev.wait(timeout)


def unasked(sid):
    return [q for q in db.get_questions(sid) if q.get("kind") == "generated" and not q.get("asked")]
