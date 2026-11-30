"""Integrity checks: two video sources watch the candidate during a mock interview, and their flags are merged.

  meeting  the mock page analyses the meeting tab it already captures to hear the candidate (pin the candidate
           large in the meeting). No setup for the candidate; about 720p, so faces and head turns, not eyes.
  camera   the candidate opens a link (/check/<sid>?c=<token>) and allows their webcam. Sharper: eye direction,
           camera covered, second monitor. They see what is checked and agree first.

Both run the face analysis in the browser (static/js/integrity/face.js); only flags arrive here, never video.
Flags are stored in the "integrity" artifact: {t0, events: [{src, kind, at, dur, dir, detail}]}, `at` in epoch
seconds. t0 = when the interview started, so the report shows times on the interview clock.

Working together (summary()): a flag seen by both sources is "confirmed"; no face in the meeting while the link
camera sees one = the meeting video is off or hidden, not absence; the reverse = the link camera points elsewhere
or runs on another device. The live view tells the interviewer whether the link camera is connected.

This module is the entry point (the rest of the app calls integrity.<name>): an interview's start and end, the
sources' reports, the per-answer read-outs and the live view. The other parts, re-exported here:
  integrity_store.py     the stored record, the one-writer lock, terminal lines
  integrity_files.py     the MediaPipe files (downloaded once)
  integrity_link.py      the candidate's camera link and what its token lets through
  integrity_pictures.py  flag pictures and Gemini's look at them
  integrity_timeline.py  flags cross-checked, labels, counts, glance spots, the report section
"""
import time

from .. import db
from .integrity_store import LOST_AFTER, _live, ended, locked as _locked, rec as _rec, say  # noqa: F401
from .integrity_files import MP_FILES, mp_file, warm  # noqa: F401
from .integrity_link import allows, make_link, sid_for_token  # noqa: F401
from .integrity_pictures import SNAP_DIR, save_snapshot, snapshot_path  # noqa: F401
from .integrity_timeline import (LABEL, answers_report, answers_report_rows, counts, forget_spots,  # noqa: F401
                                 looks_during, looks_note, markdown, merged, print_flag as _print_flag, same_spots,
                                 shown_rec, spot_text, summary,
                                 _note_new_spots)

_say = say
MAX_EVENTS = 1500


STANDING = {"checks_failed", "no_camera"}   # states, not moments: still true after Start, so they're kept


@_locked
def start(sid, t0, waiting=False):
    """A new interview started: earlier flags are cleared, times count from t0 (epoch seconds). Snapshots are kept
    (the files stay in debug/integrity/)."""
    forget_spots(sid)
    _say(sid, "checks running while waiting for ▶ Start (times reset when it's pressed)" if waiting
         else "interview started: times count from here, earlier flags cleared")
    t0, old = float(t0 or time.time()), _rec(sid)
    still = [{**e, "at": t0} for e in old.get("events", []) if e.get("kind") in STANDING][:len(STANDING)]
    earlier = list(old.get("earlier") or [])
    if has_checks(old):                              # the round before had checks: kept, not wiped (the report shows
        earlier = (earlier + [{k: old.get(k) for k in ("t0", "events", "answers", "ended")}])[-EARLIER_KEEP:]   # it
    db.set_artifact(sid, "integrity", {"t0": t0, "events": still, "snapshots": old.get("snapshots", []),  # until the
                                       **({"earlier": earlier} if earlier else {})})                       # new one has)


EARLIER_KEEP = 5      # earlier rounds' checks kept per interview


def has_checks(rec):
    """Did this round record anything beyond the standing flags (an answer read-out, a flag after it began)?"""
    t0 = rec.get("t0") or 0
    return bool(rec.get("answers")) or any(e.get("kind") not in STANDING and e.get("at", 0) + e.get("dur", 0) >= t0
                                           for e in rec.get("events") or [])


