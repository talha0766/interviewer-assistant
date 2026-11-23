"""Recent interviewer speech, kept so a sentence made ahead of time (prefetch) is served at once when it's asked for.

The candidate's page can't fetch a question's voice ahead itself: it isn't told the question until it's asked.
So the server makes it ahead (routes/mock.py prefetch) and keeps it here; the page's normal /api/tts3d or /api/tts
request for the same sentence then gets it straight away, or waits for the one already being made instead of making
it twice."""
import re
import threading
from collections import OrderedDict

KEEP = 120                                 # sentences kept

_lock = threading.Lock()
_done: "OrderedDict[tuple, object]" = OrderedDict()
_making: dict[tuple, threading.Event] = {}


def get(key, make):
    """-> make()'s result for key, from the cache, from a run already going, or made now (and kept)."""
    while True:
        with _lock:
            if key in _done:
                _done.move_to_end(key)
                return _done[key]
            ev = _making.get(key)
            if ev is None:
                ev = _making[key] = threading.Event()
                break
        ev.wait(120)                       # someone else is making it: use theirs
        with _lock:
            if key in _done:
                continue
            if _making.get(key) is ev:     # theirs failed or is stuck: make it ourselves
                del _making[key]
    try:
        out = make()
        with _lock:
            _done[key] = out
            while len(_done) > KEEP:
                _done.popitem(last=False)
        return out
    finally:
        with _lock:
            _making.pop(key, None)
        ev.set()


def sentences(text):
    """The same split as the page's voice.js sentences(), so the pieces made ahead match the ones it asks for."""
    raw = re.findall(r"""[^.!?]+(?:[.!?]+["')\]]*\s*|$)""", text) or [text]
    out = []
    for s in (x.strip() for x in raw):
        if not s:
            continue
        if out and len(out[-1]) < 25:
            out[-1] += " " + s
        else:
            out.append(s)
    return out
