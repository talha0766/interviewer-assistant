"""Role templates: a job's setup saved once and reused, so every candidate for the role gets the same treatment.

A template holds the role, company, company info, job description, the interview link settings, and two optional
parts that change how interviews are run and scored:
- questions: asked first, in this order, in every interview made from it (the rest are generated as usual);
- rubric: the competencies the scorecard must score (and only those), each with what a strong answer shows and a
  weight 1-3. The overall score then follows the rubric, so candidates for the role are scored on the same scale.

Interviews made from a template (a link, or + New interview with a template picked) get a copy of the rubric (the
"rubric" artifact) and the fixed questions: editing the template later doesn't change interviews already made.
"""
import json
import re

from .. import db

MAX_RUBRIC, MAX_QUESTIONS = 10, 20


def parse_rubric(text_or_list):
    """Rubric from the form: one competency per line, "Name | what a strong answer shows | weight (1-3)" (the last
    two optional), or a list already parsed. -> [{name, good, weight}]"""
    if isinstance(text_or_list, list):
        rows = text_or_list
    else:
        rows = []
        for line in (text_or_list or "").splitlines():
            parts = [p.strip() for p in line.strip().lstrip("-•*").split("|")]
            if parts and parts[0]:
                rows.append({"name": parts[0], "good": parts[1] if len(parts) > 1 else "",
                             "weight": parts[2] if len(parts) > 2 else 1})
    out = []
    for r in rows[:MAX_RUBRIC]:
        name = str(r.get("name", "")).strip()[:80]
        if not name or any(o["name"].lower() == name.lower() for o in out):
            continue
        try:
            w = max(1, min(3, int(str(r.get("weight") or 1).strip()[:1] or 1)))
        except ValueError:
            w = 1
        out.append({"name": name, "good": str(r.get("good", "")).strip()[:400], "weight": w})
    return out


def rubric_text(rubric):
    """Back to the one-per-line form (for editing)."""
    return "\n".join(f"{r['name']} | {r.get('good', '')} | {r.get('weight', 1)}" for r in rubric or [])


def parse_questions(text_or_list):
    """Fixed questions: one per line (numbering and bullets removed), or a list. -> [str]"""
    items = text_or_list if isinstance(text_or_list, list) else (text_or_list or "").splitlines()
    out = []
    for q in items:
        q = re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", str(q)).strip()
        if q and q not in out:
            out.append(q[:600])
    return out[:MAX_QUESTIONS]


def from_form(f, settings=None):
    """A template's payload from a form or JSON body (links page)."""
    return {"name": (f.get("template_name") or f.get("name") or f.get("role_title") or "Untitled role").strip()[:120],
            "role_title": (f.get("role_title") or "").strip()[:200], "company": (f.get("company") or "").strip()[:200],
            "company_info": (f.get("company_info") or "").strip()[:20000],
            "job_description": (f.get("job_description") or "").strip()[:60000],
            "settings": settings or {}, "rubric": parse_rubric(f.get("rubric")),
            "questions": parse_questions(f.get("questions"))}


def apply(sid, src):
    """Give interview sid the rubric and fixed questions of src (a template or a link made from one).
    -> how many fixed questions were added."""
    rubric, questions = parse_rubric(src.get("rubric") or []), parse_questions(src.get("questions") or [])
    if rubric:
        db.set_artifact(sid, "rubric", {"items": rubric, "from": src.get("name") or src.get("role_title") or ""})
    if questions and not any(q.get("from_role") for q in db.get_questions(sid)):
        db.add_questions(sid, "generated", [{"question": q, "category": "role", "from_role": True,
                                             "why": "Asked of every candidate for this role (role template)"}
                                            for q in questions])
    return len(questions)


def rubric(sid):
    return (db.get_artifact(sid, "rubric") or {}).get("items") or []


def scorecard_block(items):
    """The rubric as the scorecard prompt's instructions."""
    if not items:
        return ""
    lines = "\n".join(f"- {r['name']} (weight {r['weight']}): strong = {r['good'] or 'judge from the job description'}"
                      for r in items)
    return ("\nRUBRIC FOR THIS ROLE (set by the hiring team; every candidate for the role is scored on it):\n" + lines +
            "\nScore exactly these competencies, with exactly these names and in this order, and no others "
            "(1 = clearly below what 'strong' describes, 3 = partly there, 5 = fully what 'strong' describes; use the "
            "evidence, and score 1 with evidence 'not tested' when nothing was said about it). overall_score = the "
            "weighted average of these scores mapped to 0-100 ((score - 1) * 25), moved by at most 10 points for "
            "anything important outside the rubric (say what in summary).\n")


def as_json(items):
    return json.dumps(items, ensure_ascii=False)
