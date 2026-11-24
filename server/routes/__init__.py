"""URL routes, one blueprint per area.

    pages       /  /overlay/<sid>  /mock/<sid>
    sessions    interviews and their documents
    questions   generate, follow-ups, mark asked, grade one answer
    transcript  live audio chunks, uploaded recordings, speaker fixes
    analysis    notes, skills, scorecard, coding round, screen review, report
    mock        mock interview: ask, answer, coding problem
    bot         the interviewer as a meeting bot (Attendee), controls relay
    voice       text-to-speech
    integrity   the candidate's camera link, flags from the meeting video and that camera
    admin       sign in / out, interview links (admin side)
    candidate   a candidate's link -> details + resume -> interview -> their results
    roles       role templates: a job's setup, rubric and fixed questions, reused
    compare     hiring decisions, and candidates for a role side by side
    recordings  answer recordings: play back, how long they're kept
"""
from . import admin, analysis, bot, candidate, compare, integrity, mock, pages, questions, recordings, roles, sessions, transcript, voice

BLUEPRINTS = [pages.bp, sessions.bp, questions.bp, transcript.bp, analysis.bp, mock.bp, bot.bp, voice.bp, integrity.bp, admin.bp, candidate.bp, roles.bp, compare.bp, recordings.bp]


def register(app):
    for bp in BLUEPRINTS:
        app.register_blueprint(bp)
