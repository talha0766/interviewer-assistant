"""Integrity checks on one mock answer: what the candidate's browser saw during it (copied the question, left the page,
pasted), and the audio scores Gemini gave it (other voice, typing, reading out, AI-like), raised by ailike's signs.
Each becomes a terminal line, flags (sources "answer" and "audio") and the report's row for the answer. Used by
routes/mock_answer.py. Never fatal: a failure here never loses the grade."""
import json
import time
import traceback

from .. import ai, config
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
        if score >= config.INTEGRITY_AUDIO_FLAG:
            integrity.report(sid, "answer", [{"kind": "ai_like", "at": time.time(), "dur": 0,
                                              "detail": "; ".join(filter(None, [f"{score}%", qn, note]))[:120]}])
        integrity.note_answer(sid, {**entry, "ai_like": score, "note": note[:200]})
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
            if (dlv.get("words") or 0) >= 40 and (dlv.get("fillers_per_min") or 0) < 1 and not dlv.get("long_pauses"):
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
                  for k in AUDIO_FLAGS if pct[k] >= config.INTEGRITY_AUDIO_FLAG]
        if events:
            integrity.report(sid, "audio", events)
        return pct
    except Exception:
        traceback.print_exc()
