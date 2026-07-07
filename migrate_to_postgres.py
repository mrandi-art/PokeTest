#!/usr/bin/env python3
"""
migrate_to_postgres.py — one-time SQLite -> PostgreSQL data migration for PokeNova.

WHAT THIS DOES
--------------
1. Reads your existing SQLite .db files and creates equivalent tables in
   Postgres (translating sqlite-specific syntax to Postgres-compatible SQL).
2. Copies every row across — trainers.db (users, pokemon, squads, bans,
   everything), pokeapi_cache.db (the warmed-up API cache so you don't lose
   it), and two legacy db files (merged defensively so nothing is silently
   dropped).
3. After copying data, re-syncs Postgres SERIAL sequences so the id counters
   continue from the highest migrated id — critical for tables like
   user_pokemon whose ids are stored inside squad pokemon_ids JSON arrays.

IDEMPOTENT / SAFE TO RE-RUN
----------------------------
Every INSERT uses `ON CONFLICT DO NOTHING`.  Running twice never duplicates
rows or errors out.  Your original .db files are NEVER modified or deleted.

HOW TO RUN (on your server)
----------------------------
1. Stop the bot (important — no writes during migration).
2. Install psycopg2 if you haven't already:
       pip install psycopg2-binary
3. Set your Postgres session-pooler connection string:
       export DATABASE_URL="postgresql://...your-connection-string..."
   (Same value you'll set when starting PokeNova.py from now on.)
4. Run from the same directory as PokeNova.py / database.py / your .db files:
       python3 migrate_to_postgres.py
5. Read the summary.  Per-table counts show SQLite rows vs. Postgres inserts
   vs. skipped (already present).  Any row that fails is printed explicitly.
6. Start the bot normally.  PokeNova.py now reads from Postgres automatically.

NOTE: The bot's own startup (init_db, pokeapi_cache_init, etc.) will run
CREATE TABLE IF NOT EXISTS for any tables that don't exist yet so you don't
need to worry about schema gaps between old and new code.
"""

from __future__ import annotations

import os
import re
import sqlite3 as _real_sqlite
import sys

import psycopg2
import psycopg2.extensions

DB_DIR = os.path.dirname(os.path.abspath(__file__))

TRAINERS_DB      = os.path.join(DB_DIR, "trainers.db")
POKEAPI_DB       = os.path.join(DB_DIR, "pokeapi_cache.db")
LEGACY_ADMINS_DB = os.path.join(DB_DIR, "t17273728287283373738.db")
LEGACY_DUPE_DB   = os.path.join(DB_DIR, "t1727372828728stereolodu8.db")

SERIAL_PK_TABLES = [
    "user_pokemon", "user_squads", "referrals", "battle_events", "admin_logs"
]

_AUTOINCREMENT_RE = re.compile(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", re.IGNORECASE)


def _translate_ddl(sqlite_ddl: str) -> str:
    """Convert a sqlite CREATE TABLE statement to Postgres DDL.
    Always uses an explicit `public.` schema prefix to avoid ambiguity on
    hosted Postgres services (e.g. Supabase) that have multiple schemas."""
    sql = sqlite_ddl

    sql = re.sub(
        r"CREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS)",
        "CREATE TABLE IF NOT EXISTS public.",
        sql, count=1, flags=re.IGNORECASE,
    )
    sql = re.sub(
        r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(?!public\.)",
        "CREATE TABLE IF NOT EXISTS public.",
        sql, count=1, flags=re.IGNORECASE,
    )
    sql = _AUTOINCREMENT_RE.sub("SERIAL PRIMARY KEY", sql)
    return sql


def _pg_connect() -> psycopg2.extensions.connection:
    url = os.environ.get("DATABASE_URL") or os.environ.get("POKENOVA_DATABASE_URL")
    if not url:
        print("ERROR: DATABASE_URL (or POKENOVA_DATABASE_URL) is not set.")
        sys.exit(1)
    return psycopg2.connect(url)


def _pg_table_exists(pg_cur, table_name: str) -> bool:
    pg_cur.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = %s)",
        (table_name,),
    )
    return bool(pg_cur.fetchone()[0])


