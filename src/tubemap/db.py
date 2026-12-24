"""SQLite storage that keeps every past version of a row (SCD type 2).

A row version records the load it first appeared in (`valid_from_load`) and the
load that replaced or removed it (`valid_to_load`, NULL while it is live), so
loading an unchanged feed again writes nothing.

Every table also gets a `current_<table>` view showing only the live versions.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "london.db"
SQL_DIR = Path(__file__).resolve().parent / "sql"

# A feed that suddenly loses more than this share of its rows is taken for a
# broken download, not news. Ten rows are always allowed, for the small tables.
# If a feed really has shrunk this far, raise it for the one build that loads it.
MAX_GONE = 0.10
MAX_GONE_ROWS = 10


def _cols(names: list[str]) -> str:
    """Comma-separate column names, quoted so keywords like "From" stay safe."""
    return ", ".join(f'"{n}"' for n in names)


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database, creating the `loads` table on first use."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS loads (
            load_id      INTEGER PRIMARY KEY,
            source       TEXT NOT NULL,
            feed_version TEXT,
            loaded_at    TEXT NOT NULL
        )
    """)
    return conn


def start_load(conn: sqlite3.Connection, source: str, feed_version: str | None = None) -> int:
    """Record an ingestion run and return its load_id."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return conn.execute(
        "INSERT INTO loads (source, feed_version, loaded_at) VALUES (?, ?, ?)",
        (source, feed_version, now),
    ).lastrowid


def ingest(conn: sqlite3.Connection, df: pl.DataFrame, table: str,
           key_cols: list[str], attr_cols: list[str], load_id: int) -> dict[str, int]:
    """Store `df` in `table`, writing new versions only for rows that changed.

    The comparison is one SQL EXCEPT in each direction, which compares whole
    rows and counts two NULLs as equal:
      * a new row that is not already live  -> inserted as a new version
      * a live row that is not in the feed  -> closed off (it changed, or it is gone)

    Raises, leaving the table alone, if too many of the live rows are gone.
    """
    cols, keys = _cols(key_cols + attr_cols), _cols(key_cols)
    typed = ", ".join(f'"{c}" TEXT' for c in key_cols + attr_cols)
    df = df.select(key_cols + attr_cols).cast(pl.Utf8)

    if df.select(key_cols).null_count().sum_horizontal().item():
        raise ValueError(f"{table}: {key_cols} contains blanks, so those rows have no identity to track")

    # One statement at a time, not executescript: that commits whatever is
    # pending, so a source failing on its second table would keep half a load.
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS "{table}" (
            row_id INTEGER PRIMARY KEY,
            {typed},
            valid_from_load INTEGER NOT NULL REFERENCES loads(load_id),
            valid_to_load   INTEGER REFERENCES loads(load_id)
        )""")
    conn.execute(f"""
        CREATE UNIQUE INDEX IF NOT EXISTS "{table}_live_key"
            ON "{table}" ({keys}) WHERE valid_to_load IS NULL""")
    conn.execute(f"""
        CREATE VIEW IF NOT EXISTS "current_{table}" AS
            SELECT * FROM "{table}" WHERE valid_to_load IS NULL""")

    conn.execute(f'CREATE TEMP TABLE "new_{table}" ({typed})')
    conn.executemany(
        f'INSERT INTO "new_{table}" ({cols}) VALUES ({", ".join(["?"] * len(df.columns))})',
        df.rows(),
    )

    # By key, so that a feed which rewords every row does not count as losing them.
    live = conn.execute(f'SELECT COUNT(*) FROM "current_{table}"').fetchone()[0]
    gone = conn.execute(f"""
        SELECT COUNT(*) FROM (SELECT {keys} FROM "current_{table}"
                              EXCEPT SELECT {keys} FROM "new_{table}")""").fetchone()[0]
    if gone > max(MAX_GONE_ROWS, live * MAX_GONE):
        raise ValueError(f"{table}: {gone} of {live} rows are missing from this download, "
                         "which looks broken, so nothing was changed")

    # Close before inserting: a changed row would briefly have two live versions,
    # which the unique index forbids.
    closed = conn.execute(f"""
        UPDATE "{table}" SET valid_to_load = ?
        WHERE valid_to_load IS NULL AND ({keys}) IN (
            SELECT {keys} FROM (
                SELECT {cols} FROM "current_{table}"
                EXCEPT
                SELECT {cols} FROM "new_{table}"
            )
        )
    """, (load_id,)).rowcount

    inserted = conn.execute(f"""
        INSERT INTO "{table}" ({cols}, valid_from_load)
        SELECT {cols}, ? FROM (
            SELECT {cols} FROM "new_{table}"
            EXCEPT
            SELECT {cols} FROM "current_{table}"
        )
    """, (load_id,)).rowcount

    conn.execute(f'DROP TABLE "new_{table}"')
    return {"inserted": inserted, "closed": closed}


def ingest_csv(conn: sqlite3.Connection, csv_path: Path, table: str,
               key_cols: list[str], attr_cols: list[str], load_id: int) -> dict[str, int]:
    """Read a CSV and store it with `ingest`.

    Every column is read as text. Guessing types from the first rows fails on a
    column that turns non-numeric later, and rewrites 1 as 1.0 when one value
    gains a decimal, which would look like every row had changed.
    """
    return ingest(conn, pl.read_csv(csv_path, infer_schema_length=0),
                  table, key_cols, attr_cols, load_id)


def replace_table(conn: sqlite3.Connection, table: str, columns: str, rows) -> None:
    """Rebuild a derived table from `rows`, all or nothing: a failure leaves the old one.

    `columns` is the inside of its CREATE TABLE.
    """
    conn.commit()
    with conn:
        conn.execute("BEGIN")       # sqlite3 only opens one by itself for the INSERT
        conn.execute(f'DROP TABLE IF EXISTS "{table}"')
        conn.execute(f'CREATE TABLE "{table}" ({columns})')
        marks = ", ".join("?" * len(conn.execute(f'SELECT * FROM "{table}"').description))
        conn.executemany(f'INSERT INTO "{table}" VALUES ({marks})', rows)


def apply_sql(conn: sqlite3.Connection, sql_dir: Path = SQL_DIR) -> list[str]:
    """Run every .sql file in `sql_dir`, in filename order.

    The files drop and recreate their views, so every build picks up any edits.
    """
    applied = []
    for path in sorted(sql_dir.glob("*.sql")):
        conn.executescript(path.read_text())
        applied.append(path.name)
    conn.commit()
    return applied
