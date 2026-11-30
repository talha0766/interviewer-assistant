"""Groq: the fast first choice for what doesn't need Gemini's ears (set GROQ_API_KEY in .env; without it, nothing
here is used and everything goes to Gemini as before).

  chat_json   prompt + JSON schema -> parsed JSON in strict mode (the output is guaranteed to match the schema), on
              the first of GROQ_MODELS with allowance left: each model has its own free-plan limits, so when one is
              used up the next takes over. With pictures: GROQ_VISION_MODEL, JSON asked for in the prompt.
  chat_text   prompt (+ pictures) -> plain text (code read from a screenshot).
  transcribe  audio -> Whisper's segments with start / end seconds (one speaker: whoever the caller says it is).

client.call / client.generate try these first and fall back to Gemini on any failure, so a Groq outage or limit
costs a moment, not an answer. Gemini still does the audio checks (another voice, typing, read out), mixed-room
transcription with speaker labels, scanned documents and the interviewer's voice.

Errors: GroqBusy on 429 / 5xx / timeouts; GroqError for anything else (bad request, unknown model). GroqSkip (a
GroqBusy) when a call isn't even tried: the model is over its rate limit (it rests for as long as Groq says, so calls
go straight to Gemini meanwhile), the request is bigger than the plan's tokens-per-minute limit (learned from Groq's
413), or the model doesn't exist on this account (learned from its 404)."""
import base64
import copy
import json
import re
import time

import requests

from .. import config

URL = "https://api.groq.com/openai/v1"
WAITS = [0, 1, 3]                 # seconds before each attempt: Groq is either quick or out of quota, not slow
BUSY = (429, 500, 502, 503, 504)


class GroqError(RuntimeError):
    pass


class GroqBusy(GroqError):
    pass


class GroqSkip(GroqBusy):
    """Not sent: see the module's notes. The caller uses Gemini without a log line each time."""


_rest = {}        # model -> time until which it's over its rate limit
_tpm = {}         # model -> the plan's tokens-per-minute limit (a request bigger than that can never pass)
_gone = set()     # models this account can't use
_left = {}        # model -> (tokens left this minute, when that resets, requests left today, when that resets)


def _tokens(body):
    """What Groq counts for a request, roughly: the input plus the reply tokens allowed."""
    return len(json.dumps(body.get("messages") or [])) / 3.8 + (body.get("max_completion_tokens") or 1000)


def _check(model, body):
    if model in _gone:
        raise GroqSkip(f"{model} isn't available on this Groq account")
    now = time.time()
    if now < _rest.get(model, 0):
        raise GroqSkip(f"{model} is resting after a rate limit")
    est = _tokens(body)
    if model in _tpm and est > _tpm[model]:
        raise GroqSkip(f"about {est:.0f} tokens: over {model}'s {_tpm[model]} tokens a minute")
    tok, tok_at, req, req_at = _left.get(model, (None, 0, None, 0))
    if tok is not None and now < tok_at and est > tok:
        raise GroqSkip(f"{model}: {tok} tokens left this minute, this needs about {est:.0f}")
    if req is not None and now < req_at and req < 1:
        raise GroqSkip(f"{model}: no requests left today")


def _secs(s):
    """Groq's reset times: "7.66s", "2m59.56s", "1h2m3s", "120ms" -> seconds."""
    if not s:
        return 0.0
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", s):
        total += float(num) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total


def _note_left(model, h):
    """Groq's x-ratelimit-* headers after a call: what's left of this model's allowance (so it's skipped before
    Groq has to refuse)."""
    try:
        now = time.time()
        tok = h.get("x-ratelimit-remaining-tokens")
        req = h.get("x-ratelimit-remaining-requests")
        _left[model] = (int(float(tok)) if tok else None, now + _secs(h.get("x-ratelimit-reset-tokens")),
                        int(float(req)) if req else None, now + _secs(h.get("x-ratelimit-reset-requests")))
    except (TypeError, ValueError):
        pass


