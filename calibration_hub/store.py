"""The hub's SQLite file: the `changes` table, one row per actual change of a dataset.

See "Storage" in docs/design.md. The hub is the only writer; the file uses WAL
so it can be read (by a backup, or sqlite3 on the command line) while the hub
runs. It belongs next to the master's results/ folder and is backed up with
it, not kept in git.

What is tracked: every persistent dataset, plus the watched (config) keys
whatever their persist flag. A dataset that goes away, or stops being
persistent, gets a row with deleted = 1.

Values are stored as pyon text (the master's own format, so NaN and numpy
values survive), except values too large to keep on every change: numpy
arrays with more than MAX_ARRAY_VALUES elements and anything whose pyon text
is over MAX_VALUE_BYTES. Those keep only their digest and a description, so
the table still says when they changed.

`time_exact` = 0 marks a change found when (re)connecting to the master: the
value differs from the last one stored, so it changed at some point before
`time`, while the hub was down or disconnected. Live changes have
time_exact = 1.
"""
import hashlib
import json
import logging
import sqlite3
import time

from sipyco import pyon

from .summary import describe_array

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MAX_ARRAY_VALUES = 16
MAX_VALUE_BYTES = 1 << 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    time REAL NOT NULL,          -- Unix time the hub saw the change
    time_exact INTEGER NOT NULL, -- 1: seen as it happened; 0: found on (re)connection, happened before `time`
    deleted INTEGER NOT NULL,    -- 1: no longer a (persistent) dataset; digest and value are NULL
    digest TEXT,                 -- SHA-256 of the value, for every value
    value TEXT,                  -- pyon; NULL when deleted or too large to keep (see description)
    description TEXT,            -- for a value kept by digest only, e.g. 'array uint16 512×512'
    rid INTEGER                  -- the RID in a calibration record (JSON with "rid"), else NULL
);
CREATE INDEX IF NOT EXISTS changes_key ON changes (key, id);
"""


class Store:
    """The `changes` table. Not thread-safe: use it from the event loop's thread only."""

    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path, isolation_level=None)  # autocommit; transactions are explicit
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            raise RuntimeError("{} has schema version {}, this hub knows {}".format(path, version, SCHEMA_VERSION))
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA user_version = {}".format(SCHEMA_VERSION))
        # key -> digest of its last row (None: deleted), so the many mods that change nothing
        # stored are dismissed without a query
        self.last_digest = dict(self.db.execute(
            "SELECT key, digest FROM changes WHERE id IN (SELECT MAX(id) FROM changes GROUP BY key)"))

    def close(self):
        self.db.close()

    # Writing

    def record(self, key, value, present=True, exact=True, now=None):
        """Store a change of `key` (`present` False: deleted). Returns whether a row was written.

        Nothing is written when the value is the same as the last one stored,
        or for a deletion of a key that isn't stored or is already deleted.
        """
        if present:
            digest = value_digest(value)
            if self.last_digest.get(key) == digest and key in self.last_digest:
                return False
            text, description = encode_value(value)
            row = (key, now or time.time(), int(exact), 0, digest, text, description, record_rid(value))
        else:
            if self.last_digest.get(key) is None:  # not stored, or already deleted
                return False
            digest = None
            row = (key, now or time.time(), int(exact), 1, None, None, None, None)
        self.db.execute("INSERT INTO changes (key, time, time_exact, deleted, digest, value, description, rid)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
        self.last_digest[key] = digest
        return True

    def sync(self, values, now=None):
        """On (re)connection: `values` is every tracked dataset now (key -> value).

        Records each difference from the last stored values as a change with
        unknown time (time_exact = 0), including stored keys that are gone.
        Returns the keys written.
        """
        now = now or time.time()
        written = []
        self.db.execute("BEGIN")
        try:
            for key, value in values.items():
                if self.record(key, value, exact=False, now=now):
                    written.append(key)
            for key in list(self.last_digest):
                if key not in values and self.record(key, None, present=False, exact=False, now=now):
                    written.append(key)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            self.last_digest = dict(self.db.execute(
                "SELECT key, digest FROM changes WHERE id IN (SELECT MAX(id) FROM changes GROUP BY key)"))
            raise
        return written

    # Reading

    def latest(self, key):
        """The last stored state of `key`: (present, value, time), or None if never stored.

        value is None for a value kept by digest only.
        """
        row = self.db.execute("SELECT deleted, value, time FROM changes WHERE key = ? ORDER BY id DESC LIMIT 1",
                              (key,)).fetchone()
        if row is None:
            return None
        deleted, text, when = row
        return (not deleted, decode_value(text), when)

    def previous(self, key):
        """The value `key` had before its last change (None if none, or kept by digest only).

        After a deletion that is the deleted value; otherwise the most recent
        earlier value that differs from the current one, so A, B, A gives B.
        """
        last = self.db.execute("SELECT id, deleted, digest FROM changes WHERE key = ? ORDER BY id DESC LIMIT 1",
                               (key,)).fetchone()
        if last is None:
            return None
        last_id, deleted, digest = last
        if deleted:
            row = self.db.execute("SELECT value FROM changes WHERE key = ? AND id < ? AND deleted = 0"
                                  " ORDER BY id DESC LIMIT 1", (key, last_id)).fetchone()
        else:
            row = self.db.execute("SELECT value FROM changes WHERE key = ? AND id < ? AND deleted = 0"
                                  " AND digest != ? ORDER BY id DESC LIMIT 1", (key, last_id, digest)).fetchone()
        return decode_value(row[0]) if row else None

    def history(self, key, limit=100):
        """The last `limit` changes of `key`, newest first, as dicts (for tests and future trend views)."""
        rows = self.db.execute("SELECT time, time_exact, deleted, value, description, rid FROM changes"
                               " WHERE key = ? ORDER BY id DESC LIMIT ?", (key, limit))
        return [{"time": when, "time_exact": bool(exact), "deleted": bool(deleted),
                 "value": decode_value(text), "description": description, "rid": rid}
                for when, exact, deleted, text, description, rid in rows]


def value_digest(value):
    """SHA-256 of a dataset value, the same whether or not the value itself is stored."""
    if _is_array(value):
        header = "nparray|{}|{}|".format(value.dtype.str, value.shape).encode()
        return hashlib.sha256(header + value.tobytes()).hexdigest()
    return hashlib.sha256(_pyon(value).encode()).hexdigest()


def encode_value(value):
    """(pyon text, None), or (None, description) for a value too large to keep on every change."""
    if _is_array(value) and value.size > MAX_ARRAY_VALUES:
        return None, describe_array(value)
    text = _pyon(value)
    if len(text) > MAX_VALUE_BYTES:
        return None, "{} of {} bytes (pyon)".format(type(value).__name__, len(text))
    return text, None


def decode_value(text):
    if text is None:
        return None
    try:
        return pyon.decode(text)
    except Exception:
        logger.warning("could not decode a stored value", exc_info=True)
        return None


def record_rid(value):
    """The "rid" of a calibration record (a JSON object string), else None."""
    if not isinstance(value, str) or not value.lstrip().startswith("{"):
        return None
    try:
        rid = json.loads(value).get("rid")
    except (ValueError, AttributeError):
        return None
    return rid if isinstance(rid, int) and not isinstance(rid, bool) else None


def _pyon(value):
    try:
        return pyon.encode(value)
    except Exception:
        return "repr:" + repr(value)  # not pyon-encodable (the notifier only carries pyon, so unexpected)


def _is_array(value):
    return hasattr(value, "dtype") and hasattr(value, "shape") and hasattr(value, "tobytes") and value.shape != ()
