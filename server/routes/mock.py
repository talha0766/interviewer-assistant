"""Mock interview API: the avatar asks, the person practising answers (spoken and/or typed), coding problems."""
import json
import os
import re
import random
import threading
import time
import traceback

from flask import Blueprint, current_app, g, jsonify, request

from .. import ai, config, db, voice
from ..services import access, ailike, console, coverage, deferred, delivery, grading, voicecache, history, integrity, mock, notes, rounds, turns as turn_step
from .common import body, err, need_session, own_question

bp = Blueprint("mock", __name__, url_prefix="/api/mock")
_graded: dict[int, int] = {}     # graded mock answers per interview since the server started (notes every 3rd)


@bp.post("/<int:sid>/ask")
def ask(sid):
    """The avatar is about to ask a question. JSON: {question_id} for a prepared question, or
    {question, parent_id} for a follow-up it came up with. Also: t = seconds on the transcript clock,
    spoken = exactly what the avatar says (with any lead-in). Marks it asked and logs the Interviewer line."""
    need_session(sid)
    b = body()
    t = float(b.get("t") or 0)
    if b.get("question_id"):
        qid = int(b["question_id"])
        if not own_question(sid, qid):
            return jsonify({"error": "question not found"}), 404
    else:
        text = (b.get("question") or "").strip()
        if not text:
            return jsonify({"error": "no question"}), 400
        parent = own_question(sid, b.get("parent_id")) if b.get("parent_id") else None
        model, points = b.get("model_answer") or "", b.get("key_points") or []
        if not model and g.get("cand_sid") == sid:      # a candidate's page never receives model answers
            model, points = access.followup_answer_for(sid, text)
        qid = db.add_questions(sid, "followup", [mock.followup_question(
            text, parent, model[:4000], [str(k)[:300] for k in points][:8])])[0]
    db.mark_asked(qid, True)
    q = db.get_question(qid)
    if "asked_at" not in q:
        db.update_question(qid, asked_at=time.time(), asked_t=t)
    db.update_question(qid, turns=[], partials=[])   # clarifications and thinking-aloud chunks for this asking (see answer)
    line = b.get("spoken") or ((b.get("lead") or "") + (q.get("spoken") or q["question"]))
    db.add_segments(sid, [{"speaker": "Interviewer", "text": line, "t_start": t}], "mock")
    return jsonify({**db.get_question(qid), "asked": True})


@bp.post("/<int:sid>/say")
def said(sid):
    """JSON {text}: what the interviewer is saying right now (sent by the page for every voice, including the 2D
    cartoon's in-browser one), printed in the terminal next to the candidate's answers."""
    console.line(sid, "Interviewer", (body().get("text") or "")[:4000])
    return ("", 204)


