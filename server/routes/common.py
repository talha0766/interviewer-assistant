"""Helpers every blueprint uses."""
import traceback

from flask import jsonify, request

from .. import ai, db
from ..extract import extract_text


def err(e, code=500):
    if isinstance(e, ai.GeminiBusy):   # not a bug: one line in the terminal, a plain message in the app
        print(f"[gemini] {e}", flush=True)
        return jsonify({"error": str(e)}), 503
    traceback.print_exc()
    return jsonify({"error": f"{type(e).__name__}: {e}"}), code


def need_session(sid):
    """The interview row, or a 404 (via the LookupError handler in server/__init__.py)."""
    s = db.get_session(sid)
    if not s:
        raise LookupError(f"session {sid} not found")
    return s


def body():
    return request.json or {}


def read_files(*fields):
    """Extract text from every uploaded file in the given form fields. Returns ([(filename, text)], warnings)."""
    out, warnings = [], []
    for field in fields:
        for fs in request.files.getlist(field):
            if not fs.filename:
                continue
            try:
                text = extract_text(fs.filename, fs.read(), ai.ocr)
                if text.strip():
                    out.append((fs.filename, text))
                else:
                    warnings.append(f"{fs.filename}: no readable text found")
            except Exception as e:
                traceback.print_exc()
                warnings.append(f"{fs.filename}: {e}")
    return out, warnings
