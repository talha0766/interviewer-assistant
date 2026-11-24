"""SQLite storage for interview sessions, questions, transcript segments and AI artifacts."""
import contextlib
import json
import sqlite3
import threading
import time

from . import config

DB_PATH = config.DB_PATH
_lock = threading.Lock()
_bound = threading.local()


@contextlib.contextmanager
def interview(sid):
    """Background work for interview sid (a kept answer, notes, coverage, claims, a scorecard). Interview numbers are
    reused, so if this one is deleted meanwhile and a new interview gets its number, this thread's writes for it
    (artifacts, questions, transcript lines) are dropped instead of landing in the new interview."""
    with _conn() as c:
        row = c.execute("SELECT created_at FROM sessions WHERE id=?", (sid,)).fetchone()
    prev = getattr(_bound, "map", None)
    _bound.map = {**(prev or {}), int(sid): row[0] if row else None}
    try:
        yield
    finally:
        _bound.map = prev


def _gone(c, sid):
    """True if this thread works for an earlier interview with this number (see interview())."""
    m = getattr(_bound, "map", None)
    if not m or int(sid) not in m:
        return False
    row = c.execute("SELECT created_at FROM sessions WHERE id=?", (sid,)).fetchone()
    if row and row[0] == m[int(sid)]:
        return False
    print(f"[db] interview {sid} was deleted while work for it was running: that result is dropped", flush=True)
    return True


def _conn():
    # timeout: wait up to 10 s for another write to finish instead of failing with "database is locked"
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _lock, _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_name TEXT, role_title TEXT, company TEXT, company_info TEXT,
                job_description TEXT, resume_text TEXT, created_at REAL
            );
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER, kind TEXT, payload TEXT, asked INTEGER DEFAULT 0, created_at REAL
            );
            CREATE TABLE IF NOT EXISTS segments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER, speaker TEXT, text TEXT, t_start REAL, source TEXT, created_at REAL
            );
            -- uploaded files; kind = jd | company | resume | other (portfolio, take-home, earlier-round notes...)
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER, kind TEXT, filename TEXT, text TEXT, created_at REAL
            );
            -- notes / skills / scorecard: one JSON blob per session per kind
            CREATE TABLE IF NOT EXISTS artifacts (
                session_id INTEGER, kind TEXT, payload TEXT, updated_at REAL,
                PRIMARY KEY (session_id, kind)
            );
            -- interview links for candidates (services/access.py): token in the URL, the job and settings in payload
            CREATE TABLE IF NOT EXISTS links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT UNIQUE, payload TEXT, active INTEGER DEFAULT 1, created_at REAL
            );
            -- candidate answers that arrived while Gemini was busy (services/deferred.py): graded later, kept here so
            -- a restart doesn't lose them; the recording is a file in kept_answers/
            CREATE TABLE IF NOT EXISTS kept (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER, form TEXT, audio_path TEXT, filename TEXT, created_at REAL
            );
            -- role templates (services/roles.py): a job's setup + rubric + fixed questions, reused for links and interviews
            CREATE TABLE IF NOT EXISTS roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT, created_at REAL, updated_at REAL
            );
            -- app-wide settings changed in the app (e.g. how long answer recordings are kept)
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE INDEX IF NOT EXISTS questions_by_session ON questions (session_id);
            CREATE INDEX IF NOT EXISTS segments_by_session ON segments (session_id);
            CREATE INDEX IF NOT EXISTS documents_by_session ON documents (session_id);
            """
        )
        # WAL: reads don't wait for writes, and writes from several threads queue up cleanly (kept in the file;
        # it adds interviews.db-wal and -shm next to it, which .gitignore already leaves out)
        c.execute("PRAGMA journal_mode=WAL")


# ---------- sessions ----------
def create_session(**fields):
    with _lock, _conn() as c:
        # reuse the lowest free interview number (AUTOINCREMENT alone never gives a deleted number back)
        used = {r[0] for r in c.execute("SELECT id FROM sessions")}
        sid = 1
        while sid in used:
            sid += 1
        for table in ("documents", "questions", "segments", "artifacts", "kept"):  # leftovers of a deleted interview
            c.execute(f"DELETE FROM {table} WHERE session_id=?", (sid,))
        _drop_files(sid)
        c.execute(
            "INSERT INTO sessions (id, candidate_name, role_title, company, company_info, job_description, resume_text, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (sid, fields.get("candidate_name"), fields.get("role_title"), fields.get("company"),
             fields.get("company_info"), fields.get("job_description"), fields.get("resume_text"), time.time()),
        )
        return sid


DOC_FIELD = {"jd": "job_description", "company": "company_info", "resume": "resume_text", "other": "extra_docs"}


PASTED_FIELDS = ("candidate_name", "role_title", "company", "company_info", "job_description", "resume_text")


def get_session_row(sid):
    """The interview's own fields as typed or pasted when it was created (no uploaded documents merged in)."""
    with _conn() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    return dict(row) if row else None