@bp.post("/<int:sid>/answer")
def answer(sid):
    """Multipart: audio = the spoken answer (webm) and/or typed = text or code typed into the answer box,
    question_id, offset = transcript-clock seconds when the answer started, latency = seconds from the end of
    the question to the first speech or keystroke, duration = seconds from there to Done (both measured in the
    browser), partial=1 = a remark in the middle of a coding problem (checked, not graded), cover=1 = the
    interviewer picks questions by coverage (refresh it after this answer).

    A spoken reply takes ONE Gemini call (ai.hear_and_grade): transcribe, decide what kind of reply it is, grade it
    if it's an answer. The fixed rules (services/turns.py) sit on top. Typed-only answers are graded directly."""
    s = need_session(sid)
    fs, qid = request.files.get("audio"), int(request.form.get("question_id", 0))
    typed = (request.form.get("typed") or "").strip()[:20000]
    q = own_question(sid, qid)
    if not q or not (fs or typed):
        return jsonify({"error": "need question_id and an answer (audio or typed)"}), 400
    offset = float(request.form.get("offset", 0))
    partial = request.form.get("partial") == "1"
    replay = request.headers.get("X-Replay") == "1" and access.is_admin()   # a kept answer, sent again (deferred.py)
    raw, ext, hearing = None, ".webm", False
    try:
        turns, partials = q.get("turns") or [], q.get("partials") or []
        before = "\n".join(f"Candidate: {t['said']}\nInterviewer: {t['reply']}" for t in turns if t.get("said"))
        earlier = "\n".join(filter(None, [before, "\n".join(partials)]))
        # typed code (or a long typed answer) makes it an answer; a few typed words ("repeat that") are checked
        typed_answer = typed if typed and (turn_step.looks_like_code(typed) or len(typed.split()) > 25) else ""
        typed_words = typed if typed and not typed_answer else ""
        sig = _browser_signals(request.form.get("browser"))
        bnote = _browser_note(sig, typed)

        rows, verbatim, audio, heard = [], "", None, None
        if fs:
            ext = os.path.splitext(fs.filename or "")[1].lower() or ".webm"
            raw = fs.read()
            try:   # the latest answer as heard, to listen to when it comes back empty ("didn't catch that")
                (config.ROOT / f"last_answer{ext}").write_bytes(raw)
            except OSError:
                pass
            audio = ai.to_flac(raw, ext)
            lat = request.form.get("latency") or ""
            hearing = True
            heard = ai.hear_and_grade(s, q, audio, "audio/flac", db.transcript_text(sid, last_n=12), earlier,
                                      typed_answer, grading.thread(sid, q), grade=not partial,
                                      latency=float(lat) if lat.replace(".", "", 1).isdigit() else None,
                                      **({"browser": bnote} if bnote else {}))
            hearing = False
            if (heard or {}).get("kind") not in ("answer", "skip"):   # answers: below, with the delivery numbers
                _integrity_from_audio(sid, q, heard, request.form.get("duration"))
            segs = heard.get("segments") or []
            verbatim = " ".join(x.get("text", "") for x in segs)        # with {fillers}, for delivery feedback
            rows = _join_rows([{"speaker": "Candidate", "text": delivery.strip_fillers(x["text"]),
                                "t_start": offset + float(x.get("start_sec", 0))}
                               for x in segs if delivery.strip_fillers(x.get("text", ""))])
        spoken = " ".join(r["text"] for r in rows)
        console.line(sid, "Candidate", spoken)
        if typed:
            console.line(sid, "Candidate", typed, typed=True)
            rows.append({"speaker": "Candidate", "text": f"[typed answer]\n{typed}",
                         "t_start": (rows[-1]["t_start"] + 0.5) if rows else offset})
        if not rows:
            if fs:
                print(f"[mock {sid}] heard no words in the answer ({len(raw) // 1024} KB). "
                      f"It's saved as last_answer{ext} in the app folder.", flush=True)
            return jsonify({"answer": "", "typed": "", "evaluation": None})
        n_spoken = len(rows) - (1 if typed else 0)

        # What kind of reply is it? Gemini's judgment from that same call, with the fixed rules on top.
        if typed_answer:
            kind, reply = "answer", ""
        else:
            said = rows[n_spoken - 1]["text"] if partial and n_spoken else " ".join(filter(None, [spoken, typed_words]))
            turn = turn_step.decide(q, said, {"kind": heard.get("kind"), "reply": heard.get("reply")} if heard else None)
            kind, reply = turn["kind"], turn["reply"]
            if replay and kind not in ("answer", "skip"):
                kind, reply = "answer", ""   # it was taken as an answer at the time (the interview moved on)
            elif kind == "dont_know":    # can't answer it: recorded as not answered, and the page asks another
                kind, reply = "skip", "No problem, let's move on."   # question in its place (flow.js)
            elif sum(t["kind"] != "skip" for t in turns) >= 4 and kind not in ("skip", "answer"):
                kind = "answer"          # enough back and forth on one question: grade what there is
        skipped = kind == "skip" and not partial   # skipping still leaves a record: graded as not answered

        ids = db.add_segments(sid, rows, "mock")
        lines = [db.seg_line({**r, "id": i}) for r, i in zip(rows[:n_spoken], ids)]   # [#id mm:ss] for evidence links

        if kind != "answer" and not skipped:       # not an answer: reply, keep listening; no grade, no attempt
            if partial and n_spoken > 1:            # thinking aloud before the remark: keep it for the grade
                partials = partials + lines[:-1]
            if reply:
                db.add_segments(sid, [{"speaker": "Interviewer", "text": reply, "t_start": rows[-1]["t_start"] + 1}], "mock")
            db.update_question(qid, partials=partials,
                               turns=turns + [{"kind": kind, "said": spoken or typed, "reply": reply, "at": time.time()}])
            _voice_ahead(sid, request.form.get("voice"), reply)        # its voice, while the page gets this
            return jsonify({"answer": spoken, "typed": typed, "evaluation": None,
                            "turn": {"kind": kind, "reply": reply, "clear_typed": bool(typed)}})
        if partial:                                 # thinking aloud during a coding problem: keep it, grade at Done
            db.update_question(qid, partials=partials + lines)
            return jsonify({"answer": spoken, "typed": "", "evaluation": None, "partial": True})

        # The grade usually came with the same call. Otherwise (typed-only, or the rules overrode Gemini) grade now.
        ev = heard.get("evaluation") if heard and heard.get("kind") in ("answer", "skip") else None
        if ev:
            ev = ai.map_evidence(ev, ids[:n_spoken])
        else:
            graded = "\n".join(filter(None, [
                before and ("Earlier on this question (clarifications, and anything they already said about it, "
                            "which counts as part of the answer):\n" + before),
                (partials or lines) and "Candidate (spoken):\n" + "\n".join(partials + lines),
                typed and f"Candidate (typed into the answer box) [#{ids[-1]}]:\n{typed}",
                skipped and "The candidate asked to skip this question without answering it. "
                            "Grade it as not answered and say so plainly in the feedback."]))
            ev = ai.evaluate_answer(s, q, graded, True, practice=True, thread=grading.thread(sid, q))
        fu_lead = None
        if ev and ev.get("suggested_followup"):
            ev["suggested_followup"] = clean_followup(ev["suggested_followup"])
            if request.form.get("follow_ok") == "1" and ev.get("status") != "not_answered":
                fu_lead = random.choice(FOLLOW_LEADS)   # the follow-up's voice starts now, while the rest is done
                _voice_ahead(sid, request.form.get("voice"), fu_lead + ev["suggested_followup"])
        if skipped:
            _voice_ahead(sid, request.form.get("voice"), reply)
        timing = {k: round(float(request.form[k]), 1) for k in ("latency", "duration")
                  if (request.form.get(k) or "").replace(".", "", 1).isdigit()}
        dlv = None
        if audio and rows:
            try:
                dlv = delivery.analyze(audio, ".flac", verbatim, timing.get("latency"))
                if dlv:
                    dlv["rating"] = delivery.rating(dlv)
            except Exception:
                traceback.print_exc()   # delivery is extra: never lose the grade over it
        bflag = _integrity_from_browser(sid, q, sig, typed)
        up = ailike.boost(s, q, spoken, typed, bflag, sig) if not skipped else None   # signs that raise AI-like
        pct = _integrity_from_audio(sid, q, heard, request.form.get("duration"), dlv, up) if heard else None
        entry = {                                        # for the report: how AI-like each answer seemed, and why
            "qid": qid, "question": " ".join((q.get("spoken") or q.get("question") or "").split()[:14]),
            "typed": bool(typed and not spoken), "browser": _browser_note(sig, typed), "flag": bflag or "",
            **({k: pct[k] for k in AUDIO_FLAGS} if pct else {}),
            "note": "; ".join(filter(None, [((heard or {}).get("integrity") or {}).get("note"),
                                            pct and up and ", ".join(up[2])]))[:200]}
        integrity.note_answer(sid, entry)
        if not heard and typed and not skipped:          # typed only: no audio call scored it, so check the text
            threading.Thread(target=_typed_ai_check, args=(sid, s, q, typed, bnote, up, entry), daemon=True).start()
        attempts = (q.get("attempts") or []) + [{"at": time.time(), "answer": spoken, "typed": typed, "evaluation": ev,
                                                 "delivery": dlv, **timing}]
        db.update_question(qid, evaluation=ev, attempts=attempts)
        # Fewer calls: notes every 3rd graded answer (in full at the end, before the scorecard); coverage after each
        # answer only when the interviewer picks questions by it, otherwise once at the end of the round.
        _graded[sid] = _graded.get(sid, 0) + 1
        if _graded[sid] % 3 == 0:
            notes.update_soon(sid)
        if request.form.get("cover") == "1":
            coverage.refresh_soon(sid)
        if skipped:
            db.add_segments(sid, [{"speaker": "Interviewer", "text": reply, "t_start": rows[-1]["t_start"] + 1}], "mock")
        return jsonify({"answer": spoken, "typed": typed, "evaluation": ev, "attempt": len(attempts), "delivery": dlv,
                        **({"followup_lead": fu_lead} if fu_lead is not None else {}),
                        "timing": {**timing, "exact": True} if "latency" in timing else None,
                        **({"turn": {"kind": "skip", "reply": reply, "clear_typed": bool(typed)}} if skipped else {})})
    except Exception as e:
        # Gemini busy on a candidate's answer (nothing saved yet): keep it, grade it later, and let them go on
        if (isinstance(e, ai.GeminiBusy) and hearing and not replay and not partial and access.candidate(sid)):
            deferred.keep(current_app._get_current_object(), sid, request.form.to_dict(), raw, f"answer{ext}")
            return jsonify({"answer": "", "typed": typed, "evaluation": {"status": "pending"}, "deferred": True})
        return err(e)


