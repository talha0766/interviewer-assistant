"""Bot version: the mock interviewer joins a meeting as a guest participant through Attendee.

Attendee (self-hosted in Docker) sends a bot into the meeting and loads our interview page in it as a "voice
agent": the page's picture and sound become the bot's camera and microphone, and the meeting's audio is fed
into the page as its microphone. The page is reached through a public HTTPS tunnel, so:

  - each bot gets a secret token, in its page address (?bot=<token>) and then a cookie;
  - guard(): requests that come in through the tunnel only reach that one interview's page and the calls it
    makes, with a valid token. Everything else (the workspace, other interviews) answers 403.
"""
import re
import secrets
import time

import requests

from .. import config, db

_tokens: dict[str, int] = {}          # token -> interview id (rebuilt from the "bot" artifacts after a restart)
STATE_TEXT = {
    "ready": "starting", "joining": "joining the meeting", "waiting_room": "waiting to be admitted",
    "joined_not_recording": "in the meeting", "joined_recording": "in the meeting",
    "joined_recording_paused": "in the meeting", "leaving": "leaving", "post_processing": "finished",
    "ended": "finished", "fatal_error": "failed", "data_deleted": "finished",
}


BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/157.0.0.0 Safari/537.36")


class BotError(Exception):
    pass


# ---------------------------------------------------------------- Attendee API
def _attendee(method, path, **kw):
    if not config.ATTENDEE_API_KEY:
        raise BotError("ATTENDEE_API_KEY isn't set in .env (create one in Attendee under API Keys).")
    try:
        r = requests.request(method, config.ATTENDEE_URL + path, timeout=30,
                             headers={"Authorization": f"Token {config.ATTENDEE_API_KEY}",
                                      "Content-Type": "application/json"}, **kw)
    except requests.ConnectionError:
        raise BotError(f"Can't reach Attendee at {config.ATTENDEE_URL}. Is it running (docker compose up)?")
    if r.status_code >= 400:
        raise BotError(f"Attendee said {r.status_code}: {r.text[:300]}")
    return r.json() if r.content else {}


def send(sid, meeting_url, public_url, settings, bot_name):
    """Sends the interviewer into the meeting. -> the saved bot record."""
    if not re.match(r"^https://(meet\.google\.com|[\w.-]*zoom\.us|teams\.(microsoft|live)\.com)/", meeting_url or ""):
        raise BotError("That doesn't look like a Google Meet, Zoom or Teams link.")
    public_url = (public_url or config.PUBLIC_URL).rstrip("/")
    if not public_url.startswith("https://"):
        raise BotError("The interview page needs a public https:// address (start the tunnel, then paste its address).")
    token = secrets.token_urlsafe(24)
    page = f"{public_url}/mock/{sid}?bot={token}"
    _tokens[token] = sid
    db.set_artifact(sid, "bot", {"token": token, "settings": settings or {}, "meeting_url": meeting_url,
                                 "public_url": public_url, "at": time.time(), "state": "checking"})
    try:   # the tunnel must work before the bot is sent, or it joins and stays silent. Asked as a browser:
        # some free tunnels put a "are you sure?" page in front of browsers only, which the bot can't click past.
        r = requests.get(page, timeout=15, headers={"User-Agent": BROWSER_UA})
        if r.status_code != 200 or f'data-sid="{sid}"' not in r.text:
            raise BotError(f"The tunnel answered, but not with the interview page (it may show browsers a warning "
                           f"page first, like free Pinggy/ngrok). Use cloudflared, or check {public_url}.")
    except requests.RequestException:
        raise BotError(f"Can't open the interview page through {public_url}. Is the tunnel running?")
    res = _attendee("POST", "/api/v1/bots", json={
        "meeting_url": meeting_url, "bot_name": bot_name or "Interviewer",
        "voice_agent_settings": {"url": page},
    })
    rec = {**db.get_artifact(sid, "bot"), "bot_id": res.get("id"), "state": res.get("state", "joining")}
    db.set_artifact(sid, "bot", rec)
    return public(rec)


def status(sid):
    rec = db.get_artifact(sid, "bot") or {}
    if rec.get("bot_id") and rec.get("state") not in ("ended", "fatal_error", "left"):
        try:
            res = _attendee("GET", f"/api/v1/bots/{rec['bot_id']}")
            rec = {**rec, "state": res.get("state", rec.get("state")),
                   "detail": res.get("sub_state") or res.get("transcription_state") or ""}
            db.set_artifact(sid, "bot", rec)
        except BotError as e:
            rec = {**rec, "error": str(e)}
    return public(rec)


def leave(sid):
    rec = db.get_artifact(sid, "bot") or {}
    if rec.get("bot_id"):
        _attendee("POST", f"/api/v1/bots/{rec['bot_id']}/leave")
    _tokens.pop(rec.get("token", ""), None)
    db.set_artifact(sid, "bot", {**rec, "state": "left", "token": ""})
    return public(db.get_artifact(sid, "bot"))


def public(rec):
    """What the browser may see of the bot record (no token)."""
    st = rec.get("state", "")
    return {"state": st, "text": STATE_TEXT.get(st, st.replace("_", " ")), "meeting_url": rec.get("meeting_url", ""),
            "bot_id": rec.get("bot_id", ""), "error": rec.get("error", ""), "detail": rec.get("detail", "")}


def settings_for(sid, token):
    rec = db.get_artifact(sid, "bot") or {}
    return rec.get("settings") if token and rec.get("token") == token else None


# ---------------------------------------------------------------- the tunnel guard
def sid_for_token(token):
    if not token:
        return None
    sid = _tokens.get(token)          # interview numbers are reused after a delete: check it's still this token's
    if sid and (db.get_artifact(sid, "bot") or {}).get("token") != token:
        _tokens.pop(token, None)
    if token not in _tokens:          # after a restart: look it up in the interviews' bot records
        for s in db.list_sessions():
            if (db.get_artifact(s["id"], "bot") or {}).get("token") == token:
                _tokens[token] = s["id"]
                break
    return _tokens.get(token)


_PRIVATE = re.compile(r"^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|host\.docker\.internal)")
_OPEN = re.compile(r"^/(static/|favicon\.ico$|api/tts3d$|api/tts$)")
_SID_PATHS = [   # (pattern, allowed methods) for paths that name the interview
    (re.compile(r"^/mock/(\d+)$"), {"GET"}),
    (re.compile(r"^/api/mock/(\d+)/"), {"GET", "POST"}),
    (re.compile(r"^/api/sessions/(\d+)$"), {"GET"}),
    (re.compile(r"^/api/sessions/(\d+)/(evaluate|questions)$"), {"POST"}),
    (re.compile(r"^/api/integrity/(\d+)/(start|end)$"), {"POST"}),
]
_QUESTION = re.compile(r"^/api/questions/(\d+)/(asked|evaluate)$")


def came_through_tunnel(req):
    return bool(req.headers.get("Cf-Connecting-Ip") or req.headers.get("X-Forwarded-For")) \
        or not _PRIVATE.match(req.host.split(":")[0])


def allows(req):
    """For the access guard (services/access.py): may this request through with a bot's token? Only that bot's
    own interview page and the calls it makes."""
    sid = sid_for_token(req.args.get("bot") or req.cookies.get("bot_token"))
    if not sid:
        return False
    path = req.path
    if _OPEN.match(path):
        return True
    for pat, methods in _SID_PATHS:
        m = pat.match(path)
        if m and int(m.group(1)) == sid and req.method in methods:
            return True
    m = _QUESTION.match(path)
    return bool(m and (db.get_question(int(m.group(1))) or {}).get("session_id") == sid)
