"""The geometry rules d3-tube-map enforces."""

import unittest

from tubemap.derived.layout import chain, directions, place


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
