"""The Gemini client and the one helper every feature uses: prompt + JSON schema -> parsed JSON (Groq first when
GROQ_API_KEY is set, see groq.py)."""
import json
import contextlib
import threading
import time

from google import genai
from google.genai import types

from .. import config
from . import groq

_clients = {}

SYSTEM = (
    "You are an expert technical interviewer and hiring-panel assistant. "
    "Base every judgment strictly on evidence from the resume, job description and transcript. "
    "Never infer or consider age, gender, ethnicity, religion, nationality, disability, accent, or other "
    "protected characteristics. When evidence is insufficient, say so instead of guessing."
)


def client(api_version=None):
    """The Gemini client. api_version="v1beta" for features the stable v1 API doesn't have (text-to-speech)."""
    if api_version not in _clients:
        key = config.GEMINI_API_KEY
        if not key or "your-key" in key:
            raise RuntimeError("No Gemini API key - put GEMINI_API_KEY=... in the .env file next to app.py "
                               "and restart the server")
        http = {"timeout": int(config.GEMINI_TIMEOUT * 1000)}      # a call that hangs gives up (and is retried)
        if api_version:
            http["api_version"] = api_version
        _clients[api_version] = genai.Client(api_key=key, http_options=http)
    return _clients[api_version]


BUSY = (429, 500, 503, 504)          # overloaded, rate-limited or a passing server error: worth another try
WAITS = [0, 1.5, 4, 8, 15]           # seconds before each attempt (about half a minute in all)
HURRY_WAITS = [0, 1.5, 4]            # inside hurry(): someone is waiting live, so give up sooner (the caller has a plan B)
_local = threading.local()


@contextlib.contextmanager
def hurry():
    """Calls in this block (this thread) give up on a busy Gemini after a few seconds instead of half a minute: for a
    candidate waiting on the interviewer's reply, whose answer is kept and graded later instead."""
    old, _local.waits = getattr(_local, "waits", None), HURRY_WAITS
    try:
        yield
    finally:
        _local.waits = old


def _timed_out(e):
    """True for a request that got no answer in GEMINI_TIMEOUT (httpx / httpx2 ReadTimeout, ConnectTimeout, ...)."""
    return isinstance(e, TimeoutError) or any("Timeout" in c.__name__ for c in type(e).__mro__)


class GeminiBusy(RuntimeError):
    """Every model we tried was overloaded. The message is shown to the user as is."""


_refused = set()       # text models that turned a request down as unsupported (not busy): skipped from then on


def models_to_try(model=None):
    """Text and picture calls (no model named): TEXT_MODELS (Gemma) first, then the main model and its backups.
    A named model (audio, PDFs): that one, then the backups. Without repeats."""
    out = []
    first = [m for m in config.TEXT_MODELS if m not in _refused] if model is None else []
    for m in [*first, model or config.MODEL, *config.FALLBACK_MODELS, config.MODEL]:
        if m and m not in out:
            out.append(m)
    return out


def generate(contents, cfg, model=None, label="gemini"):
    """generate_content that rides out busy periods: on 429/5xx it waits a little longer each time and goes round
    the main and backup models (GEMINI_FALLBACK_MODEL, comma-separated for more than one)."""
    models = models_to_try(model)
    last = None
    waits = getattr(_local, "waits", None) or WAITS
    i = k = 0                                         # i = attempt (waits[i] before it), k = which model
    waited = -1                                       # (a refused model's replacement goes at once: no second wait)
    while i < len(waits):
        m = models[k % len(models)]
        if waits[i] and waited != i:
            time.sleep(waits[i])
        waited = i
        try:
            return client().models.generate_content(model=m, contents=contents, config=cfg)
        except Exception as e:
            if isinstance(e, genai.errors.APIError):
                if e.code in (400, 404) and m in config.TEXT_MODELS and len(models) > 1:
                    _refused.add(m)                 # (Gemma doesn't do what this call asks): not again; next model,
                    models = [x for x in models if x != m]   # straight away, without using up an attempt
                    print(f"[{label}] {m} can't do this ({e.code}: {str(getattr(e, 'message', e))[:120]}); "
                          f"using {', '.join(models)}", flush=True)
                    continue
                if e.code not in BUSY:
                    raise
                why = str(e.code)
            elif _timed_out(e):
                why = f"no answer in {config.GEMINI_TIMEOUT:g}s"
            else:
                raise
            last = e
            i += 1; k += 1
            nxt = models[k % len(models)]
            if i < len(waits):
                print(f"[{label}] {m}: {why}; trying {nxt} in {waits[i]:g}s", flush=True)
    code = getattr(last, "code", "timeout")
    raise GeminiBusy(f"Gemini is busy right now ({code}): tried {', '.join(models)} {len(waits)} times. "
                     "This usually passes in a minute or two; please try again.") from last


def set_live(on):
    """Marks this thread's work as live (someone waiting during an interview: see config.GROQ_USE)."""
    _local.live = bool(on)


@contextlib.contextmanager
def live():
    old = getattr(_local, "live", False)
    _local.live = True
    try:
        yield
    finally:
        _local.live = old


def groq_backup(fn, label="gemini"):
    """fn() on Gemini (background work); if Gemini is busy and Groq is set up, fn() once more with Groq first (smaller
    context, see context()) and a short Gemini wait after it. Still busy -> GeminiBusy, as before."""
    try:
        return fn()
    except GeminiBusy:
        if not groq.enabled() or getattr(_local, "live", False):
            raise
        print(f"[{label}] Gemini is busy: trying Groq", flush=True)
        with live(), hurry():
            return fn()


