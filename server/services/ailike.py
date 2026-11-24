"""Raises an answer's AI-like score (0-100) on signs that don't need Gemini's opinion:
    - it uses the AI-written model answer's words (most of its content words are in the model answer or key points);
    - it repeats the candidate's resume or the job description word for word (6 words or more in a row);
    - it's a long typed answer (the easiest way to hand in AI text);
    - the browser saw them copy the question, leave the page or paste during it.
A flagged browser pattern (outside_help / pasted_answer) also sets a floor. Never lowers Gemini's score."""
import re

STOP = set("""about above after again also always another because before being between both cannot could
didn't does doing done down during each either else even every first from have having here into itself just like
made make many more most much must need never only other over same should since some such than that their them
then there these they thing things this those through very want were what when where which while will with would
your using used uses then""".split())

FLOOR = {"outside_help": 80, "pasted_answer": 65}
CAP = 95


def _words(text):
    return re.findall(r"[a-z0-9][a-z0-9+#.\-]*[a-z0-9+#]|[a-z0-9]", (text or "").lower())


def _content(text):
    return {w for w in _words(text) if len(w) > 3 and w not in STOP}


def _shared_run(text, source, n=6):
    """True if text and source share n or more words in a row."""
    a, b = _words(text), _words(source)
    if len(a) < n or len(b) < n:
        return False
    grams = {tuple(b[i:i + n]) for i in range(len(b) - n + 1)}
    return any(tuple(a[i:i + n]) in grams for i in range(len(a) - n + 1))


def boost(session, q, said, typed, bflag=None, sig=None):
    """said = everything they said and typed for this answer. -> (points to add, floor, [reasons])."""
    add, why, text = 0, [], " ".join(filter(None, [said, typed]))
    mine = _content(text)
    model = _content(" ".join([q.get("model_answer") or ""] + list(q.get("key_points") or [])))
    if len(mine) >= 12 and model:
        share = len(mine & model) / len(mine)
        if share >= 0.5:
            add += 20; why.append(f"{share:.0%} of its key words are in the model answer")
        elif share >= 0.35:
            add += 10; why.append(f"{share:.0%} of its key words are in the model answer")
    for name, src in (("their resume", session.get("resume_text")), ("the job description", session.get("job_description"))):
        if _shared_run(text, src or ""):
            add += 15; why.append(f"repeats {name} word for word"); break
    if typed and len(typed.split()) >= 25:
        add += 10; why.append("a long typed answer")
    sig = sig or {}
    if not bflag and (sig.get("copied_question") or (sig.get("away_s") or 0) >= 3 or (sig.get("pasted") or 0) >= 40):
        add += 15; why.append("the browser saw copying, pasting or leaving the page")
    if bflag in FLOOR:
        why.append({"outside_help": "copied the question, left the page, then answered",
                    "pasted_answer": "most of the typed answer was pasted in"}[bflag])
    return add, FLOOR.get(bflag or "", 0), why


def apply(score, add, floor):
    return min(CAP, max(floor, int(score or 0) + add)) if (add or floor) else int(score or 0)
