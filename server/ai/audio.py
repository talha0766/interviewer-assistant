"""Audio: convert/split with ffmpeg, then transcribe with speaker labels."""
import difflib
import os
import re
import subprocess
import tempfile

from google.genai import types

from .. import config
from . import groq
from .client import call, client
from .schemas import SEGMENTS


# ---------------------------------------------------------------- 3+4. transcription + speaker ID
def to_flac(data: bytes, suffix=".webm") -> bytes:
    """Browser MediaRecorder gives webm/opus, which Gemini doesn't list as supported; convert to 16k mono FLAC."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + suffix), os.path.join(d, "out.flac")
        with open(src, "wb") as f:
            f.write(data)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "16000", dst], check=True)
        with open(dst, "rb") as f:
            return f.read()


def split_audio(path: str, out_dir: str, seconds: int = 600):
    """Long recording (audio or video, any format ffmpeg reads) -> list of (offset_sec, flac_path),
    16 kHz mono parts of `seconds` each (~10-15 MB per 10 min, small enough to send inline)."""
    pattern = os.path.join(out_dir, "part_%04d.flac")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000",
                    "-f", "segment", "-segment_time", str(seconds), "-reset_timestamps", "1", pattern], check=True)
    parts = sorted(f for f in os.listdir(out_dir) if f.startswith("part_"))
    return [(i * seconds, os.path.join(out_dir, f)) for i, f in enumerate(parts)]


def transcribe(session, audio: bytes, mime: str, source: str, recent_transcript="", keep_fillers=False):
    """
    source:
      'mic'  -> only the interviewer's microphone (online interview)  => every word is the Interviewer
      'tab'  -> meeting-tab audio (Meet/Zoom/Teams in browser)          => the Candidate (remote side)
      'room' -> a single mic / uploaded recording with both people       => diarize by content
      'candidate' -> mock interview: the person practising answers into their mic => every word is the Candidate
    keep_fillers: keep filler words, each in braces ({um}, {you know}), for delivery feedback
    """
    if source in WHO and groq.enabled() and len(audio) < 24 * 1024 * 1024:
        try:
            return whisper(session, audio, mime, WHO[source], recent_transcript, keep_fillers)
        except groq.GroqSkip:
            pass
        except Exception as e:
            print(f"[transcribe] Groq didn't answer ({str(e)[:160]}); using Gemini", flush=True)
    prompt = transcribe_prompt(session, source, recent_transcript, keep_fillers)
    if len(audio) > 18 * 1024 * 1024:  # large uploaded recordings go through the Files API
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as f:
            f.write(audio)
        part = client().files.upload(file=f.name, config={"mime_type": mime})
        os.unlink(f.name)
    else:
        part = types.Part.from_bytes(data=audio, mime_type=mime)
    return call(prompt, SEGMENTS, parts=[part], model=config.AUDIO_MODEL)["segments"]


WHO = {"mic": "Interviewer", "tab": "Candidate", "candidate": "Candidate"}   # one speaker: Whisper can do it ("room": Gemini)
EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/wav": "wav",
       "audio/x-wav": "wav", "video/webm": "webm", "video/mp4": "mp4"}


def to_wav(data: bytes, suffix=".flac") -> bytes:
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + suffix), os.path.join(d, "out.wav")
        with open(src, "wb") as f:
            f.write(data)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "16000", dst], check=True)
        with open(dst, "rb") as f:
            return f.read()


_NOT_TERMS = {"the", "and", "for", "with", "experience", "education", "skills", "summary", "projects", "project", "work",
              "university", "bachelor", "master", "degree", "present", "responsibilities", "requirements", "about", "role",
              "team", "company", "we", "you", "our", "your", "this", "that", "will", "must", "nice", "have", "years",
              "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
              "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}


def tech_terms(session, limit=30):
    """Names of tools and technologies in the resume and JD (Flask, FastAPI, PostgreSQL, LLM, Pinecone...), most
    mentioned first: Whisper is told them so it spells them right ("Flask", not "flash")."""
    text = " ".join(str(session.get(k) or "") for k in ("job_description", "resume_text", "extra_docs"))
    counts = {}
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9+#.\-]*[A-Za-z0-9+#]", text):
        w = m.group().rstrip(".")
        if len(w) < 2 or w.lower() in _NOT_TERMS or not (any(c.isupper() for c in w) or re.search(r"[0-9+#]", w)):
            continue
        before = text[max(0, m.start() - 3):m.start()]
        if w[0].isupper() and w[1:].islower() and (not before.strip() or re.search(r"[.!?•\-*\n]\s*$", before)):
            continue                                   # (a capital only because it starts a sentence or a bullet)
        if w.isupper() and len(w) > 6:               # (a heading in capitals, not an acronym)
            continue
        counts[w] = counts.get(w, 0) + 1
    out, seen = [], set()
    for w, _ in sorted(counts.items(), key=lambda kv: -kv[1]):
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return out[:limit]


# words every coding answer uses but no resume lists ("if statement" came out as "iff station", "try/except" as "try a step")
CODE_WORDS = "if statement, else, try/except, regex, rstrip, strip, list comprehension, for loop, return, None"


def whisper(session, audio: bytes, mime: str, speaker: str, recent_transcript="", keep_fillers=False):
    """One speaker's audio -> segments like Gemini's ({speaker, start_sec, text}), through Groq's Whisper. Its prompt
    carries the names and technical terms (spelling) and the last thing said (context)."""
    ext = EXT.get((mime or "").split(";")[0])
    if not ext or ext == "webm":                     # FLAC and anything else: Groq's list doesn't include it. And the
        # browser's webm: a recording that began before she stopped (cutting in) or was read mid-way (a short remark)
        # has no proper length in its header, and Groq refused it ("Audio file is too short") though it held 2 s
        audio, ext = to_wav(audio, "." + ((mime or "x/flac").split("/")[-1].split(";")[0] or "flac")), "wav"
    names = ", ".join(filter(None, [session.get("candidate_name"), session.get("role_title"), session.get("company")]))
    # the last thing said (usually the question) FIRST: Groq keeps 600 characters of the prompt, and at the end it was
    # cut off ("asynchronous polling" in the question, "isometric polling" in the answer)
    last = re.sub(r"\[[\d:#\s]+\]|\b(Interviewer|Candidate):", " ", recent_transcript or "")
    hint = ". ".join(filter(None, [" ".join(last.split()[-30:]), names, ", ".join(tech_terms(session)), CODE_WORDS]))
    segs = groq.transcribe(audio, "clip." + ext, hint, keep_fillers)
    segs = [s for s in segs if not _echo(s["text"], _theirs(recent_transcript))]
    for s in segs:
        s["text"] = collapse_repeats(s["text"])
    # (no letters or digits: "." for a stretch of silence or typing, twice in the transcript)
    return [{"speaker": speaker, "start_sec": s["start"], "end_sec": s["end"], "text": s["text"]} for s in segs
            if re.search(r"[A-Za-z0-9]", s["text"] or "")]


def _theirs(recent):
    """What the interviewer said (the echo check compares with that only: the candidate saying "I guess, that's it"
    twice was dropped the second time as an echo of their own words)."""
    lines = [m.group(1) for l in (recent or "").splitlines()
             if (m := re.match(r"^\s*(?:\[[^\]]*\]\s*)?interviewer:\s*(.*)$", l, re.I))]
    return " ".join(lines)


REPEATS = 3                # a phrase this many times in a row: Whisper looping over unclear audio


def collapse_repeats(text):
    """ "It's not easy. It's not easy. It's not easy. It's not easy." and "the... the... the... the..." (Whisper
    looping over unclear or quiet audio) -> said once. A phrase of 1-8 words repeated 3+ times in a row is kept once;
    twice stays (people do repeat themselves)."""
    words = (text or "").split()
    norm = [re.sub(r"[^a-z0-9']+", "", w.lower()) for w in words]
    out, i, changed = [], 0, False
    while i < len(words):
        for n in range(1, 9):                       # (the shortest repeating phrase: "the" not "the the")
            if not all(norm[i:i + n]) or i + n * REPEATS > len(words):
                continue
            k = 1
            while norm[i + k * n:i + (k + 1) * n] == norm[i:i + n]:
                k += 1
            if k >= REPEATS:
                out += words[i:i + n]; i += k * n; changed = True
                break
        else:
            out.append(words[i]); i += 1
    if changed:
        print(f"[whisper] said once what came back {REPEATS}+ times in a row: {text[:80]!r}", flush=True)
    return " ".join(out)


ECHO_MIN_WORDS = 4         # ("The full description and", 4 words of the question, came back as an answer)


def _echo(text, recent):
    """Whisper writes out its own prompt over silence: the end of the recent transcript (the interviewer's question)
    came back as the candidate's last line ("Could you please walk me through the architecture and the challenges you
    faced?"). A piece that matches a stretch of what was just said, word for word or nearly, is dropped."""
    words = re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower().replace("{", "").replace("}", "")).split()
    tail = re.sub(r"[^a-z0-9' ]+", " ", " ".join((recent or "").split()[-60:]).lower()).split()
    if len(words) < ECHO_MIN_WORDS or len(tail) < ECHO_MIN_WORDS:
        return False
    n = len(words)
    best = max(difflib.SequenceMatcher(None, words, tail[i:i + n]).ratio() for i in range(0, max(1, len(tail) - n + 1)))
    if best >= 0.85:
        print(f"[whisper] dropped a piece that repeats what was just said (its prompt, written out over silence): "
              f"{text[:80]!r}", flush=True)
        return True
    return False


