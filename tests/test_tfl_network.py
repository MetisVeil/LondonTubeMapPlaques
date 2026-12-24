"""Turning TfL route sequences into track, without the network."""

import unittest
from unittest import mock

from tubemap.sources import tfl_network
from tubemap.sources.tfl_network import _runs, _stop


class TflNetwork(unittest.TestCase):
    def test_runs(self):
        a, b, c, d = (("a", None, "A"), ("b", None, "B"), ("c", None, "C"), ("d", None, "D"))
        assert _runs([a, b, c], set()) == [[a, b, c]]
        assert _runs([a, b, c, d], {frozenset("bc")}) == [[a, b], [c, d]]     # a gap splits it
        assert _runs([c, b, a], {frozenset("ab"), frozenset("bc")}) == []     # all seen, backwards

    def test_stop(self):
        assert _stop({"id": "x", "stationId": "940GZZLUEUS", "topMostParentId": "HUBEUS",
                      "name": "Euston"}) == ("940GZZLUEUS", "HUBEUS", "Euston")

    def test_stop_sent_as_a_platform(self):
        with mock.patch.object(tfl_network, "_get", return_value={"id": "HUBNWX"}) as get:
            assert _stop({"id": "9100NWCRELL1", "topMostParentId": "9100NWCRELL1",
                          "name": "New Cross"}) == ("910GNWCRELL", "HUBNWX", "New Cross")
        get.assert_called_once_with("/StopPoint/910GNWCRELL")
