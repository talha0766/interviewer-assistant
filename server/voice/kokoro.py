"""Kokoro on the server, for the 3D interviewers: one sentence -> WAV + timed mouth shapes (visemes).

Adapted from the avatar-3d app (backend/tts.py); visemes.py is copied from it unchanged.
Settings live in server/config.py.
The Kokoro model files are NOT included: drag avatar-3d's models/ folder into this project, or set
KOKORO_MODELS_DIR in .env to wherever they are (e.g. ~/Desktop/avatar-3d/models).

Settings (.env, all optional):
    KOKORO_MODELS_DIR   folder with kokoro-v1.0.int8.onnx + voices-v1.0.bin   (default: ./models)
    KOKORO_MODEL        model file name                                        (default: kokoro-v1.0.int8.onnx)
    AVATAR_SPEED        speaking speed                                         (default: 1.0)
    NAME_AVATARSDK / NAME_AVATURN / NAME_BRUNETTE / NAME_MPFB      what each interviewer calls itself
    VOICE_AVATARSDK / VOICE_AVATURN / VOICE_BRUNETTE / VOICE_MPFB  Kokoro voice for each
"""
from __future__ import annotations

import io
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np

from .. import config
from .visemes import from_timings, visemes

AVATARS = config.AVATARS
NAMES = config.AVATAR_NAMES
VOICES = config.AVATAR_VOICES
SPEED = config.AVATAR_SPEED
MAX_CHARS = 600


def models_dir() -> Path:
    d = Path(config.KOKORO_MODELS_DIR).expanduser()
    return d if d.is_absolute() else config.ROOT / d


# Without KOKORO_MODEL in .env, the first of these found in the models folder is used. kokoro-v1.0.onnx from
# kokoro-onnx's model-files-v1.1 release is preferred: it reports when each sound is spoken (exact lip sync)
# and runs faster on a CPU than the int8 one.
MODEL_CHOICES = ["kokoro-v1.0.onnx", "kokoro-v1.0.int8.onnx", "kokoro-v1.0.fp16.onnx"]


def model_files() -> tuple[Path, Path]:
    d = models_dir()
    name = config.KOKORO_MODEL or next((m for m in MODEL_CHOICES if (d / m).exists()), MODEL_CHOICES[1])
    return d / name, d / "voices-v1.0.bin"


def available() -> bool:
    model, voices = model_files()
    return model.exists() and voices.exists()


class VoiceModelMissing(RuntimeError):
    pass


def to_wav(samples: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())
    return buf.getvalue()


_engine = None
_lock = threading.Lock()   # one sentence at a time, in order


def _get_engine():
    global _engine
    if _engine is None:
        model, voices = model_files()
        if not (model.exists() and voices.exists()):
            raise VoiceModelMissing(f"Kokoro model missing in {model.parent}: drag avatar-3d's models folder into "
                                    "this project, or set KOKORO_MODELS_DIR in .env")
        from kokoro_onnx import Kokoro
        t = time.time()
        _engine = Kokoro(str(model), str(voices))
        print(f"[kokoro] loaded {model.name} in {time.time() - t:.1f}s", flush=True)
    return _engine


def exact_timing(k=None) -> bool:
    """True if the loaded model reports phoneme durations (exact lip sync) rather than us estimating them."""
    k = k or _engine
    return bool(k and getattr(k, "has_timings", False) and hasattr(k, "create_timed"))


# Sounds Kokoro would spell out letter by letter ("Mm-hm" -> "em em aitch em"): said from these phonemes instead.
HUMS = [(re.compile(r"\b(?:m+-?h+m+|m+\s+h+m+)\b", re.I), "mhˈm"),      # mm-hm, mhm, mmhmm, mm hmm
        (re.compile(r"\bu+h-?h+u+h+\b", re.I), "ʌhˈʌ"),                    # uh-huh
        (re.compile(r"\bh+m+\b", re.I), "hˈmː"),                           # hmm
        (re.compile(r"\bm{2,}\b", re.I), "mː"),                           # mm
        (re.compile(r"\bs?h{2,}\b", re.I), "ʃː"),                          # shh (was spelled out)
        (re.compile(r"\byeah\b", re.I), "jˈɛə")]                           # yeah (was "yeh")


