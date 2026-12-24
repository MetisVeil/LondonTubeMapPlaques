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

    def test_a_page_that_arrives_in_pieces_is_put_back_together(self):
        def sent(*pieces: dict) -> mock._patch:
            bodies = [{"query": {"pages": {"1": {"title": "Ada Lovelace", **piece}}},
                       "continue": {"next": "1"}} for piece in pieces]
            del bodies[-1]["continue"]
            return mock.patch.object(wikipedia.session, "post", side_effect=[
                mock.Mock(**{"json.return_value": body}) for body in bodies])

        with mock.patch.object(wikipedia, "PAUSE_S", 0):
            with sent({"extract": "Ada was."}, {"thumbnail": {"source": "ada.jpg"}}):
                ada = fetch_articles(["Ada Lovelace"])["Ada Lovelace"]
            assert (ada["extract"], ada["image"]) == (["Ada was."], "ada.jpg")

            with sent({"pageprops": {"wikibase_item": "Q7259"}, "categories": [{"title": "Category:A"}]},
                      {"categories": [{"title": "Category:B"}]}):
                assert subject_facts.from_wikipedia(["Ada Lovelace"]) == (
                    {"Ada Lovelace": "Q7259"}, {"Ada Lovelace": ["A", "B"]})