def _learn(model, status, msg, retry_after):
    """What a refusal tells us for later calls; one terminal line when it changes something."""
    if status == 429 and "too large" in msg.lower() and (m := re.search(r"Limit:? (\d+)", msg)):
        status = 413                       # too big for this model at all (not "too many right now"): like a 413
        msg = f"(TPM): Limit {m.group(1)}"
    if status == 429:
        wait = float(retry_after) if (retry_after or "").replace(".", "", 1).isdigit() else 20.0
        if time.time() >= _rest.get(model, 0):
            print(f"[groq] {model} is over its rate limit: Gemini takes its calls for {wait:.0f} s", flush=True)
        _rest[model] = time.time() + max(wait, 5)
    elif status == 413 and (m := re.search(r"\(TPM\): Limit (\d+)", msg)):
        if model not in _tpm:
            print(f"[groq] {model}: this Groq plan allows {m.group(1)} tokens a minute, so bigger requests go to "
                  "Gemini (the Developer plan raises it)", flush=True)
        _tpm[model] = int(m.group(1))
    elif status == 404 and "does not exist" in msg:
        print(f"[groq] {model} isn't available on this Groq account: Gemini takes its calls (set another model in .env)",
              flush=True)
        _gone.add(model)


def enabled():
    return bool(config.GROQ_API_KEY)


def _post(path, label, model="", **kw):
    """POST with retries on busy answers (not on rate limits: Gemini is right there) -> the response JSON."""
    last = ""
    for i, wait in enumerate(WAITS):
        if wait:
            time.sleep(wait)
        try:
            r = requests.post(f"{URL}/{path}", headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
                              timeout=config.GROQ_TIMEOUT, **kw)
        except requests.RequestException as e:
            last = f"no answer ({type(e).__name__})"
            continue
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", "")
            except ValueError:
                msg = r.text[:200]
            _learn(model, r.status_code, msg, r.headers.get("retry-after"))
            if r.status_code == 429:
                raise GroqBusy(f"Groq is over its limit (429): {msg[:160]}")
            if r.status_code in BUSY:
                last = f"{r.status_code}"
                continue
            raise GroqError(f"Groq {r.status_code}: {msg[:300]}")
        if model:
            _note_left(model, r.headers)
        return r.json()
    raise GroqBusy(f"Groq is busy or over its limit ({last})")


# ---------------------------------------------------------------- JSON schemas for strict mode
_DROP = {"minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "pattern", "format", "default"}


def strict_schema(schema):
    """The app's schemas (written for Gemini) -> what Groq's strict mode accepts: every object closed
    (additionalProperties false) with all its properties required, the optional ones allowed to be null; range and
    length limits dropped (the prompts state them)."""
    def walk(s):
        if not isinstance(s, dict):
            return s
        s = {k: v for k, v in s.items() if k not in _DROP}
        if s.get("type") == "object" or "properties" in s:
            props = {k: walk(v) for k, v in (s.get("properties") or {}).items()}
            req = set(s.get("required") or [])
            for k, v in props.items():
                if k not in req:                       # optional -> nullable, but listed as required
                    props[k] = _nullable(v)
            s.update(properties=props, required=list(props), additionalProperties=False)
        if "items" in s:
            s["items"] = walk(s["items"])
        if "anyOf" in s:
            s["anyOf"] = [walk(x) for x in s["anyOf"]]
        return s
    return walk(copy.deepcopy(schema))


def _nullable(s):
    s = dict(s)
    t = s.get("type")
    if isinstance(t, str):
        s["type"] = [t, "null"]
        if "enum" in s:
            s["enum"] = list(s["enum"]) + [None]
    elif isinstance(t, list) and "null" not in t:
        s["type"] = t + ["null"]
    elif "anyOf" in s:
        s["anyOf"] = s["anyOf"] + [{"type": "null"}]
    return s


def _no_nulls(x):
    """Optional fields Groq filled with null are left out, as Gemini leaves them out (callers use .get)."""
    if isinstance(x, dict):
        return {k: _no_nulls(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [_no_nulls(v) for v in x]
    return x


# ---------------------------------------------------------------- calls
def _image_parts(images):
    return [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}
            for data, mime in images]


def _text_body(model, system, prompt, schema=None, temperature=0.3):
    body = {"model": model, "temperature": temperature, "max_completion_tokens": config.GROQ_MAX_OUT,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if schema is not None:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "strict": True, "schema": strict_schema(schema)}}
    if "gpt-oss" in model and config.GROQ_REASONING:
        body["reasoning_effort"] = config.GROQ_REASONING
    elif "qwen" in model:
        body["reasoning_format"] = "hidden"               # (its thinking stays out of the answer)
    return body


def _each_model(make, label):
    """make(model) -> request body; tried on GROQ_MODELS in order, skipping the used-up ones -> the response JSON.
    All skipped -> GroqSkip (Gemini, quietly); otherwise the last error."""
    last = None
    for model in config.GROQ_MODELS:
        body = make(model)
        try:
            _check(model, body)
            return _post("chat/completions", label, model=model, json=body)
        except GroqSkip as e:
            last = last or e
        except GroqError as e:                    # over its limit, refused this request: the next model may take it
            last = e
    raise last or GroqSkip("no Groq text model configured")


def _parse_json(out, schema):
    text = _no_think(out["choices"][0]["message"].get("content") or "")
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except ValueError as e:
        raise GroqError(f"Groq returned something that isn't JSON: {text[:120]!r}") from e
    data = _no_nulls(data)
    missing = [k for k in schema.get("required") or [] if k not in data]
    if missing:                                         # (the vision model's JSON isn't guaranteed)
        raise GroqError(f"Groq's answer is missing {', '.join(missing)}")
    return data


def chat_json(system, prompt, schema, images=(), label="groq"):
    """-> parsed JSON matching schema. Text: strict mode, on the first GROQ_MODELS model with allowance left.
    Pictures: the vision model, schema given in the prompt."""
    if not images:
        return _parse_json(_each_model(lambda m: _text_body(m, system, prompt, schema), label), schema)
    body = {"model": config.GROQ_VISION_MODEL, "temperature": 0.2, "reasoning_format": "hidden",
            "max_completion_tokens": config.GROQ_MAX_OUT, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": [{"type": "text", "text": prompt + "\n\nReply with only a JSON "
                                                       "object matching this JSON schema:\n" + json.dumps(schema)},
                                                      *_image_parts(images)]}]}
    _check(body["model"], body)
    return _parse_json(_post("chat/completions", label, model=body["model"], json=body), schema)


