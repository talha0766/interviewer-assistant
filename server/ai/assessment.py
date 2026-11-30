"""Running notes, skills, the scorecard, JD requirements + coverage, and the structured summary."""
import json

from .client import call, context
from .prompts import EVIDENCE_RULE, PRACTICE_SCORECARD_NOTE
from .schemas import COVERAGE, NOTES, REQUIREMENTS, SCORECARD, SCORECARD_SKILLS, SKILLS, SUMMARY


# ---------------------------------------------------------------- 5. notes
def update_notes(session, previous_notes, new_transcript, grades=""):
    prompt = (
        f"{context(session)}\n"
        + (f"GRADES OF THE ANSWERS SO FAR (each graded on its own):\n{grades}\n\n" if grades else "")
        + 
        f"EXISTING NOTES (JSON):\n{json.dumps(previous_notes or {}, ensure_ascii=False)}\n\n"
        f"NEW TRANSCRIPT SINCE LAST UPDATE:\n{new_transcript}\n\n"
        "Update the interviewer's running notes. Keep everything still relevant from the existing notes, merge "
        "the new material in, and keep it concise (bullet-length strings). 'answers' = one entry per topic the "
        "candidate answered. 'claims_to_verify' = specific claims worth checking with references or follow-ups. "
        "'open_threads' = things the interviewer should come back to."
        + (" Each 'answers' entry's quality must agree with the grade of the question(s) it covers (2/5 or less "
           "is weak, 3 adequate, 4-5 strong; a topic over a question and its follow-ups goes by the main question's "
           "grade), and code that the grades say would not run is never \"strong\"." if grades else "")
    )
    return call(prompt, NOTES)


# ---------------------------------------------------------------- 6. skills
def extract_skills(session, transcript):
    prompt = (
        f"{context(session)}\n"
        f"TRANSCRIPT SO FAR:\n{transcript or '(interview not started - use resume only)'}\n\n"
        "List the candidate's relevant skills. source = where the evidence comes from. demonstrated_level 0-5 "
        "reflects what was actually SHOWN (0 = only listed on resume, never demonstrated). Then list which JD "
        "requirements are matched and which are missing/unverified."
    )
    return call(prompt, SKILLS)


FAIR_READ = (
    "- The interviewer is an AI and can slip: answering a clarifying question with a question back, saying \"go on\" "
    "after a complete answer, asking again what was already answered, or asking the same question twice. When the "
    "candidate points that out (\"I already answered this\", \"wasn't this the first question?\"), they're right: "
    "don't call it hostile, combative, evasive or a refusal, and don't hold the extra askings against them. Judge "
    "their tone only where it's unprovoked.\n"
    "- Asking what the question or a term in it means (\"what do you mean by stop words?\", \"I don't understand the "
    "question\") is a normal clarifying question, not deflecting or poor engagement: don't list it as a weakness. "
    "What counts is what they said once it was explained. If the interviewer answered their question with a question "
    "back, that's the interviewer's slip.\n"
    "- Only state what the transcript, the grades or the other evidence show. Don't add details, numbers, tools or "
    "events that aren't there (no \"initiated coding\" for a problem they skipped).\n"
    "- Typed code: when a grade says the code as typed would not run (code_problems), don't call it clean, correct, "
    "working or successful, and don't rate the language skill high on it: say what the approach got right and "
    "that it had bugs that would stop it running (name them briefly).\n"
)


EVIDENCE_USE = (
    "\nHOW TO USE THE OTHER EVIDENCE ABOVE:\n"
    "- Per-answer grades: each answer was already graded on its own. Base the competency scores and overall_score "
    "on them, so the scorecard agrees with them; if you judge an answer differently from the whole transcript, say "
    "why in that competency's evidence.\n"
    "- Coverage: a must-have requirement that was never tested can't be scored as demonstrated. Name untested "
    "musts in feedback_for_hiring_team and in what a next round should verify, and lower confidence when several "
    "musts are untested.\n"
    "- Integrity: these are flags for a person to review, not proof. Don't subtract points for a flag by itself. But "
    "an answer marked likely AI-written, pasted or read out is weak evidence: don't credit what it says as "
    "something the candidate showed. Lower confidence when the recommendation rests on such answers, and in "
    "feedback_for_hiring_team say plainly which integrity findings stand out (with times or questions) and what to "
    "verify live. Glances on their own matter little; a phone, another person, repeated glances to the same spot, "
    "leaving the page or pasting matter more. Never mention the integrity checks in feedback_for_candidate or "
    "suggested_next_steps (the candidate sees those).\n"
    "- Delivery: use it for communication only.\n"
    + FAIR_READ
)


