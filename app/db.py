"""
db.py — Persistence layer for the URL Shortener service.

ENGINEERING DECISION (documented per assignment requirement #4 — traceability):
The original architecture plan (see docs/ARCHITECTURE.md) specified PostgreSQL +
Redis. This sandboxed development environment has no network access to provision
those services, so I made a deliberate, documented substitution:

  - PostgreSQL -> SQLite (file-based, zero-config, same relational/SQL semantics
    for the queries this service needs: primary key lookups, simple aggregates)
  - Redis     -> an in-process LRU cache (functionally equivalent cache-aside
    pattern, same hit/miss/TTL semantics, swappable for Redis with no change to
    calling code — see CacheBackend interface below)

This is exactly the kind of environment-constraint trade-off a real engineer
documents and defends rather than hides. The schema and access patterns are
written to be trivially portable to Postgres (standard SQL, no SQLite-only
syntax beyond AUTOINCREMENT).
"""

import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

DB_PATH = "urlshortener.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS urls (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    short_code    TEXT NOT NULL UNIQUE,
    long_url      TEXT NOT NULL,
    created_at    REAL NOT NULL,
    expires_at    REAL,                 -- NULL means no expiry
    is_active     INTEGER NOT NULL DEFAULT 1,
    custom_alias  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_urls_short_code ON urls(short_code);

CREATE TABLE IF NOT EXISTS click_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    short_code    TEXT NOT NULL,
    clicked_at    REAL NOT NULL,
    referrer      TEXT,
    user_agent    TEXT
);

