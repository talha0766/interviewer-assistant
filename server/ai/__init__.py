"""All AI calls (Groq first where it can do the job, see groq.py; Gemini otherwise). Each returns parsed JSON via structured output (except tts, which returns WAV bytes).

    client.py      Gemini client, call(prompt, schema) with the backup model on 429/503, interview context, ocr
    schemas.py     JSON schemas          prompts.py   shared prompt text
    questions.py   questions, follow-ups, grading one answer
    groq.py        Groq: strict-JSON text, pictures, Whisper transcription
    hear.py        a spoken reply heard and graded (Gemini in one call, or Whisper + Groq with Gemini listening after)
    audio.py       ffmpeg conversion/splitting, transcription with speakers
    assessment.py  notes, skills, scorecard, JD requirements + coverage, structured summary
    claims.py      the claims tracker (resume and interview claims, checked or not)
    coding.py      coding-round plan, mock coding problem, screenshot code review
    speech.py      text-to-speech

Callers use the package (from server import ai; ai.transcribe(...)) so tests can swap any function.
"""
from .assessment import coverage, evaluate, extract_requirements, extract_skills, summarize, update_notes
from .audio import split_audio, to_flac, transcribe
from .claims import claims
from .client import GeminiBusy, call, client, context, ocr, read_code
from .coding import generate_coding_problem, plan_coding_questions, review_snapshot
from .questions import evaluate_answer, generate_followups, generate_questions
from .client import gemini_first, groq_backup, groq_now, hurry, live, set_live
from .groq import GroqSkip, enabled as groq_enabled
from .hear import hear_and_grade, hear_fast, listen_integrity, map_evidence, typed_integrity, typed_turn
from .speech import tts
from .their_questions import answer_their_question
from .narrow import narrow_question

__all__ = ["GeminiBusy", "call", "client", "context", "ocr", "read_code", "generate_questions", "generate_followups", "evaluate_answer", "hear_and_grade", "hear_fast", "listen_integrity", "groq_enabled", "GroqSkip", "hurry", "live", "set_live", "groq_now", "groq_backup", "gemini_first", "map_evidence", "typed_integrity", "typed_turn",
           "to_flac", "split_audio", "transcribe", "update_notes", "extract_skills", "evaluate", "extract_requirements", "coverage", "summarize", "claims",
           "plan_coding_questions", "generate_coding_problem", "review_snapshot", "tts", "answer_their_question", "narrow_question"]
