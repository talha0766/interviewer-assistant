"""Interview questions, follow-ups, and grading one answer."""
import json

from .client import call, context, gemini_first
from .prompts import EVIDENCE_RULE, MODEL_ANSWER_RULES, PRACTICE_ANSWER_NOTE, QUESTION_STYLE, TECH_PROBES
from .schemas import ANSWER_EVAL, ANSWER_EVAL_PRACTICE, FOLLOWUP, QUESTION


# ---------------------------------------------------------------- 1. questions
def _so_far(existing, open_requirements):
    """Questions already in this interview (asked ones with their grade) + job requirements not tested yet."""
    if not existing and not open_requirements:
        return ""
    lines = [f"- [{'asked, ' + (str(q['grade']) + '/5' if q.get('grade') is not None else 'not graded') if q['asked'] else 'not asked yet'}] "
             f"{q['question'][:220]}" for q in existing]
    return ("\nALREADY IN THIS INTERVIEW: don't repeat or reword any of these, and don't ask about the same project, "
            "task or topic again (each resume project gets one question; a \"[coding problem]\" here is the coding round's "
            "task: no spoken question on the same task). Where an answer was "
            "graded 2/5 or lower, a new question may test the same skill from a different angle. Prefer what hasn't "
            "been covered yet.\n" + "\n".join(lines[:60])
            + (f"\nJOB REQUIREMENTS NOT TESTED YET: {'; '.join(open_requirements)}" if open_requirements else "") + "\n")


def generate_questions(session, count=12, focus="", existing=(), open_requirements=()):
    """existing = [{question, asked, grade}] already in this interview (new questions mustn't repeat them);
    open_requirements = job requirements the coverage tracker says haven't been tested. Gemini first (better
    grounded questions), Groq if Gemini is busy: see client.gemini_first."""
    return gemini_first(lambda: _questions(session, count, focus, existing, open_requirements), "questions")


def _questions(session, count, focus, existing, open_requirements):
    prompt = (
        f"{context(session)}\n"
        + _so_far(list(existing), list(open_requirements))
        + f"\n"
        f"Write {count} interview questions tailored to THIS candidate for THIS role at THIS company.\n"
        "Mix: deep dives into specific resume projects/claims, technical questions on the JD's core skills, "
        "at least one system-design or problem-solving question if the role is technical, behavioral (STAR) "
        "questions tied to the JD's responsibilities, and company/mission fit. Prioritise JD requirements the "
        "resume shows weakly or not at all. Order them as a natural interview flow (warm-up -> deep -> wrap-up).\n"
        + (f"Extra focus requested by the interviewer: {focus}\n" if focus else "")
        + QUESTION_STYLE + "\n"
        + MODEL_ANSWER_RULES
    )
    schema = {"type": "object", "properties": {"questions": {"type": "array", "items": QUESTION}}, "required": ["questions"]}
    return call(prompt, schema)["questions"]


# ---------------------------------------------------------------- 2. follow-ups
FOLLOWUP_RULES = (
    "Every follow-up must come from THIS answer: pick up something specific the candidate said (name the component, "
    "number, tool, decision or claim, in their words) or something the grader found missing or wrong, and push on it. "
    "Don't ask anything they've already answered, and don't repeat or reword a question in ALREADY ASKED. "
    "If the answer was strong, go one level deeper or change the scenario; if it was weak or vague, ask for the "
    "specifics or give them a concrete case to reason through; if it was wrong, give a case that exposes the mistake "
    "so they can correct themselves. If they've been asked several follow-ups on this topic already, only continue "
    "if there is still something important to test."
)


def _grading_notes(ev):
    if not ev:
        return "(not graded yet)"
    parts = [f"score {ev.get('score')}/5: {ev.get('summary', '')}"]
    for label, key in (("missed", "missed_points"), ("wrong", "inaccuracies"), ("covered", "covered_points")):
        if ev.get(key):
            parts.append(f"{label}: " + "; ".join(ev[key]))
    return "\n".join(parts)


def thread_text(thread):
    """[(question, answer)] earlier in this line of questioning -> prompt text."""
    if not thread:
        return "(this is the first question on the topic)"
    return "\n\n".join(f"Q: {q}\nA: {a or '(no answer recorded)'}" for q, a in thread)


