"""JSON schemas for Gemini's structured output. One per kind of answer the app asks for."""
STR = {"type": "string"}
STRS = {"type": "array", "items": STR}
IDS = {"type": "array", "items": {"type": "integer"}}   # transcript segment ids (the #N in "[#N mm:ss]")

QUESTION = {
    "type": "object",
    "properties": {
        "question": STR,
        "category": {"type": "string", "enum": ["technical", "resume_deep_dive", "behavioral", "system_design", "company_fit", "situational"]},
        "skill": STR,
        "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
        "rationale": STR,
        "model_answer": STR,
        "key_points": STRS,
        "good_answer_signals": STRS,
        "red_flags": STRS,
    },
    "required": ["question", "category", "skill", "difficulty", "rationale", "model_answer", "key_points",
                 "good_answer_signals"],
}

# what kind of probe a follow-up is (shown as a chip in the app)
PROBES = ["what_if", "break_and_fix", "trade_off", "go_deeper", "specifics", "consistency"]
FOLLOWUP = {
    **QUESTION,
    "properties": {**QUESTION["properties"], "probe": {"type": "string", "enum": PROBES}},
    "required": QUESTION["required"] + ["probe"],
}

ANSWER_EVAL = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["answered", "partially_answered", "not_answered"]},
        "score": {"type": "integer", "minimum": 0, "maximum": 5},
        "verdict": {"type": "string", "enum": ["strong", "adequate", "weak", "incorrect", "not_answered"]},
        "summary": STR,
        "covered_points": STRS,
        "missed_points": STRS,
        "inaccuracies": STRS,
        "depth_signals": STRS,
        "suggested_followup": STR,
        "followup_model_answer": STR,       # what a strong answer to suggested_followup says ("" if none)
        "followup_key_points": STRS,
        "evidence_ids": IDS,
    },
    "required": ["status", "score", "verdict", "summary", "covered_points", "missed_points", "inaccuracies",
                 "depth_signals", "suggested_followup", "followup_model_answer", "followup_key_points", "evidence_ids"],
}

# A question checking the candidate understands what they submitted (asked when the answer looks pasted or read out)
CHECK_QUESTION = {
    "type": "object",
    "properties": {"quote": STR, "question": STR, "look_for": STR},
    "required": ["quote", "question", "look_for"],
}

# Mock interview: same grade plus coaching for the person practising, and the check question.
ANSWER_EVAL_PRACTICE = {
    **ANSWER_EVAL,
    "properties": {**ANSWER_EVAL["properties"], "coaching": STRS, "better_answer": STR, "check_question": CHECK_QUESTION},
    "required": ANSWER_EVAL["required"] + ["coaching", "better_answer", "check_question"],
}


CODING_PROBLEM = {
    "type": "object",
    "properties": {
        "title": STR, "statement": STR, "language": STR, "skill": STR,
        "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
        "examples": {"type": "array", "items": {"type": "object", "properties": {"input": STR, "output": STR, "explanation": STR},
                                                 "required": ["input", "output", "explanation"]}},
        "constraints": STRS, "spoken_intro": STR, "reference_solution": STR, "complexity": STR,
        "key_points": STRS, "good_answer_signals": STRS,
    },
    "required": ["title", "statement", "language", "skill", "difficulty", "examples", "constraints", "spoken_intro",
                 "reference_solution", "complexity", "key_points", "good_answer_signals"],
}


SEGMENTS = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "speaker": {"type": "string", "enum": ["Interviewer", "Candidate", "Other"]},
                    "start_sec": {"type": "number"},
                    "text": STR,
                },
                "required": ["speaker", "start_sec", "text"],
            },
        }
    },
    "required": ["segments"],
}

NOTES = {
    "type": "object",
    "properties": {
        "summary": STR,
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": STR,
                    "candidate_said": STR,
                    "quality": {"type": "string", "enum": ["strong", "adequate", "weak", "unclear"]},
                    "note": STR,
                },
                "required": ["topic", "candidate_said", "quality"],
            },
        },
        "claims_to_verify": STRS,
        "red_flags": STRS,
        "positives": STRS,
        "open_threads": STRS,
    },
    "required": ["summary", "answers", "claims_to_verify", "red_flags", "positives", "open_threads"],
}

