"""Interview Assistant. Run: python app.py  ->  http://localhost:5050

The code lives in the server/ package (back end) and static/js/ (front end); see README.md."""
import logging
import os
import threading

from server import config, create_app, voice
from server.services import answer_audio, backup, deferred

app = create_app()


class _Quiet(logging.Filter):
    """Hide the access-log lines for the interviewer's 'say' pings (the conversation itself is printed instead) and
    for the background polling that succeeds (integrity checks, controls relay, MediaPipe files). Errors still show."""
    POLLS = ("/api/integrity/", "/remote/state", "/mp/")

    def filter(self, record):
        msg = record.getMessage()
        if "/say HTTP" in msg:
            return False
        return not (any(p in msg for p in self.POLLS) and ('" 200' in msg or '" 204' in msg or '" 304' in msg))


logging.getLogger("werkzeug").addFilter(_Quiet())

# DEBUG=1 in .env: Flask's debugger and auto-reload, for working on the code on your own machine only. Off by default:
# the debugger must never be reachable through the tunnel, and auto-reload restarts the server whenever a file
# changes, which ends interviews in progress and loses answers still waiting for Gemini (services/deferred.py).
# HOST: 0.0.0.0 (default) also serves other devices on your network and the meeting bot's Docker container;
# 127.0.0.1 keeps it to this computer (the tunnel still works).
DEBUG = os.getenv("DEBUG", "0") == "1"
HOST = os.getenv("HOST", "0.0.0.0")

if __name__ == "__main__":
    serving = not DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true"   # with auto-reload: its serving process only
    if voice.kokoro and serving:
        threading.Thread(target=voice.kokoro.warm_up, daemon=True).start()
    if serving:
        deferred.resume(app)      # answers kept while Gemini was busy that the last run didn't get to grade
        answer_audio.start_sweeping()   # answer recordings past the keep time (Links page) are deleted
        backup.start()                  # a daily copy of the database in backups/
    if DEBUG:
        print("[config] DEBUG=1: debugger and auto-reload are on. Don't send candidates links while it is.", flush=True)
    app.run(host=HOST, port=config.PORT, debug=DEBUG, threaded=True)
