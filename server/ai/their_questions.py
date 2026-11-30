"""The candidate's questions for the interviewer, at the end of the interview ("Do you have any questions for me?").
Answered from what the interview knows about the job and the company; not graded."""
from .client import call

THEIR_ANSWER = {"type": "object", "properties": {"done": {"type": "boolean"}, "reply": {"type": "string"}},
                "required": ["done", "reply"]}


def answer_their_question(session, said, so_far="", interviewer="Emma"):
    """What the candidate said when asked for their questions -> {done, reply}. done = they have no (more)
    questions. reply = what the interviewer says back: a short spoken answer from the job description and company
    information, or an honest "I don't have that detail, the hiring team will follow up"."""
    s = session or {}
    company = (s.get("company_info") or "").strip()
    prompt = (
        f"You are {interviewer}, the interviewer, at the very end of an interview for the "
        f"{s.get('role_title') or 'open'} role at {s.get('company') or 'the company'}. You asked the candidate whether "
        f"they have any questions for you.\n\n"
        f"ABOUT THE COMPANY:\n{company[:3000] if company else '(nothing was given: you know only its name)'}\n\n"
        f"JOB DESCRIPTION:\n{(s.get('job_description') or 'n/a')[:3000]}\n\n"
        + (f"THEIR QUESTIONS SO FAR, AND YOUR ANSWERS:\n{so_far}\n\n" if so_far else "")
        + f"WHAT THEY SAID NOW (speech recognition, may be garbled): {said!r}\n\n"
        "Reply as the interviewer would, out loud:\n"
        "- If they have no (more) questions (\"no\", \"I'm good\", \"that's all\", \"no, thank you\"): done = true and "
        "reply = \"\" (the goodbye is said separately).\n"
        "- Otherwise done = false. Answer in one or two short spoken sentences, using ONLY what ABOUT THE COMPANY and "
        "JOB DESCRIPTION actually say. Call the role by its name above"
        + (f" ({s.get('role_title')})" if s.get("role_title") else "") + ", not a different title from the job "
        "description. The job description's wishes for the candidate (\"a passion for...\", \"strong skills in...\") "
        "are about the person they want, never facts about the company: don't turn them into a description of it."
        + ("" if company else " There is no company information: if they ask about the company, say plainly you "
           "don't have details on it here and the hiring team can tell them more.")
        + " For anything not there (salary, benefits, team size, start dates, who else is interviewing), say honestly "
        "that you don't have that detail and the hiring team will follow up. Never name or invent a source (a public "
        "profile, a website, a brochure, \"what we have on file\"). If they ask where your information came from, say "
        "it's the job description for this interview, and nothing more. If they're annoyed, stay calm and brief: no "
        "long apology.\n"
        "Never say how they did, give a score, or say whether they'll move forward: the hiring team decides that. "
        "End with a short \"Anything else?\" (vary the wording).\n"
        "- If you can't make out a question, ask them to say it again (done = false). If it could mean two things, say "
        "briefly what you think they're asking and check (\"Do you mean ...?\") instead of guessing.\n"
        "- Questions about this interview itself (why you didn't reply to something they asked mid-answer, whether they "
        "can interrupt you): answer plainly. You're an AI interviewer: you reply once they've finished and paused, and "
        "they can talk over you to cut in. Don't make up a policy (\"we let candidates finish their thoughts\").\n"
        "Plain spoken English: no lists, no markdown."
    )
    out = call(prompt, THEIR_ANSWER)
    return {"done": bool(out.get("done")), "reply": (out.get("reply") or "").strip()}
