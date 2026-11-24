"""The interviewer's voice made ahead of time, in the background (kept in voicecache, served when the page asks for
the same sentences): a question before it's asked, a reply or a follow-up while the page is still getting the answer."""
import json
import threading

from .. import ai, voice
from . import voicecache


def make(sid, params, text):
    """Make the interviewer's voice for text in the background (kept in voicecache, served when the page asks for the
    same sentences). params = {avatar} (a 3D interviewer: Kokoro here) or {voice} (a Gemini voice), from the page."""
    if isinstance(params, str):
        try:
            params = json.loads(params or "{}")
        except ValueError:
            return
    params = params if isinstance(params, dict) else {}
    avatar, gvoice, k = (params.get("avatar") or "").strip(), (params.get("voice") or "").strip(), voice.kokoro
    if not (text or "").strip() or not ((avatar and k) or gvoice):
        return

    def run():
        for s in voicecache.sentences(text):
            try:
                if avatar and k:
                    voicecache.get(("kokoro", s, avatar), lambda: k.synthesize(s, avatar))
                else:
                    voicecache.get(("gemini", s, gvoice, ""), lambda: ai.tts(s, gvoice, ""))
            except Exception as e:
                print(f"[mock {sid}] couldn't make the voice ahead: {e}", flush=True)
                return
    threading.Thread(target=run, daemon=True).start()
