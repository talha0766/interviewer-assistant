"""A spoken mock-interview reply: transcribe it, decide what kind of reply it is (an answer, or "can you repeat that?",
a clarifying question, "let me think"...), and, if it's an answer, grade it.

  hear_and_grade    one Gemini call does it all, listening for integrity signs too (another voice, typing, read out).
  hear_fast         with Groq set up: Whisper transcribes, one Groq call decides and grades (a few seconds, so the
                    interviewer answers sooner). The listening check then runs in the background: listen_integrity."""
import re

from google.genai import types

from .. import config
from .audio import transcribe_prompt
from . import groq
from .audio import whisper
from .client import SYSTEM, call, ctx_chars
from .questions import TURN_RULES, answer_prompt, thread_text
from .schemas import ANSWER_EVAL_PRACTICE, EMOTES, HEARD, HEARD_INTEGRITY, TURN_KINDS

CLIP_EVIDENCE = (" evidence_ids = the numbers of THIS clip's segments (1 = the clip's first segment) that a "
                 "judgement rests on, at most 6, most important first; [] if none. Don't use any other numbers.")


# How to score ai_like (shared by the spoken-answer call and the typed-answer check). Tuned to lean high: it is a
# flag for a human to review, and a missed AI answer costs more than a second look at an honest one.
AI_LIKE_RULE = (
    "the CONTENT came from an AI (read out, pasted, typed from another screen, or AI-written points recited). Judge "
    "what they said AND anything they typed. Real signs: unusually complete and polished for speech (every point "
    "covered, in order, neatly enumerated, textbook definitions, written-style sentences with no hesitations); "
    "buzzword lists with no link to their own work; it follows the AI-written model answer below in its points, "
    "order or phrasing much more closely than someone answering from memory would; polished prose or code pasted "
    "into the answer box; \"let me think\" followed at once by a fluent, complete list with no actual thinking; "
    "definitions worded like documentation (\"X is a Y that...\"); echoing the question back as a heading before "
    "answering (\"What is X? X is...\"), as AI answers do; several precise technical steps or terms in a row (library "
    "names, preprocessing steps) recited in one breath. Speech recognition garbles terms (\"curing\" for querying, "
    "\"dotonized\" for tokenized): judge what they meant. NOT signs: a vague, generic, short or shallow answer (that's a weak answer: grade it down, "
    "but it isn't AI-written); casual phrasing, fillers, self-corrections, wrong or misheard terms, mistakes; \"we "
    "did X\" without detail. Calibrate: under 30 for normal spoken answers, weak or vague ones included; 40-60 for "
    "one or two real signs; 70+ only for several clear signs; 85+ when it closely matches the model answer or reads "
    "like written text. When unsure between two values, pick the lower one: wrongly accusing someone is worse than "
    "missing one."
)

INTEGRITY_STEP = (
    "STEP 4, INTEGRITY SIGNALS. Score each 0-100 = how likely it is in this clip (0 = no sign at all, 50 = some signs, "
    "80+ = clear). These are flags for a human to review, so give your honest estimate; don't round everything to 0. "
    "note = a few words on the highest score.\n"
    "- other_voice: another person's voice in the clip, speaking or whispering (for example someone feeding them "
    "answers). Not the interviewer: an AI interviewer's voice faintly coming back through their speakers doesn't "
    "count. Not a TV, music or street noise.\n"
    "- typing: keyboard typing sounds while they are speaking or just before they speak.\n"
    "- reading: it sounds read out or recited rather than thought up: an even, steady pace, few or no fillers, no "
    "pauses to think, no self-corrections, written-style sentences, often after a long silence.{latency}\n"
    "- ai_like: " + AI_LIKE_RULE + "\n"
    "{model}"
    "Only judge this reply: this clip and anything typed with it.\n"
    "Keep suggested_followup a normal follow-up even if reading or ai_like is high: the evaluation's check_question "
    "is what tests whether the answer is really theirs."
)


