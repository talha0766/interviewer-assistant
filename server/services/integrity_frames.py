"""The camera debugger (INTEGRITY_FRAMES=1 in .env): for working on the camera checks, not part of the app. What the
candidate's camera saw, at full picture size, instead of guessing from a screen recording.

    debug/frames/<interview>/
        f-01m23.4s-p23.jpg                  a plain frame every INTEGRITY_FRAMES_EVERY s (face.js record()); the time
                                            counts from the start of the interview, p = the best phone guess (%)
        s-01m23.4s-maybe_phone.jpg          each picture sent: the circled one people see
        s-01m23.4s-maybe_phone-clean.jpg    and the clean one Gemini looked at (phone pictures)
        log.jsonl                           one line per frame (phone score, guess boxes in pixels, faces, looks), per
                                            picture sent, and per Gemini answer (tag = the picture's name)

Before the interview starts, times are the clock time instead (f-pre-173402.1-p0.jpg). Deleted
INTEGRITY_FRAMES_KEEP_H hours (default 1) after an interview's last file: checked at startup and every 10 minutes.
"""
import json
import shutil
import threading
import time

from .. import config

DIR = config.ROOT / "debug" / "frames"
MAX_FRAMES = 4000                   # per interview (an hour at one a second)
MAX_BYTES = 3 * 1024 * 1024
SWEEP_EVERY = 600                   # s between clean-ups
_lock = threading.Lock()
_count = {}                         # interview -> frames saved (this run)


def on():
    return config.INTEGRITY_FRAMES


def folder(sid):
    return DIR / str(int(sid))


def _clock(sid, t):
    """01m23.4s from the start of the interview, or pre-173402.1 (clock time) before it."""
    from .integrity_store import rec
    t0 = rec(sid).get("t0")
    if t0 and t >= t0:
        d = t - t0
        return f"{int(d // 60):02d}m{d % 60:04.1f}s"
    return "pre-" + time.strftime("%H%M%S", time.localtime(t)) + f".{int(t * 10) % 10}"


def note(sid, **kv):
    """One line in the interview's log.jsonl. Nothing when off."""
    if not on():
        return
    try:
        with _lock:
            folder(sid).mkdir(parents=True, exist_ok=True)
            with open(folder(sid) / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": round(time.time(), 3), **kv}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _jpeg(data):
    return bool(data) and len(data) <= MAX_BYTES and data.startswith(b"\xff\xd8")


def _free(sid, name):
    """name, or name with -2, -3 ... if two land in the same tenth of a second."""
    p, n = folder(sid) / name, 2
    while p.exists():
        p = folder(sid) / name.replace(".jpg", f"-{n}.jpg"); n += 1
    return p


def save_frame(sid, data, meta):
    """A frame from the camera page, with what the checks made of it. -> file name, '' when off or full, or
    ValueError for something that isn't a JPEG."""
    if not on():
        return ""
    if not _jpeg(data):
        raise ValueError("not a JPEG picture")
    if _count.get(sid, 0) >= MAX_FRAMES:
        return ""
    _count[sid] = _count.get(sid, 0) + 1
    meta = meta if isinstance(meta, dict) else {}
    try:
        phone = round(float(meta.get("phone") or 0) * 100)
    except (TypeError, ValueError):
        phone = 0
    folder(sid).mkdir(parents=True, exist_ok=True)
    p = _free(sid, f"f-{_clock(sid, time.time())}-p{phone}.jpg")
    p.write_bytes(data)
    keep = {k: meta.get(k) for k in ("w", "h", "phone", "fresh", "flag", "faces", "yaw", "pitch", "looks", "phones",
                                     "people", "steady") if k in meta}
    note(sid, type="frame", file=p.name, **keep)
    return p.name


def sent(sid, kind, data, clean=None, score=0.0, name=""):
    """A picture the page sent (flag, maybe-phone, spot): copies kept with the frames. -> its tag, for Gemini's answer
    (gemini()), or '' when off."""
    if not on() or not _jpeg(data):
        return ""
    try:
        folder(sid).mkdir(parents=True, exist_ok=True)
        p = _free(sid, f"s-{_clock(sid, time.time())}-{kind}.jpg")
        p.write_bytes(data)
        has_clean = bool(clean and _jpeg(clean))
        if has_clean:
            p.with_name(p.stem + "-clean.jpg").write_bytes(clean)
    except OSError:
        return ""
    note(sid, type="sent", tag=p.stem, kind=kind, score=round(float(score or 0), 2), saved_as=name or "",
         clean=has_clean)
    return p.stem


def gemini(sid, tag, v, ask=""):
    """Gemini's answer on a picture sent (tag from sent())."""
    if tag:
        note(sid, type="gemini", tag=tag, yes=bool(v.get("yes")), what=str(v.get("what") or "")[:200], ask=ask)


def cleanup():
    """Delete interviews' debugger files whose newest file is older than INTEGRITY_FRAMES_KEEP_H hours."""
    if not DIR.exists():
        return 0
    cut, gone = time.time() - config.INTEGRITY_FRAMES_KEEP_H * 3600, 0
    for d in DIR.iterdir():
        if d.is_dir() and d.name.isdigit():
            newest = max((p.stat().st_mtime for p in d.iterdir()), default=0)
            if newest < cut:
                shutil.rmtree(d, ignore_errors=True)
                _count.pop(int(d.name), None)
                gone += 1
    if gone:
        print(f"[frames] deleted the camera debugger's files of {gone} interview(s) "
              f"({config.INTEGRITY_FRAMES_KEEP_H:g} h after their last frame)", flush=True)
    return gone


def start_sweeper():
    """Clean up now, then every SWEEP_EVERY s (in the background)."""
    def run():
        while True:
            try:
                cleanup()
            except Exception as e:                     # (never let a clean-up error stop the sweeper)
                print(f"[frames] clean-up failed: {e}", flush=True)
            time.sleep(SWEEP_EVERY)
    threading.Thread(target=run, daemon=True, name="frames-sweeper").start()