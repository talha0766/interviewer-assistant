"""Prompt text shared by more than one feature (model answers, practice-mode coaching)."""
MODEL_ANSWER_RULES = (
    "For every question also write: model_answer = a concise reference answer (max ~120 words) an expert would "
    "give, so a non-specialist interviewer can judge the reply; for resume/behavioral questions, where only the "
    "candidate knows the facts, describe what a strong answer would contain (structure, specifics, metrics, "
    "ownership) instead of inventing their story. key_points = 3-6 short checklist items a complete answer covers."
)

# Questions are spoken aloud by the interviewer and answered out loud: one ask, short enough to remember.
QUESTION_STYLE = (
    "Write each question the way an interviewer says it aloud: ONE main ask, at most two sentences and about 40 "
    "words. No lists of things to cover (\"cover the architecture, data flow, scaling and monitoring\"): the "
    "candidate decides what matters, and the follow-ups dig into the rest. A resume deep dive names the project "
    "or claim from their resume in their words (\"your Legal Q&A Assistant\"); don't invent projects, domains or "
    "products they never mentioned. Design and technical questions use a scenario from the job description or "
    "their own work, stated simply."
)

# Asked only when the answer looks pasted in or read out (services/answer_checks.needs_check), but written with
# every grade so it costs no extra call. Graded against look_for: could they explain what they submitted?
CHECK_QUESTION_RULES = (
    "check_question: in case this answer was pasted in or read out rather than their own, one question that checks "
    "they understand what they submitted. quote = a short excerpt copied exactly from THEIR answer (at most 15 "
    "words, or one line of their code). question = phrased to be spoken aloud, it refers to that part of their "
    "answer (\"You said ...\" / \"In your code, the line that ...\"; describe code in words, don't read symbols out) "
    "and asks them to explain it in their own words or give a detail only its author would know: why that choice "
    "over an obvious alternative, what it does on a specific input, what number they measured and how, what broke "
    "first. One clear question; never ask them to repeat or rewrite the whole answer, and never mention pasting, "
    "AI or cheating. look_for = what a genuine explanation contains (2-3 sentences), to grade their reply. "
    "Empty strings if the answer is too short or vague to quote."
)

PRACTICE_ANSWER_NOTE = (
    "\nThis is a PRACTICE interview: the candidate is rehearsing with an AI interviewer to learn. Address the "
    "candidate directly ('you'). coaching = 2-4 short, specific tips for answering this question better next time "
    "(structure, missing specifics, delivery). better_answer = how THEY could have answered, in first person, about "
    "120 words, built from their real resume and what they said; never invent achievements - write placeholders "
    "like [metric] or [project] where only they know the fact. suggested_followup = the single follow-up a real "
    "interviewer would most likely ask next, phrased to be spoken aloud, or an empty string if none is needed; for a "
    "technical answer make it a what-if (change one thing in what they said) or a break-and-fix (a failure in their "
    "design or code: how would you find and fix it?). "
    "If the answer includes typed CODE: trace it on the problem's examples and on edge cases, judge correctness, "
    "time/space complexity and readability, and list each bug (with the fix) in inaccuracies. Then better_answer "
    "may be corrected or cleaner code with a one-line explanation, kept short. "
    "\n" + CHECK_QUESTION_RULES
)



PRACTICE_SCORECARD_NOTE = (
    "\nThis was a PRACTICE (mock) interview the candidate did with an AI interviewer to learn, not a real hiring "
    "decision. Keep overall_score and recommendation as your honest estimate of how a real panel would decide. "
    "Write feedback_for_candidate as detailed coaching addressed to them ('you'): the 3 most important things to "
    "practise next, each with a concrete example from this transcript of what to say differently. Still write "
    "feedback_for_hiring_team in full, as an honest, evidence-based assessment a hiring panel could act on (the AI "
    "interviewer is sometimes used to run a real interview): strengths, risks, the recommendation with its reasons, "
    "and what a next round should verify. Make suggested_next_steps practice actions for the candidate (topics to "
    "study, questions to re-try)."
)


# How to dig into a technical answer. Used for follow-up questions and for the single suggested follow-up.
TECH_PROBES = (
    "For TECHNICAL answers (code, systems, design, algorithms, tools) prefer probes that make the candidate reason "
    "on the spot rather than recite: what_if = change one concrete thing in what they described and ask what "
    "happens (10x/100x the load or data, input unsorted or with duplicates, data no longer fits in memory, a "
    "second writer/concurrent requests, a dependency is slow or down, a requirement flips, e.g. strong vs eventual "
    "consistency); break_and_fix = describe a specific failure or bug in their own design or code (a node dies "
    "mid-write, a cache goes stale, an off-by-one, a race, a memory leak, a query gets slow) and ask how they'd "
    "notice it, find the cause and fix it; trade_off = why their choice over a named alternative and when they'd "
    "switch. Build the scenario from THEIR answer (name their components, data and numbers), make it one clear "
    "question, and in model_answer say what a strong reply covers (the effect of the change, how to detect it, the "
    "fix and its cost). For non-technical answers use go_deeper (how/why, their own part), specifics (numbers, "
    "examples) or consistency (a mismatch with the resume or an earlier answer)."
)


# Evidence links: transcripts given to Gemini have "[#id mm:ss]" at the start of each line.
EVIDENCE_RULE = (
    " Transcript lines start with [#id mm:ss]. evidence_ids = the ids (the number after #) of the transcript lines "
    "a judgement rests on, usually the candidate's own lines, at most 6, most important first; [] if there are none. "
    "Only use ids that appear in the transcript."
)