def chat_text(system, prompt, images=(), label="groq"):
    if not images:
        return _no_think(_each_model(lambda m: _text_body(m, system, prompt, temperature=0.1), label)
                         ["choices"][0]["message"].get("content") or "")
    body = {"model": config.GROQ_VISION_MODEL, "temperature": 0.1, "reasoning_format": "hidden",
            "max_completion_tokens": config.GROQ_MAX_OUT,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": [{"type": "text", "text": prompt}, *_image_parts(images)]}]}
    _check(body["model"], body)
    out = _post("chat/completions", label, model=body["model"], json=body)
    return _no_think(out["choices"][0]["message"].get("content") or "")


def _no_think(text):
    """A reasoning model's <think>...</think>, if it came back in the text anyway."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


FILLER_PROMPT = "Umm, so, uh, I mean, let me think... Hmm, yeah. Uh, we used, um, Kafka and, uh, Python."
_FILLERS = re.compile(r"\b(um+|umm+|uh+|uhm+|erm+|er|ah+|hmm+|mm+|you know)\b[,.]?", re.I)


def transcribe(audio, filename, prompt="", keep_fillers=True):
    """Whisper (GROQ_STT_MODEL) -> [{start, end, text}]. The prompt (a sample with fillers, plus names and terms)
    keeps "um" and "uh" in, which Whisper otherwise drops; with keep_fillers they come back as {um}, as Gemini's
    transcripts mark them for the delivery feedback."""
    data = {"model": config.GROQ_STT_MODEL, "response_format": "verbose_json", "temperature": "0",
            "prompt": ((FILLER_PROMPT + " ") if keep_fillers else "") + (prompt or "")[:600]}
    if config.GROQ_STT_LANGUAGE:
        data["language"] = config.GROQ_STT_LANGUAGE
    if config.GROQ_STT_MODEL in _gone or time.time() < _rest.get(config.GROQ_STT_MODEL, 0):
        raise GroqSkip(f"{config.GROQ_STT_MODEL} is resting or unavailable")
    out = _post("audio/transcriptions", "groq-stt", model=config.GROQ_STT_MODEL, data=data, files={"file": (filename, audio)})
    segs = []
    for s in out.get("segments") or []:
        text = " ".join((s.get("text") or "").split())
        if not text or (s.get("no_speech_prob") or 0) > 0.8:
            continue
        if keep_fillers:
            text = _FILLERS.sub(lambda m: "{" + m.group(1).lower() + "}", text)
        segs.append({"start": float(s.get("start") or 0), "end": float(s.get("end") or 0), "text": text})
    return segs
