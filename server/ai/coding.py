"""Coding: plan a coding round, write a mock-interview problem, review a screenshot of the candidate's code."""
import json

from google.genai import types

from .client import call, context, gemini_first
from .schemas import CODE_REVIEW, CODING_PLAN, CODING_PROBLEM


# ---------------------------------------------------------------- 9. coding question plan
def plan_coding_questions(session, skills, n_each=3):
    prompt = (
        f"{context(session)}\n"
        f"SKILLS ANALYSIS: {json.dumps(skills or {}, ensure_ascii=False)[:4000]}\n\n"
        "Plan a coding round suited to this role and the candidate's level.\n"
        f"- leetcode_topics: {n_each} LeetCode topic tag slugs exactly as LeetCode uses them (e.g. 'array', "
        "'hash-table', 'dynamic-programming', 'graph', 'tree', 'sliding-window', 'database', 'concurrency') with a difficulty.\n"
        f"- codewars_katas: {n_each + 2} real, well-known Codewars kata slugs (the part after /kata/ in the URL, "
        "e.g. 'valid-parentheses', 'snail', 'sum-of-intervals'). Only suggest katas you are confident exist.\n"
        f"- techiedelight_problems: {n_each + 2} real Techie Delight article slugs (the URL path, e.g. "
        "'longest-common-subsequence', 'find-pair-with-given-sum-array'). Only ones you are confident exist.\n"
        "Every suggestion is verified against the site afterwards and dropped if it doesn't exist."
    )
    return call(prompt, CODING_PLAN)


def generate_coding_problem(session, avoid_titles=(), difficulty="medium", focus="", questions=()):
    """One self-contained coding problem for a mock interview, to be answered in a plain text box. Gemini first,
    Groq if Gemini is busy (it's written while the interview's first questions run: see client.gemini_first).
    questions = this interview's spoken questions: the problem mustn't be the same task as one of them."""
    return gemini_first(lambda: _problem(session, avoid_titles, difficulty, focus, questions), "coding")


def _problem(session, avoid_titles, difficulty, focus, questions=()):
    prompt = (
        f"{context(session)}\n"
        f"Write ONE {difficulty} coding interview problem for this candidate and role{f' focusing on: {focus}' if focus else ''}. "
        "Solvable in 20-30 minutes in a plain text box: no external libraries, no setup, standard input/output in a "
        "function signature. Use the main programming language from the JD (or the resume if the JD has none) and say "
        "it in language. Make it original (not a verbatim LeetCode problem) and relevant to the kind of work in the JD. "
        f"Don't repeat these: {json.dumps(list(avoid_titles))}. "
        + (f"The interview's spoken questions (the problem must be a DIFFERENT task from all of these, not the same "
           f"algorithm or data reworded; candidates notice): {json.dumps([q[:200] for q in questions][:12])}. "
           if questions else "")
        + "statement = the full task including the function "
        "signature to implement; 2-3 examples; constraints. spoken_intro = 1-2 short sentences the interviewer says "
        "aloud: what to build and that the full problem is on screen, ask them to write a solution and talk through "
        "their approach; no code, symbols or numbers lists. reference_solution = a clean correct solution with brief "
        "comments. key_points = what a strong solution must get right (algorithm, edge cases, complexity)."
    )
    return call(prompt, CODING_PROBLEM)


def review_snapshot(session, image: bytes, mime: str, problem_context: str):
    prompt = (
        f"{context(session)}\n"
        f"CURRENT PROBLEM / QUESTION CONTEXT:\n{problem_context or '(unknown - infer from the screen)'}\n\n"
        "The image is a screenshot of the candidate's shared screen during the interview (code editor, "
        "whiteboard or diagram). Transcribe the relevant content (code verbatim, diagrams as a short description), "
        "then review it as the interviewer: correctness, bugs, missed edge cases, complexity, and code quality. "
        "The work may be in progress - judge what is there and mark it 'incomplete' if unfinished."
    )
    return call(prompt, CODE_REVIEW, parts=[types.Part.from_bytes(data=image, mime_type=mime)])
