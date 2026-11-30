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
    have = db.get_questions(sid)
    existing = [{"question": q["question"], "asked": bool(q.get("asked")), "grade": (q.get("evaluation") or {}).get("score")}
                for q in have if not q.get("coding")]
    coding = [_coding_text(q) for q in have if q.get("coding")]       # (a spoken question mustn't be the coding task)
    # questions this candidate was already asked in their earlier interviews (the same RAG question two interviews
    # running: "wasn't this the same question from the last interview I took?")
    past = [q["question"] for osid in history.linked(sid) for q in db.get_questions(osid)
            if q.get("asked") and not q.get("coding") and q.get("question")]
    open_reqs = [c["requirement"] for c in (db.get_artifact(sid, "coverage") or {}).get("items") or [] if c["status"] != "tested"]
    for _ in range(2):                 # (the first question is made on its own: the next batch can repeat it)
        qs, kept = [], [e["question"] for e in existing] + coding + past
        for q in ai.generate_questions(s, count, focus, existing + [{"question": f"[coding problem] {c}", "asked": False,
                                                                     "grade": None} for c in coding]
                                       + [{"question": f"[asked in an earlier interview] {p}", "asked": True, "grade": None}
                                          for p in past[-20:]], open_reqs):
            if any(_same(q.get("question"), e) or same_topic(q.get("question"), e) for e in kept):
                print(f"[prepare] interview {sid}: left out a question on a topic already covered: "
                      f"{(q.get('question') or '')[:70]!r}", flush=True)
                continue
            qs.append(q); kept.append(q.get("question") or "")   # (nor two on the same topic in one batch)
        if qs:
            break
    db.add_questions(sid, "generated", qs)


_STOP = set("""the and for you your are was were with that this what when where which who how why can could would should
will did does have has had about into over from during their them they our its it's not but any some more most very
also than then there here just like such each other same walk through tell describe explain discuss share talk give
example specific experience built build building worked working work using used use time role team project approach
handle handled handling decide decided decision design designed key way ways things thing make made sure mind
given these those while within much possible need needs return function implement list write solution problem
""".split())


def _words(t):
    out = set()
    for w in re.findall(r"[a-z0-9]+", (t or "").lower()):
        if len(w) >= 3 and w not in _STOP:
            out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def same_topic(a, b):
    """The same project or task, however it's worded: most of the shorter one's content words are in the other
    ("walk me through the RAG system over legal documents at Bluescarf" / "the architecture of the RAG system for
    legal document question answering at Bluescarf"; a chunking question / a chunking coding problem)."""
    wa, wb = _words(a), _words(b)
    small, shared = min(len(wa), len(wb)), len(wa & wb)
    # (two long texts share a smaller share of their words, so there: 6+ shared content words and a third of them)
    return small >= 4 and (shared / small >= 0.6 or (shared >= 6 and shared / small >= 0.33))


def _coding_text(q):
    """A coding question's title and the start of its task, for topic checks."""
    return f"{q.get('title') or ''} {(q.get('question') or '')[:300]}"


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
            first = batch(1, "the first question")    # (Gemini first, Groq if it's busy: ai.generate_questions)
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