SKILLS = {
    "type": "object",
    "properties": {
        "skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": STR,
                    "category": {"type": "string", "enum": ["language", "framework", "tool", "domain", "cs_fundamentals", "soft_skill", "other"]},
                    "source": {"type": "string", "enum": ["resume", "interview", "both"]},
                    "required_by_jd": {"type": "boolean"},
                    "demonstrated_level": {"type": "integer", "minimum": 0, "maximum": 5},
                    "evidence": STR,
                },
                "required": ["name", "category", "source", "required_by_jd", "demonstrated_level", "evidence"],
            },
        },
        "jd_requirements_matched": STRS,
        "jd_requirements_missing": STRS,
    },
    "required": ["skills", "jd_requirements_matched", "jd_requirements_missing"],
}

POINT = {"type": "object", "properties": {"point": STR, "evidence": STR, "evidence_ids": IDS},
         "required": ["point", "evidence", "evidence_ids"]}

SCORECARD = {
    "type": "object",
    "properties": {
        "overall_score": {"type": "integer", "minimum": 0, "maximum": 100},
        "recommendation": {"type": "string", "enum": ["Strong Hire", "Hire", "Lean Hire", "Lean No Hire", "No Hire", "Insufficient Evidence"]},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "summary": STR,
        "competencies": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": STR, "score": {"type": "integer", "minimum": 1, "maximum": 5}, "evidence": STR,
                               "evidence_ids": IDS},
                "required": ["name", "score", "evidence", "evidence_ids"],
            },
        },
        "technical_competency": {
            "type": "object",
            "properties": {
                "score": {"type": "integer", "minimum": 1, "maximum": 5},
                "estimated_level": {"type": "string", "enum": ["Intern", "Junior", "Mid", "Senior", "Staff+", "Unclear"]},
                "assessment": STR,
                "depth_areas": STRS,
                "gap_areas": STRS,
                "evidence_ids": IDS,
            },
            "required": ["score", "estimated_level", "assessment", "depth_areas", "gap_areas", "evidence_ids"],
        },
        "communication_score": {"type": "integer", "minimum": 1, "maximum": 5},
        "strengths": {"type": "array", "items": POINT},
        "weaknesses": {"type": "array", "items": POINT},
        "feedback_for_candidate": STR,
        "feedback_for_hiring_team": STR,
        "suggested_next_steps": STRS,
        "progress": STR,          # compared with earlier interviews with this candidate; "" if there are none
    },
    "required": ["overall_score", "recommendation", "confidence", "summary", "competencies", "technical_competency",
                 "communication_score", "strengths", "weaknesses", "feedback_for_candidate",
                 "feedback_for_hiring_team", "suggested_next_steps", "progress"],
}

CODING_PLAN = {
    "type": "object",
    "properties": {
        "leetcode_topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"tag_slug": STR, "difficulty": {"type": "string", "enum": ["EASY", "MEDIUM", "HARD"]}, "why": STR},
                "required": ["tag_slug", "difficulty", "why"],
            },
        },
        "codewars_katas": {
            "type": "array",
            "items": {"type": "object", "properties": {"slug": STR, "why": STR}, "required": ["slug", "why"]},
        },
        "techiedelight_problems": {
            "type": "array",
            "items": {"type": "object", "properties": {"slug": STR, "why": STR}, "required": ["slug", "why"]},
        },
    },
    "required": ["leetcode_topics", "codewars_katas", "techiedelight_problems"],
}


CODE_REVIEW = {
    "type": "object",
    "properties": {
        "content_type": {"type": "string", "enum": ["code", "diagram", "text", "other"]},
        "transcribed_content": STR,
        "problem_guess": STR,
        "correctness": {"type": "string", "enum": ["correct", "mostly_correct", "buggy", "incomplete", "unclear"]},
        "score": {"type": "integer", "minimum": 0, "maximum": 5},
        "time_complexity": STR,
        "space_complexity": STR,
        "bugs": STRS,
        "edge_cases_missed": STRS,
        "quality_notes": STRS,
        "summary": STR,
        "suggested_followup": STR,
    },
    "required": ["content_type", "transcribed_content", "problem_guess", "correctness", "score", "time_complexity",
                 "space_complexity", "bugs", "edge_cases_missed", "quality_notes", "summary", "suggested_followup"],
}


RECOMMENDATIONS = ["Strong Hire", "Hire", "Lean Hire", "Lean No Hire", "No Hire", "Insufficient Evidence"]

