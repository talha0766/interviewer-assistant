"""Daily copies of the database (interviews.db: every interview, transcript, scorecard, link and setting).

At start-up and then every hour it checks: if the newest copy in backups/ is a day old or more (BACKUP_EVERY_HOURS),
it makes a new one with SQLite's own backup (safe while interviews are running), named interviews-<date>-<time>.db,
and keeps the newest BACKUP_KEEP of them (deleting older ones). BACKUP_KEEP=0 in .env turns this off.
To restore one: stop the app, copy it over interviews.db (and delete interviews.db-wal and -shm), start the app.
Recordings (answer_audio/) and uploads aren't in it."""
import sqlite3
import threading
import time

from .. import config, db

CHECK_EVERY = 3600


def _copies():
    return sorted(config.BACKUP_DIR.glob("interviews-*.db")) if config.BACKUP_DIR.is_dir() else []


def make():
    """A copy now -> its path."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = config.BACKUP_DIR / f"interviews-{time.strftime('%Y%m%d-%H%M%S')}.db"
    tmp = out.with_suffix(".part")
    src = sqlite3.connect(db.DB_PATH, timeout=30)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    tmp.replace(out)
    for old in _copies()[:-config.BACKUP_KEEP]:          # keep the newest BACKUP_KEEP
        old.unlink(missing_ok=True)
    return out


def due():
    c = _copies()
    return not c or time.time() - c[-1].stat().st_mtime >= config.BACKUP_EVERY_HOURS * 3600 - 60


def start():
    """At start-up: a copy now if the last one is old enough, then a check every hour."""
    if config.BACKUP_KEEP <= 0 or not db.DB_PATH.exists():
        return

    def run():
        while True:
            try:
                if due():
                    p = make()
                    print(f"[backup] database copied to backups/{p.name} "
                          f"({p.stat().st_size // 1024} KB; keeping the newest {config.BACKUP_KEEP})", flush=True)
            except Exception as e:
                print(f"[backup] couldn't copy the database: {e}", flush=True)
            time.sleep(CHECK_EVERY)
    threading.Thread(target=run, daemon=True).start()