def _get_sqlite_tables(sqlite_path: str) -> list[tuple[str, str]]:
    """Return [(table_name, create_sql), ...] for all user tables."""
    conn = _real_sqlite.connect(sqlite_path)
    cur  = conn.cursor()
    cur.execute(
        "SELECT name, sql FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def _ensure_table_in_pg(pg_conn, table_name: str, sqlite_ddl: str) -> None:
    pg_ddl = _translate_ddl(sqlite_ddl)
    # Use autocommit for DDL — avoids transaction-pooler interference and is
    # correct practice: CREATE TABLE IF NOT EXISTS is naturally idempotent.
    old_autocommit = pg_conn.autocommit
    pg_conn.autocommit = True
    cur = pg_conn.cursor()
    try:
        cur.execute(pg_ddl)
    except psycopg2.Error as e:
        print(f"    (DDL warning for '{table_name}': {str(e)[:100]})")
    finally:
        pg_conn.autocommit = old_autocommit


def _migrate_table(
    sqlite_path: str,
    table_name: str,
    pg_conn,
    source_label: str,
) -> tuple[int, int, int]:
    """Copy rows from one sqlite table into the matching public Postgres table.
    Returns (found, inserted, skipped_existing)."""
    s_conn = _real_sqlite.connect(sqlite_path)
    s_cur  = s_conn.cursor()
    s_cur.execute(f"SELECT * FROM {table_name}")
    rows = s_cur.fetchall()
    col_names = [d[0] for d in s_cur.description]
    s_conn.close()

    found = len(rows)
    if found == 0:
        return (0, 0, 0)

    pg_cur = pg_conn.cursor()
    if not _pg_table_exists(pg_cur, table_name):
        print(f"  [{source_label}] '{table_name}': no Postgres table found — "
              f"skipping {found} rows (bot startup will create it on first run).")
        return (found, 0, 0)

    col_list     = ", ".join(f'"{c}"' for c in col_names)
    placeholders = ", ".join(["%s"] * len(col_names))
    insert_sql   = (
        f'INSERT INTO public."{table_name}" ({col_list}) '
        f"VALUES ({placeholders}) ON CONFLICT DO NOTHING"
    )

    inserted = 0
    errors: list[tuple] = []

    BATCH = 500
    for i in range(0, len(rows), BATCH):
        batch = rows[i : i + BATCH]
        for row in batch:
            try:
                pg_cur.execute(insert_sql, tuple(row))
                if pg_cur.rowcount and pg_cur.rowcount > 0:
                    inserted += 1
            except psycopg2.Error as e:
                errors.append((row, str(e)))
                pg_conn.rollback()
        pg_conn.commit()

    skipped = found - inserted - len(errors)
    print(
        f"  [{source_label}] {table_name}: "
        f"sqlite={found}  inserted={inserted}  already_present={skipped}"
        + (f"  ERRORS={len(errors)}" if errors else "")
    )
    for row, err in errors[:3]:
        print(f"      ! row {row!r}: {err[:100]}")
    if len(errors) > 3:
        print(f"      ! ...and {len(errors) - 3} more errors")

    return (found, inserted, skipped)


def _resync_sequences(pg_conn, tables_seen: set[str]) -> None:
    print("\n== Re-syncing Postgres SERIAL sequences ==")
    for table in SERIAL_PK_TABLES:
        if table not in tables_seen:
            continue
        cur = pg_conn.cursor()
        try:
            cur.execute(
                f"""
                SELECT setval(
                    pg_get_serial_sequence('public.{table}', 'id'),
                    COALESCE((SELECT MAX(id) FROM public."{table}"), 1),
                    (SELECT MAX(id) FROM public."{table}") IS NOT NULL
                )
                """
            )
            pg_conn.commit()
            print(f"  {table}: sequence synced")
        except psycopg2.Error as e:
            pg_conn.rollback()
            print(f"  {table}: sequence sync FAILED: {e}")


def main() -> None:
    print("PokeNova  SQLite -> PostgreSQL  data migration\n" + "=" * 52)

    url = os.environ.get("DATABASE_URL") or os.environ.get("POKENOVA_DATABASE_URL")
    if not url:
        print("ERROR: Set DATABASE_URL first.\n"
              '  export DATABASE_URL="postgresql://...your-connection-string..."')
        sys.exit(1)

    if not os.path.exists(TRAINERS_DB):
        print(f"ERROR: trainers.db not found at {TRAINERS_DB}")
        print("Run this script from the same directory as PokeNova.py.")
        sys.exit(1)

    if "--yes" not in sys.argv and os.environ.get("MIGRATE_YES") != "1":
        print("This will copy your SQLite data into Postgres.")
        print("Your .db files will NOT be modified or deleted.")
        answer = input("Continue? [y/N]: ").strip().lower()
        if answer not in ("y", "yes"):
            print("Aborted.")
            sys.exit(0)

    pg_conn = _pg_connect()
    print("Connected to Postgres.\n")

    sources = [
        (TRAINERS_DB,      "trainers.db"),
        (POKEAPI_DB,       "pokeapi_cache.db"),
        (LEGACY_ADMINS_DB, "legacy-admins"),
        (LEGACY_DUPE_DB,   "legacy-dupe"),
    ]

    grand: dict[str, int] = {"found": 0, "inserted": 0, "skipped": 0}
    tables_seen: set[str] = set()

    print("== Step 1/2: creating Postgres schema from SQLite table definitions ==")
    for path, label in sources:
        if not os.path.exists(path):
            print(f"  [{label}] not found — skipping.")
            continue
        tables = _get_sqlite_tables(path)
        for tname, tsql in tables:
            _ensure_table_in_pg(pg_conn, tname, tsql)

    print()
    print("== Step 2/2: copying rows ==")
    for path, label in sources:
        if not os.path.exists(path):
            continue
        tables = _get_sqlite_tables(path)
        for tname, _ in tables:
            f, ins, sk = _migrate_table(path, tname, pg_conn, label)
            grand["found"]    += f
            grand["inserted"] += ins
            grand["skipped"]  += sk
            if f > 0:
                tables_seen.add(tname)

    _resync_sequences(pg_conn, tables_seen)
    pg_conn.close()

    print("\n" + "=" * 52)
    print("MIGRATION SUMMARY")
    print(f"  Total SQLite rows found:          {grand['found']}")
    print(f"  Rows inserted into Postgres:      {grand['inserted']}")
    print(f"  Rows already present (skipped):   {grand['skipped']}")
    print("=" * 52)
    print("\nDone.  Your original .db files were NOT modified.")
    print("Start PokeNova.py — it now uses Postgres automatically.")
    print("(Bot startup will create any tables added by newer code.)")


if __name__ == "__main__":
    main()
