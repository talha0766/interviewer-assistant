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
"""
import re
import secrets
import threading
import time
from pathlib import Path

import requests

from .. import config, db

MAX_EVENTS = 1500
LOST_AFTER = 12                     # seconds without a heartbeat from the link camera = it stopped
_live: dict[int, dict] = {}         # sid -> {src: {"at": t, "active": [...], "info": {...}}}
_tokens: dict[str, int] = {}        # candidate link token -> interview id

# ---------------------------------------------------------------- MediaPipe files (downloaded once, then local)
MP_VERSION = "1.2.3"
_NPM = f"https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@{MP_VERSION}"
MP_FILES = {
    "vision_bundle.mjs": f"{_NPM}/vision_bundle.mjs",
    "vision_wasm_internal.js": f"{_NPM}/wasm/vision_wasm_internal.js",
    "vision_wasm_internal.wasm": f"{_NPM}/wasm/vision_wasm_internal.wasm",
    "face_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "efficientdet_lite2.tflite":
        "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite2/float16/latest/efficientdet_lite2.tflite",
    "efficientdet_lite0.tflite":
        "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
}
MP_DIR = config.ROOT / "models" / "mediapipe"
_dl_lock = threading.Lock()


def mp_file(name) -> Path:
    """Local path of a MediaPipe file, downloading it the first time (about 30 MB in all)."""
    if name not in MP_FILES:
        raise LookupError(name)
    path = MP_DIR / MP_VERSION / name
    with _dl_lock:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            print(f"[integrity] downloading {name} (first time only)…", flush=True)
            r = requests.get(MP_FILES[name], timeout=120)
            r.raise_for_status()
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
    return path


def warm():
    """Download the MediaPipe files in the background, so the first check doesn't wait for them."""
    def run():
        for n in MP_FILES:
            try:
                mp_file(n)
            except Exception as e:
                print(f"[integrity] couldn't download {n}: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- the candidate's link
def make_link(sid, public_url):
    public_url = (public_url or config.PUBLIC_URL or "").rstrip("/")
    if not public_url.startswith("https://"):
        raise ValueError("The candidate's link needs the tunnel's public https:// address (start the tunnel, then paste it).")
    rec = db.get_artifact(sid, "integrity_link") or {}
    token = rec.get("token") or secrets.token_urlsafe(18)
    db.set_artifact(sid, "integrity_link", {"token": token})
    _tokens[token] = sid
    warm()
    return f"{public_url}/check/{sid}?c={token}"


def sid_for_token(token):
    if not token:
        return None
    sid = _tokens.get(token)          # interview numbers are reused after a delete: check it's still this token's
    if sid and (db.get_artifact(sid, "integrity_link") or {}).get("token") != token:
        _tokens.pop(token, None)
    if token not in _tokens:          # after a restart
        for s in db.list_sessions():
            if (db.get_artifact(s["id"], "integrity_link") or {}).get("token") == token:
                _tokens[token] = s["id"]
                break
    return _tokens.get(token)


_CAND_PATHS = [   # through the tunnel with a candidate token: only the check page, its files and its reports
    (re.compile(r"^/check/(\d+)$"), {"GET"}),
    (re.compile(r"^/api/integrity/(\d+)/report$"), {"POST"}),
    (re.compile(r"^/api/integrity/(\d+)/snapshot$"), {"POST"}),
]
_CAND_OPEN = re.compile(r"^/(static/(js/integrity/|js/common/|style\.css)|mp/[\w.]+$|favicon\.ico$)")


def allows(req):
    """For the tunnel guard (services/bot.py): may this outside request through with a candidate token?"""
    sid = sid_for_token(req.args.get("c") or req.cookies.get("cand_token"))
    if not sid:
        return False
    if _CAND_OPEN.match(req.path) and req.method == "GET":
        return True
    return any((m := p.match(req.path)) and int(m.group(1)) == sid and req.method in meth for p, meth in _CAND_PATHS)


# ---------------------------------------------------------------- flags
# One writer at a time: the camera's and the browser's reports, Gemini's answers and the answer flags arrive on
# different threads, and each reads the record, changes it and writes it back (without this, one write could
# drop the flags another had just added).
_rw = threading.RLock()


def _locked(fn):
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        with _rw:
            return fn(*a, **k)
    return run


def _rec(sid):
    return db.get_artifact(sid, "integrity") or {"t0": None, "events": []}


STANDING = {"checks_failed", "no_camera"}   # states, not moments: still true after Start, so they're kept


@_locked
def start(sid, t0, waiting=False):
    """A new interview started: earlier flags are cleared, times count from t0 (epoch seconds). Snapshots are kept
    (the files stay in debug/integrity/)."""
    _spots_said.pop(sid, None)
    _say(sid, "checks running while waiting for ▶ Start (times reset when it's pressed)" if waiting
         else "interview started: times count from here, earlier flags cleared")
    t0, old = float(t0 or time.time()), _rec(sid)
    still = [{**e, "at": t0} for e in old.get("events", []) if e.get("kind") in STANDING][:len(STANDING)]
    db.set_artifact(sid, "integrity", {"t0": t0, "events": still, "snapshots": old.get("snapshots", [])})


@_locked
def end(sid):
    """The interview is over: the candidate's camera page is told to stop (in its next report's answer)."""
    rec = _rec(sid)
    if not rec.get("ended"):
        rec["ended"] = time.time()
        db.set_artifact(sid, "integrity", rec)
        if (_live.get(sid) or {}).get("camera"):
            _say(sid, "interview ended: the candidate's camera page is told to stop")


def ended(sid):
    return bool(_rec(sid).get("ended"))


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


# ---------------------------------------------------------------- snapshots (phone flags, for debugging)
SNAP_DIR = config.ROOT / "debug" / "integrity"
MAX_SNAPS = 40                      # per interview
MAX_SNAP_BYTES = 3 * 1024 * 1024


SNAP_KINDS = {"phone": "phone", "multiple_faces": "people", "phone_maybe": "maybe_phone",
              "phone_spot": "phone"}                                                        # kind -> file name part
MAX_SPOTS = 80                      # spot checks per interview (a plain picture now and then, for Gemini to look at)
MAX_MAYBE_SNAPS = 20                # "maybe a phone" pictures per interview (for tuning the detector)


@_locked
def save_snapshot(sid, kind, data, score=0.0, src="camera"):
    """A JPEG of the moment a flag started (a phone or more than one person, circled). -> file name, or ValueError."""
    if kind not in SNAP_KINDS:
        raise ValueError("unknown snapshot kind")
    src = src if src in ("camera", "meeting") else "camera"
    if not data or len(data) > MAX_SNAP_BYTES or not data.startswith(b"\xff\xd8"):
        raise ValueError("not a JPEG picture")
    if kind == "phone_spot":                     # kept in memory only; saved if Gemini sees a phone
        if not config.INTEGRITY_GEMINI_CHECK:
            raise ValueError("Gemini checks are off (INTEGRITY_GEMINI_CHECK=0)")
        rec = _rec(sid)
        if rec.get("spots", 0) >= MAX_SPOTS or not rec.get("t0") or rec.get("ended"):
            return ""
        rec["spots"] = rec.get("spots", 0) + 1
        db.set_artifact(sid, "integrity", rec)
        threading.Thread(target=_gemini_phone, args=(sid, None, data, float(score or 0), src), daemon=True).start()
        return ""
    if kind == "phone_maybe" and not config.INTEGRITY_DEBUG_SNAPS and not config.INTEGRITY_GEMINI_CHECK:
        raise ValueError("maybe-phone pictures are off (INTEGRITY_DEBUG_SNAPS=0)")
    rec = _rec(sid)
    snaps = rec.setdefault("snapshots", [])
    if len(snaps) >= MAX_SNAPS + MAX_MAYBE_SNAPS or (
            kind == "phone_maybe" and sum(x["kind"] == "phone_maybe" for x in snaps) >= MAX_MAYBE_SNAPS):
        raise ValueError("enough snapshots for this interview")
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    name = f"{sid}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}_{src}_{SNAP_KINDS[kind]}.jpg"
    (SNAP_DIR / name).write_bytes(data)
    snaps.append({"name": name, "kind": kind, "src": src, "at": now, "score": round(float(score or 0), 2)})
    db.set_artifact(sid, "integrity", rec)
    if kind in CHECK_KINDS and config.INTEGRITY_GEMINI_CHECK:
        threading.Thread(target=_second_opinion, args=(sid, name, kind, data), daemon=True).start()
    elif kind == "phone_maybe" and config.INTEGRITY_GEMINI_CHECK:     # the detector half-thinks so: ask Gemini
        threading.Thread(target=_gemini_phone, args=(sid, name, data, float(score or 0), src), daemon=True).start()
    t0 = rec.get("t0")
    when = _mmss(now - t0) if t0 and now >= t0 else time.strftime("%H:%M:%S")
    what = (f"phone snapshot ({round(float(score or 0) * 100)}% sure)" if kind == "phone"
            else f"maybe-phone snapshot ({round(float(score or 0) * 100)}% sure, not flagged)" if kind == "phone_maybe"
            else f"snapshot of {int(score or 0)} people")
    _say(sid, f"{when} {src}: {what} saved: debug/integrity/{name}")
    return name


# ---------------------------------------------------------------- Gemini's second opinion on flag pictures
# The small detectors confuse headphone ear cups, chair edges and hands with phones, and posters or reflections with
# people. Each flag picture (not the "maybe" ones) is shown to Gemini once; when it says no, the flag is relabelled
# "not a phone / not another person after all" in the report, the timeline and the counts.
CHECK_KINDS = {
    "phone": ("Is the object circled in red a mobile phone (or tablet) that the person is holding or that is in view? "
              "Headphones or earbuds, glasses, a hand, a chair, a cup, a remote or a dark patch is NOT a phone."),
    "multiple_faces": ("Is there more than one real person in this picture? The candidate may be circled in grey; the "
                       "others are circled in red. Count only real people "
                       "physically there; a poster, a photo, a picture frame, a reflection, a screen showing a face, or "
                       "a clothes pile is NOT a person."),
}
VERDICT = {"type": "object", "properties": {"yes": {"type": "boolean"}, "what": {"type": "string"}},
           "required": ["yes", "what"]}


def _second_opinion(sid, name, kind, data):
    try:
        from google.genai import types
        from ..ai import call
        v = call(CHECK_KINDS[kind] + " Answer yes = true or false, and what = a few words on what the circled thing is.",
                 VERDICT, parts=[types.Part.from_bytes(data=data, mime_type="image/jpeg")])
    except Exception as e:
        _say(sid, f"couldn't get Gemini's opinion on {name}: {e}")
        return
    with _rw:
        _record_opinion(sid, name, v)
    thing = "a phone" if kind == "phone" else "another person"
    _say(sid, f"Gemini checked {name}: " + (f"yes, {thing}" if v.get("yes") else f"NOT {thing}")
         + (f" ({v.get('what')})" if v.get("what") else ""))


def _record_opinion(sid, name, v):
    rec = _rec(sid)
    for x in rec.get("snapshots", []):
        if x["name"] == name:
            x["checked"] = bool(v.get("yes")); x["what"] = str(v.get("what") or "")[:80]
    db.set_artifact(sid, "integrity", rec)


@_locked
def note_answer(sid, a):
    """One graded answer's integrity read-out (AI-like, reading, other voice, typing scores 0-100, Gemini's note,
    what the browser saw) -> kept for the report's "Answers" part. Replaced if the same question is answered again."""
    rec = _rec(sid)
    if not rec.get("t0"):
        return
    a = {**a, "at": time.time()}
    rec["answers"] = [x for x in rec.get("answers") or [] if x.get("qid") != a.get("qid")] + [a]
    db.set_artifact(sid, "integrity", rec)


AI_LIKELY, AI_POSSIBLE = 60, 35        # AI-like score: "likely" / "possible" an AI-written or read-out answer


def answers_report_rows(sid):
    """answers_report's rows with each one's question id (for the scorecard)."""
    rec = _rec(sid)
    rows, _ = answers_report(rec)
    return [dict(r, qid=a.get("qid")) for r, a in zip(rows, rec.get("answers") or [])]


def answers_report(rec):
    """-> [{question, ai_like, reading, verdict, why}] for the report, and a one-line summary."""
    out = []
    for a in rec.get("answers") or []:
        ai_like, reading = int(a.get("ai_like") or 0), int(a.get("reading") or 0)
        top = max(ai_like, reading)
        verdict = ("likely" if top >= AI_LIKELY or a.get("flag") == "outside_help" else
                   "possible" if top >= AI_POSSIBLE or a.get("flag") == "pasted_answer" else "unlikely")
        why = "; ".join(filter(None, [a.get("browser"), a.get("note")]))
        out.append({"question": a.get("question", ""), "ai_like": ai_like if "ai_like" in a else None,
                    "reading": reading if "reading" in a else None, "typed": a.get("typed"), "verdict": verdict,
                    "why": why[:300]})
    n_l, n_p = sum(x["verdict"] == "likely" for x in out), sum(x["verdict"] == "possible" for x in out)
    line = (f"{n_l} answer{'s' if n_l != 1 else ''} likely" if n_l else "") + (" and " if n_l and n_p else "") + \
           (f"{n_p} possibly" if n_p else "")
    return out, (f"AI-written or read-out answers: {line}, of {len(out)}." if line else
                 (f"No sign of AI-written or read-out answers in {len(out)} answer{'s' if len(out) != 1 else ''}." if out else ""))


# The phone detector misses many phones (held flat, side-on, partly in the hand): the "maybe" pictures and a plain
# picture every so often (face.js SPOT_EVERY) are shown to Gemini too, and a yes becomes a phone flag.
LOOK_PHONE = ("Is a mobile phone or tablet visible anywhere in this webcam picture: held in a hand, on the desk, "
              "propped up, or partly hidden? Anything circled may or may not be it. Headphones or earbuds, glasses, a "
              "watch, a remote, a cup, a wallet, a hand on its own or a dark patch is NOT a phone. Answer yes = true or "
              "false, and what = a few words on where the phone is (or what you see instead).")
PHONE_MERGE = 30                    # s: a yes this soon after the last one makes that flag longer, not a new one


def _gemini_phone(sid, name, data, score, src):
    try:
        from google.genai import types
        from ..ai import call
        v = call(LOOK_PHONE, VERDICT, parts=[types.Part.from_bytes(data=data, mime_type="image/jpeg")])
    except Exception as e:
        _say(sid, f"couldn't get Gemini's look for a phone: {str(e)[:100]}")
        return
    if not v.get("yes"):
        if name:
            _say(sid, f"Gemini checked {name}: no phone ({v.get('what', '')})")
        return
    with _rw:
        _record_phone(sid, name, data, score, src, v)


def _record_phone(sid, name, data, score, src, v):
    now = time.time()
    rec = _rec(sid)
    if name is None:                                   # a spot check that found one: keep this picture
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{sid}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}_{src}_phone.jpg"
        (SNAP_DIR / name).write_bytes(data)
    what = str(v.get("what") or "")[:80]
    rec.setdefault("snapshots", []).append({"name": name, "kind": "phone", "src": src, "at": now, "score": round(score, 2),
                                            "checked": True, "what": what, "by": "gemini"})
    last = next((e for e in reversed(rec["events"]) if e["kind"] == "phone" and e["src"] == src), None)
    if last and now - (last["at"] + last["dur"]) <= PHONE_MERGE:
        last["dur"] = round(now - last["at"], 1)
    else:
        e = {"src": src, "kind": "phone", "at": now, "dur": 0.0, "dir": "",
             "detail": f"seen by Gemini: {what}"[:120] + (f" (detector {round(score * 100)}% sure)" if score else "")}
        rec["events"].append(e)
        _print_flag(sid, src, e, rec.get("t0"))
    db.set_artifact(sid, "integrity", rec)
    _say(sid, f"Gemini sees a phone: {what} · picture: debug/integrity/{name}")


