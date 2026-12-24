"""The versioned tables: what opens a row version, what closes one, what a failure leaves."""

import sqlite3
import unittest

import polars as pl

from utils.db import get_connection, ingest, start_load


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
