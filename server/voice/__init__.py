"""Interviewer voices on the server.

    gemini_tts   -> server.ai.tts (any interviewer; WAV)
    kokoro       -> 3D interviewers: WAV + timed mouth shapes. Optional: needs  pip install kokoro-onnx numpy
"""
try:
    from . import kokoro
except ImportError as _e:  # numpy / kokoro-onnx not installed: the 3D interviewers use the Gemini voice
    kokoro = None
    print(f"[kokoro] not installed ({_e.name}): the 3D interviewers will use the Gemini voice", flush=True)

from .. import config


def interviewer_names():
    return dict(config.AVATAR_NAMES)


def kokoro_ready():
    return bool(kokoro and kokoro.available())
