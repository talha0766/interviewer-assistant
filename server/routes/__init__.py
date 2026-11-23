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
"""
from . import admin, analysis, bot, candidate, integrity, mock, pages, questions, sessions, transcript, voice

BLUEPRINTS = [pages.bp, sessions.bp, questions.bp, transcript.bp, analysis.bp, mock.bp, bot.bp, voice.bp, integrity.bp, admin.bp, candidate.bp]


def register(app):
    for bp in BLUEPRINTS:
        app.register_blueprint(bp)