def generate_followups(session, question, answer, count=4, thread=None, evaluation=None, already=None):
    """Follow-ups built from the candidate's answer to `question`.
    thread = [(question, answer)] asked before it on the same topic; evaluation = its grade (if any);
    already = follow-ups already asked or suggested for it (not to repeat)."""
    prompt = (
        f"{context(session)}\n"
        f"EARLIER IN THIS LINE OF QUESTIONING:\n{thread_text(thread)}\n\n"
        f"CURRENT QUESTION: {question or '(not specified - infer it from the transcript)'}\n\n"
        f"THE CANDIDATE'S ANSWER (transcript):\n{answer or '(empty)'}\n\n"
        f"WHAT THE GRADER FOUND:\n{_grading_notes(evaluation)}\n\n"
        f"ALREADY ASKED OR SUGGESTED: {json.dumps(already or [])}\n\n"
        f"Suggest {count} sharp follow-up questions. " + FOLLOWUP_RULES + " Each must be askable verbatim. "
        "probe = the kind of follow-up.\n" + TECH_PROBES + " If the topic is technical, at least half must be "
        "what_if or break_and_fix, and include at least one of each.\n" + QUESTION_STYLE + "\n" + MODEL_ANSWER_RULES
    )
    schema = {"type": "object", "properties": {"questions": {"type": "array", "items": FOLLOWUP}}, "required": ["questions"]}
    return call(prompt, schema)["questions"]


# ---------------------------------------------------------------- 2b. grade one answer
def evaluate_answer(session, q, answer_transcript, located=True, practice=False, thread=None):
    """thread = [(question, answer)] asked before this one on the same topic (for follow-ups), so the
    suggested next question builds on the whole exchange."""
    return call(answer_prompt(session, q, answer_transcript, located, practice, thread),
                ANSWER_EVAL_PRACTICE if practice else ANSWER_EVAL)


def answer_prompt(session, q, answer_transcript, located=True, practice=False, thread=None, evidence_rule=EVIDENCE_RULE):
    """The grading instructions (also used by hear.hear_and_grade, which transcribes and grades in one call)."""
    where = (
        "The transcript below starts when the interviewer asked this question and ends at the next question."
        if located else
        "This is the FULL interview transcript. First find where this question (or a close paraphrase) was asked, "
        "then grade only the candidate's reply to it. If it was never asked or answered, use status not_answered."
    )
    prompt = (
        f"{context(session)}\n"
        f"QUESTION: {q.get('question')}\n"
        f"REFERENCE ANSWER: {q.get('model_answer') or '(none - use your own expert judgment)'}\n"
        f"KEY POINTS: {json.dumps(q.get('key_points') or [])}\n"
        f"GOOD SIGNALS: {json.dumps(q.get('good_answer_signals') or [])}\n"
        f"RED FLAGS: {json.dumps(q.get('red_flags') or [])}\n\n"
        + (f"EARLIER IN THIS LINE OF QUESTIONING (context only, grade the current answer):\n{thread_text(thread)}\n\n" if thread else "")
        + f"{where}\nTRANSCRIPT:\n{answer_transcript or '(empty)'}\n\n"
        "Grade the CANDIDATE's answer (ignore what the interviewer says except as context). score 0-5 "
        "(0 = no answer, 3 = acceptable, 5 = excellent and beyond the reference). covered_points / missed_points "
        "compare against the key points. inaccuracies = factually or technically wrong statements, with the "
        "correction. depth_signals = concrete evidence of real hands-on experience (or its absence). "
        "Speech-to-text may garble technical terms; don't penalise obvious transcription errors. "
        "suggested_followup: one question to ask next, built from what they actually said in this answer; for a technical "
        "answer a what-if (change one thing in what they said and ask what happens) or a break-and-fix (a failure in their "
        "design/code: how would you find and fix it?). Target the most important thing that is missing, wrong or "
        "untested; don't repeat anything from earlier in the line of questioning; empty string if the topic is done. "
        "followup_model_answer / followup_key_points = what a strong answer to that follow-up says, for the interviewer "
        "(specific to this candidate's situation, 3-6 sentences / 3-5 points; empty if there is no follow-up)."
        + evidence_rule + (PRACTICE_ANSWER_NOTE if practice else "")
    )
    return prompt