def transcribe_prompt(session, source: str, recent_transcript="", keep_fillers=False) -> str:
    """The transcription instructions (also used by hear.hear_and_grade, which transcribes and grades in one call)."""
    if source == "mic":
        who = "All speech in this clip is from the Interviewer."
    elif source == "candidate":
        who = ("The Candidate is answering an interview question into their microphone (the interviewer is an AI voice "
               "and is not in this clip). Transcribe ONLY the Candidate: the main voice, close to the microphone. Leave "
               "out background voices (other people talking in the room, a TV, a video, a phone call nearby) and noises, "
               "even when you can make out the words. If only background speech is audible, return an empty list.")
    elif source == "tab":
        who = ("This clip is the remote side of a video call; label speech as Candidate unless it is clearly "
               "someone else (e.g. a co-interviewer introducing themselves -> Interviewer, or 'Other').")
    else:
        who = ("Two or more people are speaking. Identify who is the Interviewer (asks questions, explains the "
               "process, steers) and who is the Candidate (answers, describes their experience). "
               "Use the recent transcript to keep labels consistent.")
    prompt = (
        ("Transcribe this interview audio clip exactly as spoken, INCLUDING filler words and false starts. Wrap "
           "each filler in braces: {um}, {uh}, {er}, {you know}, {I mean}, {sort of}, and {like} / {basically} / "
           "{actually} / {so} only when used as a filler, not for their meaning. A repeated false start too: "
           "'we {we} built'. " if keep_fillers else "Transcribe this interview audio clip verbatim (drop filler like 'um'). ")
        + f"{who}\n"
        f"Candidate name: {session.get('candidate_name')}. Role: {session.get('role_title')}.\n"
        "Split into segments at speaker changes or sentence boundaries; start_sec is seconds from the start "
        "of THIS clip. Use correct spelling for technical terms that appear in the resume/JD. "
        "If the clip has no intelligible speech, return an empty list.\n\n"
        f"Recent transcript for context (do NOT repeat it):\n{recent_transcript[-2000:] or '(none)'}\n\n"
        f"Technical vocabulary hints: {(session.get('job_description') or '')[:1500]}"
    )
    return prompt