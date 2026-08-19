"""SQLite state: what has been published, and the reply approval queue.

Its main job is making runs idempotent - a bundle is never published twice to
the same target, even if the tool is stopped and restarted mid-run.
"""

import os
import sqlite3
import threading
import time

from . import log

_LOG = log.get("state")

SCHEMA = """
CREATE TABLE IF NOT EXISTS publications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bundle_key  TEXT NOT NULL,
    bundle_name TEXT NOT NULL DEFAULT '',
    account_id  TEXT NOT NULL,
    platform    TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL,            -- post | comment | share
    ref         TEXT NOT NULL DEFAULT '', -- disambiguates e.g. subreddit
    status      TEXT NOT NULL,            -- ok | failed | skipped | dry-run
    remote_id   TEXT NOT NULL DEFAULT '',
    remote_url  TEXT NOT NULL DEFAULT '',
    error       TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_pub_unique
    ON publications (bundle_key, account_id, kind, ref)
    WHERE status = 'ok';

CREATE INDEX IF NOT EXISTS ix_pub_account_time
    ON publications (account_id, created_at);

CREATE TABLE IF NOT EXISTS reply_queue (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    platform     TEXT NOT NULL,
    account_id   TEXT NOT NULL,
    target_id    TEXT NOT NULL,
    target_url   TEXT NOT NULL DEFAULT '',
    target_text  TEXT NOT NULL DEFAULT '',
    action       TEXT NOT NULL DEFAULT 'reply',   -- reply|like|repost|follow
    draft        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending|approved|sent|rejected|failed
    error        TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    decided_at   REAL
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_reply_target
    ON reply_queue (account_id, target_id, action);
"""

# Databases written before engagement existed have no `action` column and carry
# the old two-column unique index. Both are fixed in place on open.
MIGRATIONS = [
    ("reply_queue", "action",
     "ALTER TABLE reply_queue ADD COLUMN action TEXT NOT NULL DEFAULT 'reply'"),
]