# What the job asks for, read from the JD once per interview (coverage tracker)
REQUIREMENTS = {
    "type": "object",
    "properties": {"requirements": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "requirement": STR,                                          # short, e.g. "Kafka / event streaming"
            "importance": {"type": "string", "enum": ["must", "nice"]},
            "area": {"type": "string", "enum": ["technical", "system_design", "behavioral", "domain", "communication", "other"]},
        },
        "required": ["requirement", "importance", "area"],
    }}},
    "required": ["requirements"],
}

# Which requirements the interview has tested so far
COVERAGE = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "requirement": STR,
            "status": {"type": "string", "enum": ["not_tested", "mentioned", "tested"]},
            "score": {"type": "integer", "minimum": 0, "maximum": 5},   # 0 when not tested
            "evidence": STR,
            "evidence_ids": IDS,
            "question_ids": IDS,                                         # the app's question ids that tested it
            "suggested_question": STR,                                   # what to ask next to test it (or test it better)
            "suggested_model_answer": STR,                               # what a strong answer to it says
            "suggested_key_points": STRS,
        },
        "required": ["requirement", "status", "score", "evidence", "evidence_ids", "question_ids", "suggested_question",
                     "suggested_model_answer", "suggested_key_points"],
    }}},
    "required": ["items"],
}

# The one-page structured summary of the interview
SUMMARY = {
    "type": "object",
    "properties": {
        "overview": STR,
        "background": STR,                         # who the candidate is, from the resume, 1-2 sentences
        "questions": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "question_id": {"type": "integer"},
                "question": STR,
                "answer_summary": STR,
                "score": {"type": "integer", "minimum": 0, "maximum": 5},
                "verdict": {"type": "string", "enum": ["strong", "adequate", "weak", "incorrect", "not_answered"]},
                "evidence_ids": IDS,
            },
            "required": ["question_id", "question", "answer_summary", "score", "verdict", "evidence_ids"],
        }},
        "strengths": {"type": "array", "items": POINT},
        "concerns": {"type": "array", "items": POINT},
        "open_questions": STRS,                    # what is still unknown and worth checking in the next round
        "recommendation": {"type": "string", "enum": RECOMMENDATIONS},
        "rationale": STR,
        "next_round_focus": STRS,
        "progress": STR,                           # compared with earlier interviews with this candidate; "" if none
    },
    "required": ["overview", "background", "questions", "strengths", "concerns", "open_questions",
                 "recommendation", "rationale", "next_round_focus", "progress"],
}

# The mock interviewer's turn step: what kind of reply did the candidate just give, and what to say back.
TURN_KINDS = ["answer", "clarify", "repeat", "think", "check", "unfinished", "meta", "dont_know", "skip", "unclear"]
# The interviewer's visible reaction as it replies (the 3D avatar acts it out, static/avatar3d/js/avatar_th.js emote()).
EMOTES = ["none", "nod", "smile", "thinking", "thumbup", "ok", "index", "shrug", "handup"]

# One call for a spoken mock answer: transcribe it, decide what kind of reply it is, and grade it if it's an answer.
# Integrity signals heard in one spoken reply, each 0-100 = how likely (flags for a human to review, never verdicts).
PCT = {"type": "integer"}
HEARD_INTEGRITY = {
    "type": "object",
    "properties": {
        "other_voice": PCT,                   # another person speaking or whispering
        "typing": PCT,                        # keyboard typing while they talk
        "reading": PCT,                       # sounds read out or recited
        "ai_like": PCT,                       # the content comes from an AI (wording, structure, or the model answer)
        "note": STR,                          # short reason for the highest score
    },
    "required": ["other_voice", "typing", "reading", "ai_like", "note"],
}

HEARD = {
    "type": "object",
    "properties": {
        "segments": SEGMENTS["properties"]["segments"],
        "kind": {"type": "string", "enum": TURN_KINDS},
        "reply": STR,
        "aside": STR,                            # an answer with a question to the interviewer in it: her reply first
        "emote": {"type": "string", "enum": EMOTES},
        "evaluation": ANSWER_EVAL_PRACTICE,      # only for kind "answer" (and "skip": graded as not answered)
        "integrity": HEARD_INTEGRITY,
    },
    "required": ["segments", "kind", "reply", "integrity"],   # (emote: optional, none if left out)
}

# The scorecard with the skills report folded in (one call at the end instead of two).
SCORECARD_SKILLS = {
    **SCORECARD,
    "properties": {**SCORECARD["properties"], "skills_report": SKILLS},
    "required": SCORECARD["required"] + ["skills_report"],
}