def hear_and_grade(session, q, audio, mime, recent="", earlier="", typed="", thread=None, grade=True, latency=None,
                   browser=""):
    """-> {segments, kind, reply, evaluation?, integrity}.
    latency = seconds of silence before they started answering (helps tell a read-out answer).
    earlier = what was already said on this question (clarifications, thinking aloud), as text;
    typed = code or text typed into the answer box with this reply (then it's always an answer);
    grade = False for a mid-problem remark during coding: transcribe and judge, but don't grade.
    browser = what the candidate's browser showed during this question (copied the question, left the page,
    pasted into the answer box), as a sentence; it informs ai_like."""
    prompt = (
        "STEP 1, TRANSCRIBE THE CLIP.\n" + transcribe_prompt(session, "candidate", recent, keep_fillers=True)
        + _steps(session, q, earlier, typed, thread, grade, "(the clip you just transcribed")
        + "\n\n" + INTEGRITY_STEP
        .replace("{latency}", f" (They started answering {latency:.0f} s after the question.)" if latency is not None else "")
        .replace("{model}", _model_answer(q))
        + _browser(browser)
    )
    return call(prompt, HEARD, parts=[types.Part.from_bytes(data=audio, mime_type=mime)], model=config.AUDIO_MODEL)


def _model_answer(q):
    return ("AI-WRITTEN MODEL ANSWER for this question (for ai_like only; never tell the candidate):\n"
            + (q.get("model_answer") or "")[:1500] + "\nKey points: " + "; ".join(q.get("key_points") or [])[:600]
            + "\n") if q.get("model_answer") else ""


def _browser(browser):
    return (f"\nWHAT THEIR BROWSER AND CAMERA SHOWED during this question: {browser}. Take it into account for ai_like "
            "(and reading): text pasted into the answer box, especially after copying the question and leaving the "
            "page, very likely came from somewhere else (an AI, notes): with any of the real signs, rate ai_like 60 or "
            "more and name it in the note. Looking again and again at one spot is WEAK on its own: many people look to "
            "the same side whenever they think. It only counts together with an answer that is itself fluent, complete "
            "and polished (few fillers, no false starts, textbook wording); with a hesitant, filler-heavy, short or "
            "vague answer it means nothing, so don't raise ai_like or reading for it." if browser else "")


def _steps(session, q, earlier, typed, thread, grade, clip, quick=False):
    """STEP 2 (what kind of reply) and STEP 3 (the grade), shared by both ways of hearing an answer."""
    earlier = re.sub(r"\[#\d+ [\d:]+\]\s*", "", earlier or "")       # their ids would clash with the clip's numbers
    if typed:
        judge = "They also typed something into the answer box, so this reply is an answer: kind = answer."
    else:
        judge = (TURN_RULES + "\nIf they already said they don't know earlier on this question, or there have been 4 or "
                 "more exchanges already, use kind = answer and grade what there is." + ASIDE_RULE)
    if grade and quick:
        task = QUICK_TASK + (f"\nKEY POINTS of a strong answer: {'; '.join(q.get('key_points') or [])[:600]}"
                             if q.get("key_points") else "") \
               + (f"\nEARLIER IN THIS LINE OF QUESTIONING:\n{thread_text(thread)[:1500]}" if thread else "")
    elif not grade:
        task = ("This is a remark made in the middle of a coding problem; the solution isn't finished. Do NOT grade: leave "
                "evaluation out. If it's them thinking aloud about the solution, kind = answer with an empty reply.")
    else:
        task = ("If kind is answer, also fill evaluation (grade everything they said on this question: the earlier part "
                "too, plus anything typed). If kind is skip, fill evaluation too, graded as not answered, and say in its "
                "feedback that they skipped it. For any other kind, leave evaluation out.\n\n"
                + answer_prompt(session, q, clip
                                + (", the earlier part above" if earlier else "") + (", and the typed text" if typed else "")
                                + ")", True, True, thread, evidence_rule=CLIP_EVIDENCE))
    return (f"\n\nSTEP 2, WHAT KIND OF REPLY IS IT? The question was: {q.get('spoken') or q.get('question')}\n"
            + (f"ALREADY SAID ON THIS QUESTION:\n{earlier}\n" if earlier else "")
            + (f"TYPED INTO THE ANSWER BOX:\n{typed}\n" if typed else "")
            + judge + EMOTE_RULE
            + "\n\nSTEP 3.\n" + task)


