"""Integrity checks, read back: the flags cross-checked between the two video sources (merged), the labels, counts,
repeated glances to one spot, the per-answer AI-like rows, and the report's integrity section (summary, markdown)."""
import time

from .integrity_store import LOST_AFTER, _live, mmss as _mmss, rec as _rec, say as _say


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


def print_flag(sid, src, e, t0):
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


_print_flag = print_flag


def _running(sid, rec, src, e):
    """Was this source running for the whole of flag e? (The stored spans lag up to 10 s; the live report doesn't.)"""
    spans = [list(x) for x in rec.get("spans", {}).get(src, [])]
    live_at = ((_live.get(sid) or {}).get(src) or {}).get("at")
    if spans and live_at and live_at - spans[-1][1] <= LOST_AFTER:
        spans[-1][1] = max(spans[-1][1], live_at)
    return any(a - 2 <= e["at"] and e["at"] + e["dur"] <= b + 2 for a, b in spans)


def _overlap(a, b, slack=1.5):
    return a["at"] - slack < b["at"] + b["dur"] and b["at"] - slack < a["at"] + a["dur"]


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


def shown_rec(sid):
    """The record the report shows: this round's, or, while it has no checks yet (just started, or restarted after
    the interview by mistake), the latest earlier round's."""
    from .integrity import has_checks
    rec = _rec(sid)
    if has_checks(rec) or not rec.get("earlier"):
        return rec
    return {**rec["earlier"][-1], "snapshots": rec.get("snapshots", []), "events": rec["earlier"][-1].get("events") or []}


def merged(sid, rec=None):
    """Flags from both sources, cross-checked. -> (t0, [event + {"confirmed": bool}])"""
    rec = rec or _rec(sid)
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


def counts(ev):
    c = {}
    for e in ev:
        c[e["kind"]] = c.get(e["kind"], 0) + 1
    return c


REPEAT_MIN = 2                      # this many glances / look-aways to one side or one spot = a pattern
SPOT_DEG = 12                       # glances within this many degrees of each other = the same spot
OFF_SCREEN_H, OFF_SCREEN_V = 8, 10      # a "spot" nearer the middle than this is the screen they're looking at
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
            for sp in spots:                    # (same direction too: a left and a right glance averaged out
                if sp["dir"] == e.get("dir") and \
                        ((sp["h"] - e["h"]) ** 2 + (sp["v"] - e["v"]) ** 2) ** 0.5 <= SPOT_DEG:   # as "straight ahead")
                    sp["hs"].append(e["h"]); sp["vs"].append(e["v"]); sp["at"].append(e["at"])
                    sp["h"], sp["v"] = sum(sp["hs"]) / len(sp["hs"]), sum(sp["vs"]) / len(sp["vs"])
                    break
            else:
                spots.append({"src": src, "dir": e.get("dir"), "h": e["h"], "v": e["v"], "hs": [e["h"]], "vs": [e["v"]],
                              "at": [e["at"]]})
        out += [{"src": src, "h": round(sp["h"]), "v": round(sp["v"]), "n": len(sp["at"]), "at": sp["at"]}
                for sp in spots if len(sp["at"]) >= REPEAT_MIN
                and (abs(sp["h"]) >= OFF_SCREEN_H or abs(sp["v"]) >= OFF_SCREEN_V)]   # (about the screen itself: not a spot)
    return sorted(out, key=lambda x: -x["n"])


def looks_during(sid, t_from, t_to):
    """The camera's glances / look-aways between t_from and t_to (epoch s: one answer) -> None, or
    {"n", "away_s", "side", "spot", "known"}: how many, how long in all, the side most of them went to, that side's
    average spot, and known = it's a spot they kept going back to over the interview (REPEAT_MIN+ looks before)."""
    rec = _rec(sid)
    t0 = rec.get("t0")
    ev = [e for e in rec.get("events", []) if e["src"] == "camera" and e["kind"] in ("glance", "looking_away")
          and (not t0 or e["at"] >= t0)]
    now = [e for e in ev if t_from <= e["at"] + e.get("dur", 0) and e["at"] <= t_to]
    if not now:
        return None
    sides = {}
    for e in now:
        sides.setdefault(e["dir"] or "?", []).append(e)
    side, mine = max(sides.items(), key=lambda kv: (len(kv[1]), sum(e["dur"] for e in kv[1])))
    hv = [e for e in mine if "h" in e]
    spot = {"h": round(sum(e["h"] for e in hv) / len(hv)), "v": round(sum(e["v"] for e in hv) / len(hv))} if hv else None
    known = bool(spot) and any(sp["src"] == "camera" and sp["n"] - sum(1 for t in sp["at"] if t >= t_from) >= REPEAT_MIN
                               and ((sp["h"] - spot["h"]) ** 2 + (sp["v"] - spot["v"]) ** 2) ** 0.5 <= SPOT_DEG
                               for sp in same_spots(ev))
    return {"n": len(mine), "away_s": round(sum(e["dur"] for e in mine), 1), "side": side, "spot": spot, "known": known}


def looks_note(lk):
    """looks_during(...) -> a sentence for the AI check and the report ("" when it isn't a pattern): a look to the
    side now and then is normal thinking; looking again and again at one spot while answering is how people read
    from a second screen or a phone."""
    if not lk or not (lk["n"] >= 3 or (lk["n"] >= 2 and lk["away_s"] >= 4) or (lk["known"] and lk["away_s"] >= 2)):
        return ""
    if lk["spot"] and abs(lk["spot"]["h"]) < OFF_SCREEN_H and abs(lk["spot"]["v"]) < OFF_SCREEN_V:
        return ""                                       # (about the screen itself)
    where = spot_text(lk["spot"]) if lk["spot"] else f"to their {lk['side']}"
    return (f"the camera saw them look at the same spot ({where}) {lk['n']} time(s), {lk['away_s']:g} s in all, while "
            "answering" + (", a spot they kept looking at during the interview" if lk["known"] else ""))


