"""
database.py — sqlite3-compatible facade backed by PostgreSQL.

PokeNova.py was originally written against Python's stdlib `sqlite3` module,
with 200+ call sites doing `sqlite3.connect("trainers.db")` /
`sqlite3.connect("pokeapi_cache.db")` / etc. Rewriting every call site to a
native psycopg2 style would touch huge parts of a 30k-line file and be very
risky to get "perfect" by hand.

Instead, this module exposes a small compatibility layer with the same
shape as `sqlite3` (`connect()`, `Connection`, `Cursor`, `OperationalError`,
`IntegrityError`, `Error`) but backed by a pooled PostgreSQL connection.
PokeNova.py only needs ONE line changed:

    import sqlite3          ->      import database as sqlite3

Everything else (`sqlite3.connect("whatever.db")`, `cursor.execute(...)`,
`cursor.lastrowid`, `except sqlite3.OperationalError`, etc.) keeps working
because:

- All the old separate .db files (trainers.db, pokeapi_cache.db, the legacy
  t1727...db files) now collapse into ONE Postgres database. The filename
  argument to `connect()` is accepted but ignored.
- `?` placeholders are rewritten to `%s` automatically.
- `INSERT OR IGNORE` -> `INSERT ... ON CONFLICT DO NOTHING`.
- `INSERT OR REPLACE INTO <table> (...)` -> `INSERT ... ON CONFLICT (<pk>) DO
  UPDATE SET ...` using a small table -> primary-key map below.
- `... INTEGER PRIMARY KEY AUTOINCREMENT` -> `... SERIAL PRIMARY KEY` inside
  CREATE TABLE statements.
- `ALTER TABLE x ADD COLUMN y` -> `ALTER TABLE x ADD COLUMN IF NOT EXISTS y`
  so the defensive "add column if it's an old DB" pattern used throughout
  init_db() never raises (Postgres aborts the whole transaction on error,
  unlike sqlite, so avoiding the error entirely is important here).
- `cursor.lastrowid` is emulated for the tables that actually use it
  (`user_pokemon`, `user_squads`) by appending `RETURNING id` to plain
  INSERT statements and caching the returned id.
- Any Postgres error rolls back the connection immediately so the
  connection is never left "stuck" mid-aborted-transaction for the next
  statement/caller (this matters a lot given how much code in PokeNova.py
  reuses a connection across many sequential statements inside a single
  try/except).

If you add NEW tables that need `INSERT OR REPLACE` support, add their
primary key to `_TABLE_PK` below.
"""

from __future__ import annotations

import os
import re
import threading

import psycopg2
import psycopg2.extensions
import psycopg2.pool

# Auto-load a .env file sitting next to this file (or in the working dir),
# so you can just create one file on your server instead of exporting vars.
def _load_dotenv():
    for candidate in (
        os.path.join(os.path.dirname(__file__), ".env"),
        os.path.join(os.getcwd(), ".env"),
    ):
        if os.path.isfile(candidate):
            with open(candidate) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, val = line.partition("=")
                    key = key.strip()
                    val = val.strip().strip("'\"")
                    os.environ.setdefault(key, val)
            break

_load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POKENOVA_DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError(
        "\n\n"
        "  DATABASE_URL is not set!\n"
        "  PokeNova now uses PostgreSQL. Before starting the bot, run:\n\n"
        "    export POKENOVA_DATABASE_URL='postgresql://user:password@host:5432/dbname'\n\n"
        "  Get this URL from your Postgres host (Supabase → Settings → Database,\n"
        "  Railway/Render → your project dashboard, etc.).\n"
    )

# Catch template placeholders like 'host:port/dbname' before psycopg2 gives a cryptic error.
if "://user:password@" in DATABASE_URL or DATABASE_URL.endswith(":port/dbname"):
    raise RuntimeError(
        "\n\n"
        "  POKENOVA_DATABASE_URL looks like the example template, not a real URL.\n"
        "  Replace it with your actual Postgres connection string, e.g.:\n\n"
        "    export POKENOVA_DATABASE_URL='postgresql://postgres:MYPASS@db.abc123.supabase.co:5432/postgres'\n"
    )

