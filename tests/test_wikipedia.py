"""Cleaning up what Wikipedia sends back."""

import unittest

from utils.sources.wikipedia import article_url, follow, tidy


class Wikipedia(unittest.TestCase):
    def test_tidy(self):
        assert tidy("Aldgate () is a station.") == "Aldgate is a station."
        assert tidy("King's Cross (; also known as X) is") == "King's Cross (also known as X) is"
        assert tidy("Bank (/bæŋk/) is") == "Bank (/b\u00e6\u014bk/) is"     # a real one survives
        assert tidy("Foo (born 1900;) is") == "Foo (born 1900) is"

    def test_titles(self):
        assert article_url("Oval tube station") == "https://en.wikipedia.org/wiki/Oval_tube_station"
        assert follow("Old", {"Old": "Newer", "Newer": "Current"}) == "Current"
        assert follow("Loop", {"Loop": "Loop"}) == "Loop"
