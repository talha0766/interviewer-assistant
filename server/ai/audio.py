"""Audio: convert/split with ffmpeg, then transcribe with speaker labels."""
import os
import subprocess
import tempfile

from google.genai import types

from .. import config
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
    prompt = transcribe_prompt(session, source, recent_transcript, keep_fillers)
    if len(audio) > 18 * 1024 * 1024:  # large uploaded recordings go through the Files API
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as f:
            f.write(audio)
        part = client().files.upload(file=f.name, config={"mime_type": mime})
        os.unlink(f.name)
    else:
        part = types.Part.from_bytes(data=audio, mime_type=mime)
    return call(prompt, SEGMENTS, parts=[part], model=config.AUDIO_MODEL)["segments"]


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
