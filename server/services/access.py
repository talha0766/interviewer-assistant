"""Who may open what: the admin side behind a password, candidates only inside their own interview.

    admin       signed in with ADMIN_PASSWORD (a signed cookie, ADMIN_HOURS long). Everything.
    candidate   opened an interview link (/i/<link token>), gave their name and resume: a private token (cookie
                "cand") tied to that one interview. Only its interview page, its results page and the calls that
                page makes, and the answers those calls give are trimmed (filter_response) so nothing meant for the
                hiring team reaches their browser: model answers, key points, hiring notes, recommendation,
                integrity flags.
    bot         the Attendee meeting bot's page (services/bot.py allows), and a camera-check link
                (services/integrity.py allows), as before.
    anyone      the login page and the static files.

guard() runs before every request (server/__init__.py), filter_response() after every candidate request.
"""
import re
import secrets
import threading
import time

from flask import g, jsonify, redirect, request, session

from .. import config, db

# ---------------------------------------------------------------- admin
def is_admin():
    return bool(session.get("admin"))


def sign_in(password):
    """True if the password is right (and then the admin cookie is set)."""
    if not config.ADMIN_PASSWORD or not secrets.compare_digest(password or "", config.ADMIN_PASSWORD):
        time.sleep(1)                  # slows down guessing
        return False
    session.clear()
    session.permanent = True
    session["admin"] = True
    return True


def sign_out():
    session.clear()


# Wrong passwords: the admin side is reachable through the tunnel, so guessing is slowed down. One visitor (by the
# address Cloudflare reports) is locked out for LOCK_FOR after PER_VISITOR wrong passwords within LOCK_FOR; and since
# that address can be faked, all logins through the tunnel are locked for an hour after ALL_TUNNEL wrong ones within
# an hour. Logins on this computer itself are never locked (you can't lock yourself out); a locked visitor's guesses
# aren't even checked. A right password clears that visitor's count.
PER_VISITOR, LOCK_FOR = 5, 15 * 60
ALL_TUNNEL, ALL_WINDOW = 30, 3600
_fails: dict[str, list[float]] = {}
_tunnel_fails: list[float] = []
_fails_lock = threading.Lock()


def _visitor():
    """-> (who, through the tunnel / another device). This computer = ("local", False)."""
    from .bot import came_through_tunnel
    if came_through_tunnel(request):
        ip = request.headers.get("Cf-Connecting-Ip") or (request.headers.get("X-Forwarded-For") or "").split(",")[0]
        return "tunnel:" + (ip.strip() or "?"), True
    if request.remote_addr in ("127.0.0.1", "::1"):
        return "local", False
    return "lan:" + (request.remote_addr or "?"), True


def login_wait():
    """Seconds this visitor must wait before trying the password again (0 = may try now)."""
    who, remote = _visitor()
    if not remote:
        return 0
    now = time.time()
    with _fails_lock:
        mine = [t for t in _fails.get(who, []) if now - t < LOCK_FOR]
        _fails[who] = mine
        _tunnel_fails[:] = [t for t in _tunnel_fails if now - t < ALL_WINDOW]
        waits = [0]
        if len(mine) >= PER_VISITOR:
            waits.append(mine[-PER_VISITOR] + LOCK_FOR - now)
        if who.startswith("tunnel:") and len(_tunnel_fails) >= ALL_TUNNEL:
            waits.append(_tunnel_fails[-ALL_TUNNEL] + ALL_WINDOW - now)
        return max(0, int(max(waits)) + 1) if max(waits) > 0 else 0


def note_login(ok):
    who, remote = _visitor()
    if not remote:
        return
    now = time.time()
    with _fails_lock:
        if ok:
            _fails.pop(who, None)
            return
        _fails.setdefault(who, []).append(now)
        n = len(_fails[who])
        if who.startswith("tunnel:"):
            _tunnel_fails.append(now)
        for k in [k for k, v in _fails.items() if not v or now - v[-1] > ALL_WINDOW]:   # forget old visitors
            _fails.pop(k, None)
    if n >= PER_VISITOR:
        print(f"[login] {n} wrong admin passwords from {who}: locked out for {LOCK_FOR // 60} min", flush=True)
    if who.startswith("tunnel:") and len(_tunnel_fails) >= ALL_TUNNEL:
        print(f"[login] {len(_tunnel_fails)} wrong admin passwords through the tunnel in the last hour: "
              "logins through the tunnel are locked for an hour (this computer can still sign in)", flush=True)


