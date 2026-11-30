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
import os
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

    from .services import backgrounds, integrity_files
    if not app.testing and not os.environ.get("NO_WARM"):
        integrity_files.warm()      # the camera checks' files (face tracker, YOLOX), fetched once, in the background
        from .services import integrity_frames
        integrity_frames.start_sweeper()   # the camera debugger's files: deleted INTEGRITY_FRAMES_KEEP_H after
        if config.INTEGRITY_FRAMES:        # an interview's last one (even with it since turned off)
            print(f"[frames] camera debugger on: a frame every {config.INTEGRITY_FRAMES_EVERY:g} s from the candidate's "
                  f"camera, in debug/frames/<interview>/, deleted {config.INTEGRITY_FRAMES_KEEP_H:g} h after the last "
                  f"one", flush=True)
    app.jinja_env.globals["background_photos"] = backgrounds.photos   # Background list: photos in static/avatar3d/backgrounds

    from .services import access

    import re
    big = re.compile(r"^/api/sessions/\d+/recording$")   # the only upload that may be a whole meeting (4 GB)

    @app.before_request   # the mock interview's own calls are live: Groq first, if set up (config.GROQ_USE)
    def _live():
        from . import ai
        ai.set_live(request.path.startswith("/api/mock/"))

    @app.before_request   # anything else over MAX_REQUEST_BYTES is turned away before it's read
    def _size():
        if big.match(request.path):
            return None
        n = request.content_length
        if n and n > config.MAX_REQUEST_BYTES:
            return jsonify({"error": f"too large (max {config.MAX_REQUEST_BYTES // 1024 ** 2} MB)"}), 413
        try:                  # no length given (chunked): Flask 3.1+ stops reading at the limit instead
            request.max_content_length = config.MAX_REQUEST_BYTES
        except AttributeError:
            pass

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