# ---------------------------------------------------------------- the fast way: Whisper + Groq, listening afterwards
TEXT_READING_CAP = 35      # (below the flag and check-question thresholds)
TEXT_INTEGRITY = {"type": "object", "properties": {k: HEARD_INTEGRITY["properties"][k] for k in ("reading", "ai_like", "note")},
                  "required": ["reading", "ai_like", "note"]}
HEARD_TEXT = {"type": "object",
              "properties": {"kind": {"type": "string", "enum": TURN_KINDS}, "reply": {"type": "string"}, "aside": {"type": "string"},
                             "emote": {"type": "string", "enum": EMOTES},
                             "evaluation": ANSWER_EVAL_PRACTICE, "integrity": TEXT_INTEGRITY},
              "required": ["kind", "reply", "integrity"]}

# A question to the interviewer inside an answer ("...can you explain what you mean by that? Okay, so I built...")
# got no reply: she only answers after they stop. aside = her one-line reply to it, said before what comes next.
ASIDE_RULE = (
    "\naside: only when kind is answer and somewhere in it they asked YOU, the interviewer, something that is still "
    "unanswered at the end (\"can you explain what you mean by X?\", \"is it okay if I use a library?\", \"should I "
    "include the tests?\"): aside = a short spoken reply to it, one sentence. Not for questions they ask themselves "
    "(\"what's it called?\", \"how did we do that?\"), rhetorical ones, or ones they then answer themselves, nor for "
    "repeating your question back while thinking. Otherwise aside = \"\"."
)


# The faster reply (live interviews): the turn, and for an answer only what's needed to go on (did they answer it,
# and a follow-up). The full grade is written after the reply, in the background (services/later.py).
QUICK = {"type": "object", "properties": {
    "status": {"type": "string", "enum": ["answered", "partially_answered", "not_answered"]},
    "followup": {"type": "string"}}, "required": ["status", "followup"]}
HEARD_QUICK = {"type": "object",
               "properties": {"kind": {"type": "string", "enum": TURN_KINDS}, "reply": {"type": "string"}, "aside": {"type": "string"},
                              "emote": {"type": "string", "enum": EMOTES}, "quick": QUICK, "integrity": TEXT_INTEGRITY},
               "required": ["kind", "reply", "integrity"]}
QUICK_TASK = (
    "Don't grade the answer: a full grade is written separately. If kind is answer or skip, fill quick: status = "
    "answered, partially_answered, or not_answered (nothing about the question; skip is always not_answered). "
    "followup = one question to ask next, built from what they actually said in this answer; for a technical answer "
    "a what-if (change one thing in what they said and ask what happens) or a break-and-fix (a failure in their "
    "design or code: how would you find and fix it?). Target the most important thing that is missing, wrong or "
    "untested; don't repeat anything from earlier in the line of questioning; one spoken sentence; empty string if "
    "the topic is done or they didn't answer. For any other kind, leave quick out."
)

# The interviewer's body language: the 3D avatar acts it out as it replies (or, for an answer, as it takes it in).
EMOTE_RULE = (
    "\n\nALSO, emote = the interviewer's visible reaction, as a warm, professional human interviewer on a video call "
    "would react to this reply. One of: none; nod (heard you, understood, go on: the most common); smile (a friendly or "
    "light moment, a greeting, thanks, they relaxed or joked); thinking (a hard or unusual point you are weighing); "
    "thumbup or ok (a clearly strong, correct answer; only those); index (you are about to make or ask a precise point); "
    "shrug (\"no problem\", \"it happens\", when they don't know or ask to skip, to put them at ease); handup (hello or "
    "goodbye). Keep it natural: none or nod for most replies, the bigger ones now and then, never mocking, impatient "
    "or negative."
)

