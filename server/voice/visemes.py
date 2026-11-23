"""Turn a spoken sentence into timed mouth shapes ("visemes") for the TalkingHead avatars.

Kokoro gives us the sentence as phonemes (e.g. "Would you like" -> "wʊd juː lˈaɪk"). Each sound gets
one of the 15 standard Oculus mouth shapes that the avatars have built in:

    sil (silence)  PP (p b m)  FF (f v)  TH (th)  DD (t d)  kk (k g)  CH (ch j sh)  SS (s z)
    nn (n l)  RR (r)  aa (ah)  E (eh)  I (ee)  O (oh)  U (oo)

Timing: the standard English Kokoro model doesn't report when each sound happens, so we estimate it:
find where speech actually is in the audio (start, end and the pauses at commas), then spread the
sounds across each stretch of speech in proportion to how long each kind of sound usually lasts
(vowels longer than consonants, stressed vowels longer still).

Output: {"v": [shape, ...], "t": [start_ms, ...], "d": [duration_ms, ...]} - TalkingHead blends
each shape in and out around its slot, so no smoothing is needed here.
"""
from __future__ import annotations

import numpy as np

# sound -> [(shape, relative duration)]. shape None = no visible shape of its own (h, glottal stop).
_DIPHTHONGS = {
    "aɪ": [("aa", 0.75), ("I", 0.5)],    # "eye", "like"
    "aʊ": [("aa", 0.75), ("U", 0.5)],    # "how", "now"
    "eɪ": [("E", 0.7), ("I", 0.45)],     # "day", "say"
    "oʊ": [("O", 0.75), ("U", 0.45)],    # "go", "hello"
    "ɔɪ": [("O", 0.7), ("I", 0.45)],     # "boy"
    "dʒ": [("CH", 0.9)],                 # "judge"
    "tʃ": [("CH", 0.9)],                 # "church"
}
_SINGLE = {
    "p": ("PP", 0.7), "b": ("PP", 0.7), "m": ("PP", 0.75),
    "f": ("FF", 0.8), "v": ("FF", 0.7),
    "θ": ("TH", 0.7), "ð": ("TH", 0.5),
    "t": ("DD", 0.55), "d": ("DD", 0.5), "ɾ": ("DD", 0.35),
    "k": ("kk", 0.6), "ɡ": ("kk", 0.55), "g": ("kk", 0.55), "ŋ": ("kk", 0.6),
    "ʃ": ("CH", 0.9), "ʒ": ("CH", 0.8),
    "s": ("SS", 0.85), "z": ("SS", 0.7),
    "n": ("nn", 0.6), "l": ("nn", 0.6),
    "ɹ": ("RR", 0.55), "w": ("U", 0.6), "j": ("I", 0.45),
    "h": (None, 0.5), "ʔ": (None, 0.3),
    # vowels
    "ɑ": ("aa", 1.1), "a": ("aa", 1.0), "æ": ("aa", 1.0), "ʌ": ("aa", 0.85), "ɐ": ("aa", 0.7),
    "ɛ": ("E", 0.9), "e": ("E", 0.9), "ɜ": ("E", 0.95), "ə": ("E", 0.55), "ᵻ": ("E", 0.5),
    "ɚ": ("RR", 0.7), "ɪ": ("I", 0.7), "i": ("I", 0.95), "ʊ": ("U", 0.75), "u": ("U", 1.0),
    "o": ("O", 1.0), "ɔ": ("O", 1.0), "ɒ": ("O", 1.0),
}
_VOWEL_START = set("ɑaæʌɐɛeɜəɚᵻɪiʊuoɔɒ")
_CLAUSE = set(",;:—–")
_END = set(".!?…")
SILENCE = "sil"


def phoneme_units(phonemes: str) -> list[tuple[str | None, float, bool]]:
    """phoneme string -> [(shape, weight, is_clause_pause)], in order."""
    units: list[tuple[str | None, float, bool]] = []
    i, stress = 0, 1.0
    while i < len(phonemes):
        ch = phonemes[i]
        if ch == "ˈ":
            stress = 1.25; i += 1; continue
        if ch == "ˌ":
            stress = 1.1; i += 1; continue
        if ch == " ":
            units.append((None, 0.12, False)); i += 1; continue
        if ch in _CLAUSE:
            units.append((SILENCE, 1.6, True)); i += 1; continue
        if ch in _END:
            units.append((SILENCE, 1.0, False)); i += 1; continue
        parts, step = _DIPHTHONGS.get(phonemes[i:i + 2]), 2
        if parts is None:
            single = _SINGLE.get(ch)
            parts, step = ([single] if single else [(None, 0.4)]), 1
        long = phonemes[i + step:i + step + 1] == "ː"
        is_vowel = ch in _VOWEL_START
        for shape, w in parts:
            if is_vowel:
                w *= stress
            if long:
                w *= 1.4
            units.append((shape, w, False))
        if is_vowel:
            stress = 1.0
        i += step + (1 if long else 0)
    return units