_MIN_POOL_CONNS = int(os.environ.get("PG_POOL_MIN", "2"))
_MAX_POOL_CONNS = int(os.environ.get("PG_POOL_MAX", "20"))

_pool_lock = threading.Lock()
_pool: psycopg2.pool.ThreadedConnectionPool | None = None


def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = psycopg2.pool.ThreadedConnectionPool(
                    _MIN_POOL_CONNS, _MAX_POOL_CONNS, dsn=DATABASE_URL
                )
    return _pool


# ── sqlite3-compatible exception hierarchy ──────────────────────────────────

class Error(Exception):
    """Base class, mirrors sqlite3.Error."""


class OperationalError(Error):
    """Mirrors sqlite3.OperationalError (bad SQL, missing column/table, etc.)."""


class IntegrityError(Error):
    """Mirrors sqlite3.IntegrityError (constraint violations)."""


# ── SQL translation helpers ─────────────────────────────────────────────────

# Tables whose auto-increment primary key column is named "id". Used to
# emulate sqlite3's cursor.lastrowid via `RETURNING id`.
_SERIAL_PK_TABLES = {"user_pokemon", "user_squads", "referrals", "battle_events", "admin_logs"}

# Tables that use "INSERT OR REPLACE" in PokeNova.py, mapped to their primary
# key column, so we can rewrite to a proper Postgres UPSERT.
_TABLE_PK = {
    "users": "user_id",
    "banned_users": "user_id",
    "admin_details": "user_id",
    "head_admin_details": "user_id",
    "muted_users": "user_id",
    "mega_stone_images": "stone_name",
}

