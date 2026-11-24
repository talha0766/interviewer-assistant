"""Role templates (services/roles.py), admin side.

    GET    /api/roles              every template
    POST   /api/roles              save one (form or JSON: template_name, role_title, company, company_info,
                                   job_description, rubric, questions, + link settings); same name = replaces it
    DELETE /api/roles/<id>
"""
from flask import Blueprint, jsonify, request

from .. import db
from ..services import roles
from .admin import _settings
from .common import body

bp = Blueprint("roles", __name__, url_prefix="/api")


def _out(r):
    return {**r, "rubric_text": roles.rubric_text(r.get("rubric")), "questions_text": "\n".join(r.get("questions") or [])}


@bp.get("/roles")
def list_roles():
    return jsonify([_out(r) for r in db.list_roles()])


@bp.post("/roles")
def save_role():
    f = request.form if request.form else body()
    payload = roles.from_form(f, _settings(f))
    if not payload["job_description"]:
        return jsonify({"error": "Add a job description first: the template is the whole role."}), 400
    same = next((r for r in db.list_roles() if r.get("name", "").lower() == payload["name"].lower()), None)
    rid = db.save_role(payload, same["id"] if same else None)
    return jsonify({**_out(db.get_role(rid)), "replaced": bool(same)})


@bp.delete("/roles/<int:role_id>")
def delete_role(role_id):
    db.delete_role(role_id)
    return jsonify({"ok": True})
