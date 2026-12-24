"""From the Wikipedia address on a plaque to an article title, and back to a portrait."""

import sqlite3
import unittest
from unittest import mock

import requests

from tubemap import db
from tubemap.derived.person_articles import COLUMNS, TABLE, build, portraits, subjects
from tubemap.sources import wikipedia


class PersonArticles(unittest.TestCase):
    def test_subjects_and_portraits(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript("""
            CREATE TABLE current_plaques (lead_subject_wikipedia TEXT);
            INSERT INTO current_plaques VALUES
                ('https://en.wikipedia.org/wiki/Ada_Lovelace'),
                ('https://en.wikipedia.org/wiki/Ada_Lovelace'),
                ('https://en.wikipedia.org/wiki/Jimi_Hendrix'),
                (NULL);
        """)
        assert subjects(conn) == {
            "https://en.wikipedia.org/wiki/Ada_Lovelace": "Ada Lovelace",
            "https://en.wikipedia.org/wiki/Jimi_Hendrix": "Jimi Hendrix"}

        # A percent-encoded title, which is how an apostrophe reaches the dump.
        conn.execute("INSERT INTO current_plaques VALUES "
                     "('https://en.wikipedia.org/wiki/Bridget_O%27Connor')")
        assert subjects(conn)["https://en.wikipedia.org/wiki/Bridget_O%27Connor"] \
            == "Bridget O'Connor"

        assert portraits(conn) == {}         # no table yet
        db.replace_table(conn, TABLE, COLUMNS, [
            ("u", "Ada Lovelace", "url", "portrait.jpg", "Ada was."),
            ("v", "Nobody", "url", None, "Nobody was.")])
        assert portraits(conn) == {"u": "portrait.jpg"}

        # An outage reaches tubemap.build, which reports it, and the last articles stay.
        with mock.patch.object(wikipedia, "fetch_articles", side_effect=requests.ConnectionError):
            with self.assertRaises(requests.RequestException):
                build(conn)
        assert portraits(conn) == {"u": "portrait.jpg"}