@_locked
def end(sid):
    """The interview is over: the candidate's camera page is told to stop (in its next report's answer)."""
    rec = _rec(sid)
    if not rec.get("ended"):
        rec["ended"] = time.time()
        db.set_artifact(sid, "integrity", rec)
        if (_live.get(sid) or {}).get("camera"):
            _say(sid, "interview ended: the candidate's camera page is told to stop")


@_locked
def report(sid, src, events=(), active=(), info=None):
    """From a watcher: finished flags, what is going on right now (active), and its state (info)."""
    if src not in ("meeting", "camera", "audio", "browser", "answer"):
        raise ValueError("unknown source")
    now = time.time()
    prev = (_live.get(sid) or {}).get(src)
    cont = prev and now - prev["at"] <= LOST_AFTER                 # still the same run of this source
    cur = {"at": now, "active": list(active)[:10], "info": info or {},
           "from": prev["from"] if cont else now, "saved": prev["saved"] if cont else 0}
    _live.setdefault(sid, {})[src] = cur
    if not cont and src not in ("audio", "browser", "answer"):            # (audio flags come one answer at a time, not as a running check)
        _say(sid, f"{src} check {'reconnected' if prev else 'started'}")
    if src == "camera":
        _phone_debug(sid, cur, prev if cont else None)
    if not events and now - cur["saved"] < 5:                     # the running span is saved every 5 s at most
        return
    rec = _rec(sid)
    for e in list(events)[:100]:
        _print_flag(sid, src, e, rec.get("t0"))
        rec["events"].append({"src": src, "kind": str(e.get("kind", ""))[:30], "at": float(e.get("at") or now),
                              "dur": round(float(e.get("dur") or 0), 1), "dir": str(e.get("dir") or "")[:10],
                              "detail": str(e.get("detail") or "")[:120],
                              **{k: round(float(e[k]), 1) for k in ("h", "v") if isinstance(e.get(k), (int, float))}})
    rec["events"] = rec["events"][-MAX_EVENTS:]
    if events:
        _note_new_spots(sid, rec)
    if src == "camera" and any(e.get("kind") == "camera_stopped" for e in events):
        cur["at"] = 0; cur["lost_noted"] = True       # closed or stopped: show it now, not after LOST_AFTER
    # when each source was running: [[from, to], ...] (for the cross-checks in merged())
    spans = rec.setdefault("spans", {}).setdefault(src, [])
    if spans and abs(spans[-1][0] - cur["from"]) < 0.01:
        spans[-1][1] = now
    else:
        spans.append([cur["from"], now])
    rec["spans"][src] = spans[-200:]
    cur["saved"] = now
    db.set_artifact(sid, "integrity", rec)


@_locked
def note_answer(sid, a):
    """One graded answer's integrity read-out (AI-like, reading, other voice, typing scores 0-100, Gemini's note,
    what the browser saw) -> kept for the report's "Answers" part. Replaced if the same question is answered again."""
    rec = _rec(sid)
    if not rec.get("t0"):
        return
    a = {**a, "at": time.time()}
    old = next((x for x in rec.get("answers") or [] if x.get("qid") == a.get("qid")), None)
    if old and old.get("check_result") and "check_result" not in a:   # the typed AI check can land after the
        a["check_result"] = old["check_result"]                          # check question's verdict: keep it
    rec["answers"] = [x for x in rec.get("answers") or [] if x.get("qid") != a.get("qid")] + [a]
    db.set_artifact(sid, "integrity", rec)


@_locked
def note_check(sid, qid, result):
    """The check question on answer qid was answered: {verdict: explained | partly | not_explained, label, score,
    question, why, note} goes on that answer's row (answers_report shows it)."""
    rec = _rec(sid)
    for a in rec.get("answers") or []:
        if a.get("qid") == qid:
            a["check_result"] = result
            db.set_artifact(sid, "integrity", rec)
            return True
    return False


PHONE_SEEN_PRINT = 0.3              # phone scores from this up are printed (the flag needs 0.5 twice in a row)


