"""Integrity checks on one mock answer: what the candidate's browser saw during it (copied the question, left the page,
pasted), and the audio scores Gemini gave it (other voice, typing, reading out, AI-like), raised by ailike's signs.
Each becomes a terminal line, flags (sources "answer" and "audio") and the report's row for the answer. Used by
routes/mock_answer.py. Never fatal: a failure here never loses the grade."""
import json
import time
import traceback
import random

from .. import ai, config, db
from . import ailike, integrity


def question_tag(q):
    """-> 'on "the first six words…"' (for terminal lines and flag details)."""
    words = (q.get("spoken") or q.get("question") or "").split()
    return ("on \"" + " ".join(words[:6]) + ("…" if len(words) > 6 else "") + "\"") if words else ""


def browser_signals(raw):
    """The candidate page's per-answer browser numbers (candidate_checks.answerSignals) -> dict of numbers."""
    try:
        d = json.loads(raw or "{}")
        return {k: max(0.0, float(d.get(k) or 0)) for k in ("copied_question", "copied", "away_s", "away_n", "pasted", "pastes")}
    except (ValueError, TypeError, AttributeError):
        return {}


def browser_note(sig, typed):
    """-> one sentence for Gemini's AI check ("" if nothing happened)."""
    if not sig:
        return ""
    parts = []
    if sig["copied_question"]:
        parts.append(f"copied the question text ({sig['copied_question']:.0f} characters)")
    if sig["away_s"] >= 1:
        parts.append(f"left the interview page {sig['away_n']:.0f} time(s), {sig['away_s']:.0f} s in all")
    if sig["pasted"]:
        share = f", {min(100, round(100 * sig['pasted'] / len(typed)))}% of the typed answer" if typed else ""
        parts.append(f"pasted {sig['pasted']:.0f} characters into the answer box{share}")
    return "; ".join(parts)


PASTED_MIN = 80          # characters: a pasted sentence or more
PASTED_SHARE = 0.5       # of the typed answer


def from_browser(sid, q, sig, typed):
    """A graded answer: what the candidate's browser saw during it -> at most one flag (source "answer").
    outside_help: copied the question, left the page, then pasted an answer (or answered right after coming back);
    pasted_answer: most of the typed answer was pasted in. Never fatal."""
    try:
        if not sig:
            return
        pasted, away = sig["pasted"], sig["away_s"]
        mostly_pasted = pasted >= PASTED_MIN and (not typed or pasted >= PASTED_SHARE * len(typed))
        qn = question_tag(q)
        note = "; ".join(filter(None, [
            sig["copied_question"] and "copied the question",
            away >= 1 and f"away {away:.0f} s ({sig['away_n']:.0f}x)",
            pasted and f"pasted {pasted:.0f} chars" + (f" ({min(100, round(100 * pasted / len(typed)))}% of the answer)" if typed else "")]))
        if sig["copied_question"] and away >= 3 and (mostly_pasted or pasted >= PASTED_MIN):
            kind = "outside_help"
        elif mostly_pasted:
            kind = "pasted_answer"
        elif sig["copied_question"] and away >= 10:
            kind = "outside_help"          # copied it, went elsewhere for a while, then answered (spoken or typed)
        else:
            return
        integrity.report(sid, "answer", [{"kind": kind, "at": time.time(), "dur": away,
                                          "detail": "; ".join(filter(None, [note, qn]))[:120]}])
        return kind
    except Exception:
        traceback.print_exc()


AUDIO_FLAGS = ("other_voice", "typing", "reading", "ai_like")
AUDIO_NAMES = {"other_voice": "other voice", "typing": "typing", "reading": "reading", "ai_like": "AI-like"}