@contextlib.contextmanager
def ctx_chars(n):
    """context() in this block keeps n characters per field (a call with long rules of its own, sent to Groq)."""
    old = getattr(_local, "ctx", None)
    _local.ctx = n
    try:
        yield
    finally:
        _local.ctx = old


def gemini_first(make, label="gemini"):
    """make() builds its prompt and calls call(): run on Gemini first, with the whole resume and JD and a short wait
    (writing questions: Gemini grounds them better, and they're made ahead, so nobody waits on the few seconds);
    if Gemini is busy, once more with Groq first (smaller context) and Gemini after it."""
    was = getattr(_local, "live", False)
    _local.live = False                               # (not live: call() goes to Gemini, context() is full size)
    try:
        with hurry():
            return make()
    except GeminiBusy:
        if not groq.enabled():
            raise
        print(f"[{label}] Gemini is busy: trying Groq", flush=True)
        _local.live = True
        with hurry():
            return make()
    finally:
        _local.live = was


def groq_now():
    """Is this call one for Groq? (a key, and live work unless GROQ_USE=all)"""
    return groq.enabled() and (config.GROQ_USE == "all" or getattr(_local, "live", False))


def _groq_parts(parts):
    """Gemini parts -> (pictures, extra text) for Groq, or None if any part needs Gemini (audio, an uploaded file)."""
    images, text = [], []
    for p in parts or []:
        if isinstance(p, str):
            text.append(p)
            continue
        blob = getattr(p, "inline_data", None)
        if not blob or not (blob.mime_type or "").startswith("image/"):
            return None
        images.append((blob.data, blob.mime_type))
    return images, text


def _groq_first(label, fn):
    """Run fn on Groq; any failure -> None and one log line, so the caller falls back to Gemini."""
    try:
        return fn()
    except groq.GroqSkip:                             # not sent (resting, too big, unavailable): said once already
        return None
    except Exception as e:                            # (GroqBusy, GroqError, or something unexpected)
        print(f"[{label}] Groq didn't answer ({str(e)[:160]}); using Gemini", flush=True)
        return None


def call(prompt, schema, parts=None, model=None):
    """prompt (+ pictures) + JSON schema -> parsed JSON. Groq first when it's set up (text and pictures; not audio,
    which passes model=AUDIO_MODEL), Gemini otherwise or if Groq fails."""
    if groq_now() and model is None:
        split = _groq_parts(parts)
        if split is not None:
            images, extra = split
            out = _groq_first("groq", lambda: groq.chat_json(SYSTEM, "\n\n".join([*extra, prompt]), schema, images))
            if out is not None:
                return out
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        response_mime_type="application/json",
        response_json_schema=schema,
    )
    resp = generate([*(parts or []), prompt], cfg, model)
    return json.loads(resp.text)


def context(s):
    """Shared interview context block from a session row."""
    n = getattr(_local, "ctx", None) or (config.GROQ_CTX_CHARS if groq_now() else config.MAX_CTX_CHARS)   # (Groq's free plan: small requests)
    t = lambda x: (x or "")[:n]
    return (
        f"COMPANY: {s.get('company') or 'n/a'}\n"
        f"ABOUT THE COMPANY:\n{t(s.get('company_info')) or 'n/a'}\n\n"
        f"ROLE: {s.get('role_title') or 'n/a'}\n"
        f"JOB DESCRIPTION:\n{t(s.get('job_description'))}\n\n"
        f"CANDIDATE: {s.get('candidate_name') or 'Candidate'}\n"
        f"RESUME:\n{t(s.get('resume_text'))}\n"
        + (f"\nOTHER CANDIDATE MATERIALS (portfolio, take-home, earlier-round notes):\n{t(s.get('extra_docs'))}\n"
           if s.get("extra_docs") else "")
        + (f"\nEARLIER INTERVIEWS / PRACTICE ROUNDS WITH THIS CANDIDATE (most recent first). Use them to avoid repeating questions "
           "already asked (re-testing a weak area is fine if asked differently), to follow up on their open questions, "
           "weak areas, claims not yet backed up and job requirements left uncovered, and to note progress. Judge THIS interview only on its own "
           f"transcript.\n{t(s['history'])}\n" if s.get("history") else "")
    )


def read_code(data: bytes, mime: str) -> str:
    """Screenshot of a video call (the candidate sharing an editor, or code pasted in the chat) -> that code."""
    text = None
    if groq_now():
        text = _groq_first("read_code", lambda: groq.chat_text(SYSTEM, READ_CODE, images=[(data, mime)]))
    if text is None:
        text = (generate(cfg=None, label="read_code",
                         contents=[types.Part.from_bytes(data=data, mime_type=mime), READ_CODE]).text or "").strip()
    if text.startswith("```"):                       # strip fences if the model added them anyway
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].rstrip()
    return text


READ_CODE = ("This is a screenshot of a video call. The candidate is sharing their screen with code on it, or has "
            "pasted code into the meeting chat. Transcribe that source code exactly, keeping indentation and line "
            "breaks. Ignore line numbers, menus, participant tiles and other text. Output only the code, no "
            "markdown fences or commentary. If there is no code, output nothing.")


def ocr(data: bytes, mime: str) -> str:
    """Read a scanned PDF or an image (resume photo, screenshot of a JD) into plain text."""
    resp = generate(
        cfg=None, label="ocr", model=None if mime.startswith("image/") else config.AUDIO_MODEL,   # (PDFs: Gemini)
        contents=[types.Part.from_bytes(data=data, mime_type=mime),
                  "Transcribe all text in this document faithfully, preserving headings, bullet points and "
                  "table rows (use ' | ' between cells). Output only the text, no commentary."],
    )
    return (resp.text or "").strip()