def _phone_debug(sid, cur, prev):
    """Terminal lines for tuning the phone check: whether the detector loaded, and every score it sees."""
    info, pinfo = cur["info"], (prev or {}).get("info", {})
    cur["model_said"] = (prev or {}).get("model_said", False)
    if info.get("faces") is not None and not cur["model_said"]:
        cur["model_said"] = True
        m = info.get("phoneModel")
        _say(sid, "camera: phone detector " + (f"loaded ({m if m.startswith('YOLOX') else 'EfficientDet-' + m})" if isinstance(m, str) and m
                                               else "loaded" if m else "NOT loaded (no phone checks)"))
    if info.get("phoneDelegate") and info.get("phoneDelegate") != pinfo.get("phoneDelegate") and pinfo:
        _say(sid, f"camera: phone detector moved to the {info['phoneDelegate']}")
    if info.get("phoneErr") and info.get("phoneErr") != pinfo.get("phoneErr"):
        _say(sid, f"camera: phone check error: {str(info['phoneErr'])[:120]}")
    if "phoneN30" in info and (prev or {}).get("phone_beat") and time.time() - prev["phone_beat"] >= 30:   # every 30 s: is it running?
        n = int(info.get("phoneN30") or 0)
        _say(sid, f"camera: phone checks in the last 30 s: {n}" + (
            f", best phone score {round(float(info.get('phoneBest30') or 0) * 100)}%, a person seen in "
            f"{int(info.get('personChecks') or 0)} of {int(info.get('phoneChecks') or 0)} checks so far "
            f"({info.get('phoneModel')} on the {info.get('phoneDelegate')})" if n else " - NOT RUNNING"))
        cur["phone_beat"] = time.time()
    else:
        cur["phone_beat"] = (prev or {}).get("phone_beat", 0) or time.time()
    score = float(info.get("phone") or 0)
    if score >= PHONE_SEEN_PRINT and (score != float(pinfo.get("phone") or 0)):
        _say(sid, f"camera: phone? {round(score * 100)}% sure" + ("" if score >= 0.5 else " (flags at 50%)"))


def live(sid):
    """For the controls window: each source's state and what it sees right now, plus the latest flags."""
    now, srcs = time.time(), _live.get(sid) or {}
    state = {}
    for src in ("meeting", "camera"):
        s = srcs.get(src)
        state[src] = {"state": "off" if not s else "lost" if now - s["at"] > LOST_AFTER else "on",
                      "active": s["active"] if s and now - s["at"] <= LOST_AFTER else [], "info": (s or {}).get("info", {})}
    t0, ev = merged(sid)
    rel = lambda t: max(0, t - (t0 or t))
    recent = [dict(e, t=round(rel(e["at"]))) for e in ev if e["kind"] != "glance"][-8:]
    t0r = _rec(sid).get("t0")
    snaps = [dict(x, t=round(max(0, x["at"] - (t0r or x["at"])))) for x in _rec(sid).get("snapshots", [])
             if not t0r or x["at"] >= t0r][-6:]
    spots = [{"src": x["src"], "n": x["n"], "text": spot_text(x)} for x in same_spots(ev)][:3]
    return {"sources": state, "recent": recent, "counts": counts(ev), "snapshots": snaps, "spots": spots, "ended": ended(sid),
            "link": bool((db.get_artifact(sid, "integrity_link") or {}).get("token"))}


@_locked
def note_camera_lost(sid):
    """Called on the live poll: the link camera's heartbeat stopped -> one 'camera_stopped' flag (not after the end)."""
    s = (_live.get(sid) or {}).get("camera")
    if s and time.time() - s["at"] > LOST_AFTER and not s.get("lost_noted") and not ended(sid):
        s["lost_noted"] = True
        _say(sid, "camera check stopped (no word from the candidate's page for 12 s)")
        report_event = {"kind": "camera_stopped", "at": s["at"], "dur": 0, "detail": "the check page closed or paused"}
        rec = _rec(sid)
        rec["events"].append({"src": "camera", "dir": "", **report_event})
        db.set_artifact(sid, "integrity", rec)