def speech_spans(audio: np.ndarray, rate: int, min_gap: float = 0.09) -> list[tuple[float, float]]:
    """Where in the audio someone is actually speaking: [(start_s, end_s), ...] split at pauses."""
    hop = int(rate * 0.01)
    if len(audio) < hop:
        return [(0.0, len(audio) / rate)]
    frames = audio[: len(audio) // hop * hop].reshape(-1, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    idx = np.flatnonzero(rms > max(rms.max() * 0.06, 1e-4))
    if not len(idx):
        return [(0.0, len(audio) / rate)]
    spans, start, prev = [], idx[0], idx[0]
    for f in idx[1:]:
        if (f - prev) * 0.01 >= min_gap:
            spans.append((start * 0.01, (prev + 1) * 0.01))
            start = f
        prev = f
    spans.append((start * 0.01, (prev + 1) * 0.01))
    return spans


def _layout(units, t0: float, t1: float, out: list) -> None:
    """Spread units over [t0, t1] by weight: appends (start, duration, shape)."""
    total = sum(u[1] for u in units) or 1.0
    t = t0
    for shape, w, _ in units:
        d = (t1 - t0) * w / total
        out.append((t, d, shape))
        t += d


def visemes(phonemes: str, audio: np.ndarray, rate: int) -> dict:
    units = phoneme_units(phonemes)
    spans = speech_spans(audio, rate)
    raw: list[tuple[float, float, str | None]] = []

    # Split at commas etc. If the audio has the same number of pauses, give each clause its own stretch
    # of speech (keeps timing locked to the real pauses); otherwise spread over the whole spoken part.
    clauses, cur = [], []
    for u in units:
        if u[2]:
            clauses.append(cur); cur = []
        else:
            cur.append(u)
    clauses.append(cur)
    clauses = [c for c in clauses if any(u[0] not in (None, SILENCE) for u in c)]
    if clauses and len(clauses) == len(spans):
        for c, (a, b) in zip(clauses, spans):
            _layout(c, a, b, raw)
    else:
        _layout([u for u in units if not u[2]], spans[0][0], spans[-1][1], raw)

    # Sounds with no shape stretch the previous one; silence just leaves the mouth to relax.
    out: list[list] = []   # [start, duration, shape]
    for t, d, shape in raw:
        if shape is None:
            if out:
                out[-1][1] += d
            continue
        if shape == SILENCE:
            continue
        if out and out[-1][2] == shape and abs(out[-1][0] + out[-1][1] - t) < 1e-6:
            out[-1][1] += d          # same shape twice in a row: one longer shape
            continue
        out.append([t, d, shape])
    return {
        "v": [s for _, _, s in out],
        "t": [int(round(t * 1000)) for t, _, _ in out],
        "d": [max(20, int(round(d * 1000))) for _, d, _ in out],
    }


# ---------------------------------------------------------------- exact timing (models that report durations)
_MARKS_BEFORE = set("ˈˌ")     # stress: belongs to the sound after it
_MARKS_AFTER = set("ːˑ")      # length: belongs to the sound before it
_AFFRICATES = {("d", "ʒ"), ("t", "ʃ")}   # "judge", "church": one CH shape
START_SHIFT = 0.010            # show each shape 10 ms early, as HeadTTS does (the eye sees lips before the ear hears)


def from_timings(timings) -> dict:
    """Mouth shapes from the model's own phoneme timings (kokoro-onnx create_timed: .phoneme .start .end, seconds).

    Same shapes as visemes(), but every sound starts and ends where the model actually put it, so nothing has
    to be estimated. Spaces and punctuation get no shape (the mouth relaxes on its own in longer pauses)."""
    items = [(t.phoneme, float(t.start), float(t.end)) for t in timings]
    out: list[list] = []   # [start, end, shape]
    pending_start = None   # a stress mark's start, given to the next sound
    prev = ""
    for ch, a, b in items:
        if ch in _MARKS_BEFORE:
            pending_start = a if pending_start is None else pending_start
            continue
        if ch in _MARKS_AFTER:
            if out:
                out[-1][1] = b
            continue
        if (prev, ch) in _AFFRICATES and out and out[-1][2] == "DD":
            out[-1][1], out[-1][2] = b, "CH"
            prev = ch
            continue
        prev = ch
        shape = _SINGLE.get(ch, (None,))[0]
        if pending_start is not None and shape is not None:
            a, pending_start = pending_start, None
        if shape is None:
            # h / glottal stop: keeps the previous shape a little longer; spaces, punctuation: nothing
            if ch in ("h", "ʔ") and out and abs(out[-1][1] - a) < 0.03:
                out[-1][1] = b
            pending_start = None if ch in _END or ch in _CLAUSE else pending_start
            continue
        if out and out[-1][2] == shape and abs(out[-1][1] - a) < 0.03:
            out[-1][1] = b       # same shape twice in a row: one longer shape
            continue
        out.append([a, b, shape])
    return {
        "v": [s for _, _, s in out],
        "t": [max(0, int(round((a - START_SHIFT) * 1000))) for a, _, _ in out],
        "d": [max(20, int(round((b - a) * 1000))) for a, b, _ in out],
    }
