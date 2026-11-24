"""The admin side's own pages: sign in / out, and the interview links candidates receive (services/access.py)."""
import json
import re
import secrets

from flask import Blueprint, jsonify, redirect, render_template, request

from .. import config, db, voice
from ..services import access, roles
from .common import body, read_files

bp = Blueprint("admin", __name__)

LINK_SETTINGS = {   # what an interview link sets (the mock page's settings ids) and the values allowed
    "sInterviewer": re.compile(r"^(2d|3d:[a-z]+)$"), "sVoice": re.compile(r"^[\w:]{1,40}$"),
    "sView": re.compile(r"^(head|upper|mid|full)$"), "sBackground": re.compile(r"^(office|room|plain)$"),
    "sCount": re.compile(r"^([1-9]|1\d|20)$"), "sFollow": re.compile(r"^[0-2]$"),
    "sCodingLevel": re.compile(r"^(easy|medium|hard)$"),
    "sAvatarLight": re.compile(r"^([2-9]\d|1\d\d|200)$"), "sRoomLight": re.compile(r"^([2-9]\d|1\d\d|200)$"),
}
FACING = {"turn": 45, "tilt": 20, "camY": 50}   # the interviewer's pose (mock page sliders), +/- limits
LINK_FLAGS = ("sCaptions", "sCover", "sCoding", "sWarmup", "sRequireCamera", "sRequireFullscreen")


def _safe_next(url):
    return url if url and url.startswith("/") and not url.startswith("//") else "/"


@bp.route("/login", methods=["GET", "POST"])
def login():
    nxt = _safe_next(request.values.get("next", "/"))
    if request.method == "POST":
        if access.sign_in(request.form.get("password", "")):
            return redirect(nxt)
        msg = ("The admin password isn't set: add ADMIN_PASSWORD=... to .env and restart the app."
               if not config.ADMIN_PASSWORD else "Wrong password.")
        return render_template("login.html", error=msg, next=nxt), 401
    return render_template("login.html", error="", next=nxt)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    access.sign_out()
    return redirect("/login")


@bp.get("/links")
def links_page():
    return render_template("links.html", av3d={"names": voice.interviewer_names()}, accept=config.UPLOAD_ACCEPT)


def _settings(src):
    out = {}
    for k, pat in LINK_SETTINGS.items():
        v = str(src.get(k, "")).strip()
        if v and pat.match(v):
            out[k] = v
    for k in LINK_FLAGS:
        out[k] = str(src.get(k, "")).lower() in ("1", "true", "on", "yes")
    try:                                         # the pose set on the admin's mock page, for this interviewer
        f = json.loads(src.get("facing") or "{}")
        out["facing"] = {k: max(-lim, min(lim, float(f[k]))) for k, lim in FACING.items() if isinstance(f.get(k), (int, float))}
    except (ValueError, TypeError):
        pass
    return out


def _public(link, base):
    uses = access.link_uses(link["id"])
    return {**link, "url": f"{base}/i/{link['token']}", "uses": uses, "problem": access.link_problem(link)}


@bp.get("/api/links")
def list_links():
    base = (request.args.get("base") or request.host_url).rstrip("/")
    return jsonify([_public(link, base) for link in db.list_links()])


@bp.post("/api/links")
def create_link():
    """Multipart form: role_title, company, company_info, job_description (or jd_files), expires (YYYY-MM-DD),
    max_uses, and the interview settings (LINK_SETTINGS / LINK_FLAGS)."""
    f = request.form
    jd_docs, warnings = read_files("jd_files")
    jd = "\n\n".join([f.get("job_description", "").strip()] + [t for _, t in jd_docs]).strip()
    if not jd:
        return jsonify({"error": "Add a job description (paste it or upload a file).", "warnings": warnings}), 400
    exp = f.get("expires", "").strip()
    if exp and not re.match(r"^\d{4}-\d{2}-\d{2}$", exp):
        return jsonify({"error": "Expiry date: use YYYY-MM-DD."}), 400
    mx = f.get("max_uses", "").strip()
    payload = {"role_title": f.get("role_title", "").strip()[:200], "company": f.get("company", "").strip()[:200],
               "company_info": f.get("company_info", "").strip()[:20000], "job_description": jd[:60000],
               "expires": exp, "max_uses": int(mx) if mx.isdigit() and int(mx) > 0 else None,
               "settings": _settings(f),
               # from a role template (or typed in): every candidate gets these questions first and this rubric
               "rubric": roles.parse_rubric(f.get("rubric")), "questions": roles.parse_questions(f.get("questions")),
               "template": f.get("template_name", "").strip()[:120]}
    link_id = db.add_link(secrets.token_urlsafe(12), payload)
    base = (f.get("base") or request.host_url).rstrip("/")
    return jsonify({**_public(db.get_link(link_id), base), "warnings": warnings})


@bp.patch("/api/links/<int:link_id>")
def update_link(link_id):
    """JSON {active: bool}: turn a link off or on (interviews already started carry on)."""
    if not db.get_link(link_id):
        return jsonify({"error": "no such link"}), 404
    b = body()
    if "active" in b:
        db.update_link(link_id, active=bool(b["active"]))
    return jsonify({"ok": True})


@bp.delete("/api/links/<int:link_id>")
def delete_link(link_id):
    """Removes the link (the interviews made from it stay)."""
    db.delete_link(link_id)
    return jsonify({"ok": True})
