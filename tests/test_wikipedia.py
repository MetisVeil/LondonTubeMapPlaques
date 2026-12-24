"""Cleaning up what Wikipedia sends back."""

import unittest
from unittest import mock

import requests

from tubemap.derived import subject_facts
from tubemap.sources import wikipedia
from tubemap.sources.wikipedia import article_url, fetch_articles, follow, tidy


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

    def test_an_error_sent_with_a_200_is_not_an_empty_result(self):
        limited = mock.Mock(**{"json.return_value": {"error": {"code": "ratelimited"}}})
        with mock.patch.object(wikipedia.session, "post", return_value=limited), \
                mock.patch.object(wikipedia.session, "get", return_value=limited):
            for lookup in (fetch_articles, subject_facts.from_wikipedia):
                with self.subTest(lookup.__name__), \
                        self.assertRaisesRegex(requests.RequestException, "ratelimited"):
                    lookup(["Ada Lovelace"])