def typed_ai_check(sid, s, q, typed, bnote, up, entry):
    """A typed-only answer (in the background, so the next question isn't held up): Gemini's AI-like score for the
    text, raised by ailike's signs -> a terminal line, a flag (source "answer") at INTEGRITY_AUDIO_FLAG or more, and
    the report's row for this answer. Never fatal."""
    try:
        r = ai.typed_integrity(s, q, typed, bnote) or {}
        add, floor, why = up or (0, 0, [])
        score = ailike.apply(max(0, min(100, int(r.get("ai_like") or 0))), add, floor)
        note = "; ".join(filter(None, [r.get("note"), ", ".join(why)]))
        qn = question_tag(q)
        integrity.say(sid, f"typed answer: AI-like {score}% (Gemini {r.get('ai_like', '?')}%"
                      + (f" +{add}" if add else "") + ")" + (f" · {qn}" if qn else "") + (f" · {note}" if note else ""))
        if score >= flag_at("ai_like"):
            integrity.report(sid, "answer", [{"kind": "ai_like", "at": time.time(), "dur": 0,
                                              "detail": "; ".join(filter(None, [f"{score}%", qn, note]))[:120]}])
        integrity.note_answer(sid, {**entry, "ai_like": score, "note": note[:200]})
    except ai.GeminiBusy as e:                           # busy: one line, not a traceback
        integrity.say(sid, f"typed answer not checked for AI-like wording ({str(e)[:60]})")
    except Exception:
        traceback.print_exc()


def from_audio(sid, q, heard, duration, dlv=None, up=None):
    """The integrity scores Gemini gave this reply (0-100) -> one terminal line with all of them (for tuning), and a
    flag (source "audio") for each at INTEGRITY_AUDIO_FLAG or more. dlv = the delivery numbers, when it's an answer:
    no fillers and no pauses over a long answer raise the reading score. Never fatal."""
    try:
        sig = (heard or {}).get("integrity") or {}
        pct = {k: max(0, min(100, int(sig.get(k) or 0))) if not isinstance(sig.get(k), bool) else (80 if sig[k] else 0)
               for k in AUDIO_FLAGS}
        stats = ""
        if dlv:
            if not heard.get("later") and (dlv.get("words") or 0) >= 40 and (dlv.get("fillers_per_min") or 0) < 1 and not dlv.get("long_pauses"):
                pct["reading"] = min(100, pct["reading"] + 20)    # a long answer with no fillers and no pauses to think
            stats = (f" · {dlv.get('fillers_per_min', 0)} fillers/min, {dlv.get('wpm') or '?'} wpm, "
                     f"{dlv.get('long_pauses', 0)} long pauses" + (f", {dlv['latency']:.0f} s before answering"
                                                                    if isinstance(dlv.get("latency"), (int, float)) else ""))
        if up:                                                    # signs that raise AI-like (services/ailike.py)
            gem = pct["ai_like"]
            pct["ai_like"] = ailike.apply(gem, up[0], up[1])
            if pct["ai_like"] != gem:
                stats += f" · AI-like {gem}% +{pct['ai_like'] - gem} ({', '.join(up[2]) or 'browser flag'})"
        qn = question_tag(q)
        integrity.say(sid, "audio: " + ", ".join(f"{AUDIO_NAMES[k]} {pct[k]}%" for k in AUDIO_FLAGS)
                      + stats + (f" · {qn}" if qn else "") + (f" · {sig.get('note')}" if sig.get("note") else ""))
        dur = float(duration) if (duration or "").replace(".", "", 1).isdigit() else 0.0
        events = [{"kind": k, "at": time.time() - dur, "dur": dur,
                   "detail": "; ".join(filter(None, [f"{pct[k]}%", qn, sig.get("note", "")]))[:120]}
                  for k in AUDIO_FLAGS if pct[k] >= flag_at(k)]
        if events:
            integrity.report(sid, "audio", events)
        return pct
    except Exception:
        traceback.print_exc()