def snapshot_path(name):
    if not re.fullmatch(r"\d+_\d{8}-\d{6}_(camera_|meeting_)?(phone|people|maybe_phone)\.jpg", name or ""):
        raise LookupError(name)
    p = SNAP_DIR / name
    if not p.exists():
        raise LookupError(name)
    return p


def _say(sid, text):
    print(f"[integrity {sid}] {text}", flush=True)


say = _say


PHONE_SEEN_PRINT = 0.3              # phone scores from this up are printed (the flag needs 0.5 twice in a row)


def _phone_debug(sid, cur, prev):
    """Terminal lines for tuning the phone check: whether the detector loaded, and every score it sees."""
    info, pinfo = cur["info"], (prev or {}).get("info", {})
    cur["model_said"] = (prev or {}).get("model_said", False)
    if info.get("faces") is not None and not cur["model_said"]:
        cur["model_said"] = True
        m = info.get("phoneModel")
        _say(sid, "camera: phone detector " + (f"loaded (EfficientDet-{m})" if isinstance(m, str) and m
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


def _print_flag(sid, src, e, t0):
    """One terminal line per flag, for debugging: time on the interview clock, source, what, how long."""
    at = float(e.get("at") or time.time())
    dur = float(e.get("dur") or 0)
    when = (_mmss(at - t0) if t0 and at >= t0 else "00:00" if t0 and at + dur >= t0     # began just before Start
            else time.strftime("%H:%M:%S", time.localtime(at)))
    kind = str(e.get("kind", ""))
    what = LABEL.get(kind, kind) + (f" ({e['dir']})" if e.get("dir") else "")
    dur = f", {float(e['dur']):.1f} s" if e.get("dur") else ""
    detail = f" - {e['detail']}" if e.get("detail") else ""
    _say(sid, f"{when} {src}: {what}{dur}{detail}")


def _running(sid, rec, src, e):
    """Was this source running for the whole of flag e? (The stored spans lag up to 10 s; the live report doesn't.)"""
    spans = [list(x) for x in rec.get("spans", {}).get(src, [])]
    live_at = ((_live.get(sid) or {}).get(src) or {}).get("at")
    if spans and live_at and live_at - spans[-1][1] <= LOST_AFTER:
        spans[-1][1] = max(spans[-1][1], live_at)
    return any(a - 2 <= e["at"] and e["at"] + e["dur"] <= b + 2 for a, b in spans)


def _overlap(a, b, slack=1.5):
    return a["at"] - slack < b["at"] + b["dur"] and b["at"] - slack < a["at"] + a["dur"]


LABEL = {
    "face_missing": "No face visible", "multiple_faces": "More than one person", "looking_away": "Looking away",
    "glance": "Glance away", "camera_covered": "Camera dark or covered", "phone": "Phone in view",
    "other_person": "Another person in view (seen by body, e.g. in the background)",
    "phone_not": "Not a phone after all (Gemini checked the picture)",
    "people_not": "Not another person after all (Gemini checked the picture)",
    "second_monitor": "Second monitor connected", "camera_stopped": "Link camera stopped",
    "meeting_video_off": "Not visible in the meeting (left it, or video off or hidden) while the link camera still sees them",
    "camera_elsewhere": "Link camera sees no one while the meeting shows them (another device or pointed away?)",
    "left_page": "Left the interview page (another tab, app or window)", "copied": "Copied text",
    "pasted": "Pasted text", "pasted_answer": "Answer pasted in",
    "outside_help": "Likely outside help (copied the question, left the page, came back with an answer)", "left_fullscreen": "Left full screen", "devtools": "Developer tools open (best guess)",
    "no_camera": "No camera (the link didn't require one)",
    "checks_failed": "Camera checks didn't start (camera on, but faces, phones and glances weren't checked)",
    "other_voice": "Another voice or whispering during the answer", "typing": "Typing sounds while answering",
    "reading": "Sounds read out (even pace, no fillers, no pauses to think)", "ai_like": "Answer sounds AI-written",
}


def _rejected_by_picture(rec, e):
    """For a phone / another-person flag: Gemini's description if it said no on the picture taken when the flag
    started, else None (no picture, not checked yet, or it agreed)."""
    want = {"phone": "phone", "multiple_faces": "multiple_faces", "other_person": "multiple_faces"}.get(e["kind"])
    if not want:
        return None
    for x in rec.get("snapshots", []):
        if (x["kind"] == want and x.get("src", "camera") == e["src"] and x.get("checked") is False
                and e["at"] - 2 <= x["at"] <= e["at"] + e["dur"] + 4):
            return x.get("what", "")
    return None


def merged(sid):
    """Flags from both sources, cross-checked. -> (t0, [event + {"confirmed": bool}])"""
    rec = _rec(sid)
    t0, ev = rec.get("t0"), sorted(rec["events"], key=lambda e: e["at"])
    if t0:
        ev = [e for e in ev if e["at"] + e["dur"] >= t0]
    by = {"camera": [e for e in ev if e["src"] == "camera"], "meeting": [e for e in ev if e["src"] == "meeting"]}
    out = []
    for e in ev:
        e = dict(e, confirmed=False)
        osrc = "meeting" if e["src"] == "camera" else "camera"
        other = by[osrc]
        if e["kind"] in ("face_missing", "multiple_faces", "looking_away", "phone", "other_person"):
            same = {"multiple_faces", "other_person"} if e["kind"] in ("multiple_faces", "other_person") else {e["kind"]}
            e["confirmed"] = any(o["kind"] in same and _overlap(e, o) for o in other)
        rejected = _rejected_by_picture(rec, e)
        if rejected is not None:
            e["kind"] = "phone_not" if e["kind"] == "phone" else "people_not"
            e["detail"] = f"Gemini: {rejected}" if rejected else "Gemini: no"
            e["confirmed"] = False
        if e["kind"] == "face_missing" and not e["confirmed"] and e["dur"] >= 3 and _running(sid, rec, osrc, e):
            # the other source was running and didn't lose the face: it isn't absence
            if not any(o["kind"] in ("face_missing", "camera_covered") and _overlap(e, o) for o in other):
                e["kind"] = "meeting_video_off" if e["src"] == "meeting" else "camera_elsewhere"
        out.append(e)
    return t0, out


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


def counts(ev):
    c = {}
    for e in ev:
        c[e["kind"]] = c.get(e["kind"], 0) + 1
    return c


REPEAT_MIN = 2                      # this many glances / look-aways to one side or one spot = a pattern
SPOT_DEG = 12                       # glances within this many degrees of each other = the same spot
_spots_said: dict[int, dict] = {}   # sid -> {spot key: count already printed}


def _glance_pattern(ev):
    """Repeated glances or look-aways to the same side: the usual sign of notes or a second screen.
    -> [(side, count)], counted per source (both sources see the same glance) and the larger count kept."""
    by = {}
    for e in ev:
        if e["kind"] in ("glance", "looking_away") and e["dir"]:
            k = (e["src"], e["dir"])
            by[k] = by.get(k, 0) + 1
    side = {}
    for (src, d), n in by.items():
        side[d] = max(side.get(d, 0), n)
    return [(d, n) for d, n in sorted(side.items(), key=lambda x: -x[1]) if n >= REPEAT_MIN]


def same_spots(ev):
    """Glances / look-aways to the same spot (within SPOT_DEG), per source: looking at one place again and again.
    -> [{"src", "h", "v", "n", "at": [times]}] with n >= REPEAT_MIN, biggest first."""
    out = []
    for src in ("camera", "meeting"):
        spots = []
        for e in ev:
            if e["src"] != src or e["kind"] not in ("glance", "looking_away") or "h" not in e:
                continue
            for sp in spots:
                if ((sp["h"] - e["h"]) ** 2 + (sp["v"] - e["v"]) ** 2) ** 0.5 <= SPOT_DEG:
                    sp["hs"].append(e["h"]); sp["vs"].append(e["v"]); sp["at"].append(e["at"])
                    sp["h"], sp["v"] = sum(sp["hs"]) / len(sp["hs"]), sum(sp["vs"]) / len(sp["vs"])
                    break
            else:
                spots.append({"src": src, "h": e["h"], "v": e["v"], "hs": [e["h"]], "vs": [e["v"]], "at": [e["at"]]})
        out += [{"src": src, "h": round(sp["h"]), "v": round(sp["v"]), "n": len(sp["at"]), "at": sp["at"]}
                for sp in spots if len(sp["at"]) >= REPEAT_MIN]
    return sorted(out, key=lambda x: -x["n"])


def spot_text(sp):
    """{"h": 24, "v": 8} -> "about 24° to their left, 8° down" """
    h, v = sp["h"], sp["v"]
    parts = [f"{abs(h)}° to their {'left' if h > 0 else 'right'}" if abs(h) >= 5 else "straight ahead"]
    if abs(v) >= 5:
        parts.append(f"{abs(v)}° {'down' if v > 0 else 'up'}")
    return "about " + ", ".join(parts)


def _note_new_spots(sid, rec):
    """Terminal line when glances to one spot reach REPEAT_MIN, and each time that count grows."""
    t0 = rec.get("t0")
    ev = [e for e in rec["events"] if not t0 or e["at"] >= t0]
    said = _spots_said.setdefault(sid, {})
    for sp in same_spots(ev):
        key = (sp["src"], sp["at"][0])                  # a spot is known by its first glance
        if said.get(key, 0) < sp["n"]:
            said[key] = sp["n"]
            _say(sid, f"repeated glances to the same spot ({spot_text(sp)}): {sp['n']} times · {sp['src']}")


def _mmss(t):
    t = int(max(0, t))
    return f"{t // 60:02d}:{t % 60:02d}"


def summary(sid):
    """The report's integrity section as data, for the mock page: counts, patterns, timeline, snapshots."""
    t0, ev = merged(sid)
    rel = lambda t: max(0, round(t - (t0 or t)))
    snaps = [dict(x, t=rel(x["at"])) for x in _rec(sid).get("snapshots", [])
             if (not t0 or x["at"] >= t0) and x["kind"] != "phone_maybe"]
    answers, answers_line = answers_report(_rec(sid))
    return {
        "answers": answers, "answers_line": answers_line,
        "sources": sorted({e["src"] for e in ev}),
        "counts": [{"label": LABEL.get(k, k), "n": n} for k, n in sorted(counts(ev).items(), key=lambda x: -x[1])],
        "spots": [{"text": spot_text(sp), "n": sp["n"], "src": sp["src"], "times": [rel(t) for t in sp["at"][:12]]}
                  for sp in same_spots(ev)],
        "sides": [{"dir": d, "n": n} for d, n in _glance_pattern(ev)],
        "both": sum(e["confirmed"] for e in ev),
        "timeline": [{"t": rel(e["at"]), "label": LABEL.get(e["kind"], e["kind"]) + (f" ({e['dir']})" if e["dir"] else ""),
                      "src": e["src"], "dur": e["dur"], "detail": e["detail"], "confirmed": e["confirmed"]}
                     for e in ev if e["kind"] != "glance"][:200],
        "snapshots": snaps,
    }


def markdown(sid):
    """The report's "Integrity checks" section ([] if nothing was watched)."""
    t0, ev = merged(sid)
    answers, answers_line = answers_report(_rec(sid))
    if not ev and not answers:
        return []
    srcs = sorted({e["src"] for e in ev})
    L = ["", "## Integrity checks",
         "Flags for you to review, not verdicts: people look away while thinking, lighting or glasses confuse "
         "the face tracking, and well-prepared people can sound polished. Sources: "
         + ", ".join({"meeting": "meeting video", "camera": "candidate's camera", "audio": "the answers' audio",
                      "browser": "the candidate's browser", "answer": "the answers in the browser"}.get(s, s)
                     for s in srcs) + "."]
    if answers:
        L += ["", f"**{answers_line}**", "", "| Answer to | AI-like | Read out | | Why |", "|---|---|---|---|---|"]
        L += [f"| {a['question']}… | {'' if a['ai_like'] is None else str(a['ai_like']) + '%'} | "
              f"{'' if a['reading'] is None else str(a['reading']) + '%'} | {a['verdict']} | {a['why']} |" for a in answers]
        L.append("")
    c = counts(ev)
    L += [f"- {LABEL.get(k, k)}: {n}" for k, n in sorted(c.items(), key=lambda x: -x[1])]
    for sp in same_spots(ev):
        times = ", ".join(_mmss(t - (t0 or t)) for t in sp["at"][:12])
        L.append(f"- **Repeated glances to the same spot ({spot_text(sp)}): {sp['n']} times** · {sp['src']} · at {times}"
                 " (a note or another screen there?)")
    for d, n in _glance_pattern(ev):
        L.append(f"- Repeated glances or look-aways to the {d}: {n}")
    conf = sum(e["confirmed"] for e in ev)
    if conf:
        L.append(f"- Seen by both sources: {conf}")
    shown = [e for e in ev if e["kind"] != "glance"]
    if shown:
        L += ["", "| Time | Flag | Source | Length | |", "|---|---|---|---|---|"]
        L += [f"| {_mmss(e['at'] - (t0 or e['at']))} | {LABEL.get(e['kind'], e['kind'])}{' (' + e['dir'] + ')' if e['dir'] else ''} "
              f"| {e['src']} | {str(e['dur']) + ' s' if e['dur'] else ''} | {'✓ both' if e['confirmed'] else e['detail']} |"
              for e in shown[:200]]
    return L
