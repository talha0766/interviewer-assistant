"""Claims tracker: the candidate's concrete claims (resume and interview), each supported, vague, contradicted or
unchecked, with the transcript lines behind it and a question to check it next time.

Built with one Gemini call (ai.claims) from the resume, this interview's transcript and the claims tracked in
earlier linked interviews (history.linked), so a claim left unchecked in round 1 is still on the list in round 2.
Built at the end of an interview (after the scorecard, in the background), by Finish & build report (before the
scorecard, so it weighs them), and on demand in the workspace. Saved as the "claims" artifact: {items, at, seg_max}.
Later interviews see the unchecked and contradicted ones (history.digest), so their questions can test them."""
import threading
import time
import traceback

from .. import ai, db
from . import history

ORDER = {"contradicted": 0, "vague": 1, "unchecked": 2, "supported": 3}
_locks: dict[int, threading.Lock] = {}


def earlier(sid):
    """Claims tracked in the earlier interviews linked to this one -> [{claim, status, evidence}]."""
    out = []
    for osid in history.linked(sid):
        for c in (db.get_artifact(osid, "claims") or {}).get("items") or []:
            out.append({"claim": c["claim"], "status": c["status"], "evidence": (c.get("evidence") or "")[:200]})
    return out


def _seg_max(sid):
    return max((x["id"] for x in db.get_segments(sid)), default=0)


def refresh(sid, wait=True):
    """Builds the claims list again, unless nothing was said since it was built. wait=False: also skip if one is
    already being built."""
    lock = _locks.setdefault(sid, threading.Lock())
    if not lock.acquire(blocking=wait):
        return db.get_artifact(sid, "claims")
    try:
        saved = db.get_artifact(sid, "claims") or {}
        if saved.get("items") is not None and saved.get("seg_max") == _seg_max(sid):
            return saved    # nothing said since: the same list (built again, it came out 7 claims / 2 supported in the
                            # log and 6 / 0 in the report a minute later, for the same transcript)
        s = history.session(sid, with_rounds=False)
        if not s:                                # deleted meanwhile
            return None
        items = ai.claims(s, db.transcript_text(sid, ids=True), earlier(sid))
        items.sort(key=lambda c: ORDER.get(c.get("status"), 9))
        out = {"items": items, "at": time.time(), "seg_max": _seg_max(sid)}
        db.set_artifact(sid, "claims", out)
        n = {k: sum(c["status"] == k for c in items) for k in ORDER}
        print(f"[claims {sid}] {len(items)} claims: {n['supported']} supported, {n['vague']} vague, "
              f"{n['contradicted']} contradicted, {n['unchecked']} unchecked", flush=True)
        return out
    finally:
        lock.release()


def refresh_soon(sid):
    def run():
        try:
            with db.interview(sid):
                refresh(sid, wait=False)
        except ai.GeminiBusy as e:
            print(f"[claims {sid}] not updated this time: {str(e).split(':')[0]}", flush=True)
        except Exception:
            traceback.print_exc()
    threading.Thread(target=run, daemon=True).start()


def open_lines(sid, limit=8):
    """For a later interview's context: claims not yet backed up -> ["contradicted: ... (check: ...)", ...]."""
    items = (db.get_artifact(sid, "claims") or {}).get("items") or []
    return [f"{c['status']}: {c['claim']}" + (f" (check: {c['check_next']})" if c.get("check_next") else "")
            for c in items if c.get("status") != "supported"][:limit]


def for_scorecard(sid):
    """The scorecard's evidence block: the claims and where they stand ("" if none built yet)."""
    items = (db.get_artifact(sid, "claims") or {}).get("items") or []
    if not items:
        return ""
    return "\n".join(f"- [{c['status']}] {c['claim']}" + (f": {c['evidence'][:160]}" if c.get("evidence") else "")
                     for c in items)


def markdown(sid):
    """The report's Claims section (empty list if none built)."""
    cl = db.get_artifact(sid, "claims") or {}
    items = cl.get("items") or []
    if not items:
        return []
    n = {k: sum(c["status"] == k for c in items) for k in ORDER}
    L = ["", "## Claims", f"{len(items)} claims from the resume and the interview: {n['supported']} supported, "
         f"{n['vague']} vague, {n['contradicted']} contradicted, {n['unchecked']} not checked yet.", "",
         "| Claim | From | Status | What they said | To check next |", "|---|---|---|---|---|"]
    cell = lambda t: " ".join(str(t or "").split()).replace("|", "/")
    L += [f"| {cell(c['claim'])} | {c.get('source', '')} | {c['status']} | {cell(c.get('evidence'))} | {cell(c.get('check_next'))} |"
          for c in items]
    return L
