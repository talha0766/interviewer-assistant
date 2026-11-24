"""Integrity checks: the candidate's camera link (/check/<sid>?c=<token>) and what that token lets through the tunnel."""
import re
import secrets

from .. import config, db
from .integrity_files import warm

_tokens: dict[str, int] = {}        # candidate link token -> interview id


def make_link(sid, public_url):
    public_url = (public_url or config.PUBLIC_URL or "").rstrip("/")
    if not public_url.startswith("https://"):
        raise ValueError("The candidate's link needs the tunnel's public https:// address (start the tunnel, then paste it).")
    rec = db.get_artifact(sid, "integrity_link") or {}
    token = rec.get("token") or secrets.token_urlsafe(18)
    db.set_artifact(sid, "integrity_link", {"token": token})
    _tokens[token] = sid
    warm()
    return f"{public_url}/check/{sid}?c={token}"


def sid_for_token(token):
    if not token:
        return None
    sid = _tokens.get(token)          # interview numbers are reused after a delete: check it's still this token's
    if sid and (db.get_artifact(sid, "integrity_link") or {}).get("token") != token:
        _tokens.pop(token, None)
    if token not in _tokens:          # after a restart
        for s in db.list_sessions():
            if (db.get_artifact(s["id"], "integrity_link") or {}).get("token") == token:
                _tokens[token] = s["id"]
                break
    return _tokens.get(token)


_CAND_PATHS = [   # through the tunnel with a candidate token: only the check page, its files and its reports
    (re.compile(r"^/check/(\d+)$"), {"GET"}),
    (re.compile(r"^/api/integrity/(\d+)/report$"), {"POST"}),
    (re.compile(r"^/api/integrity/(\d+)/snapshot$"), {"POST"}),
]
_CAND_OPEN = re.compile(r"^/(static/(js/integrity/|js/common/|style\.css)|mp/[\w.]+$|favicon\.ico$)")


def allows(req):
    """For the tunnel guard (services/bot.py): may this outside request through with a candidate token?"""
    sid = sid_for_token(req.args.get("c") or req.cookies.get("cand_token"))
    if not sid:
        return False
    if _CAND_OPEN.match(req.path) and req.method == "GET":
        return True
    return any((m := p.match(req.path)) and int(m.group(1)) == sid and req.method in meth for p, meth in _CAND_PATHS)