def _with_hums(k, text: str) -> str | None:
    """text with a hum in it -> Kokoro phonemes for all of it (the hums from HUMS), else None (say it as text)."""
    spans = sorted(((m.start(), m.end(), ph) for rx, ph in HUMS for m in rx.finditer(text)),
                   key=lambda x: (x[0], -x[1]))               # the longest match at each place wins
    if not spans:
        return None
    out, at = [], 0
    for a, b, ph in spans:
        if a < at:
            continue                                   # overlaps one already taken
        if text[at:a].strip():
            out.append(k.tokenizer.phonemize(text[at:a], lang="en-us") + (" " if text[a - 1].isspace() else ""))
        elif text[at:a]:
            out.append(" ")
        out.append(ph)
        at = b
    if text[at:]:
        rest = text[at:]
        out.append(k.tokenizer.phonemize(rest, lang="en-us") if re.search(r"\w", rest) else rest.strip())
    return "".join(out).strip()


def synthesize(text: str, avatar: str) -> tuple[bytes, dict]:
    """-> (WAV bytes, {"v": shapes, "t": start ms, "d": duration ms})"""
    m = re.match(r"^voice:([a-z]{2}_[a-z]+)$", avatar or "")    # a Kokoro voice by name (the 2D cartoon in a bot)
    voice = m.group(1) if m else (VOICES.get(avatar) or VOICES["avatarsdk"])
    text = text.strip()[:MAX_CHARS]
    with _lock:
        k = _get_engine()
        timed = exact_timing(k)
        try:
            ph = _with_hums(k, text)
        except Exception:
            ph = None
        say, as_ph = (ph, True) if ph else (text, False)
        if timed:   # the model says when each sound is spoken (kokoro-onnx 0.6+ with a model-files-v1.1 model)
            samples, rate, timings = k.create_timed(say, voice=voice, speed=SPEED, lang="en-us", is_phonemes=as_ph)
        else:       # older model: estimate the timing from the audio
            samples, rate = k.create(say, voice=voice, speed=SPEED, lang="en-us", is_phonemes=as_ph)
            try:
                phonemes = ph or k.tokenizer.phonemize(text, lang="en-us")
            except Exception:
                phonemes = ""
    try:
        if timed:
            vis = from_timings(timings)
        else:
            vis = visemes(phonemes, samples, rate) if phonemes else {"v": [], "t": [], "d": []}
    except Exception as e:   # lip sync must never break speech; the avatar then works it out from the text
        print(f"[kokoro] mouth shapes failed ({e!r}); the avatar will work them out from the text", flush=True)
        vis = {"v": [], "t": [], "d": []}
    return to_wav(samples, rate), vis


def warm_up() -> None:
    """Load the model in the background at startup so the first question isn't slow."""
    if not available():
        print(f"[kokoro] no model in {models_dir()}: the 3D interviewers will use the Gemini voice "
              "(drag avatar-3d's models folder into this project for Kokoro + accurate lip sync)", flush=True)
        return
    try:
        synthesize("Hello.", "avatarsdk")
        if exact_timing():
            print("[kokoro] voice ready, exact lip sync (the model reports when each sound is spoken)", flush=True)
        else:
            print("[kokoro] voice ready, estimated lip sync. For exact lip sync: pip install -U kokoro-onnx, then put "
                  f"kokoro-v1.0.onnx from github.com/thewh1teagle/kokoro-onnx/releases (model-files-v1.1) in {models_dir()}; "
                  "see README", flush=True)
    except Exception as e:
        print(f"[kokoro] failed to start: {e!r}", flush=True)