_AUTOINCREMENT_RE = re.compile(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", re.IGNORECASE)
_ALTER_ADD_COLUMN_RE = re.compile(
    r"(ALTER\s+TABLE\s+\w+\s+ADD\s+COLUMN\s+)(?!IF\s+NOT\s+EXISTS)", re.IGNORECASE
)
_INSERT_OR_IGNORE_RE = re.compile(r"INSERT\s+OR\s+IGNORE\s+INTO", re.IGNORECASE)
_INSERT_OR_REPLACE_RE = re.compile(
    r"INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*\(([^)]*)\)", re.IGNORECASE
)
_INSERT_INTO_TABLE_RE = re.compile(r"^\s*INSERT\s+INTO\s+(\w+)", re.IGNORECASE)


def _translate(sql: str) -> tuple[str, bool]:
    """Rewrite a sqlite3-flavoured SQL string to Postgres-flavoured SQL.

    Returns (translated_sql, wants_lastrowid).
    """
    wants_lastrowid = False

    # AUTOINCREMENT -> SERIAL (only matters inside CREATE TABLE statements)
    sql = _AUTOINCREMENT_RE.sub("SERIAL PRIMARY KEY", sql)

    # Defensive ALTER TABLE ADD COLUMN -> add IF NOT EXISTS so it never
    # raises (Postgres aborts the whole transaction on error; sqlite doesn't).
    sql = _ALTER_ADD_COLUMN_RE.sub(lambda m: m.group(1) + "IF NOT EXISTS ", sql)

    # INSERT OR IGNORE INTO ... -> INSERT INTO ... ON CONFLICT DO NOTHING
    if _INSERT_OR_IGNORE_RE.search(sql):
        sql = _INSERT_OR_IGNORE_RE.sub("INSERT INTO", sql)
        if not re.search(r"ON\s+CONFLICT", sql, re.IGNORECASE):
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"

    # INSERT OR REPLACE INTO table (cols) -> INSERT ... ON CONFLICT (pk) DO UPDATE SET ...
    replace_match = _INSERT_OR_REPLACE_RE.search(sql)
    if replace_match:
        table = replace_match.group(1)
        cols = [c.strip() for c in replace_match.group(2).split(",")]
        pk = _TABLE_PK.get(table)
        if not pk:
            raise OperationalError(
                f"database.py: INSERT OR REPLACE INTO '{table}' has no known primary key "
                f"mapping in _TABLE_PK — add it before this statement can run."
            )
        update_cols = [c for c in cols if c.lower() != pk.lower()]
        set_clause = ", ".join(f"{c}=EXCLUDED.{c}" for c in update_cols)
        sql = _INSERT_OR_REPLACE_RE.sub(f"INSERT INTO {table} ({', '.join(cols)})", sql, count=1)
        sql = sql.rstrip().rstrip(";")
        if update_cols:
            sql += f" ON CONFLICT ({pk}) DO UPDATE SET {set_clause}"
        else:
            sql += f" ON CONFLICT ({pk}) DO NOTHING"

    # Emulate cursor.lastrowid for plain INSERTs into known SERIAL-pk tables.
    insert_match = _INSERT_INTO_TABLE_RE.match(sql)
    if insert_match and insert_match.group(1) in _SERIAL_PK_TABLES and not re.search(
        r"RETURNING", sql, re.IGNORECASE
    ):
        sql = sql.rstrip().rstrip(";") + " RETURNING id"
        wants_lastrowid = True

    # `?` positional placeholders -> `%s` (psycopg2 / Postgres style).
    sql = sql.replace("?", "%s")

    return sql, wants_lastrowid


def _map_error(exc: Exception) -> Error:
    if isinstance(exc, psycopg2.IntegrityError):
        return IntegrityError(str(exc))
    return OperationalError(str(exc))


# ── Cursor / Connection wrappers ─────────────────────────────────────────────

class Cursor:
    __slots__ = ("_cur", "_conn", "lastrowid")

    def __init__(self, pg_cursor, conn: "Connection"):
        self._cur = pg_cursor
        self._conn = conn
        self.lastrowid = None

    def execute(self, sql: str, params=None) -> "Cursor":
        translated, wants_lastrowid = _translate(sql)
        try:
            if params is None:
                self._cur.execute(translated)
            else:
                self._cur.execute(translated, params)
        except psycopg2.Error as e:
            try:
                self._conn._pg_conn.rollback()
            except Exception:
                pass
            raise _map_error(e) from e

        if wants_lastrowid:
            row = self._cur.fetchone()
            self.lastrowid = row[0] if row else None
        return self

    def executemany(self, sql: str, seq_of_params) -> "Cursor":
        translated, _wants_lastrowid = _translate(sql)
        try:
            self._cur.executemany(translated, seq_of_params)
        except psycopg2.Error as e:
            try:
                self._conn._pg_conn.rollback()
            except Exception:
                pass
            raise _map_error(e) from e
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def fetchmany(self, size=None):
        return self._cur.fetchmany(size) if size is not None else self._cur.fetchmany()

    def __iter__(self):
        return iter(self._cur)

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description

    def close(self):
        try:
            self._cur.close()
        except Exception:
            pass


class Connection:
    __slots__ = ("_pg_conn",)

    def __init__(self, pg_conn):
        self._pg_conn = pg_conn

    def cursor(self) -> Cursor:
        return Cursor(self._pg_conn.cursor(), self)

    def execute(self, sql: str, params=None) -> Cursor:
        """Mirrors sqlite3.Connection.execute() shortcut (no explicit cursor)."""
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        try:
            self._pg_conn.commit()
        except psycopg2.Error as e:
            raise _map_error(e) from e

    def rollback(self):
        try:
            self._pg_conn.rollback()
        except psycopg2.Error:
            pass

    def close(self):
        try:
            if self._pg_conn.closed == 0:
                status = self._pg_conn.get_transaction_status()
                if status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                    self._pg_conn.rollback()
        except Exception:
            pass
        finally:
            try:
                _get_pool().putconn(self._pg_conn)
            except Exception:
                try:
                    self._pg_conn.close()
                except Exception:
                    pass

    def __enter__(self) -> "Connection":
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


def connect(_db_path_ignored: str = "", *args, **kwargs) -> Connection:
    """Drop-in replacement for sqlite3.connect(path). The path is ignored —
    every former .db file now lives as tables in one shared Postgres DB."""
    pg_conn = _get_pool().getconn()
    return Connection(pg_conn)


def close_all_pools():
    """Optional: call on clean shutdown to release all pooled connections."""
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None