# ---------------------------------------------------------------- candidates
_cand: dict[str, int] = {}             # candidate token -> interview id


def candidate(sid):
    """The candidate record of an interview made from a link, or None."""
    return db.get_artifact(sid, "candidate")


def sid_for_candidate(token):
    if not token:
        return None
    sid = _cand.get(token)             # interview numbers are reused after a delete: check it's still theirs
    if sid and (candidate(sid) or {}).get("token") != token:
        _cand.pop(token, None)
    if token not in _cand:             # after a restart (or the cached interview was deleted)
        for s in db.list_sessions():
            if (candidate(s["id"]) or {}).get("token") == token:
                _cand[token] = s["id"]
                break
    return _cand.get(token)


def start_candidate(link, name, email, resume_name, resume_text):
    """A candidate opened a link and gave their details -> (interview id, their private token)."""
    sid = db.create_session(candidate_name=name, role_title=link.get("role_title", ""), company=link.get("company", ""),
                            company_info=link.get("company_info", ""), job_description=link.get("job_description", ""),
                            resume_text="")
    db.add_document(sid, "resume", resume_name, resume_text)
    token = secrets.token_urlsafe(24)
    db.set_artifact(sid, "candidate", {"token": token, "link_id": link["id"], "name": name, "email": email,
                                       "status": "registered", "at": time.time()})
    _cand[token] = sid
    return sid, token


def set_status(sid, status):
    c = candidate(sid)
    if c and c.get("status") != status:
        c["status"] = status
        c[status + "_at"] = time.time()
        db.set_artifact(sid, "candidate", c)


# ---------------------------------------------------------------- links
def link_problem(link):
    """Why a link can't be used now ("" if it can)."""
    if not link or not link.get("active"):
        return "This interview link isn't active."
    exp = link.get("expires")
    if exp and time.strftime("%Y-%m-%d") > exp:
        return "This interview link has expired."
    if link.get("max_uses") and len(link_uses(link["id"])) >= int(link["max_uses"]):
        return "This interview link has already been used."
    return ""


def link_uses(link_id):
    """Interviews started from a link: [{sid, name, email, status, at}], newest first."""
    out = []
    for s in db.list_sessions():
        c = candidate(s["id"])
        if c and c.get("link_id") == link_id:
            status = c.get("status", "")
            if status in ("registered", "started") and time.time() - c.get("at", 0) > 3 * 3600:
                status = "abandoned"
            out.append({"sid": s["id"], "name": c.get("name", ""), "email": c.get("email", ""), "status": status,
                        "at": c.get("at"), "flags": _flag_count(s["id"])})
    return out


def _flag_count(sid):
    """Integrity flags worth a look (not glances, not ones Gemini rejected) in the interview's latest round."""
    from . import integrity
    try:
        _, ev = integrity.merged(sid, integrity.shown_rec(sid))
    except Exception:
        return 0
    return sum(e["kind"] not in ("glance", "phone_not", "people_not") for e in ev)


# ---------------------------------------------------------------- the guard
_PUBLIC = re.compile(r"^/(static/|mp/[\w.-]+$|favicon\.ico$|login$|logout$|i/[\w-]+$)")
_CAND_PATHS = [   # (pattern, methods): what a candidate's own interview page uses; group 1 = the interview id
    (re.compile(r"^/interview/(\d+)(/results)?$"), {"GET"}),
    (re.compile(r"^/api/sessions/(\d+)$"), {"GET"}),
    (re.compile(r"^/api/sessions/(\d+)/(questions|evaluate)$"), {"POST"}),
    (re.compile(r"^/api/mock/(\d+)/(round|ask|answer|next|say|coding|prefetch|warmup|skipped|their_question|late_check)$"), {"POST"}),
    (re.compile(r"^/api/integrity/(\d+)/(start|end|report|snapshot|frame)$"), {"POST"}),
]
_CAND_OPEN = re.compile(r"^/api/(tts|tts3d)$")


def guard(req):
    """Flask before_request: None = go ahead, else the response (login page, 401 or 403)."""
    g.cand_sid = None
    if _PUBLIC.match(req.path) or is_admin():
        return None
    from . import bot, integrity
    if bot.allows(req) or integrity.allows(req):
        return None
    sid = sid_for_candidate(req.cookies.get("cand"))
    if sid:
        if _CAND_OPEN.match(req.path) and req.method == "POST":
            g.cand_sid = sid
            return None
        for pat, methods in _CAND_PATHS:
            m = pat.match(req.path)
            if m and int(m.group(1)) == sid and req.method in methods:
                g.cand_sid = sid
                return None
        return (jsonify({"error": "not part of your interview"}), 403)
    if req.path.startswith("/api/") or req.method != "GET":
        return (jsonify({"error": "sign in to the admin side first"}), 401)
    return redirect("/login?next=" + req.full_path.rstrip("?"))