TEXT_INTEGRITY_STEP = (
    "STEP 4, INTEGRITY SIGNALS from the transcript (another check listens to the audio later). Score each 0-100 = how "
    "likely (0 = no sign, 50 = some signs, 80+ = clear); flags for a human to review, so give your honest estimate. "
    "note = a few words on the higher score.\n"
    "- reading: it reads like something read out or recited rather than thought up: written-style sentences, no "
    "self-corrections or restarts, no thinking aloud, a neat structure, often after a long silence.{latency} Speech "
    "recognition drops some fillers, so few fillers alone is weak evidence.\n"
    "- ai_like: " + AI_LIKE_RULE + "\n{model}Only judge this reply: this clip and anything typed with it.\n"
    "Keep suggested_followup a normal follow-up even if reading or ai_like is high: the evaluation's check_question "
    "is what tests whether the answer is really theirs."
)


def hear_fast(session, q, audio, mime, recent="", earlier="", typed="", thread=None, grade=True, latency=None,
              browser="", quick=False):
    """Same arguments and result as hear_and_grade, plus later=True: integrity has reading and ai_like from the text;
    other_voice and typing are 0 until listen_integrity has heard the clip. None if Whisper heard nothing (the caller
    then asks Gemini, which hears quiet speech better). Raises on a Groq failure (the caller falls back to Gemini)."""
    segs = whisper(session, audio, mime, "Candidate", recent, keep_fillers=True)
    if not segs:
        return None
    with ctx_chars(config.GROQ_HEAR_CTX_CHARS):           # (long rules: less of the resume and JD, to fit Groq's limit)
        prompt = _fast_prompt(session, q, segs, earlier, typed, thread, grade, latency, browser, quick and grade)
    out = groq.chat_json(SYSTEM, prompt, HEARD_QUICK if quick and grade else HEARD_TEXT, label="hear")
    out["segments"] = segs
    return _finish_fast(out)


def _fast_prompt(session, q, segs, earlier, typed, thread, grade, latency, browser, quick=False):
    clip = "\n".join(f"{i}. ({s['start_sec']:.1f}-{s.get('end_sec', s['start_sec']):.1f} s) {s['text']}"
                     for i, s in enumerate(segs, 1))
    gaps = [round(b["start_sec"] - a.get("end_sec", a["start_sec"]), 1) for a, b in zip(segs, segs[1:])]
    return (
        "STEP 1, THE CANDIDATE'S SPOKEN REPLY, transcribed by speech recognition (numbered segments with seconds from "
        "the start of the clip; fillers in braces):\n" + clip
        + (f"\nPauses between segments: {', '.join(f'{g:g} s' for g in gaps)}." if gaps else "")
        + "\nSpeech recognition mishears names and technical terms (\"flash\" for Flask, \"LMM\" for LLM, \"Pynecone\" "
          "for Pinecone): read each as what the candidate most likely said, given the question, the resume and the job. "
          "Never quote, ask about or mark them down for a likely mis-hearing: not in the reply, the follow-up or the "
          "check question; those must be about the substance of what they said."
        + _steps(session, q, earlier, typed, thread, grade, "(the transcribed reply above", quick)
        + "\n\n" + TEXT_INTEGRITY_STEP
        .replace("{latency}", f" (They started answering {latency:.0f} s after the question.)" if latency is not None else "")
        .replace("{model}", _model_answer(q))
        + _browser(browser)
    )


def _finish_fast(out):
    integ = out.get("integrity", {})
    guess = integ.get("reading", 0) or 0                 # from text alone: a weak guess (it can't hear the pace or the
    integ["reading"] = min(guess, TEXT_READING_CAP)      # pauses), so it can't flag or ask a check question on its own;
    if guess > TEXT_READING_CAP:                         # Gemini's listen (listen_integrity) decides
        integ["note"] = "; ".join(filter(None, [integ.get("note"), f"text suggests read out ({guess}%), to be confirmed by listening"]))
    out["integrity"] = {"other_voice": 0, "typing": 0, **integ}
    out["later"] = True
    return out


LISTENED = {"type": "object", "properties": {k: HEARD_INTEGRITY["properties"][k] for k in ("other_voice", "typing", "reading", "note")},
            "required": ["other_voice", "typing", "reading", "note"]}


