"""Gemini text-to-speech for the mock interviewer (any avatar)."""
import functools
import io
import wave

from google.genai import errors, types

from .. import config
from .client import client


# ---------------------------------------------------------------- 10. text-to-speech for the mock interviewer
def _wav(pcm: bytes, rate=24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


@functools.lru_cache(maxsize=64)  # repeats / retries of the same question cost nothing
def tts(text: str, voice: str = "", style: str = "") -> bytes:
    """Speak `text` with a Gemini TTS voice. Returns WAV bytes (24 kHz mono 16-bit).

    Text-to-speech only exists in the v1beta API (the SDK's default v1 rejects speechConfig / speechMetadata),
    so it uses its own v1beta client. The Gemini 3.8 TTS request shape is tried first, then the older one."""
    voice, style = voice or config.TTS_VOICE, style or config.TTS_STYLE
    gem = client("v1beta").models
    try:
        resp = gem.generate_content(
            model=config.TTS_MODEL,
            contents=[{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": style}}]}],
            config={"response_modalities": ["AUDIO"], "speech_config": {"voice_config": {"voice": voice}}},
        )
    except (TypeError, ValueError, errors.ClientError) as e:
        if isinstance(e, errors.ClientError) and e.code != 400:
            raise                         # key, quota or permission problem: the older shape won't help
        resp = gem.generate_content(      # older SDK or model: style in the text, prebuilt voice
            model=config.TTS_MODEL, contents=f"Say this as {style}: {text}" if style else text,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)))),
        )
    data = resp.candidates[0].content.parts[0].inline_data.data
    return data if data[:4] == b"RIFF" else _wav(data)  # 3.8 models send WAV; older ones raw PCM
