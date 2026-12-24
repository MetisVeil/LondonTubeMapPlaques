"""Which Wikipedia article is a station's own."""

import unittest

from tubemap.derived.station_articles import candidates, choose


class StationArticles(unittest.TestCase):
    def test_candidates(self):
        listed = {"Edgware Road": ["Edgware Road tube station (Bakerloo line)",
                                   "Edgware Road tube station (Circle, District and "
                                   "Hammersmith & City lines)"]}

        bakerloo = {"name": "Edgware Road", "lines": {"Bakerloo"}, "modes": {"tube"}}
        circle = {"name": "Edgware Road", "lines": {"Circle", "District"}, "modes": {"tube"}}
        assert candidates(bakerloo, listed)[0] == listed["Edgware Road"][0]
        assert candidates(circle, listed)[0] == listed["Edgware Road"][1]

        # Same name, no tube through it: the list is not about this station.
        overground = {"name": "Edgware Road", "lines": {"Mildmay"}, "modes": {"overground"}}
        assert candidates(overground, listed)[0] == "Edgware Road railway station"

        excel = {"name": "Custom House for ExCel", "lines": {"DLR"}, "modes": {"dlr"}}
        assert candidates(excel, listed)[:3] == ["Custom House DLR station",
                                                 "Custom House station",
                                                 "Custom House railway station"]
        assert candidates({"name": "Anerley", "lines": set(), "modes": {"overground"}},
                          listed)[0] == "Anerley railway station"
        assert candidates(excel, listed)[-1] == "Custom House station (London)"

    def test_choose(self):
        found = {"Cyprus": {"title": "Cyprus", "disambiguation": False},
                 "Woolwich station": {"title": "Woolwich station", "disambiguation": True},
                 "Woolwich railway station": {"title": "Woolwich railway station",
                                              "disambiguation": False},
                 "Cyprus DLR station": {"title": "Cyprus DLR station", "disambiguation": False}}
        assert choose(["Cyprus", "Cyprus DLR station"], found)["title"] == "Cyprus DLR station"
        assert choose(["Woolwich station", "Woolwich railway station"],
                      found)["title"] == "Woolwich railway station"
        assert choose(["Nowhere station"], found) is None