def may_run(sid):
    """For routes the interview page itself calls (start/end of the checks): admin, its bot, or its candidate."""
    from . import bot
    return is_admin() or g.get("cand_sid") == sid or bot.sid_for_token(request.cookies.get("bot_token")) == sid


# ---------------------------------------------------------------- what a candidate's browser may receive
SECRET = {"model_answer", "key_points", "good_answer_signals", "red_flags", "rationale", "probe", "reference_solution",
          "complexity", "followup_model_answer", "followup_key_points", "feedback_for_hiring_team", "recommendation",
          "confidence", "evidence_ids", "evidence", "attempts", "better_answer", "inaccuracies", "missed_points",
          "covered_points", "coaching", "depth_signals", "estimated_level", "progress", "summary", "skills_report",
          "check_question", "look_for", "check_reason", "check_result"}
ANSWER_KEEP = {"status", "score", "verdict", "suggested_followup"}   # of a graded answer, what the flow needs


def _scrub(x):
    if isinstance(x, dict):
        return {k: _scrub(v) for k, v in x.items() if k not in SECRET}
    if isinstance(x, list):
        return [_scrub(v) for v in x]
    return x


def candidate_card(card):
    """The scorecard as the candidate sees it: scores, strengths, what to improve, overall feedback."""
    card = card or {}
    tech = card.get("technical_competency") or {}
    return {
        "overall_score": card.get("overall_score"),
        "technical_score": tech.get("score"),
        "communication_score": card.get("communication_score"),
        "competencies": [{"name": c.get("name", ""), "score": c.get("score")} for c in card.get("competencies") or []],
        "strengths": [p.get("point", "") for p in card.get("strengths") or []],
        "improve": [p.get("point", "") for p in card.get("weaknesses") or []],
        "feedback": card.get("feedback_for_candidate", ""),
        "next_steps": card.get("suggested_next_steps") or [],
    }


QUESTION_SKELETON = ("id", "kind", "asked", "coding", "parent_id")


def _slim_session(d):
    """A candidate's page gets the text of a question only once it's been asked (the ask call returns it); for the
    rest just enough to count them and know what's next."""
    qs = [q if q.get("asked") else {k: q.get(k) for k in QUESTION_SKELETON} | {"question": "", "spoken": ""}
          for q in d.get("questions") or []]
    return {"session": {k: (d.get("session") or {}).get(k) for k in ("id", "candidate_name", "role_title", "company")},
            "questions": qs, "segments": d.get("segments") or [], "delivery": d.get("delivery"), "coverage": None}


def filter_response(resp):
    """Flask after_request: trims a JSON answer meant for a candidate's page (see the module docstring)."""
    sid = g.get("cand_sid")
    if not sid or not resp.is_json or resp.status_code >= 400:
        return resp
    data, ep = resp.get_json(), request.endpoint or ""
    if ep == "sessions.session_state":
        data = _slim_session(data)
    elif ep == "questions.generate":
        data = {"ok": True, "count": len(data or [])}
    elif ep == "analysis.evaluate" and "waiting" in (data or {}):
        pass                               # not made yet: answers kept while Gemini was busy are still being graded
    elif ep == "analysis.evaluate":
        set_status(sid, "finished")
        data = candidate_card(data)
    elif ep == "mock.answer" and isinstance(data.get("evaluation"), dict):
        data["evaluation"] = {k: v for k, v in data["evaluation"].items() if k in ANSWER_KEEP}
    resp.set_data(jsonify(_scrub(data)).get_data())
    return resp


def followup_answer_for(sid, text):
    """A candidate's page asks a follow-up without its model answer (it never receives one): find it in the
    graded answer that suggested this follow-up -> (model_answer, key_points)."""
    text = (text or "").strip()
    for q in reversed(db.get_questions(sid)):
        ev = q.get("evaluation") or {}
        if (ev.get("suggested_followup") or "").strip() == text:
            return ev.get("followup_model_answer") or "", ev.get("followup_key_points") or []
    return "", []
