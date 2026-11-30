"""A clarification that fits the question: when the candidate asks "what do you want to know?" and the model's own
reply handed the choice back to them (or said the same thing again), the interviewer narrows the question to one
concrete part of it instead of a stock line that ignores what was asked."""
from .client import call

NARROW = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}


def narrow_question(q, said, before=""):
    """-> one or two spoken sentences that point the candidate at one specific part of the question ("" on failure)."""
    question = q.get("spoken") or q.get("question") or ""
    prompt = (
        f"You are the interviewer. You asked: {question!r}\n"
        + (f"Already said on this question:\n{before[-1200:]}\n" if before else "")
        + f"The candidate replied (speech recognition): {said!r}. They want you to be more specific, or to explain what you meant.\n\n"
        "If they asked what a word or term in your question means (\"what do you mean by stop words?\"), explain it "
        "plainly in one sentence, then ask the question again in simpler words. Otherwise, reply in one or two short "
        "spoken sentences that narrow the question to ONE concrete part of it, named in the "
        "question's own terms. For example, for \"Walk me through how you built the search in X with A and B\": "
        "\"Let's start with A. How did you set it up in X, and what did you feed into it?\" Rules: don't ask what "
        "they'd like to talk about or hand the choice back; don't repeat the question word for word; don't give the "
        "answer away; no filler like \"Great question\". Plain spoken English."
    )
    try:
        return (call(prompt, NARROW).get("reply") or "").strip()
    except Exception as e:
        print(f"[turn] couldn't narrow the question ({str(e)[:100]})", flush=True)
        return ""