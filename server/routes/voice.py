"""Text-to-speech for the mock interviewer: Gemini (any avatar) and Kokoro with mouth shapes (3D avatars)."""
import json

from flask import Blueprint, Response, jsonify

from .. import ai, voice
from ..services import voicecache
from .common import body, err

bp = Blueprint("voice", __name__, url_prefix="/api")


@bp.post("/tts")
def tts():
    """JSON {text, voice?, style?} -> audio/wav spoken by the mock interviewer."""
    b = body()
    text = (b.get("text") or "").strip()[:3000]
    if not text:
        return jsonify({"error": "no text"}), 400
    try:
        v, st = b.get("voice") or "", b.get("style") or ""
        return Response(voicecache.get(("gemini", text, v, st), lambda: ai.tts(text, v, st)), mimetype="audio/wav")
    except Exception as e:
        if _offline(e):                  # the internet dropped (not a bug): one line, not a traceback
            print(f"[voice] couldn't reach Google for the Gemini voice ({type(e).__name__}): is the internet down?",
                  flush=True)
            return jsonify({"error": "couldn't reach the voice service (connection problem)"}), 503
        return err(e)


def _offline(e):
    """A network failure anywhere in the exception chain (no connection, TLS cut off, timed out)."""
    while e is not None:
        name = type(e).__name__
        if name in ("ConnectError", "ConnectTimeout", "ReadTimeout", "RemoteProtocolError", "ConnectionError",
                    "SSLError", "SSLEOFError", "TimeoutError", "ConnectionResetError"):
            return True
        e = e.__cause__ or e.__context__
    return False


@bp.post("/tts3d")
def tts3d():
    """JSON {text, avatar} -> WAV in that 3D interviewer's Kokoro voice; mouth shapes in the X-Visemes header."""
    b = body()
    text = (b.get("text") or "").strip()
    if not text:
        return jsonify({"error": "no text"}), 400
    k = voice.kokoro
    if not k:
        return jsonify({"error": "kokoro-onnx not installed"}), 503
    try:
        av = b.get("avatar") or "avatarsdk"
        wav, vis = voicecache.get(("kokoro", text, av), lambda: k.synthesize(text, av))
    except k.VoiceModelMissing as e:
        return jsonify({"error": str(e)}), 503
    except Exception as e:
        return err(e)
    return Response(wav, mimetype="audio/wav", headers={"X-Visemes": json.dumps(vis, separators=(",", ":"))})
