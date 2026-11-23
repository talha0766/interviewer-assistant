"""Interview Assistant. Run: python app.py  ->  http://localhost:5050

The code lives in the server/ package (back end) and static/js/ (front end); see README.md."""
import logging
import os
import threading

from server import config, create_app, voice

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

if __name__ == "__main__":
    if voice.kokoro and os.environ.get("WERKZEUG_RUN_MAIN") == "true":  # the debug reloader's serving process only
        threading.Thread(target=voice.kokoro.warm_up, daemon=True).start()
    app.run(host="0.0.0.0", port=config.PORT, debug=True, threaded=True)
