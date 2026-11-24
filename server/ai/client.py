"""The Gemini client and the one helper every feature uses: prompt + JSON schema -> parsed JSON."""
import json
import time

from google import genai
from google.genai import types

from .. import config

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


def _timed_out(e):
    """True for a request that got no answer in GEMINI_TIMEOUT (httpx / httpx2 ReadTimeout, ConnectTimeout, ...)."""
    return isinstance(e, TimeoutError) or any("Timeout" in c.__name__ for c in type(e).__mro__)


class GeminiBusy(RuntimeError):
    """Every model we tried was overloaded. The message is shown to the user as is."""


def models_to_try(model=None):
    """Main model first, then the backups, without repeats."""
    out = []
    for m in [model or config.MODEL, *config.FALLBACK_MODELS, config.MODEL]:
        if m and m not in out:
            out.append(m)
    return out


def generate(contents, cfg, model=None, label="gemini"):
    """generate_content that rides out busy periods: on 429/5xx it waits a little longer each time and goes round
    the main and backup models (GEMINI_FALLBACK_MODEL, comma-separated for more than one)."""
    models = models_to_try(model)
    last = None
    for i, wait in enumerate(WAITS):
        m = models[i % len(models)]
        if wait:
            time.sleep(wait)
        try:
            return client().models.generate_content(model=m, contents=contents, config=cfg)
        except Exception as e:
            if isinstance(e, genai.errors.APIError):
                if e.code not in BUSY:
                    raise
                why = str(e.code)
            elif _timed_out(e):
                why = f"no answer in {config.GEMINI_TIMEOUT:g}s"
            else:
                raise
            last = e
            nxt = models[(i + 1) % len(models)]
            if i + 1 < len(WAITS):
                print(f"[{label}] {m}: {why}; trying {nxt} in {WAITS[i + 1]:g}s", flush=True)
    code = getattr(last, "code", "timeout")
    raise GeminiBusy(f"Gemini is busy right now ({code}): tried {', '.join(models)} {len(WAITS)} times. "
                     "This usually passes in a minute or two; please try again.") from last


def call(prompt, schema, parts=None, model=None):
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        response_mime_type="application/json",
        response_json_schema=schema,
    )
    resp = generate([*(parts or []), prompt], cfg, model)
    return json.loads(resp.text)


def context(s):
    """Shared interview context block from a session row."""
    t = lambda x: (x or "")[:config.MAX_CTX_CHARS]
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
           f"transcript.\n{s['history']}\n" if s.get("history") else "")
    )


def read_code(data: bytes, mime: str) -> str:
    """Screenshot of a video call (the candidate sharing an editor, or code pasted in the chat) -> that code."""
    resp = generate(
        cfg=None, label="read_code",
        contents=[types.Part.from_bytes(data=data, mime_type=mime),
                  "This is a screenshot of a video call. The candidate is sharing their screen with code on it, or has "
                  "pasted code into the meeting chat. Transcribe that source code exactly, keeping indentation and line "
                  "breaks. Ignore line numbers, menus, participant tiles and other text. Output only the code, no "
                  "markdown fences or commentary. If there is no code, output nothing."],
    )
    text = (resp.text or "").strip()
    if text.startswith("```"):                       # strip fences if the model added them anyway
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].rstrip()
    return text


def ocr(data: bytes, mime: str) -> str:
    """Read a scanned PDF or an image (resume photo, screenshot of a JD) into plain text."""
    resp = generate(
        cfg=None, label="ocr",
        contents=[types.Part.from_bytes(data=data, mime_type=mime),
                  "Transcribe all text in this document faithfully, preserving headings, bullet points and "
                  "table rows (use ' | ' between cells). Output only the text, no commentary."],
    )
    return (resp.text or "").strip()