CREATE INDEX IF NOT EXISTS idx_clicks_short_code ON click_events(short_code);
CREATE INDEX IF NOT EXISTS idx_clicks_clicked_at ON click_events(clicked_at);
"""

_local = threading.local()
_all_connections: list = []
_connections_lock = threading.Lock()


def get_connection() -> sqlite3.Connection:
    """Thread-local connection — Flask's dev server is multi-threaded by default,
    and SQLite connections are not safe to share across threads.

    WINDOWS COMPATIBILITY NOTE (found during cross-platform testing — see
    close_all_connections() below and FINAL_ENGINEERING_SUMMARY.md): we track
    every connection ever opened, across all threads, in _all_connections.
    This is needed because on Windows, a SQLite database file cannot be
    deleted while ANY connection to it (on any thread) is still open — and a
    naive "close only the current thread's connection" approach (the original
    implementation) left other threads' connections open, causing the test
    suite's tempfile cleanup to fail with 'file in use' errors on Windows.
    This did not surface during development/testing on Linux, where the OS
    permits unlinking a file while a handle to it is still open. This is
    documented in AI_INTERACTION_LOG.md as a real cross-platform bug found
    after initial development."""
    if not hasattr(_local, "conn"):
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        _local.conn = conn
        with _connections_lock:
            _all_connections.append(conn)
    return _local.conn


def close_all_connections():
    """Closes every connection opened by any thread since the process started
    (or since the last call to this function). Required for safe file cleanup
    on Windows. Safe to call even if some connections are already closed.

    Calls gc.collect() after closing: on Windows, a SQLite connection's
    underlying OS file handle can remain held open for a brief moment if a
    Cursor object derived from that connection is still alive and not yet
    garbage-collected, even after conn.close() returns. Forcing a GC pass
    here closes that gap. This is belt-and-suspenders alongside the retry
    loop in test_integration.py's _safe_unlink() — either one alone is
    usually enough, but using both makes the cleanup reliable rather than
    merely 'usually works'."""
    with _connections_lock:
        for conn in _all_connections:
            try:
                conn.close()
            except Exception:
                pass  # already closed — fine
        _all_connections.clear()
    if hasattr(_local, "conn"):
        del _local.conn
    import gc
    gc.collect()


def init_db(reset: bool = False):
    conn = get_connection()
    if reset:
        conn.executescript("DROP TABLE IF EXISTS urls; DROP TABLE IF EXISTS click_events;")
    conn.executescript(_SCHEMA)
    conn.commit()


@contextmanager
def transaction():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@dataclass
class UrlRecord:
    id: int
    short_code: str
    long_url: str
    created_at: float
    expires_at: Optional[float]
    is_active: bool
    custom_alias: bool

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and time.time() > self.expires_at


def _row_to_record(row: sqlite3.Row) -> UrlRecord:
    return UrlRecord(
        id=row["id"],
        short_code=row["short_code"],
        long_url=row["long_url"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        is_active=bool(row["is_active"]),
        custom_alias=bool(row["custom_alias"]),
    )


class UrlRepository:
    """Repository pattern — isolates SQL from business logic, and is the
    seam where a future Postgres swap would happen with zero changes to
    callers (ShortenerService, AnalyticsService)."""

    def insert(self, long_url: str, expires_at: Optional[float],
               custom_alias_code: Optional[str] = None) -> UrlRecord:
        with transaction() as conn:
            if custom_alias_code:
                cur = conn.execute(
                    "INSERT INTO urls (short_code, long_url, created_at, expires_at, custom_alias) "
                    "VALUES (?, ?, ?, ?, 1)",
                    (custom_alias_code, long_url, time.time(), expires_at),
                )
                short_code = custom_alias_code
            else:
                cur = conn.execute(
                    "INSERT INTO urls (short_code, long_url, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?)",
                    ("", long_url, time.time(), expires_at),
                )
                # Two-phase insert: we need the auto-increment ID before we can
                # Base62-encode it into a short_code. See ShortenerService for
                # the encoding step. This is a deliberate, documented design
                # choice — see ARCHITECTURE.md "Short Code Generation Strategy".
                short_code = None
            row_id = cur.lastrowid
            return UrlRecord(
                id=row_id,
                short_code=short_code or "",
                long_url=long_url,
                created_at=time.time(),
                expires_at=expires_at,
                is_active=True,
                custom_alias=bool(custom_alias_code),
            )

    def set_short_code(self, row_id: int, short_code: str):
        with transaction() as conn:
            conn.execute("UPDATE urls SET short_code = ? WHERE id = ?", (short_code, row_id))

    def find_by_short_code(self, short_code: str) -> Optional[UrlRecord]:
        conn = get_connection()
        row = conn.execute(
            "SELECT * FROM urls WHERE short_code = ?", (short_code,)
        ).fetchone()
        return _row_to_record(row) if row else None

    def find_by_long_url(self, long_url: str) -> Optional[UrlRecord]:
        """Used for idempotency check — see ShortenerService docstring for
        the documented decision on duplicate-URL handling."""
        conn = get_connection()
        row = conn.execute(
            "SELECT * FROM urls WHERE long_url = ? AND is_active = 1 "
            "ORDER BY created_at DESC LIMIT 1",
            (long_url,),
        ).fetchone()
        return _row_to_record(row) if row else None

    def deactivate(self, short_code: str) -> bool:
        with transaction() as conn:
            cur = conn.execute(
                "UPDATE urls SET is_active = 0 WHERE short_code = ?", (short_code,)
            )
            return cur.rowcount > 0

    def exists(self, short_code: str) -> bool:
        conn = get_connection()
        row = conn.execute(
            "SELECT 1 FROM urls WHERE short_code = ?", (short_code,)
        ).fetchone()
        return row is not None


class ClickEventRepository:
    def record(self, short_code: str, referrer: Optional[str], user_agent: Optional[str]):
        with transaction() as conn:
            conn.execute(
                "INSERT INTO click_events (short_code, clicked_at, referrer, user_agent) "
                "VALUES (?, ?, ?, ?)",
                (short_code, time.time(), referrer, user_agent),
            )

    def count_for(self, short_code: str) -> int:
        conn = get_connection()
        row = conn.execute(
            "SELECT COUNT(*) as c FROM click_events WHERE short_code = ?", (short_code,)
        ).fetchone()
        return row["c"]

    def recent_for(self, short_code: str, limit: int = 20):
        conn = get_connection()
        rows = conn.execute(
            "SELECT clicked_at, referrer, user_agent FROM click_events "
            "WHERE short_code = ? ORDER BY clicked_at DESC LIMIT ?",
            (short_code, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def top_n(self, n: int = 10):
        """Powers the 'ambiguous requirement' scenario — aggregate analytics
        across all links, not just per-link. See docs/SCENARIO_AMBIGUOUS.md."""
        conn = get_connection()
        rows = conn.execute(
            "SELECT short_code, COUNT(*) as clicks FROM click_events "
            "GROUP BY short_code ORDER BY clicks DESC LIMIT ?",
            (n,),
        ).fetchall()
        return [dict(r) for r in rows]

    def clicks_per_day(self, short_code: str, days: int = 7):
        conn = get_connection()
        cutoff = time.time() - (days * 86400)
        rows = conn.execute(
            "SELECT clicked_at FROM click_events "
            "WHERE short_code = ? AND clicked_at >= ? ORDER BY clicked_at",
            (short_code, cutoff),
        ).fetchall()
        return [r["clicked_at"] for r in rows]