PAUSE_SPLIT = 2.5       # s of silence between two pieces of an answer that starts a new transcript line
WORDS_PER_S = 2.5       # (Gemini gives when each piece starts, not when it ends: its end is estimated from its words)


def _join_rows(rows):
    """Gemini cuts an answer into short pieces; the transcript keeps them as one line unless there was a real pause
    (PAUSE_SPLIT or more) between them."""
    out = []
    for r in rows:
        p = out[-1] if out else None
        if p and r["t_start"] - (p["t_start"] + len(p["text"].split()) / WORDS_PER_S) < PAUSE_SPLIT:
            p["text"] = p["text"].rstrip() + " " + r["text"].lstrip()
        else:
            out.append(dict(r))
    return out


def _browser_signals(raw):
    """The candidate page's per-answer browser numbers (candidate_checks.answerSignals) -> dict of numbers."""
    try:
        d = json.loads(raw or "{}")
        return {k: max(0.0, float(d.get(k) or 0)) for k in ("copied_question", "copied", "away_s", "away_n", "pasted", "pastes")}
    except (ValueError, TypeError, AttributeError):
        return {}


def _browser_note(sig, typed):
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


def _integrity_from_browser(sid, q, sig, typed):
    """A graded answer: what the candidate's browser saw during it -> at most one flag (source "answer").
    outside_help: copied the question, left the page, then pasted an answer (or answered right after coming back);
    pasted_answer: most of the typed answer was pasted in. Never fatal."""
    try:
        if not sig:
            return
        pasted, away = sig["pasted"], sig["away_s"]
        mostly_pasted = pasted >= PASTED_MIN and (not typed or pasted >= PASTED_SHARE * len(typed))
        words = (q.get("spoken") or q.get("question") or "").split()
        qn = ("on \"" + " ".join(words[:6]) + ("…" if len(words) > 6 else "") + "\"") if words else ""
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


