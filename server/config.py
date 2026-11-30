"""Every setting in one place. Read from the .env next to app.py (it wins over the shell's environment).

Imported first by the server package, so the other modules see the .env values when they load.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent          # the project folder (app.py, templates/, static/)
ENV_PATH = ROOT / ".env"
load_dotenv(ENV_PATH, override=True)


def _float(name, default):
    return float(os.getenv(name, default))


# ---------------------------------------------------------------- web server
PORT = int(os.getenv("PORT", 5050))
MAX_UPLOAD_BYTES = 4 * 1024 ** 3        # whole meeting recordings (video included); streamed to disk
MAX_REQUEST_BYTES = 200 * 1024 ** 2     # every other request (answers, documents, snapshots)
MAX_DOC_BYTES = 20 * 1024 ** 2          # one resume / job description / document: it's read into memory to extract
DB_PATH = ROOT / "interviews.db"
KEPT_DIR = ROOT / "kept_answers"   # recordings of answers waiting for Gemini (services/deferred.py); deleted once graded
BACKUP_DIR = ROOT / "backups"         # daily copies of the database (services/backup.py)
BACKUP_KEEP = int(os.getenv("BACKUP_KEEP", "14"))              # how many copies to keep (0 = no backups)
BACKUP_EVERY_HOURS = int(os.getenv("BACKUP_EVERY_HOURS", "24"))
ANSWER_AUDIO_DIR = ROOT / "answer_audio"   # candidates' answers, to play back (services/answer_audio.py)
# How long answer recordings are kept, in days (0 = not kept). The Links page changes it; this is the starting value.
ANSWER_AUDIO_DAYS = int(os.getenv("ANSWER_AUDIO_DAYS", "30"))
UPLOAD_ACCEPT = ".pdf,.docx,.pptx,.txt,.md,.csv,.json,.html,.htm,.png,.jpg,.jpeg,.webp,.heic"

# ---------------------------------------------------------------- Gemini
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip().strip('"').strip("'")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
AUDIO_MODEL = os.getenv("GEMINI_AUDIO_MODEL", MODEL)
GEMINI_TIMEOUT = _float("GEMINI_TIMEOUT", 90)
INTEGRITY_AUDIO_FLAG = _float("INTEGRITY_AUDIO_FLAG", 60)       # voice integrity scores (0-100) from this up are flagged
INTEGRITY_GEMINI_CHECK = os.getenv("INTEGRITY_GEMINI_CHECK", "1") != "0"   # Gemini double-checks phone / person pictures
INTEGRITY_SAVE_SPOTS = os.getenv("INTEGRITY_SAVE_SPOTS", "0") == "1"   # keep every spot-check picture (to see what the camera saw)
# the camera debugger (for working on the camera checks, not part of the app): the candidate's camera page sends a
# plain frame every INTEGRITY_FRAMES_EVERY s with what the checks made of it, and every picture sent to Gemini is kept
# with its answer, in debug/frames/<interview>/; deleted INTEGRITY_FRAMES_KEEP_H hours after the last one
INTEGRITY_FRAMES = os.getenv("INTEGRITY_FRAMES", "0") == "1"
INTEGRITY_FRAMES_EVERY = max(0.5, _float("INTEGRITY_FRAMES_EVERY", 1))
INTEGRITY_FRAMES_KEEP_H = _float("INTEGRITY_FRAMES_KEEP_H", 1)
INTEGRITY_DEBUG_SNAPS = os.getenv("INTEGRITY_DEBUG_SNAPS", "1") != "0"   # pictures of "maybe a phone" moments too   # seconds one call may take before it's dropped and tried again
# used when the main model is overloaded (503) or rate-limited (429). Comma-separated for more than one;
# default = whichever of flash / flash-lite isn't main
FALLBACK_MODELS = [m.strip() for m in (os.getenv("GEMINI_FALLBACK_MODEL") or (
    "gemini-3.5-flash" if MODEL == "gemini-3.5-flash-lite" else "gemini-3.5-flash-lite")).split(",") if m.strip()]
FALLBACK_MODEL = FALLBACK_MODELS[0]
# text and picture calls try these first (Gemma 4 on the same Gemini API key: its own capacity, so it's free of
# Gemini's "busy" spells); then MODEL and its backups. Audio and PDFs always go to MODEL (Gemma can't hear or read a
# PDF). Empty = Gemini only.
TEXT_MODELS = [m.strip() for m in os.getenv("GEMINI_TEXT_MODEL", "gemma-4-31b-it,gemma-4-26b-a4b-it").split(",")
               if m.strip()]
MAX_CTX_CHARS = int(os.getenv("MAX_DOC_CHARS", 40000))  # per field (JD / company / resume / other); ~10k tokens
# Groq (optional): when GROQ_API_KEY is set, text calls, pictures and single-speaker transcription go to Groq first
# (faster, and no Gemini "busy" waits); Gemini is the fallback, and still does what only it can (server/ai/groq.py).
GROQ_API_KEY = (os.getenv("GROQ_API_KEY") or "").strip().strip('"').strip("'")
# text models, tried in order: each has its own free-plan allowance, so when one is used up the next takes over
GROQ_MODELS = [m.strip() for m in os.getenv("GROQ_MODEL", "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b").split(",")
               if m.strip()]
GROQ_MODEL = GROQ_MODELS[0] if GROQ_MODELS else ""
# live = only calls someone is waiting on during an interview (the reply to an answer, the next question, the coding
# problem, code on a shared screen); background work (notes, coverage, claims, scorecard) stays on Gemini.
# all = every text call.
GROQ_USE = os.getenv("GROQ_USE", "live").strip().lower()
GROQ_CTX_CHARS = int(os.getenv("GROQ_CTX_CHARS", 6000))       # per field (JD / resume / ...) in calls sent to Groq
GROQ_HEAR_CTX_CHARS = int(os.getenv("GROQ_HEAR_CTX_CHARS", 2000))   # ...in the reply to an answer (its rules are long)
GROQ_MAX_OUT = int(os.getenv("GROQ_MAX_OUT", 2500))           # reply tokens allowed (Groq counts them in its limits)
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")   # (Llama 4 Scout was shut down in July 2026)
GROQ_STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
GROQ_STT_LANGUAGE = os.getenv("GROQ_STT_LANGUAGE", "en")     # empty = let Whisper detect it
GROQ_TIMEOUT = _float("GROQ_TIMEOUT", 60)
GROQ_REASONING = os.getenv("GROQ_REASONING", "low")         # gpt-oss reasoning effort: low is fastest
TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
TTS_VOICE = os.getenv("GEMINI_TTS_VOICE", "Kore")
TTS_STYLE = "a warm, professional job interviewer; clear, natural and unhurried"

# ---------------------------------------------------------------- Kokoro (voice of the 3D interviewers)
KOKORO_MODELS_DIR = os.getenv("KOKORO_MODELS_DIR", "models")   # relative paths are inside the project folder
KOKORO_MODEL = os.getenv("KOKORO_MODEL", "")   # empty: picked from the models folder (server/voice/kokoro.py)
AVATAR_SPEED = _float("AVATAR_SPEED", "1.0")
# avatar id -> (default name, default Kokoro voice): the same as the avatar-3d app
AVATARS = {
    "avatarsdk": ("Daniel", "am_michael"),
    "avaturn":   ("Emma", "af_heart"),
    "brunette":  ("Sofia", "af_bella"),
    "mpfb":      ("Grace", "af_sarah"),
}
AVATAR_NAMES = {a: os.getenv(f"NAME_{a.upper()}", n) for a, (n, _) in AVATARS.items()}
AVATAR_VOICES = {a: os.getenv(f"VOICE_{a.upper()}", v) for a, (_, v) in AVATARS.items()}


# ---- Admin login and candidate links (services/access.py) ----
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")     # the admin side (everything but a candidate's own interview)
ADMIN_HOURS = _float("ADMIN_HOURS", 12)              # how long an admin login lasts
SECRET_KEY_PATH = ROOT / ".secret_key"               # signs the login cookies; made on first start. Keep it private.


def secret_key():
    """SECRET_KEY from .env, else a random one kept in .secret_key (made once)."""
    k = os.getenv("SECRET_KEY", "")
    if k:
        return k
    if not SECRET_KEY_PATH.exists():
        import secrets
        SECRET_KEY_PATH.write_text(secrets.token_hex(32))
        try:
            SECRET_KEY_PATH.chmod(0o600)
        except OSError:
            pass
    return SECRET_KEY_PATH.read_text().strip()


def report():
    """One line at startup saying whether the API key was found (and whether the admin password is set)."""
    if not ADMIN_PASSWORD:
        print(f"[config] NO admin password: add a line ADMIN_PASSWORD=... to {ENV_PATH}, or nobody can sign in "
              "to the admin side.")
    k = GEMINI_API_KEY
    if k and "your-key" not in k:
        print(f"[config] Gemini API key loaded ({k[:4]}…{k[-4:]}) from {ENV_PATH}")
    else:
        print(f"[config] NO Gemini API key. Expected a line GEMINI_API_KEY=... in {ENV_PATH} "
              f"(file {'exists' if ENV_PATH.exists() else 'NOT FOUND'})")
    g = GROQ_API_KEY
    if g:
        print(f"[config] Groq API key loaded ({g[:4]}…{g[-4:]}): "
              + ("every text call" if GROQ_USE == "all" else "the interview's live calls (replies, questions, code)")
              + f" and transcription go to Groq ({', '.join(GROQ_MODELS)}; {GROQ_STT_MODEL}); "
              "Gemini does the rest and takes over when Groq is used up", flush=True)
    else:
        print("[config] no Groq API key: everything goes to Gemini (add GROQ_API_KEY=... to .env for faster replies)")

# ---- Bot version: the interviewer joins a meeting as a guest through Attendee (self-hosted in Docker) ----
ATTENDEE_URL = os.getenv("ATTENDEE_URL", "http://localhost:8000").rstrip("/")
ATTENDEE_API_KEY = os.getenv("ATTENDEE_API_KEY", "")
# Public HTTPS address of this app (a tunnel such as `cloudflared tunnel --url http://localhost:5050`).
# Attendee's bot loads the interview page from here. Can also be typed in on the mock page.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")