def evaluate(session, transcript, notes, skills, practice=False, with_skills=False, evidence="", rubric=""):
    """with_skills: also return the skills report (as extract_skills would) under "skills_report", in the same call.
    evidence = services/evidence.py's block: per-answer grades, coverage, integrity checks, delivery.
    rubric = services/roles.py's scorecard_block: the role's competencies to score, instead of choosing them."""
    prompt = (
        f"{context(session)}\n"
        f"FULL TRANSCRIPT:\n{transcript or '(no transcript)'}\n\n"
        f"INTERVIEWER NOTES: {json.dumps(notes or {}, ensure_ascii=False)}\n"
        f"SKILLS ANALYSIS: {json.dumps(skills or {}, ensure_ascii=False)}\n\n"
        + (f"{evidence}\n{EVIDENCE_USE}\n" if evidence else "") +
        "Produce a structured scorecard. "
        + (rubric or "Competencies should be the 4-7 most important ones for this JD "
           "(e.g. core technical skill, problem solving, system design, communication, ownership, role-specific). ")
        + "Every score needs concrete evidence (quote or paraphrase what was said). Weaknesses must be specific and "
        "fair. feedback_for_candidate is a kind, constructive paragraph that could be shared with them "
        "(quote or describe what they said; never transcript line numbers or ids, which mean nothing to them). "
        "If the transcript is too short to judge, use recommendation 'Insufficient Evidence' and low confidence."
        + EVIDENCE_RULE + " progress = if EARLIER INTERVIEWS are given, how this one compares: what improved, what didn't, what is still open from before, in 2-3 sentences; otherwise an empty string." + (PRACTICE_SCORECARD_NOTE if practice else "")
        + ("\nAlso fill skills_report: list the candidate's relevant skills. source = where the evidence comes from. "
           "demonstrated_level 0-5 reflects what was actually SHOWN in the transcript (0 = only listed on the resume, "
           "never demonstrated). Then list which JD requirements are matched and which are missing/unverified. "
           "(SKILLS ANALYSIS above may be from earlier in the interview; update it from the full transcript.)"
           if with_skills else "")
    )
    return call(prompt, SCORECARD_SKILLS if with_skills else SCORECARD)



# ---------------------------------------------------------------- coverage tracker
def extract_requirements(session):
    """The JD's requirements as a short checklist (read once per interview)."""
    prompt = (
        f"{context(session)}\n"
        "List what this job requires, as a checklist an interviewer can tick off: 6-12 items, each a short name "
        "(2-6 words, e.g. 'Kafka / event streaming', 'Owning production incidents'). Merge near-duplicates; skip "
        "generic filler ('team player', 'passionate'). importance = must (stated as required) or nice (preferred / "
        "bonus). Base it on the job description; use the company info only to understand it."
    )
    return call(prompt, REQUIREMENTS)["requirements"]


def coverage(session, requirements, questions, transcript):
    """For each requirement: has the interview tested it, how well, where, and what to ask next.
    questions = [{id, question, skill, score, asked}] (score None if not graded)."""
    prompt = (
        f"{context(session)}\n"
        f"REQUIREMENTS: {json.dumps(requirements, ensure_ascii=False)}\n\n"
        f"QUESTIONS (id, text, skill, grade 0-5 or null, asked?): {json.dumps(questions, ensure_ascii=False)}\n\n"
        f"TRANSCRIPT SO FAR:\n{transcript or '(the interview has not started)'}\n\n"
        "Return one item per requirement, in the same order and with the same requirement text. status: tested = "
        "the candidate was asked about it and answered with substance; mentioned = it only came up in passing or as "
        "an unverified claim (including on the resume); not_tested = nothing yet. score 0-5 = how well they showed "
        "it (0 when not tested). evidence = one sentence on what they said ABOUT THAT REQUIREMENT: their technical work, not their tone or manners (rudeness or annoyance is no evidence of, say, problem-solving; a requirement nothing on-topic was said about is not_tested, score 0). The evidence is what the score rests on, so the two agree: a low score names what was missing or wrong, not only what went right (\"2: suggested a set for duplicates, but couldn't explain scaling\"). question_ids = ids of the questions "
        "(asked or not yet asked) that test it or would test it. suggested_question = one question to ask now that would test it (or test it properly if "
        "only mentioned / weak), built from this candidate's resume and answers; empty only if it is well tested. "
        "suggested_model_answer / suggested_key_points = what a strong answer to it says (3-6 sentences / 3-5 points)."
        + EVIDENCE_RULE
    )
    return call(prompt, COVERAGE)["items"]


# ---------------------------------------------------------------- structured summary
def summarize(session, questions, transcript, notes, scorecard):
    """One-page summary: overview, each question's answer, strengths, concerns, open questions, recommendation.
    questions = [{id, question, asked, grade, timing}]."""
    prompt = (
        f"{context(session)}\n"
        f"QUESTIONS ASKED (with grades and response timing where known): {json.dumps(questions, ensure_ascii=False)}\n\n"
        f"INTERVIEWER NOTES: {json.dumps(notes or {}, ensure_ascii=False)}\n"
        f"SCORECARD (if written): {json.dumps(scorecard or {}, ensure_ascii=False)}\n\n"
        f"FULL TRANSCRIPT:\n{transcript or '(no transcript)'}\n\n"
        "Write a structured summary of this interview for someone who wasn't there. overview = 3-4 sentences on how "
        "it went. background = who the candidate is, from the resume, 1-2 sentences. questions = every question "
        "that was actually asked, in order, with question_id from the list, a 1-2 sentence answer_summary of what "
        "the candidate said (their substance, not the interviewer's), and score/verdict (use the grade when there is "
        "one). strengths / concerns = specific and fair, each with evidence. open_questions = what is still unknown "
        "or unverified. recommendation + rationale (agree with the scorecard if there is one, or say why not). "
        "next_round_focus = what the next interviewer should dig into. Base everything on the transcript."
        + " progress = if EARLIER INTERVIEWS are given, how this one compares: what improved, what didn't, what is still open from before, in 2-3 sentences; otherwise an empty string." + EVIDENCE_RULE
        + "\n" + FAIR_READ
    )
    return call(prompt, SUMMARY)