class State:
    def __init__(self, db_path):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        with self._lock:
            self._migrate()
            self._db.executescript(SCHEMA)
            self._db.commit()
        _LOG.debug("State database ready at %s", db_path)

    def _migrate(self):
        """Bring an older database up to the current schema, in place."""
        for table, column, ddl in MIGRATIONS:
            exists = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                continue                      # executescript will create it
            have = {r["name"] for r in self._db.execute(
                "PRAGMA table_info(%s)" % table)}
            if column in have:
                continue
            _LOG.info("Upgrading %s: adding %s", table, column)
            self._db.execute(ddl)
            # The old unique index did not include the new column; drop it so
            # the one in SCHEMA can be created with the wider key.
            self._db.execute("DROP INDEX IF EXISTS ix_reply_target")
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # ---------- publications ----------

    def is_done(self, bundle_key, account_id, kind="post", ref=""):
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM publications WHERE bundle_key=? AND account_id=? "
                "AND kind=? AND ref=? AND status='ok' LIMIT 1",
                (bundle_key, account_id, kind, ref),
            ).fetchone()
        return row is not None

    def get_post(self, bundle_key, account_id, ref=""):
        """Return the successful 'post' row for this bundle/account, if any."""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM publications WHERE bundle_key=? AND account_id=? "
                "AND kind='post' AND ref=? AND status='ok' "
                "ORDER BY created_at DESC LIMIT 1",
                (bundle_key, account_id, ref),
            ).fetchone()
        return dict(row) if row else None

    def record(self, bundle_key, bundle_name, account_id, platform, kind,
               status, ref="", remote_id="", remote_url="", error=""):
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO publications (bundle_key, bundle_name, account_id, "
                    "platform, kind, ref, status, remote_id, remote_url, error, "
                    "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (bundle_key, bundle_name, account_id, platform, kind, ref,
                     status, str(remote_id or ""), remote_url, error[:2000],
                     time.time()),
                )
                self._db.commit()
            except sqlite3.IntegrityError:
                # Unique index fired: it was already recorded as ok. Harmless.
                _LOG.debug("Duplicate %s for %s/%s ignored", kind, bundle_key,
                           account_id)

    def count_since(self, account_id, seconds):
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) c FROM publications WHERE account_id=? "
                "AND kind='post' AND status='ok' AND created_at >= ?",
                (account_id, time.time() - seconds),
            ).fetchone()
        return int(row["c"] if row else 0)

    def last_post_at(self, account_id):
        with self._lock:
            row = self._db.execute(
                "SELECT MAX(created_at) t FROM publications WHERE account_id=? "
                "AND kind='post' AND status='ok'",
                (account_id,),
            ).fetchone()
        return float(row["t"]) if row and row["t"] else 0.0

    # ---------- engagement ----------
    # Recorded in `publications` under a fixed bundle key, so the existing
    # unique index gives idempotency for free: one 'ok' like per account per
    # target, surviving restarts exactly like posts do.

    ENGAGE_KEY = "__engagement__"

    def engaged(self, account_id, action, target):
        return self.is_done(self.ENGAGE_KEY, account_id, action, str(target))

    def record_engagement(self, account_id, platform, action, target, result,
                          status=None):
        if status is None:
            status = "ok" if result.ok else (
                "skipped" if result.skipped else "failed")
        self.record(
            bundle_key=self.ENGAGE_KEY,
            bundle_name=action,
            account_id=account_id,
            platform=platform,
            kind=action,
            status=status,
            ref=str(target),
            remote_id=result.remote_id,
            remote_url=result.url,
            error=result.error,
        )

    def count_engagements_since(self, account_id, seconds):
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) c FROM publications WHERE account_id=? "
                "AND kind IN ('like','repost','follow') AND status='ok' "
                "AND created_at >= ?",
                (account_id, time.time() - seconds),
            ).fetchone()
        return int(row["c"] if row else 0)

    def last_engagement_at(self, account_id):
        with self._lock:
            row = self._db.execute(
                "SELECT MAX(created_at) t FROM publications WHERE account_id=? "
                "AND kind IN ('like','repost','follow') AND status='ok'",
                (account_id,),
            ).fetchone()
        return float(row["t"]) if row and row["t"] else 0.0

    def history(self, limit=200):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM publications ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def summary(self):
        """Per-account counts for the dashboard."""
        with self._lock:
            rows = self._db.execute(
                "SELECT account_id, platform, "
                "SUM(status='ok' AND kind='post') posts, "
                "SUM(status='ok' AND kind='comment') comments, "
                "SUM(status='ok' AND kind='share') shares, "
                "SUM(status='ok' AND kind IN ('like','repost','follow')) engagements, "
                "SUM(status='failed') failures "
                "FROM publications GROUP BY account_id, platform"
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- reply approval queue ----------

    def queue_reply(self, platform, account_id, target_id, target_url,
                    target_text, draft, action="reply"):
        """Add a suggested action for a human to approve. Never auto-sends.

        *action* is reply, like, repost or follow. Liking and replying to the
        same post are separate rows, each approved on its own.
        """
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO reply_queue (platform, account_id, target_id, "
                    "target_url, target_text, action, draft, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (platform, account_id, target_id, target_url,
                     target_text[:1000], action, draft, time.time()),
                )
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False  # already queued or already handled

    def pending_replies(self, limit=100):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM reply_queue WHERE status='pending' "
                "ORDER BY created_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def approved_replies(self, limit=50):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM reply_queue WHERE status='approved' "
                "ORDER BY decided_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def set_reply_status(self, reply_id, status, error="", draft=None):
        with self._lock:
            if draft is None:
                self._db.execute(
                    "UPDATE reply_queue SET status=?, error=?, decided_at=? "
                    "WHERE id=?",
                    (status, error[:1000], time.time(), reply_id),
                )
            else:
                self._db.execute(
                    "UPDATE reply_queue SET status=?, error=?, draft=?, "
                    "decided_at=? WHERE id=?",
                    (status, error[:1000], draft, time.time(), reply_id),
                )
            self._db.commit()
