"""Mock interview API, the answer: POST /api/mock/<sid>/answer (registered on the mock blueprint in routes/mock.py,
so its endpoint stays "mock.answer"). Hear it, decide what kind of reply it is, grade it, run the integrity checks on
it (services/answer_checks.py), keep it for later if Gemini is busy (services/deferred.py)."""
import contextlib
import os
import random
import threading
import time
import traceback

from flask import current_app, jsonify, request

from .. import ai, config, db
from ..services import access, ailike, answer_audio, answer_checks, console, coverage, deferred, delivery, grading, integrity, mock, notes, \
    turns as turn_step, voice_ahead
from .common import err, need_session, own_question

_graded: dict[int, int] = {}     # graded mock answers per interview since the server started (notes every 3rd)


def _hear_fast(sid, s, q, raw, ext, args):
    """Groq's hearing of the reply (ai.hear_fast), or None to use Gemini's: Groq not set up, it heard nothing, or it
    failed (one terminal line)."""
    if not ai.groq_now():
        return None
    try:
        t = time.time()
        heard = ai.hear_fast(s, q, raw, "audio/" + (ext.lstrip(".") or "webm"), **args)
        if heard:
            print(f"[mock {sid}] heard by Groq in {time.time() - t:.1f} s ({heard.get('kind')})", flush=True)
        return heard
    except ai.GroqSkip:
        return None
    except Exception as e:
        print(f"[mock {sid}] Groq couldn't hear the answer ({str(e)[:160]}); asking Gemini", flush=True)
        return None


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
        sig = answer_checks.browser_signals(request.form.get("browser"))
        bnote = answer_checks.browser_note(sig, typed)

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
            args = dict(recent=db.transcript_text(sid, last_n=12), earlier=earlier, typed=typed_answer,
                        thread=grading.thread(sid, q), grade=not partial,
                        latency=float(lat) if lat.replace(".", "", 1).isdigit() else None, **({"browser": bnote} if bnote else {}))
            heard = _hear_fast(sid, s, q, raw, ext, args)   # Whisper + Groq, when set up: the reply comes sooner
            if heard is None:
                with ai.hurry() if not replay else contextlib.nullcontext():   # live: a busy Gemini -> kept for later, soon
                    heard = ai.hear_and_grade(s, q, audio, "audio/flac", **args)
            hearing = False
            if (heard or {}).get("kind") not in ("answer", "skip"):   # answers: below, with the delivery numbers
                answer_checks.from_audio(sid, q, heard, request.form.get("duration"))
            segs = heard.get("segments") or []
            verbatim = " ".join(x.get("text", "") for x in segs)        # with {fillers}, for delivery feedback
            rows = mock.join_rows([{"speaker": "Candidate", "text": delivery.strip_fillers(x["text"]),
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
            voice_ahead.make(sid, request.form.get("voice"), reply)        # its voice, while the page gets this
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
            ev["suggested_followup"] = mock.clean_followup(ev["suggested_followup"])
            if request.form.get("follow_ok") == "1" and ev.get("status") != "not_answered":
                fu_lead = random.choice(mock.FOLLOW_LEADS)   # the follow-up's voice starts now, while the rest is done
                voice_ahead.make(sid, request.form.get("voice"), fu_lead + ev["suggested_followup"])
        if skipped:
            voice_ahead.make(sid, request.form.get("voice"), reply)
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
        bflag = answer_checks.from_browser(sid, q, sig, typed)
        up = ailike.boost(s, q, spoken, typed, bflag, sig) if not skipped else None   # signs that raise AI-like
        pct = answer_checks.from_audio(sid, q, heard, request.form.get("duration"), dlv, up) if heard else None
        entry = {                                        # for the report: how AI-like each answer seemed, and why
            "qid": qid, "question": " ".join((q.get("spoken") or q.get("question") or "").split()[:14]),
            "typed": bool(typed and not spoken), "browser": answer_checks.browser_note(sig, typed), "flag": bflag or "",
            **({"is_check": True} if q.get("check") else {}),
            **({k: pct[k] for k in answer_checks.AUDIO_FLAGS} if pct else {}),
            "note": "; ".join(filter(None, [((heard or {}).get("integrity") or {}).get("note"),
                                            pct and up and ", ".join(up[2])]))[:200]}
        integrity.note_answer(sid, entry)
        check = None                                     # pasted in or read out: a question about what they submitted
        cq = (ev or {}).get("check_question") or {}
        why = ("" if skipped or replay or (ev or {}).get("status") == "not_answered"   # (graded later: the interview
               else answer_checks.needs_check(sid, q, sig, typed, pct))                # has moved on, too late to ask)
        if why and (cq.get("question") or "").strip():
            check = {"question": mock.clean_followup(cq["question"]), "lead": random.choice(answer_checks.CHECK_LEADS)}
            ev["check"] = {**check, "quote": cq.get("quote", ""), "look_for": cq.get("look_for", ""), "why": why}
            voice_ahead.make(sid, request.form.get("voice"), check["lead"] + check["question"])
            print(f"[integrity {sid}] {why}: a check question comes next", flush=True)
        if q.get("check"):                               # skipping it counts as not explaining it
            answer_checks.record_check(sid, q, ev)
        if (heard or {}).get("later") and audio:         # heard by Groq: Gemini listens for another voice etc. now
            threading.Thread(target=answer_checks.listen_later, daemon=True,
                             args=(sid, s, q, audio, spoken, timing.get("latency"), request.form.get("duration"), pct, entry)).start()
        if not heard and typed and not skipped:          # typed only: no audio call scored it, so check the text
            threading.Thread(target=answer_checks.typed_ai_check, args=(sid, s, q, typed, bnote, up, entry), daemon=True).start()
        attempts = (q.get("attempts") or []) + [{"at": time.time(), "answer": spoken, "typed": typed, "evaluation": ev,
                                                 "delivery": dlv, **timing}]
        if raw:                                          # its recording, to play back in the workspace
            attempts[-1]["audio"] = answer_audio.save(sid, qid, len(attempts), raw, ext) or None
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
                        **({"check": check} if check else {}),
                        "timing": {**timing, "exact": True} if "latency" in timing else None,
                        **({"turn": {"kind": "skip", "reply": reply, "clear_typed": bool(typed)}} if skipped else {})})
    except Exception as e:
        # Gemini busy on a candidate's answer (nothing saved yet): keep it, grade it later, and let them go on
        if (isinstance(e, ai.GeminiBusy) and hearing and not replay and not partial and access.candidate(sid)):
            deferred.keep(current_app._get_current_object(), sid, request.form.to_dict(), raw, f"answer{ext}")
            return jsonify({"answer": "", "typed": typed, "evaluation": {"status": "pending"}, "deferred": True})
        return err(e)
