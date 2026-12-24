"""The versioned tables: what opens a row version, what closes one, what a failure leaves."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

import polars as pl

from tubemap.db import get_connection, ingest, ingest_csv, replace_table, start_load


class Ingest(unittest.TestCase):
    def test_versions_and_rollback(self):
        conn = get_connection(":memory:")

        def load(table: str, rows: dict) -> tuple[int, dict]:
            load_id = start_load(conn, "test")
            frame = pl.DataFrame({"id": list(rows), "name": list(rows.values())})
            return load_id, ingest(conn, frame, table, ["id"], ["name"], load_id)

        def live() -> dict:
            return dict(conn.execute("SELECT id, name FROM current_stops"))

        first, counts = load("stops", {"a": "Angel", "b": "Bank", "c": None})
        assert counts == {"inserted": 3, "closed": 0}
        assert load("stops", {"a": "Angel", "b": "Bank", "c": None})[1] == {"inserted": 0, "closed": 0}

        # One unchanged, one changed, one removed, one new.
        second, counts = load("stops", {"a": "Angel", "b": "Bank & Monument", "d": "Debden"})
        assert counts == {"inserted": 2, "closed": 2}
        assert live() == {"a": "Angel", "b": "Bank & Monument", "d": "Debden"}
        assert conn.execute("SELECT id, name, valid_from_load, valid_to_load FROM stops "
                            "WHERE valid_to_load IS NOT NULL ORDER BY id").fetchall() == [
            ("b", "Bank", first, second), ("c", None, first, second)]
        conn.commit()

        # A load that fails part way leaves nothing of itself behind.
        load("stops", {"a": "Somewhere else"})
        try:
            ingest(conn, pl.DataFrame({"id": ["x", "x"], "name": ["one", "two"]}),
                   "points", ["id"], ["name"], start_load(conn, "test"))
            raise AssertionError("a duplicate key was accepted")
        except sqlite3.IntegrityError:
            conn.rollback()
        assert live() == {"a": "Angel", "b": "Bank & Monument", "d": "Debden"}

    def test_a_feed_that_lost_its_rows_is_refused(self):
        conn = get_connection(":memory:")

        def load(ids: range, name: str) -> dict:
            frame = pl.DataFrame({"id": [str(i) for i in ids], "name": [name] * len(ids)})
            return ingest(conn, frame, "stops", ["id"], ["name"], start_load(conn, "test"))

        load(range(200), "old")
        assert load(range(200), "new") == {"inserted": 200, "closed": 200}   # reworded, not lost
        assert load(range(180), "new") == {"inserted": 0, "closed": 20}      # a tenth may go
        with self.assertRaisesRegex(ValueError, "90 of 180 rows are missing"):
            load(range(90), "new")
        assert conn.execute("SELECT COUNT(*) FROM current_stops").fetchone() == (180,)

    def test_a_table_that_cannot_be_replaced_is_left_as_it_was(self):
        conn = get_connection(":memory:")
        replace_table(conn, "facts", "id TEXT PRIMARY KEY, name TEXT", [("a", "Angel")])
        with self.assertRaises(sqlite3.IntegrityError):
            replace_table(conn, "facts", "id TEXT PRIMARY KEY", [("b",), ("b",)])
        assert conn.execute("SELECT * FROM facts").fetchall() == [("a", "Angel")]

    def test_csv_values_are_kept_as_written(self):
        conn = get_connection(":memory:")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "stops.csv"

            def load(rows: list[str]) -> dict:
                path.write_text("\n".join(["id,level", *rows]))
                return ingest_csv(conn, path, "stops", ["id"], ["level"], start_load(conn, "test"))

            whole = [f"{i},{i}" for i in range(150)]
            load(whole)
            # Text after a hundred numbers, and a decimal among whole ones: one row each.
            assert load([*whole, "x,n/a"]) == {"inserted": 1, "closed": 0}
            assert load([*whole, "x,0.5"]) == {"inserted": 1, "closed": 1}
