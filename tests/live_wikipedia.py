"""Checks against the real Wikipedia. Not named test_*, so a normal run skips them:

    PYTHONPATH=src python -m unittest tests/live_wikipedia.py
"""

import unittest

from tubemap.sources.wikipedia import fetch_articles, station_titles


class LiveWikipedia(unittest.TestCase):
    def test_articles(self):
        blitz = fetch_articles(["The Blitz"], paragraphs=2)["The Blitz"]
        assert blitz["title"] == "The Blitz" and len(blitz["extract"]) == 2
        assert blitz["url"] == "https://en.wikipedia.org/wiki/The_Blitz"

        # A real name, a name that only redirects, and a name with no article at all.
        got = fetch_articles(["Oval tube station", "Angel station", "Nowhere tube station",
                              "Woolwich station"])
        assert "Nowhere tube station" not in got
        assert got["Woolwich station"]["disambiguation"] is True
        assert got["Oval tube station"]["disambiguation"] is False
        assert got["Angel station"]["title"] == "Angel tube station"
        assert got["Oval tube station"]["image"].startswith("https://")
        assert len(got["Oval tube station"]["extract"]) == 1
        assert "Northern line" in got["Oval tube station"]["extract"][0]

    def test_station_list(self):
        listed = station_titles()
        assert listed["Aldgate"] == ["Aldgate tube station"]
        assert len(listed["Edgware Road"]) == 2       # there really are two of them