TURN_RULES = """Decide what kind of reply this is:
- answer: it contains actual content about the question, even if short, partial or weak ("I used Kafka for two years",
  "I'd use a hash map", "I built the scheduler; the hard part was concurrency"). A bare "yes" or "sure" to a question
  phrased "Can you describe...?" is NOT an answer: it means they're about to answer or are asking what you want.
- clarify: they ask about the question itself or what you want ("what would you like to know?", "do you mean at work
  or in a side project?", "can the input be empty?", "how detailed should I be?", "what do you mean by scale?").
- repeat: they ask you to say the question again, or didn't hear it ("sorry, can you repeat that?", "pardon?").
- think: they ask for or announce a moment to think, with no answer yet ("let me think", "good question, give me a second").
- check: they ask whether their answer was enough or whether to go on ("does that answer your question?", "should I
  go deeper?"), OR they give only a vague outline with no real specifics ("I did this, then I did that").
- unfinished: they stopped in the middle of a sentence or a thought, so they're very likely still going (it ends on
  "and", "so", "because", "and return a full", "the first step is"; or they're plainly part-way through a list or an
  explanation). Prefer this over check or answer whenever the last sentence is cut off. A reply that ends a sentence
  and makes its point is an answer, even a short or hypothetical one ("I didn't have latency issues, but if I did I'd
  use dense embeddings").
- If they say they already answered it, and ALREADY SAID shows an answer: kind = answer (grade what they said).
- meta: about the interview itself or practicalities, not the question ("can you hear me?", "my audio dropped", "how
  many questions are left?", "didn't you ask this already?", "can I use Java?", "sorry, someone was at the door").
- dont_know: they say they don't know or can't answer, with nothing else. ("I don't understand the question" is
  clarify, with a simpler way of asking it, unless you already clarified this question.)
- A short reply that corrects the question's premise ("neither project used OOP", "we didn't use a vector store")
  isn't a full answer: kind = unfinished, and reply asks what they did instead ("Then how did you structure it?").
- skip: they ask to skip it or come back to it later.
- unclear: too little or too garbled to tell (only fillers, a cut-off word, background speech).

reply = what you, the interviewer, say back out loud (empty for answer). 1-2 short spoken sentences, warm and
professional, no markdown, no lists, no code. Then the candidate answers, so end in a way that hands the turn back.
- clarify: answer their question briefly and helpfully, as a real interviewer would: say what you're looking for, or
  rephrase the question more concretely, or give a reasonable assumption for a coding detail ("Yes, assume it can be
  empty"). Never give away the answer, the model answer or the key points. You're the interviewer: YOU decide what you
  want to hear. Never hand the choice back ("which part would you like me to focus on?"), and never repeat a reply
  you already gave on this question (see ALREADY SAID): be more concrete instead (name one part to start with).
  First answer exactly what they asked: "what was this for?" or "which project?" gets the project, product or
  company named in the question or the resume ("The legal-document assistant at Bluescarf AI."), then what you want.
- repeat: say the question again, in the same or slightly simpler words.
- think: "Sure, take your time." or similar.
- check: briefly acknowledge and ask for more ("Thanks. Could you go a bit deeper into ...?"), naming one specific
  thing they left out; don't grade it.
- unfinished: a very short prompt to carry on, nothing else ("Please go on." / "Please continue."; never "Mm-hm").
- meta: answer what they actually said, honestly (use the INTERVIEW PLAN line, if there is one, for how many
  questions there are and which one this is: "is this the coding problem?" -> say whether it is, and that the coding
  problem comes after, if it does); only say you can hear them if they asked about sound or connection.
  Then hand the turn back to the question (repeat it if they may have missed it).
- dont_know: be kind, and offer an easier way in ("No problem. How would you go about finding out?" or a smaller
  version of the question). Don't reveal the answer.
- skip: agree and say you'll move on ("Sure, let's move on.").
- unclear: "Sorry, I didn't quite catch that. Could you say that again?"
"""