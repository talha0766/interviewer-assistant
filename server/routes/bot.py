"""Bot version of the mock interview (see services/bot.py), and the relay between the interview page and the
interviewer's controls window when they aren't in the same browser (the bot's page runs inside Attendee)."""
import time

from flask import Blueprint, jsonify, request

from ..services import access, bot
from .common import body, need_session

bp = Blueprint("bot", __name__, url_prefix="/api/mock")
_remote: dict[int, dict] = {}     # sid -> {"state": {...}, "at": t, "cmds": [...]}


def _local_only():
    return None if access.is_admin() else (jsonify({"error": "admin only"}), 403)


@bp.post("/<int:sid>/bot")
def send(sid):
    """JSON {meeting_url, public_url, settings, bot_name}: send the interviewer into the meeting as a guest."""
    need_session(sid)
    if (deny := _local_only()):
        return deny
    b = body()
    try:
        return jsonify(bot.send(sid, (b.get("meeting_url") or "").strip(), (b.get("public_url") or "").strip(),
                                b.get("settings") or {}, (b.get("bot_name") or "").strip()))
    except bot.BotError as e:
        return jsonify({"error": str(e)}), 400


@bp.get("/<int:sid>/bot")
def status(sid):
    need_session(sid)
    return jsonify(bot.status(sid))


@bp.post("/<int:sid>/bot/leave")
def leave(sid):
    need_session(sid)
    if (deny := _local_only()):
        return deny
    try:
        return jsonify(bot.leave(sid))
    except bot.BotError as e:
        return jsonify({"error": str(e)}), 400


@bp.post("/<int:sid>/bot/done")
def done(sid):
    """The bot's page has finished the interview: take the bot out of the meeting."""
    need_session(sid)
    if bot.settings_for(sid, request.cookies.get("bot_token")) is None:
        return jsonify({"error": "unknown bot"}), 403
    try:
        return jsonify(bot.leave(sid))
    except bot.BotError as e:
        return jsonify({"error": str(e)}), 400


@bp.get("/<int:sid>/bot/settings")
def settings(sid):
    """For the bot's page: the settings chosen on the mock page when the bot was sent."""
    need_session(sid)
    s = bot.settings_for(sid, request.cookies.get("bot_token") or request.args.get("bot"))
    return (jsonify(s), 200) if s is not None else (jsonify({"error": "unknown bot"}), 403)


# ---------------------------------------------------------------- controls relay
@bp.post("/<int:sid>/remote/state")
def put_state(sid):
    """The interview page reports what's happening; answers with the commands waiting for it."""
    r = _remote.setdefault(sid, {"cmds": []})
    r["state"], r["at"] = body(), time.time()
    cmds, r["cmds"] = r["cmds"], []
    return jsonify({"cmds": cmds})


@bp.get("/<int:sid>/remote/state")
def get_state(sid):
    r = _remote.get(sid) or {}
    return jsonify({"state": r.get("state"), "age": round(time.time() - r["at"], 1) if r.get("at") else None})


@bp.post("/<int:sid>/remote/cmd")
def put_cmd(sid):
    """The controls window sends a command (done, skip, end, start, typed, ...) for the interview page."""
    if (deny := _local_only()):
        return deny
    cmd = body()
    if cmd.get("type") == "readScreen":
        return jsonify({"error": "Reading the screen isn't available for the bot."}), 400
    _remote.setdefault(sid, {"cmds": []})["cmds"].append(cmd)
    return jsonify({"ok": True})