def side_words(d):
    """"left" -> "to the left", "up" -> "up" ("to the up" read badly)"""
    return f"to the {d}" if d in ("left", "right") else d


def spot_text(sp):
    """{"h": 24, "v": 8} -> "about 24° to their left, 8° down" """
    h, v = sp["h"], sp["v"]
    parts = [f"{abs(h)}° to their {'left' if h > 0 else 'right'}"] if abs(h) >= 5 else []
    if abs(v) >= 5 or not parts:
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


def forget_spots(sid):
    """A new interview: the repeated-glance lines start over."""
    _spots_said.pop(sid, None)


AI_LIKELY, AI_POSSIBLE = 75, 50        # AI-like score: "likely" / "possible" an AI-written or read-out answer
READ_POSSIBLE = 60                      # read out: "possible" only from here (Gemini's 50 was "moderately formal" speech)


def answers_report_rows(sid):
    """answers_report's rows with each one's question id (for the scorecard)."""
    rec = shown_rec(sid)
    rows, _ = answers_report(rec)
    return [dict(r, qid=a.get("qid")) for r, a in zip(rows, rec.get("answers") or [])]


def answers_report(rec):
    """-> [{question, ai_like, reading, verdict, why}] for the report, and a one-line summary."""
    out = []
    for a in rec.get("answers") or []:
        ai_like, reading = int(a.get("ai_like") or 0), int(a.get("reading") or 0)
        top = max(ai_like, reading)
        verdict = ("likely" if top >= AI_LIKELY or a.get("flag") == "outside_help" else
                   "possible" if ai_like >= AI_POSSIBLE or reading >= READ_POSSIBLE or a.get("flag") == "pasted_answer"
                   else "unlikely")
        why = "; ".join(filter(None, [a.get("browser"), a.get("note")]))
        chk = a.get("check_result") or {}
        if chk.get("verdict") == "not_explained":       # asked about their own answer and couldn't explain it
            verdict = "likely"
        out.append({"question": a.get("question", ""), "ai_like": ai_like if "ai_like" in a else None,
                    "reading": reading if "reading" in a else None, "typed": a.get("typed"), "verdict": verdict,
                    "why": why[:300], "is_check": bool(a.get("is_check")),
                    "check": ({"verdict": chk.get("verdict"), "label": chk.get("label"), "score": chk.get("score"),
                               "question": chk.get("question", ""), "note": chk.get("note", "")} if chk else None)})
    n_l, n_p = sum(x["verdict"] == "likely" for x in out), sum(x["verdict"] == "possible" for x in out)
    line = (f"{n_l} answer{'s' if n_l != 1 else ''} likely" if n_l else "") + (" and " if n_l and n_p else "") + \
           (f"{n_p} possibly" if n_p else "")
    checked = [x["check"] for x in out if x["check"]]
    chk_line = (" Asked about their own answer " + str(len(checked)) + " time" + ("s" if len(checked) != 1 else "") + ": "
                + ", ".join(f"{sum(c['verdict'] == v for c in checked)} {lbl}" for v, lbl in
                            (("explained", "explained it"), ("partly", "partly"), ("not_explained", "couldn't explain it"))
                            if any(c["verdict"] == v for c in checked)) + ".") if checked else ""
    return out, ((f"AI-written or read-out answers: {line}, of {len(out)}." if line else
                  (f"No sign of AI-written or read-out answers in {len(out)} answer{'s' if len(out) != 1 else ''}." if out else ""))
                 + chk_line)


def summary(sid):
    """The report's integrity section as data, for the mock page: counts, patterns, timeline, snapshots."""
    rec = shown_rec(sid)
    t0, ev = merged(sid, rec)
    rel = lambda t: max(0, round(t - (t0 or t)))
    snaps = [dict(x, t=rel(x["at"])) for x in rec.get("snapshots", [])
             if (not t0 or x["at"] >= t0) and x["kind"] != "phone_maybe"]
    answers, answers_line = answers_report(rec)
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
    rec = shown_rec(sid)
    t0, ev = merged(sid, rec)
    answers, answers_line = answers_report(rec)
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
        L += ["", f"**{answers_line}**", "", "| Answer to | AI-like | Read out | | Asked about it | Why |", "|---|---|---|---|---|---|"]
        L += [f"| {'(check) ' if a.get('is_check') else ''}{a['question']}… | {'' if a['ai_like'] is None else str(a['ai_like']) + '%'} | "
              f"{'' if a['reading'] is None else str(a['reading']) + '%'} | {a['verdict']} | "
              f"{(a['check']['label'] + ' (' + str(a['check']['score']) + '/5)') if a.get('check') else ''} | {a['why']} |" for a in answers]
        L.append("")
    c = counts(ev)
    L += [f"- {LABEL.get(k, k)}: {n}" for k, n in sorted(c.items(), key=lambda x: -x[1])]
    for sp in same_spots(ev):
        times = ", ".join(_mmss(t - (t0 or t)) for t in sp["at"][:12])
        L.append(f"- **Repeated glances to the same spot ({spot_text(sp)}): {sp['n']} times** · {sp['src']} · at {times}"
                 " (a note or another screen there?)")
    for d, n in _glance_pattern(ev):
        L.append(f"- Repeated glances or look-aways {side_words(d)}: {n}")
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
