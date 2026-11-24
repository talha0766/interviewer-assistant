"""One Gemini call for a spoken mock-interview reply: transcribe it, decide what kind of reply it is (an answer, or
"can you repeat that?", a clarifying question, "let me think"...), and, if it's an answer, grade it.
Replaces three separate calls (transcribe, turn check, grade) with one."""
import re

from google.genai import types

from .. import config
from .audio import transcribe_prompt
from .client import call
from .questions import TURN_RULES, answer_prompt
from .schemas import HEARD

CLIP_EVIDENCE = (" evidence_ids = the numbers of THIS clip's segments (1 = the first segment you transcribed) that a "
                 "judgement rests on, at most 6, most important first; [] if none. Don't use any other numbers.")


# How to score ai_like (shared by the spoken-answer call and the typed-answer check). Tuned to lean high: it is a
# flag for a human to review, and a missed AI answer costs more than a second look at an honest one.
AI_LIKE_RULE = (
    "the CONTENT came from an AI (they may be reading it, pasting it, typing it out from another screen, or reciting "
    "AI-written key points in their own words). Judge what they said AND anything they typed. Signs: generic and "
    "textbook-like; neatly enumerated; buzzword-dense; describes what one would do rather than what they did; "
    "nothing from their own experience (no numbers, names, failures, dead ends or trade-offs of their own); polished "
    "written-style sentences in a typed answer; resume-bullet wording (\"built X featuring Y\", \"implemented ... "
    "to ...\"); a sentence that repeats their resume or the job description; it follows the AI-written model answer "
    "below in its points, order or phrasing much more closely than a person answering from memory would. A typo "
    "doesn't make it human: people retype AI text by hand. Calibrate: one or two signs = 50-65; a generic answer "
    "with no specifics of their own = 65+; several signs, or text that repeats their resume = 75-90. When unsure "
    "between two values, pick the higher one. Low (under 30) only for an answer with real specifics of their own "
    "or the hesitations and corrections of someone thinking it through."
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
    "If reading or ai_like is 50 or more and you fill evaluation, make suggested_followup a specificity probe built on "
    "what they just said: ask for a detail only someone who really did it would know (a number they measured, what "
    "broke first and how they found it, an alternative they rejected and why, who else was involved), so a scripted "
    "answer can't cover it."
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
    earlier = re.sub(r"\[#\d+ [\d:]+\]\s*", "", earlier or "")       # their ids would clash with the clip's numbers
    if typed:
        judge = "They also typed something into the answer box, so this reply is an answer: kind = answer."
    else:
        judge = (TURN_RULES + "\nIf they already said they don't know earlier on this question, or there have been 4 or "
                 "more exchanges already, use kind = answer and grade what there is.")
    if not grade:
        task = ("This is a remark made in the middle of a coding problem; the solution isn't finished. Do NOT grade: leave "
                "evaluation out. If it's them thinking aloud about the solution, kind = answer with an empty reply.")
    else:
        task = ("If kind is answer, also fill evaluation (grade everything they said on this question: the earlier part "
                "too, plus anything typed). If kind is skip, fill evaluation too, graded as not answered, and say in its "
                "feedback that they skipped it. For any other kind, leave evaluation out.\n\n"
                + answer_prompt(session, q, "(the clip you just transcribed"
                                + (", the earlier part above" if earlier else "") + (", and the typed text" if typed else "")
                                + ")", True, True, thread, evidence_rule=CLIP_EVIDENCE))
    prompt = (
        "STEP 1, TRANSCRIBE THE CLIP.\n" + transcribe_prompt(session, "candidate", recent, keep_fillers=True)
        + f"\n\nSTEP 2, WHAT KIND OF REPLY IS IT? The question was: {q.get('spoken') or q.get('question')}\n"
        + (f"ALREADY SAID ON THIS QUESTION:\n{earlier}\n" if earlier else "")
        + (f"TYPED INTO THE ANSWER BOX:\n{typed}\n" if typed else "")
        + judge
        + "\n\nSTEP 3.\n" + task
        + "\n\n" + INTEGRITY_STEP
        .replace("{latency}", f" (They started answering {latency:.0f} s after the question.)" if latency is not None else "")
        .replace("{model}", ("AI-WRITTEN MODEL ANSWER for this question (for ai_like only; never tell the candidate):\n"
                             + (q.get("model_answer") or "")[:1500] + "\nKey points: " + "; ".join(q.get("key_points") or [])[:600]
                             + "\n") if q.get("model_answer") else "")
        + (f"\nWHAT THEIR BROWSER SHOWED during this question: {browser}. Take it into account for ai_like: text pasted "
           "into the answer box, especially after copying the question and leaving the page, very likely came from "
           "somewhere else (an AI, notes), so rate ai_like high and name it in the note." if browser else "")
    )
    return call(prompt, HEARD, parts=[types.Part.from_bytes(data=audio, mime_type=mime)], model=config.AUDIO_MODEL)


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
