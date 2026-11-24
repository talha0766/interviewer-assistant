"""Mock interview helpers: turn a generated coding problem into a question the avatar can ask, join Gemini's pieces of
an answer into transcript lines, and word a follow-up as the interviewer says it."""
import difflib
import re


def coding_question(p):
    """Gemini's coding problem -> a question row (full text on screen, short spoken intro, reference solution)."""
    ex = "\n".join(f"- Input: {e['input']}\n  Output: {e['output']}" + (f"\n  ({e['explanation']})" if e.get("explanation") else "")
                   for e in p["examples"])
    text = (f"Coding problem ({p['language']}): {p['title']}\n\n{p['statement']}\n\nExamples:\n{ex}"
            + (("\n\nConstraints:\n" + "\n".join(f"- {c}" for c in p["constraints"])) if p["constraints"] else ""))
    return {
        "question": text, "spoken": p["spoken_intro"], "coding": True, "title": p["title"], "category": "technical",
        "skill": p["skill"], "difficulty": p["difficulty"], "rationale": "Coding problem for the mock interview",
        "model_answer": f"{p['reference_solution']}\n\nComplexity: {p['complexity']}",
        "key_points": p["key_points"], "good_answer_signals": p["good_answer_signals"],
    }


def followup_question(text, parent, model_answer="", key_points=None):
    """A follow-up the avatar came up with, inheriting its parent question's category and skill. model_answer /
    key_points come with it from the grade of the answer it follows (for the overlay and the feedback)."""
    parent = parent or {}
    return {
        "question": text, "category": parent.get("category", "technical"),
        "skill": parent.get("skill", ""), "difficulty": parent.get("difficulty", "medium"),
        "rationale": "Follow-up asked by the mock interviewer", "model_answer": model_answer or "", "key_points": key_points or [],
        "good_answer_signals": [], "parent_id": parent.get("id"),
    }


def requirement_question(item):
    """A coverage item's suggested question -> a question row aimed at that job requirement."""
    area = item.get("area", "technical")
    return {
        "question": item["suggested_question"], "skill": item["requirement"], "difficulty": "medium",
        "category": area if area in ("behavioral", "system_design") else "technical",
        "rationale": f"Tests the job requirement \u201c{item['requirement']}\u201d (chosen by the mock interviewer)",
        "model_answer": item.get("suggested_model_answer", ""), "key_points": item.get("suggested_key_points") or [],
        "good_answer_signals": [], "requirement": item["requirement"],
    }


SAME_QUESTION = 0.8      # similarity at which two questions count as the same one


def _norm(t):
    return re.sub(r"[^a-z0-9 ]+", "", (t or "").lower()).strip()


def pick_next(questions, items, asked_this_run):
    """The mock interviewer's choice of the next main question, from the coverage tracker.

    1. a job requirement marked must that hasn't been tested: a prepared question that tests it, else a new one
    2. otherwise the next prepared question
    3. then nice-to-have requirements not tested yet
    Requirements already asked about in this run are not chased again (a weak answer is still an answer).
    -> ("existing", question) | ("new", question_row) | (None, None) when there is nothing left to ask."""
    planned = [q for q in questions if q["kind"] == "generated" and not q.get("asked") and not q.get("coding")]
    asked_reqs = {q.get("requirement") or q.get("skill") for q in questions if q["id"] in asked_this_run}
    open_items = [i for i in items if i["status"] != "tested" and i["requirement"] not in asked_reqs]
    open_items.sort(key=lambda i: i["status"] == "mentioned")      # nothing at all before mentioned-only

    done = [q.get("question") or "" for q in questions if q.get("asked") or q["id"] in asked_this_run]

    def repeat(text):                  # (nearly) the same as a question already asked: never ask it again
        t = _norm(text)
        return bool(t) and any(difflib.SequenceMatcher(None, t, _norm(d)).ratio() > SAME_QUESTION for d in done)

    planned = [q for q in planned if not repeat(q.get("question"))]

    def chase(item):
        match = [q for q in planned if q["id"] in (item.get("question_ids") or [])]
        if match:
            return "existing", match[0], item
        if item.get("suggested_question") and not repeat(item["suggested_question"]):
            return "new", requirement_question(item), item
        return None

    for item in (i for i in open_items if i.get("importance") == "must"):
        got = chase(item)
        if got:
            return got
    if planned:
        return "existing", planned[0], None
    for item in (i for i in open_items if i.get("importance") != "must"):
        got = chase(item)
        if got:
            return got
    return None, None, None


PAUSE_SPLIT = 2.5       # s of silence between two pieces of an answer that starts a new transcript line
WORDS_PER_S = 2.5       # (Gemini gives when each piece starts, not when it ends: its end is estimated from its words)


def join_rows(rows):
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


FOLLOW_LEADS = ["", "Follow-up on that: ", "Let me dig into that a little. "]   # (as state.js; picked here now)
LABEL = re.compile(r"^\s*(what[\s-]*if|probe|probing|deeper|go deeper|follow[\s-]*up|clarif\w*|scenario|challenge|"
                   r"break\s*(&|and)\s*fix|trade[\s-]*offs?|example|edge cases?)\s*[:\-–]\s*", re.I)


def clean_followup(text):
    """A follow-up as the interviewer says it: without a kind label Gemini sometimes leaves on it ("What-if: …")."""
    t = (text or "").strip()
    while LABEL.match(t):
        t = LABEL.sub("", t, count=1)
    return t[:1].upper() + t[1:] if t else t