@bp.post("/<int:sid>/prefetch")
def prefetch_voice(sid):
    """JSON {qid, lead, avatar | voice}: make the interviewer's voice for a question ahead of time, in the background,
    so it plays at once when the question is asked (the candidate's page isn't told the question until then, so it
    can't do this itself). avatar = a 3D interviewer's id (Kokoro on the server), voice = a Gemini voice name.
    Returns nothing about the question."""
    need_session(sid)
    b = body()
    q = db.get_question(int(b.get("qid") or 0))
    if not q or q.get("session_id") != sid or q.get("asked"):
        return "", 204
    _voice_ahead(sid, b, (b.get("lead") or "")[:80] + (q.get("spoken") or q.get("question") or ""))
    return "", 204


def _voice_ahead(sid, params, text):
    """Make the interviewer's voice for text in the background (kept in voicecache, served when the page asks for the
    same sentences). params = {avatar} (a 3D interviewer: Kokoro here) or {voice} (a Gemini voice), from the page."""
    if isinstance(params, str):
        try:
            params = json.loads(params or "{}")
        except ValueError:
            return
    params = params if isinstance(params, dict) else {}
    avatar, gvoice, k = (params.get("avatar") or "").strip(), (params.get("voice") or "").strip(), voice.kokoro
    if not (text or "").strip() or not ((avatar and k) or gvoice):
        return

    def run():
        for s in voicecache.sentences(text):
            try:
                if avatar and k:
                    voicecache.get(("kokoro", s, avatar), lambda: k.synthesize(s, avatar))
                else:
                    voicecache.get(("gemini", s, gvoice, ""), lambda: ai.tts(s, gvoice, ""))
            except Exception as e:
                print(f"[mock {sid}] couldn't make the voice ahead: {e}", flush=True)
                return
    threading.Thread(target=run, daemon=True).start()


FOLLOW_LEADS = ["", "Follow-up on that: ", "Let me dig into that a little. "]   # (as state.js; picked here now)
LABEL = re.compile(r"^\s*(what[\s-]*if|probe|probing|deeper|go deeper|follow[\s-]*up|clarif\w*|scenario|challenge|"
                   r"break\s*(&|and)\s*fix|trade[\s-]*offs?|example|edge cases?)\s*[:\-–]\s*", re.I)


def clean_followup(text):
    """A follow-up as the interviewer says it: without a kind label Gemini sometimes leaves on it ("What-if: …")."""
    t = (text or "").strip()
    while LABEL.match(t):
        t = LABEL.sub("", t, count=1)
    return t[:1].upper() + t[1:] if t else t