def listen_integrity(session, audio, mime, said, latency=None):
    """After hear_fast: Gemini listens to the clip for what a transcript can't show -> {other_voice, typing, reading,
    note}. Runs in the background; the interview has moved on."""
    prompt = (
        "This is an interview candidate's spoken answer (the interviewer is an AI voice). A transcript of it:\n"
        f"{said[:4000]}\n\nListen to the audio and score each 0-100 = how likely it is in this clip (0 = no sign at "
        "all, 50 = some signs, 80+ = clear). These are flags for a human to review, so give your honest estimate; don't "
        "round everything to 0. note = a few words on the highest score.\n"
        "- other_voice: another person's voice in the clip, speaking or whispering (for example someone feeding them "
        "answers). Not the interviewer: an AI interviewer's voice faintly coming back through their speakers doesn't "
        "count. Not a TV, music or street noise.\n"
        "- typing: keyboard typing sounds while they are speaking or just before they speak.\n"
        "- reading: it sounds read out or recited rather than thought up: an even, steady pace, few or no fillers, no "
        "pauses to think, no self-corrections, written-style sentences, often after a long silence."
        + (f" (They started answering {latency:.0f} s after the question.)" if latency is not None else "")
    )
    return call(prompt, LISTENED, parts=[types.Part.from_bytes(data=audio, mime_type=mime)], model=config.AUDIO_MODEL)


def map_evidence(obj, ids):
    """Clip segment numbers (1-based) in every evidence_ids list -> the stored transcript ids."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "evidence_ids" and isinstance(v, list):
                obj[k] = [ids[n - 1] for n in v if isinstance(n, int) and 1 <= n <= len(ids)]
            else:
                map_evidence(v, ids)
    elif isinstance(obj, list):
        for v in obj:
            map_evidence(v, ids)
    return obj


TYPED_CHECK = {"type": "object", "properties": {"ai_like": {"type": "integer"}, "note": {"type": "string"}},
               "required": ["ai_like", "note"]}


def typed_integrity(session, q, typed, browser=""):
    """A typed-only answer (no audio, so no hear_and_grade): how likely its content came from an AI, 0-100.
    -> {ai_like, note}. One small call."""
    prompt = (
        f"An interview candidate typed this answer into the answer box.\nQUESTION: {q.get('spoken') or q.get('question')}\n"
        f"TYPED ANSWER:\n{typed[:6000]}\n\n"
        f"THEIR RESUME (for spotting text repeated from it):\n{(session.get('resume_text') or '')[:4000]}\n\n"
        f"JOB DESCRIPTION:\n{(session.get('job_description') or '')[:2000]}\n\n"
        + ("AI-WRITTEN MODEL ANSWER for this question:\n" + (q.get("model_answer") or "")[:1500] + "\nKey points: "
           + "; ".join(q.get("key_points") or [])[:600] + "\n\n" if q.get("model_answer") else "")
        + (f"WHAT THEIR BROWSER SHOWED during this question: {browser}. Text pasted into the answer box, especially "
           "after copying the question and leaving the page, very likely came from somewhere else.\n\n" if browser else "")
        + "Score ai_like 0-100: " + AI_LIKE_RULE + "\nnote = a few words on why."
    )
    return call(prompt, TYPED_CHECK)


# ---------------------------------------------------------------- a short typed remark (not an answer)
TYPED_TURN = {"type": "object", "properties": {"kind": {"type": "string", "enum": TURN_KINDS}, "reply": {"type": "string"},
                                               "emote": {"type": "string", "enum": EMOTES}},
              "required": ["kind", "reply"]}


def typed_turn(q, text, recent=""):
    """A short line typed into the answer box with no speech ("Did you ask this question earlier?"): what kind of
    reply it is and what the interviewer says back, like a spoken one (TURN_RULES). -> {kind, reply, emote?}."""
    prompt = (
        f"{recent}\nTHE QUESTION ON THE TABLE: {q.get('spoken') or q.get('question')}\n"
        f"THE CANDIDATE TYPED THIS INTO THE ANSWER BOX (and said nothing): {text!r}\n\n" + TURN_RULES + EMOTE_RULE
        + "\nIt was typed, so there's nothing garbled about it: unclear only if it's meaningless."
    )
    return call(prompt, TYPED_TURN)
