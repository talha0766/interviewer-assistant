"""Delivery feedback for spoken mock-interview answers: speaking pace, filler words and pauses.

Gemini transcribes the answer verbatim with fillers in braces ({um}, {you know}, {like} when it's a filler),
so it decides when "like" or "actually" is a filler. Pace and pauses come from the audio itself."""
import re
import subprocess
from collections import Counter

RATE = 16000
FRAME = 0.05                  # seconds per loudness frame
PAUSE = 1.0                   # silence this long inside an answer counts as a pause
LONG_PAUSE = 2.5
PACE = (110, 170)             # comfortable interview pace, words a minute
FILLER_RE = re.compile(r"\{([^{}]{1,40})\}")


def strip_fillers(text):
    """'{um} so we {you know} used Kafka' -> 'so we used Kafka'."""
    return re.sub(r"\s{2,}", " ", FILLER_RE.sub("", text)).strip()


def fillers(text):
    return Counter(re.sub(r"[^\w' ]", "", m.lower()).strip() for m in FILLER_RE.findall(text))


def decode(data, ext=".webm"):
    """Any audio -> 16 kHz mono 16-bit samples (ffmpeg)."""
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"],
                         input=data, capture_output=True, check=True)
    return out.stdout


def _loudness(pcm):
    """RMS per 50 ms frame, 0..1."""
    n = int(RATE * FRAME)
    try:
        import numpy as np
        a = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        a = a[: len(a) // n * n].reshape(-1, n)
        return np.sqrt((a * a).mean(axis=1)).tolist() if len(a) else []
    except ImportError:   # numpy comes with Kokoro; this is the slow fallback
        import array
        a = array.array("h"); a.frombytes(pcm[: len(pcm) // 2 * 2])
        return [(sum(x * x for x in a[i:i + n]) / n) ** 0.5 / 32768 for i in range(0, len(a) - n + 1, n)]


def _speech_runs(levels):
    """Frames that are speech: louder than both a floor and 3x the room's noise level."""
    if not levels:
        return []
    quiet = sorted(levels)[len(levels) // 5]          # 20th percentile = background noise
    thr = max(0.012, quiet * 3)
    return [lv > thr for lv in levels]


def analyze(audio, ext, verbatim_text, latency=None):
    """-> delivery metrics + short tips for one spoken answer (None if there's too little speech)."""
    speech = _speech_runs(_loudness(decode(audio, ext)))
    if sum(speech) * FRAME < 2:
        return None
    first = speech.index(True)
    last = len(speech) - 1 - speech[::-1].index(True)
    span = (last - first + 1) * FRAME
    pauses, run = [], 0
    for s in speech[first:last + 1]:
        if s:
            if run * FRAME >= PAUSE:
                pauses.append(run * FRAME)
            run = 0
        else:
            run += 1
    words = len(strip_fillers(verbatim_text).split())
    fc = fillers(verbatim_text)
    n_fill = sum(fc.values())
    d = {
        "words": words,
        "speaking_sec": round(span, 1),
        "wpm": round(words / (span / 60)) if span > 3 else None,
        "fillers": dict(fc.most_common(6)),
        "filler_count": n_fill,
        "fillers_per_min": round(n_fill / (span / 60), 1) if span > 3 else 0,
        "pauses": len(pauses),
        "long_pauses": sum(p >= LONG_PAUSE for p in pauses),
        "longest_pause": round(max(pauses), 1) if pauses else 0,
        "latency": latency,
    }
    d["tips"] = tips(d)
    return d


def tips(d, answers=1):
    """answers > 1: d sums several answers (long pauses are the total; a tip when about one an answer or more)."""
    out = []
    wpm = d.get("wpm")
    if wpm and wpm > PACE[1]:
        out.append(f"Quite fast ({wpm} words a minute). Slow down to about 130-160, especially on the key points.")
    elif wpm and wpm < PACE[0]:
        out.append(f"A little slow ({wpm} words a minute). Aim for about 130-160 so the answer keeps momentum.")
    if d.get("fillers_per_min", 0) > 4:
        top = ", ".join(f'"{k}"' for k in list(d["fillers"])[:3])
        out.append(f"Lots of filler words ({d['filler_count']}, mostly {top}). A short silent pause sounds more confident.")
    elif d.get("fillers_per_min", 0) > 2:
        out.append(f"Some filler words ({d['filler_count']}). Try replacing them with a brief pause.")
    lp = d.get("long_pauses", 0)
    if (lp >= 2 if answers <= 1 else lp >= answers):
        out.append(f"{lp} long pauses (over {LONG_PAUSE:g} s)" + (f" across {answers} answers" if answers > 1 else "")
                   + ". If you need to think, say so: \"let me think about that for a second\".")
    lat = d.get("latency")
    if lat and lat > 8:
        out.append(f"You took {lat:g} s to start. It's fine to buy time out loud, or to restate the question first.")
    return out


def rating(d):
    """Overall: good / ok / work_on (for the chip colour)."""
    bad = sum([bool(d.get("wpm") and not PACE[0] <= d["wpm"] <= PACE[1]), d.get("fillers_per_min", 0) > 4,
               d.get("long_pauses", 0) >= 2])
    return "good" if not d.get("tips") else "ok" if bad <= 1 else "work_on"


def session_summary(questions):
    """Across the latest spoken attempt of every question: average pace, fillers, pauses, start time, tips."""
    # (not the coding problem: typing in silence between remarks isn't a slow pace or long pauses)
    ds = [a["delivery"] for q in questions if not q.get("coding")
          for a in (q.get("attempts") or [])[-1:] if a.get("delivery")]
    if not ds:
        return None
    secs = sum(d["speaking_sec"] for d in ds) or 1
    fc = Counter()
    for d in ds:
        fc.update(d["fillers"])
    lat = [d["latency"] for d in ds if d.get("latency") is not None]
    out = {
        "answers": len(ds),
        "wpm": round(sum(d["words"] for d in ds) / (secs / 60)),
        "fillers": dict(fc.most_common(6)),
        "filler_count": sum(fc.values()),
        "fillers_per_min": round(sum(fc.values()) / (secs / 60), 1),
        "long_pauses": sum(d["long_pauses"] for d in ds),
        "latency": round(sum(lat) / len(lat), 1) if lat else None,
    }
    out["tips"] = tips(out, answers=len(ds))
    out["rating"] = rating(out)
    return out