def listen_later(sid, s, q, audio, said, latency, duration, pct, entry):
    """After Groq heard the answer (no ears): Gemini listens to it for another voice, typing and reading out, in the
    background -> a terminal line, flags for new scores at INTEGRITY_AUDIO_FLAG or more, and the report's row updated
    (read out = the higher of the text's and the audio's). Never fatal; if Gemini is busy, only the text scores stay."""
    try:
        try:
            r = ai.listen_integrity(s, audio, "audio/flac", said, latency) or {}
        except Exception as e:
            integrity.say(sid, f"audio not listened to ({str(e)[:80]}): other voice and typing unknown"
                          + (f" · {question_tag(q)}" if question_tag(q) else ""))
            integrity.note_answer(sid, {**entry, "note": "; ".join(filter(None, [entry.get("note"), "audio not checked"]))[:200]})
            return
        old = pct or {}
        new = {k: max(0, min(100, int(r.get(k) or 0))) for k in ("other_voice", "typing", "reading")}
        # (read out: the listen decides; the text-only guess before it was capped, see ai/hear.py)
        qn = question_tag(q)
        integrity.say(sid, "audio, listened: " + ", ".join(f"{AUDIO_NAMES[k]} {new[k]}%" for k in new)
                      + (f" · {qn}" if qn else "") + (f" · {r.get('note')}" if r.get("note") else ""))
        dur = float(duration) if (duration or "").replace(".", "", 1).isdigit() else 0.0
        events = [{"kind": k, "at": time.time() - dur, "dur": dur,
                   "detail": "; ".join(filter(None, [f"{new[k]}%", qn, r.get("note", "")]))[:120]}
                  for k in new if new[k] >= flag_at(k) > old.get(k, 0)]   # (not flagged already)
        if events:
            integrity.report(sid, "audio", events)
        # a spoken answer that plainly isn't read out (hesitant, self-correcting) wasn't read from an AI either: the
        # text-only AI-like guess (and the camera's "same spot" boost on it) can't make it "possible" on its own.
        # (Not typed or pasted answers: those didn't need reading out.) 55% +15 was "it was, it was... I think 200
        # characters", heard as spontaneous speech, reading 0%.
        cap = {}
        # (not when anything was typed: code typed alongside the talk is judged too, and it didn't need reading out;
        # typed code copied off a phone was lowered 70 -> 45 because the talk around it was rambling)
        if (not entry.get("typed") and not entry.get("has_typed") and not entry.get("flag")
                and new["reading"] <= HEARD_NOT_READ
                and (entry.get("ai_like") or 0) > AI_CAP_NOT_READ):
            cap = {"ai_like": AI_CAP_NOT_READ}
            integrity.say(sid, f"AI-like lowered {entry['ai_like']}% -> {AI_CAP_NOT_READ}%: heard as not read out"
                          + (f" · {qn}" if qn else ""))
        integrity.note_answer(sid, {**entry, **new, **cap, "note": "; ".join(filter(None, [
            entry.get("note"), r.get("note"), cap and "lowered: heard as not read out"]))[:200]})
        if new["reading"] >= CHECK_AUDIO > (old.get("reading") or 0):
            keep_late_check(sid, q, new["reading"])
    except Exception:
        traceback.print_exc()


def keep_late_check(sid, q, reading):
    """Read out by the listen, which comes after the reply: the check question waits for the next main question
    (flow.js asks /late_check before it). One at a time; nothing if this answer already had one."""
    q = db.get_question(q["id"]) or q
    ev = q.get("evaluation") or {}
    cq = ev.get("check_question") or {}
    if ev.get("check") or ev.get("status") == "not_answered" or not (cq.get("question") or "").strip():
        return
    why = needs_check(sid, q, None, "", {"reading": reading})
    if not why:
        return
    from . import mock
    check = {"question": mock.clean_followup(cq["question"]), "lead": random.choice(CHECK_LEADS)}
    db.set_artifact(sid, "late_check", {"qid": q["id"], **check, "quote": cq.get("quote", ""),
                                        "look_for": cq.get("look_for", ""), "why": why, "at": time.time()})
    print(f"[integrity {sid}] {why}, heard after the reply: a check question before the next one", flush=True)


def take_late_check(sid):
    """-> {qid, question, lead} to ask now, or None (and it's marked on that answer as its check)."""
    lc = db.get_artifact(sid, "late_check")
    if not lc or not lc.get("qid"):
        return None
    db.set_artifact(sid, "late_check", {})
    q = db.get_question(lc["qid"])
    if not q or (q.get("evaluation") or {}).get("check"):
        return None
    ev = {**(q.get("evaluation") or {}), "check": {k: lc.get(k, "") for k in ("question", "lead", "quote", "look_for", "why")}}
    db.update_question(q["id"], evaluation=ev)
    return {"qid": q["id"], "question": lc["question"], "lead": lc["lead"]}