def update_session(sid, **fields):
    """Change typed / pasted fields (see PASTED_FIELDS)."""
    fields = {k: v for k, v in fields.items() if k in PASTED_FIELDS}
    if not fields:
        return
    with _lock, _conn() as c:
        c.execute(f"UPDATE sessions SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), sid))


def get_session(sid):
    """Session row with every uploaded document merged into its field (pasted text first, then files)."""
    with _conn() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            return None
        docs = c.execute("SELECT kind, filename, text FROM documents WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    s = dict(row)
    s["extra_docs"] = ""
    for d in docs:
        field = DOC_FIELD.get(d["kind"], "extra_docs")
        s[field] = ((s.get(field) or "") + f"\n\n--- {d['filename']} ---\n{d['text']}").strip()
    return s


def add_document(sid, kind, filename, text):
    with _lock, _conn() as c:
        return c.execute(
            "INSERT INTO documents (session_id, kind, filename, text, created_at) VALUES (?,?,?,?,?)",
            (sid, kind, filename, text, time.time()),
        ).lastrowid


def list_documents(sid):
    with _conn() as c:
        rows = c.execute(
            "SELECT id, kind, filename, length(text) AS chars, created_at FROM documents WHERE session_id=? ORDER BY id",
            (sid,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_document(doc_id):
    with _lock, _conn() as c:
        c.execute("DELETE FROM documents WHERE id=?", (doc_id,))


def delete_session(sid):
    """Removes the interview and everything recorded for it (documents, questions, transcript, notes, scores)."""
    with _lock, _conn() as c:
        for table in ("documents", "questions", "segments", "artifacts", "kept"):
            c.execute(f"DELETE FROM {table} WHERE session_id=?", (sid,))
        c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    _drop_files(sid)


def _drop_files(sid):
    """The interview's answer recordings (interview numbers are reused: a new one mustn't get an old one's audio)."""
    import shutil
    shutil.rmtree(config.ANSWER_AUDIO_DIR / str(int(sid)), ignore_errors=True)


def list_sessions():
    with _conn() as c:
        rows = c.execute(
            "SELECT id, candidate_name, role_title, company, created_at FROM sessions ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


# ---------- interview links ----------
def _link(row):
    return {"id": row["id"], "token": row["token"], "active": bool(row["active"]), "created_at": row["created_at"],
            **json.loads(row["payload"] or "{}")}


def add_link(token, payload):
    with _lock, _conn() as c:
        cur = c.execute("INSERT INTO links (token, payload, active, created_at) VALUES (?,?,1,?)",
                        (token, json.dumps(payload), time.time()))
        return cur.lastrowid


def list_links():
    with _conn() as c:
        return [_link(r) for r in c.execute("SELECT * FROM links ORDER BY id DESC")]


def get_link(link_id=None, token=None):
    with _conn() as c:
        r = c.execute("SELECT * FROM links WHERE " + ("id=?" if link_id is not None else "token=?"),
                      (link_id if link_id is not None else token,)).fetchone()
    return _link(r) if r else None


def update_link(link_id, active=None, payload=None):
    with _lock, _conn() as c:
        if active is not None:
            c.execute("UPDATE links SET active=? WHERE id=?", (1 if active else 0, link_id))
        if payload is not None:
            c.execute("UPDATE links SET payload=? WHERE id=?", (json.dumps(payload), link_id))


def delete_link(link_id):
    with _lock, _conn() as c:
        c.execute("DELETE FROM links WHERE id=?", (link_id,))


# ---------- questions ----------
def add_questions(sid, kind, items):
    now = time.time()
    with _lock, _conn() as c:
        ids = []
        if _gone(c, sid):
            return ids
        for it in items:
            cur = c.execute(
                "INSERT INTO questions (session_id, kind, payload, created_at) VALUES (?,?,?,?)",
                (sid, kind, json.dumps(it), now),
            )
            ids.append(cur.lastrowid)
        return ids


def get_questions(sid, kind=None):
    q = "SELECT * FROM questions WHERE session_id=?"
    args = [sid]
    if kind:
        q += " AND kind=?"
        args.append(kind)
    with _conn() as c:
        rows = c.execute(q + " ORDER BY id", args).fetchall()
    return [{**json.loads(r["payload"]), "id": r["id"], "kind": r["kind"], "asked": bool(r["asked"])} for r in rows]


def get_question(qid):
    with _conn() as c:
        r = c.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
    return {**json.loads(r["payload"]), "id": r["id"], "kind": r["kind"], "session_id": r["session_id"]} if r else None


def update_question(qid, **fields):
    """Merge fields into a question's JSON payload (model answer, ask marks, evaluation)."""
    with _lock, _conn() as c:
        r = c.execute("SELECT payload FROM questions WHERE id=?", (qid,)).fetchone()
        if not r:
            return
        p = json.loads(r["payload"])
        p.update(fields)
        c.execute("UPDATE questions SET payload=? WHERE id=?", (json.dumps(p), qid))


def delete_question(qid):
    with _lock, _conn() as c:
        c.execute("DELETE FROM questions WHERE id=?", (qid,))


def clear_questions(sid, kind, keep_asked=True):
    """Delete a session's questions of one kind ('generated' / 'followup'); asked ones are kept by default
    because their grades and ask-marks belong to the interview record. Returns how many were removed."""
    q = "DELETE FROM questions WHERE session_id=? AND kind=?" + (" AND asked=0" if keep_asked else "")
    with _lock, _conn() as c:
        return c.execute(q, (sid, kind)).rowcount


def mark_asked(qid, asked=True):
    with _lock, _conn() as c:
        c.execute("UPDATE questions SET asked=? WHERE id=?", (int(asked), qid))


# ---------- transcript ----------
def add_segments(sid, segments, source):
    """Stores transcript lines; returns their ids (in order)."""
    now, ids = time.time(), []
    with _lock, _conn() as c:
        if _gone(c, sid):
            return ids
        for s in segments:
            cur = c.execute(
                "INSERT INTO segments (session_id, speaker, text, t_start, source, created_at) VALUES (?,?,?,?,?,?)",
                (sid, s["speaker"], s["text"], s["t_start"], source, now),
            )
            ids.append(cur.lastrowid)
    return ids


def get_segments(sid, since_id=0):
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM segments WHERE session_id=? AND id>? ORDER BY t_start, id", (sid, since_id)
        ).fetchall()
    return [dict(r) for r in rows]


def set_speaker(seg_id, speaker):
    with _lock, _conn() as c:
        c.execute("UPDATE segments SET speaker=? WHERE id=?", (speaker, seg_id))


def transcript_text(sid, last_n=None, ids=False):
    """The transcript as text. ids=True prefixes each line with its segment id, "[#12 03:15] Candidate: ...",
    so Gemini can point at the lines its judgement rests on (evidence links)."""
    segs = get_segments(sid)
    if last_n:
        segs = segs[-last_n:]
    return "\n".join(seg_line(s, ids) for s in segs)


def seg_line(s, ids=True):
    tag = f"#{s['id']} {_mmss(s['t_start'])}" if ids else _mmss(s["t_start"])
    return f"[{tag}] {s['speaker']}: {s['text']}"


def _mmss(t):
    t = int(t or 0)
    return f"{t // 60:02d}:{t % 60:02d}"


# ---------- role templates (services/roles.py) ----------
def _role(row):
    return {"id": row["id"], "created_at": row["created_at"], "updated_at": row["updated_at"], **json.loads(row["payload"] or "{}")}


def save_role(payload, role_id=None):
    """Adds a role template, or replaces the one with role_id. -> its id."""
    now = time.time()
    with _lock, _conn() as c:
        if role_id:
            c.execute("UPDATE roles SET payload=?, updated_at=? WHERE id=?", (json.dumps(payload), now, role_id))
            return role_id
        return c.execute("INSERT INTO roles (payload, created_at, updated_at) VALUES (?,?,?)",
                         (json.dumps(payload), now, now)).lastrowid


def list_roles():
    with _conn() as c:
        return [_role(r) for r in c.execute("SELECT * FROM roles ORDER BY updated_at DESC")]


def get_role(role_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM roles WHERE id=?", (role_id,)).fetchone()
    return _role(r) if r else None


def delete_role(role_id):
    with _lock, _conn() as c:
        c.execute("DELETE FROM roles WHERE id=?", (role_id,))


# ---------- kept answers (services/deferred.py) ----------
def add_kept(sid, form, audio_path, filename):
    with _lock, _conn() as c:
        return c.execute("INSERT INTO kept (session_id, form, audio_path, filename, created_at) VALUES (?,?,?,?,?)",
                         (sid, json.dumps(form), audio_path, filename, time.time())).lastrowid


def get_kept(kid=None, sid=None):
    """One kept answer (kid) -> dict or None; else a list of them (all, or one interview's)."""
    with _conn() as c:
        if kid is not None:
            r = c.execute("SELECT * FROM kept WHERE id=?", (kid,)).fetchone()
            return {**dict(r), "form": json.loads(r["form"])} if r else None
        q, a = ("SELECT * FROM kept WHERE session_id=? ORDER BY id", (sid,)) if sid else ("SELECT * FROM kept ORDER BY id", ())
        return [{**dict(r), "form": json.loads(r["form"])} for r in c.execute(q, a)]


def count_kept(sid):
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM kept WHERE session_id=?", (sid,)).fetchone()[0]


def delete_kept(kid):
    with _lock, _conn() as c:
        c.execute("DELETE FROM kept WHERE id=?", (kid,))


def delete_artifact(sid, kind):
    with _lock, _conn() as c:
        c.execute("DELETE FROM artifacts WHERE session_id=? AND kind=?", (sid, kind))


# ---------- artifacts (notes, skills, scorecard, notes_cursor) ----------
def set_artifact(sid, kind, payload):
    with _lock, _conn() as c:
        if _gone(c, sid):
            return
        c.execute(
            "INSERT INTO artifacts (session_id, kind, payload, updated_at) VALUES (?,?,?,?)"
            " ON CONFLICT(session_id, kind) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
            (sid, kind, json.dumps(payload), time.time()),
        )


def get_artifact(sid, kind):
    with _conn() as c:
        r = c.execute("SELECT payload FROM artifacts WHERE session_id=? AND kind=?", (sid, kind)).fetchone()
    return json.loads(r["payload"]) if r else None


# ---------- app settings ----------
def get_setting(key, default=None):
    with _conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    with _lock, _conn() as c:
        c.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, json.dumps(value)))
