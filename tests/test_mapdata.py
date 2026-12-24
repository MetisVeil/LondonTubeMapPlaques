"""Building the map: what is refused, and what a hand-placed station changes."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tubemap import db
from tubemap.derived import exports, mapdata

STOPS = {"a": ("Angel", 51.53, -0.10), "b": ("Bank", 51.51, -0.09), "c": ("Oval", 51.48, -0.11)}


def network() -> sqlite3.Connection:
    """One line through three stations, under the real views."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE current_stations (UniqueId, Name);
        CREATE TABLE current_station_points (StationUniqueId, AreaName, Lat, Lon);
        CREATE TABLE current_lines (line_id, name, colour, mode);
        CREATE TABLE current_route_sequence
            (line_id, branch, seq, station_id, top_most_parent_id, station_name);
        INSERT INTO current_lines VALUES ('northern', 'Northern', '#000000', 'tube');
    """)
    for seq, (uid, (name, lat, lon)) in enumerate(STOPS.items()):
        conn.execute("INSERT INTO current_stations VALUES (?, ?)", (uid, name))
        conn.execute("INSERT INTO current_station_points VALUES (?, NULL, ?, ?)", (uid, lat, lon))
        conn.execute("INSERT INTO current_route_sequence VALUES ('northern', 'a-c', ?, ?, NULL, ?)",
                     (seq, uid, name))
    db.apply_sql(conn)
    return conn


def build(conn: sqlite3.Connection, **tuning) -> dict:
    with mock.patch.object(mapdata, "overrides", return_value=tuning):
        return mapdata.build(conn)


def nodes(built: dict) -> dict[str, dict]:
    return {node["name"]: node for line in built["lines"] for node in line["nodes"] if "name" in node}


class Mapdata(unittest.TestCase):
    def test_a_station_with_no_position_is_named(self):
        conn = network()
        conn.execute("INSERT INTO current_route_sequence VALUES "
                     "('northern', 'a-c', 3, 'new', NULL, 'Brand New')")
        with self.assertRaisesRegex(ValueError, "Brand New"):
            build(conn)

    def test_overrides_are_checked(self):
        conn = network()
        with self.assertRaisesRegex(ValueError, "Bnak"):
            build(conn, stations={"Bnak": {"labelPos": "E"}})
        with self.assertRaisesRegex(ValueError, "picadilly"):
            build(conn, lines={"picadilly": {"shiftNormal": 1}})
        with self.assertRaisesRegex(ValueError, "same place.*Angel.*Bank"):
            build(conn, stations={"Angel": {"coords": [9, 9]}, "Bank": {"coords": [9, 9]}})

    def test_a_label_moved_by_hand_drops_its_old_nudge(self):
        pushed = {uid: ("W", (-2.0, 1.6)) for uid in STOPS}
        with mock.patch.object(mapdata.layout, "label_positions", return_value=pushed):
            placed = nodes(build(network(), stations={"Bank": {"labelPos": "E"}}))
        assert (placed["Bank"]["labelPos"], placed["Bank"]["labelShiftCoords"]) == ("E", [0, 0])
        assert placed["Angel"]["labelPos"] == "W" and placed["Angel"]["labelShiftCoords"] != [0, 0]

    def test_a_map_that_fails_its_checks_is_not_written(self):
        undrawn = {"stations": {"Angel": {}, "Bank": {}},
                   "lines": [{"nodes": [{"coords": [0, 0], "name": "Angel"}], "shiftNormal": 0}]}
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(mapdata, "build", return_value=undrawn):
            path = Path(folder) / "map.json"
            with self.assertRaisesRegex(ValueError, "never drawn"):
                mapdata.export(None, path)
            assert not path.exists()

    def test_a_theme_name_may_have_brackets(self):
        person = {"person": "Ada Lovelace", "wikipedia": None}
        theme = {"name": "Scientists (all)", "group": None, "when": None, "about": None,
                 "stations": {"a": person}}
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(exports.categories, "build", return_value=[theme]), \
                mock.patch.object(exports, "export_people"), mock.patch.object(exports, "export_season"):
            path = Path(folder) / "categories.json"
            assert exports.export_categories(network(), path)["widest"] == "Scientists (all) (1 stations)"
            assert list(json.loads(path.read_text())[0]["stations"]) == ["Angel"]
