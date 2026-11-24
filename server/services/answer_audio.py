"""Candidates' answers kept as recordings, so the interviewer can play them back in the workspace.

Each graded answer's audio (as the browser recorded it) is saved as answer_audio/<interview>/<question>-<attempt>.webm,
and the attempt gets {"audio": file name}. They're kept for keep_days() days (set on the Links page; 0 = not kept,
starting value ANSWER_AUDIO_DAYS in .env), then deleted by sweep(), which runs at start-up and every hour. Deleting
an interview deletes its recordings. Only the admin side can fetch them (a candidate's page never gets attempts)."""
import re
import threading
import time

from .. import config, db

KEY = "answer_audio_days"
CHOICES = (0, 1, 7, 30, 90, 365)       # what the Links page offers
SWEEP_EVERY = 3600
_NAME = re.compile(r"^\d+-\d+\.(webm|ogg|mp4|m4a|wav|mp3|flac)$")


def keep_days():
    v = db.get_setting(KEY)
    return int(v) if isinstance(v, int) and v >= 0 else max(0, config.ANSWER_AUDIO_DAYS)


def set_keep_days(days):
    days = int(days)
    if days not in CHOICES:
        raise ValueError(f"choose one of {CHOICES}")
    db.set_setting(KEY, days)
    sweep()                                       # a shorter time (or "not kept") applies now
    return days


def _dir(sid):
    return config.ANSWER_AUDIO_DIR / str(int(sid))


def save(sid, qid, n, raw, ext):
    """One graded answer's recording -> its file name ("" if recordings aren't kept or it couldn't be saved)."""
    ext = (ext or ".webm").lower()
    if not raw or not keep_days() or not re.fullmatch(r"\.(webm|ogg|mp4|m4a|wav|mp3|flac)", ext):
        return ""
    q = db.get_question(qid)       # the interview was deleted while this answer was being graded (it can take a
    if not q or q.get("session_id") != int(sid):   # while when Gemini is busy): nothing to keep it for, and its
        return ""                  # number may already belong to a new interview (question ids are never reused)
    name = f"{int(qid)}-{int(n)}{ext}"
    try:
        _dir(sid).mkdir(parents=True, exist_ok=True)
        (_dir(sid) / name).write_bytes(raw)
    except OSError as e:
        print(f"[answer audio] couldn't save {name}: {e}", flush=True)
        return ""
    return name


def path(sid, name):
    """The file for an attempt's recording, or None (bad name, deleted, or past the keep time)."""
    if not _NAME.match(name or ""):
        return None
    p = _dir(sid) / name
    return p if p.is_file() else None


def annotate(sid, questions):
    """For the workspace: each attempt whose recording is still on disk gets audio_url. -> questions"""
    if not _dir(sid).is_dir():
        return questions
    for q in questions:
        for a in q.get("attempts") or []:
            if a.get("audio") and path(sid, a["audio"]):
                a["audio_url"] = f"/api/sessions/{sid}/audio/{a['audio']}"
    return questions


def usage():
    """-> {"files": n, "mb": size} of all kept recordings."""
    files = [p for p in config.ANSWER_AUDIO_DIR.glob("*/*") if p.is_file()] if config.ANSWER_AUDIO_DIR.is_dir() else []
    return {"files": len(files), "mb": round(sum(p.stat().st_size for p in files) / 1024 ** 2, 1)}


def sweep():
    """Deletes recordings older than the keep time (all of them when it's 0)."""
    if not config.ANSWER_AUDIO_DIR.is_dir():
        return 0
    cutoff, gone = time.time() - keep_days() * 86400, 0
    for p in config.ANSWER_AUDIO_DIR.glob("*/*"):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink(); gone += 1
        except OSError:
            pass
    for d in config.ANSWER_AUDIO_DIR.iterdir():
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    if gone:
        print(f"[answer audio] deleted {gone} recording(s) past the keep time ({keep_days()} days)", flush=True)
    return gone


def start_sweeping():
    """At start-up: one sweep now, then every hour."""
    def run():
        while True:
            try:
                sweep()
            except Exception as e:
                print(f"[answer audio] sweep failed: {e}", flush=True)
            time.sleep(SWEEP_EVERY)
    threading.Thread(target=run, daemon=True).start()