HEARD_NOT_READ = 20         # listened "reading" at or under this: plainly spontaneous speech
AI_CAP_NOT_READ = 45        # then a spoken answer's AI-like stays under "possible" (integrity_timeline.AI_POSSIBLE 50)


def flag_at(kind):
    """The score from which a voice/answer sign is flagged: AI-like and read-out are judged from the words, so they
    need more (see CHECK_AUDIO); another voice and typing are heard, so INTEGRITY_AUDIO_FLAG."""
    return max(config.INTEGRITY_AUDIO_FLAG, CHECK_AUDIO) if kind in ("ai_like", "reading") else config.INTEGRITY_AUDIO_FLAG


# ---------------------------------------------------------------- the check question
# When an answer looks pasted in or read out, the interviewer asks one question about what they submitted (written by
# the grader: evaluation.check_question), whatever the follow-up setting, and its grade says whether they could
# explain it. Only on signs known when the answer arrives; at most MAX_CHECKS per interview, never on a check.
MAX_CHECKS = 2               # check questions in a whole interview: after two, it just moves on
CHECK_PASTED = 0.5          # this share of a typed answer pasted in (of at least CHECK_MIN_CHARS)
CHECK_MIN_CHARS = 60
CHECK_AUDIO = 75            # or a spoken answer's reading / AI-like score (0-100)
CHECKS_PER_QUESTION = 2     # (so a single question can use both; the interview total is MAX_CHECKS)
CHECK_LEADS = ["I'd like to understand your answer a bit better. ", "Let me ask about something you said. ",
               "One thing about your answer. ", ""]


def needs_check(sid, q, sig, typed, pct):
    """-> why this answer gets a check question ("" = it doesn't)."""
    if q.get("check"):
        return ""
    qs = db.get_questions(sid)
    if sum(1 for x in qs if x.get("check")) >= MAX_CHECKS:
        return ""
    by_id = {x["id"]: x for x in qs}
    def root(x):                                      # the main question a follow-up or check belongs to
        seen = set()
        while x and x.get("parent_id") and x["parent_id"] in by_id and x["id"] not in seen:
            seen.add(x["id"]); x = by_id[x["parent_id"]]
        return (x or {}).get("id")
    mine = root(by_id.get(q.get("id"), q))
    if sum(1 for x in qs if x.get("check") and root(x) == mine) >= CHECKS_PER_QUESTION:
        return ""                                     # (one per main question: not a string of them on one topic)
    if typed and len(typed) >= CHECK_MIN_CHARS and (sig or {}).get("pasted", 0) >= CHECK_PASTED * len(typed):
        return f"pasted {min(100, round(100 * sig['pasted'] / len(typed)))}% of the answer"
    for k, name in (("reading", "sounded read out"), ("ai_like", "sounded AI-written")):
        if (pct or {}).get(k, 0) >= CHECK_AUDIO:
            return f"{name} ({pct[k]}%)"
    return ""


def check_verdict(ev):
    """The check question's grade -> (verdict, label)."""
    score = (ev or {}).get("score") or 0
    if (ev or {}).get("status") == "not_answered" or score <= 1:
        return "not_explained", "couldn't explain it"
    if score == 2:
        return "partly", "partly explained it"
    return "explained", "explained it"


def record_check(sid, q, ev):
    """A check question was answered: its verdict goes on the flagged answer's row in the integrity report, and a
    terminal line. q = the check question (its parent_id is the flagged answer)."""
    try:
        verdict, label = check_verdict(ev)
        integrity.note_check(sid, q.get("parent_id"), {"verdict": verdict, "label": label, "score": (ev or {}).get("score"),
                                                         "question": q.get("question", "")[:300],
                                                         "why": q.get("check_reason", ""), "note": (ev or {}).get("summary", "")[:300]})
        print(f"[integrity {sid}] check question ({q.get('check_reason')}): {label}, {(ev or {}).get('score')}/5", flush=True)
    except Exception:
        traceback.print_exc()