AUDIO_FLAGS = ("other_voice", "typing", "reading", "ai_like")
AUDIO_NAMES = {"other_voice": "other voice", "typing": "typing", "reading": "reading", "ai_like": "AI-like"}


def _typed_ai_check(sid, s, q, typed, bnote, up, entry):
    """A typed-only answer (in the background, so the next question isn't held up): Gemini's AI-like score for the
    text, raised by ailike's signs -> a terminal line, a flag (source "answer") at INTEGRITY_AUDIO_FLAG or more, and
    the report's row for this answer. Never fatal."""
    try:
        r = ai.typed_integrity(s, q, typed, bnote) or {}
        add, floor, why = up or (0, 0, [])
        score = ailike.apply(max(0, min(100, int(r.get("ai_like") or 0))), add, floor)
        note = "; ".join(filter(None, [r.get("note"), ", ".join(why)]))
        words = (q.get("spoken") or q.get("question") or "").split()
        qn = ("on \"" + " ".join(words[:6]) + ("…" if len(words) > 6 else "") + "\"") if words else ""
        integrity.say(sid, f"typed answer: AI-like {score}% (Gemini {r.get('ai_like', '?')}%"
                      + (f" +{add}" if add else "") + ")" + (f" · {qn}" if qn else "") + (f" · {note}" if note else ""))
        if score >= config.INTEGRITY_AUDIO_FLAG:
            integrity.report(sid, "answer", [{"kind": "ai_like", "at": time.time(), "dur": 0,
                                              "detail": "; ".join(filter(None, [f"{score}%", qn, note]))[:120]}])
        integrity.note_answer(sid, {**entry, "ai_like": score, "note": note[:200]})
    except Exception:
        traceback.print_exc()


def _integrity_from_audio(sid, q, heard, duration, dlv=None, up=None):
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
        words = (q.get("spoken") or q.get("question") or "").split()
        qn = ("on \"" + " ".join(words[:6]) + ("…" if len(words) > 6 else "") + "\"") if words else ""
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


@bp.post("/<int:sid>/round")
def start_round(sid):
    """▶ Start interview: a new round begins (its scorecard will cover this round and compare with earlier ones)."""
    need_session(sid)
    r = rounds.start(sid)
    return jsonify({"rounds": len(r["items"])})


@bp.post("/<int:sid>/next")
def next_question(sid):
    """The interviewer decides what to ask next from the coverage tracker. JSON {asked: [question ids asked in
    this run]} -> {question, requirement, reason} or {done: true}. Falls back to the next prepared question
    if coverage can't be worked out (e.g. Gemini busy)."""
    need_session(sid)
    asked = set((body().get("asked") or []))
    qs = db.get_questions(sid)
    try:
        items = coverage.current(sid)["items"]
    except Exception as e:
        print(f"[mock] coverage unavailable ({e}); using the prepared order", flush=True)
        items = []
    kind, q, item = mock.pick_next(qs, items, asked)
    if not kind:
        return jsonify({"done": True})
    if kind == "new":
        q = db.get_question(db.add_questions(sid, "generated", [q])[0])
    tested = sum(i["status"] == "tested" for i in items)
    return jsonify({"question": q, "requirement": item and item["requirement"], "new": kind == "new",
                    "coverage": {"tested": tested, "total": len(items)}})


@bp.post("/<int:sid>/coding")
def coding(sid):
    """JSON {difficulty?, focus?} -> a new self-contained coding problem, stored as a question the avatar can ask."""
    need_session(sid)
    s = history.session(sid)
    b = body()
    done = [q.get("title") for q in db.get_questions(sid) if q.get("coding")] + history.past_coding_titles(sid)
    try:
        p = ai.generate_coding_problem(s, done, b.get("difficulty") or "medium", b.get("focus") or "")
    except Exception as e:
        return err(e)
    qid = db.add_questions(sid, "generated", [mock.coding_question(p)])[0]
    return jsonify(db.get_question(qid))


@bp.post("/<int:sid>/screen-code")
def screen_code(sid):
    """Image (a frame of the meeting tab, or a pasted screenshot) -> {code} the candidate is showing."""
    need_session(sid)
    f = request.files.get("image")
    if not f:
        return jsonify(error="no image"), 400
    try:
        return jsonify(code=ai.read_code(f.read(), f.mimetype or "image/png"))
    except Exception as e:
        return err(e)
