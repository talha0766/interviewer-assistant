"""Integrity checks, pictures: the JPEG kept when a phone or another person is flagged (debug/integrity/), and Gemini's
look at them: a second opinion on each flag picture, and a look for a phone in the "maybe" and spot-check pictures."""
import re
import threading
import time

from .. import config, db
from . import integrity_frames as _frames
from .integrity_store import _rw, locked as _locked, mmss as _mmss, rec as _rec, say as _say
from .integrity_timeline import print_flag as _print_flag

SNAP_DIR = config.ROOT / "debug" / "integrity"
MAX_SNAPS = 40                      # per interview
MAX_SNAP_BYTES = 3 * 1024 * 1024


SNAP_KINDS = {"phone": "phone", "multiple_faces": "people", "phone_maybe": "maybe_phone",
              "phone_spot": "phone"}                                                        # kind -> file name part
MAX_SPOTS = 120                     # spot checks per interview (every 20 s: 40 minutes) (a plain picture now and then, for Gemini to look at)
MAX_MAYBE_SNAPS = 100               # "maybe a phone" pictures per interview (each one is Gemini's look at a possible phone)


@_locked
def save_snapshot(sid, kind, data, score=0.0, src="camera", clean=None):
    """A JPEG of the moment a flag started (a phone or more than one person, circled). -> file name, or ValueError.
    clean: the same moment without the circles and labels, for Gemini's look at a phone (three labelled circles over
    a white phone were read as "a headphone earcup and a pen"). The circled one is what's saved, for people."""
    if not (clean and len(clean) <= MAX_SNAP_BYTES and clean.startswith(b"\xff\xd8")):
        clean = None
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
        name = None
        if config.INTEGRITY_SAVE_SPOTS:          # testing: keep it, to see what the camera saw (and Gemini's answer)
            SNAP_DIR.mkdir(parents=True, exist_ok=True)
            name = f"{sid}_{time.strftime('%Y%m%d-%H%M%S')}_{src}_spot.jpg"
            (SNAP_DIR / name).write_bytes(data)
        tag = _frames.sent(sid, "spot", data, score=score, name=name or "")      # (the camera debugger)
        threading.Thread(target=_gemini_phone, args=(sid, name, data, float(score or 0), src),
                         kwargs={"tag": tag}, daemon=True).start()
        return name or ""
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
    tag = _frames.sent(sid, SNAP_KINDS[kind], data, clean, score, name)      # (the camera debugger)
    if kind in CHECK_KINDS and config.INTEGRITY_GEMINI_CHECK:
        threading.Thread(target=_second_opinion, args=(sid, name, kind, data, clean if kind == "phone" else None),
                         kwargs={"tag": tag}, daemon=True).start()
    elif kind == "phone_maybe" and config.INTEGRITY_GEMINI_CHECK:     # the detector half-thinks so: ask Gemini
        threading.Thread(target=_gemini_phone, args=(sid, name, clean or data, float(score or 0), src),
                         kwargs={"tag": tag}, daemon=True).start()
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
                       "a clothes pile is NOT a person. A hand or arm reaching in from the edge of the picture, even a "
                       "big blurry one close to the camera, is the candidate's own (people raise a hand, wave, lean on "
                       "an arm), unless you can see it belongs to someone else: another face, head or body attached to "
                       "it. A lone hand or arm on its own is NOT another person."),
}
VERDICT = {"type": "object", "properties": {"yes": {"type": "boolean"}, "what": {"type": "string"}},
           "required": ["yes", "what"]}


def _second_opinion(sid, name, kind, data, clean=None, tag=""):
    try:
        from google.genai import types
        from ..ai import call
        ask = (LOOK_PHONE if clean else   # (no circle to point at: the plain question, about the whole picture)
               CHECK_KINDS[kind] + " Answer yes = true or false, and what = a few words on what the circled thing is.")
        v = call(ask, VERDICT, parts=[types.Part.from_bytes(data=clean or data, mime_type="image/jpeg")])
    except Exception as e:
        _say(sid, f"couldn't get Gemini's opinion on {name}: {e}")
        _frames.note(sid, type="gemini", tag=tag, error=str(e)[:200])
        return
    _frames.gemini(sid, tag, v, "phone, clean picture" if clean else kind)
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


# The phone detector misses many phones (held flat, side-on, partly in the hand): the "maybe" pictures and a plain
# picture every so often (face.js SPOT_EVERY) are shown to Gemini too, and a yes becomes a phone flag.
LOOK_PHONE = ("Is a mobile phone or tablet visible anywhere in this webcam picture: held in a hand, on the desk, "
              "propped up, or partly hidden? Anything circled may or may not be it. Headphones or earbuds, glasses, a "
              "watch, a remote, a cup, a wallet, a hand on its own or a dark patch is NOT a phone. Something held to the "
              "ear or the face is a phone only if you can see that it is one (a screen, camera lenses, a phone's shape "
              "and edges); if it could as well be a wallet, a card or another small object, answer false. Look at the "
              "edges of the picture too: a phone can be mostly out of view (only a corner or a strip of it at the border, "
              "often bottom left or right, held low) or seen side-on (a thin flat bar with straight edges and rounded "
              "corners held in the fingers); that counts if its shape is a phone's, not a pen, a cable or a cup. Only the candidate's "
              "phone counts (the person nearest the camera: in their hand, at their ear, on their desk): a phone held by "
              "someone else in the background is false (say so in what). Answer yes = true or "
              "false, and what = a few words on where the phone is (or what you see instead).")
PHONE_MERGE = 30                    # s: a yes this soon after the last one makes that flag longer, not a new one


def _gemini_phone(sid, name, data, score, src, tag=""):
    try:
        from google.genai import types
        from ..ai import call
        v = call(LOOK_PHONE, VERDICT, parts=[types.Part.from_bytes(data=data, mime_type="image/jpeg")])
    except Exception as e:
        _say(sid, f"couldn't get Gemini's look for a phone: {str(e)[:100]}")
        _frames.note(sid, type="gemini", tag=tag, error=str(e)[:200])
        return
    _frames.gemini(sid, tag, v, "phone")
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
    if not re.fullmatch(r"\d+_\d{8}-\d{6}_(camera_|meeting_)?(phone|people|maybe_phone|spot)\.jpg", name or ""):
        raise LookupError(name)
    p = SNAP_DIR / name
    if not p.exists():
        raise LookupError(name)
    return p