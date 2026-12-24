"""The geometry rules d3-tube-map enforces."""

import unittest

from tubemap.derived.layout import chain, directions, place
from tubemap.derived.offsets import hide_opposed_markers


class Layout(unittest.TestCase):
    def test_chain_joins_stations_legally(self):
        nodes = chain([(0, 0), (7, 3), (7, 12), (0, 12)], ["A", "B", "C", "D"])
        directions(nodes)
        assert [node["name"] for node in nodes if "name" in node] == ["A", "B", "C", "D"]
        assert nodes[-1]["coords"] == [0, 12]

    def test_illegal_corner_is_refused(self):
        with self.assertRaisesRegex(ValueError, "cannot draw a corner"):
            directions([{"coords": [0, 0]}, {"coords": [5, 0]}, {"coords": [5, 5]}])

    def test_no_two_stations_share_a_cell(self):
        coords = place({"a": (51.5, -0.1), "b": (51.5, -0.1), "c": (51.6, -0.2)}, [("a", "c")], 1.8)
        assert len(set(coords.values())) == 3

    def test_a_station_crossed_in_opposite_directions_keeps_one_marker(self):
        # Two would make the library divide by zero, and draw the station in the corner.
        def line(*stops: tuple) -> dict:
            return {"nodes": [{"coords": [x, 0], "name": name} for name, x in stops]}

        east, west, also_east = (line(("A", 0), ("B", 5)), line(("B", 5), ("A", 0)),
                                 line(("A", 0), ("B", 5)))
        assert hide_opposed_markers([east, also_east, west]) == 2
        assert [["hide" in node for node in drawn["nodes"]] for drawn in (east, also_east, west)] == [
            [False, False], [False, False], [True, True]]
