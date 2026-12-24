"""The themed maps: reading the rules, and choosing the one that opens each day."""

import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from utils.derived.categories import (ENOUGH, bare_weeks, explain, in_season, occasion_text,
                                      parse, when, why)
from utils.sources import wikipedia

FULL, THIN = dict.fromkeys(range(ENOUGH)), dict.fromkeys(range(ENOUGH - 1))
YEAR = [{"name": "IWD", "group": "Special", "when": when("8 March"), "stations": FULL},
        {"name": "BHM", "group": "Special", "when": when("October"), "stations": FULL},
        {"name": "Men", "group": "Special", "when": None, "stations": FULL},
        {"name": "Law", "group": "Arts", "when": None, "stations": THIN},
        {"name": "A", "group": "Arts", "when": None, "stations": FULL},
        {"name": "B", "group": "Arts", "when": None, "stations": FULL}]
day = datetime.date


class Categories(unittest.TestCase):
    def test_config_is_valid(self):
        categories = parse(Path(__file__).parents[1] / "config" / "role_categories.md")
        names = [category["name"] for category in categories]
        assert names and len(names) == len(set(names))

    def test_unknown_field_is_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md") as file:
            file.write("## Group\n- Theme\n  - colr: blue\n")
            file.flush()
            with self.assertRaisesRegex(ValueError, "unknown field 'colr'"):
                parse(file.name)

    def test_when(self):
        assert when("October") == {"month": 10, "day": None, "note": ""}
        assert when("8 March — International Women's Day") == {
            "month": 3, "day": 8, "note": "International Women's Day"}
        assert when("october - Black History Month") == {
            "month": 10, "day": None, "note": "Black History Month"}

    def test_impossible_dates_are_refused(self):
        for date in ("31 June", "29 February", "0 May"):
            with self.subTest(date), self.assertRaises(ValueError):
                when(date)

    def test_an_outage_keeps_the_last_texts(self):
        conn = sqlite3.connect(":memory:")
        pride = {"title": "Pride Month", "extract": ["June."], "url": "u"}
        with mock.patch.object(wikipedia, "fetch_articles", return_value={"Pride Month": pride}):
            assert explain(conn, ["Pride Month"]) == {"Pride Month": pride}
        with mock.patch.object(wikipedia, "fetch_articles", side_effect=requests.ConnectionError):
            assert explain(conn, ["Pride Month"]) == {"Pride Month": pride}

    def test_in_season(self):
        assert in_season(YEAR, day(2026, 3, 2))["name"] == "IWD"     # six days ahead
        assert in_season(YEAR, day(2026, 3, 8))["name"] == "IWD"     # the day itself
        assert in_season(YEAR, day(2026, 3, 9))["name"] in ("A", "B")      # a day past: a turn
        assert in_season(YEAR, day(2026, 10, 20))["name"] == "BHM"   # all month
        assert in_season(YEAR, day(2025, 12, 30))["name"] in ("A", "B")    # reaches over new year
        assert in_season(YEAR, day(2027, 3, 4))["name"] == "IWD"     # and finds it next year
        assert in_season([], day(2026, 3, 2)) is None

    def test_a_month_keeps_its_whole_month(self):
        # A month-long theme keeps its whole month, dates inside it or just after it included.
        june = [{"name": "Reform", "group": "Arts", "when": when("7 June"), "stations": FULL},
                {"name": "NHS", "group": "Arts", "when": when("5 July"), "stations": FULL},
                {"name": "Pride", "group": "Special", "when": when("June"), "stations": FULL}]
        assert {in_season(june, day(2027, 6, d))["name"] for d in range(1, 31)} == {"Pride"}
        assert in_season(june, day(2027, 5, 31)) is None
        assert in_season(june, day(2027, 7, 1))["name"] == "NHS"

    def test_why(self):
        assert why(YEAR[0], YEAR, day(2026, 3, 2)) == "8 March"  # the fixture has no note
        assert occasion_text(when("8 March - International Women's Day")) == (
            "8 March - International Women's Day")
        assert why(YEAR[1], YEAR, day(2026, 10, 20)) == "October"
        assert why(YEAR[4], YEAR, day(2026, 5, 4)) == (          # a turn borrows the next date
            "This week's map - next on the calendar is October")
        assert why(YEAR[4], [YEAR[4]], day(2026, 5, 4)) == "This week's map"

    def test_bare_weeks(self):
        assert bare_weeks(YEAR, 2027) == 45      # one date and one month reach 7 weeks
        assert bare_weeks([YEAR[2]], 2027) == 52  # a theme with no occasion reaches nothing
