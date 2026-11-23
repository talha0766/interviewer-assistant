"""Interview Assistant server.

    config.py        every setting (.env)
    db.py            SQLite storage
    extract.py       text from PDFs / Word / PowerPoint / images
    coding_sources.py LeetCode / Codewars / Techie Delight lookups
    ai/              Gemini calls (questions, grading, transcription, notes, scorecard, coding, TTS)
    voice/           Kokoro voice + mouth shapes for the 3D interviewers
    services/        grading, background notes, recording jobs, report, mock helpers, access (admin / candidates)
    routes/          Flask blueprints (URL handlers)
"""
from . import config  # first: loads .env before anything else reads settings

from flask import Flask, jsonify, request  # noqa: E402

from . import db  # noqa: E402


def create_app():
    config.report()
    app = Flask(__name__, root_path=str(config.ROOT),
                template_folder=str(config.ROOT / "templates"), static_folder=str(config.ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES
    app.secret_key = config.secret_key()                 # signs the admin login cookie
    from datetime import timedelta
    app.config.update(PERMANENT_SESSION_LIFETIME=timedelta(hours=config.ADMIN_HOURS),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
    db.init_db()

    from . import routes
    routes.register(app)

    from .services import access

    @app.before_request   # admin side behind the password; candidates and bots only reach their own interview
    def _guard():
        return access.guard(request)

    @app.after_request    # a candidate's page never receives model answers, hiring notes or integrity flags
    def _trim(resp):
        return access.filter_response(resp)

    @app.errorhandler(LookupError)  # need_session() and missing templates -> 404 instead of 500
    def _not_found(e):
        return jsonify({"error": str(e)}), 404

    return app
