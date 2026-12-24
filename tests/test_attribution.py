"""Which station a plaque belongs to, and whose name a themed map puts there."""

import math
import sqlite3
import tempfile
import unittest
from unittest import mock

from tubemap import db
from tubemap.derived import categories, mapdata, person_articles, plaque_stations

METRES_PER_DEGREE = 6_371_000 * math.pi / 180


def at(north: float, east: float) -> tuple[float, float]:
    """The latitude and longitude that many metres from Angel."""
    return (51.5 + north / METRES_PER_DEGREE,
            -0.1 + east / (METRES_PER_DEGREE * math.cos(math.radians(51.5))))


def london(*plaques: dict) -> sqlite3.Connection:
    """Three stations, under the real views: Bank 600m east of Angel, Euston 3km north.

    TfL's routes and station files disagree about Euston's id, as they really do.
    """
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE current_stations (UniqueId, Name);
        CREATE TABLE current_station_points (StationUniqueId, AreaName, Lat, Lon);
        CREATE TABLE current_route_sequence
            (line_id, branch, seq, station_id, top_most_parent_id, station_name);
        INSERT INTO current_stations VALUES ('ANG', 'Angel'), ('BNK', 'Bank'), ('HUBEUS', 'Euston');
        INSERT INTO current_route_sequence VALUES
            ('northern', 'x', 0, 'EUS', 'HUBEUS', 'Euston'),
            ('northern', 'x', 1, 'ANG', NULL, 'Angel'),
            ('northern', 'x', 2, 'BNK', NULL, 'Bank');
        CREATE TABLE subject_facts (subject, kind, value);
        CREATE TABLE current_plaques
            (id, latitude, longitude, title, inscription, address, colour, erected, main_photo,
             area, series, organisations, lead_subject_name, lead_subject_primary_role,
             lead_subject_roles, lead_subject_sex, lead_subject_type DEFAULT 'man',
             lead_subject_born_in, lead_subject_died_in, lead_subject_wikipedia, lead_subject_image);
    """)
    for uid, place in (("ANG", at(0, 0)), ("BNK", at(0, 600)), ("HUBEUS", at(3000, 0))):
        conn.execute("INSERT INTO current_station_points VALUES (?, 'ENTR', ?, ?)", (uid, *place))
    for plaque in plaques:
        conn.execute(f"INSERT INTO current_plaques ({', '.join(plaque)}) "
                     f"VALUES ({', '.join('?' * len(plaque))})", tuple(plaque.values()))
    db.apply_sql(conn)
    return conn


def plaque(uid: str, place: tuple = (None, None), person: str | None = None,
           wikipedia: str | None = None) -> dict:
    return {"id": uid, "latitude": place[0], "longitude": place[1],
            "lead_subject_name": person or uid, "lead_subject_wikipedia": wikipedia}


class NearestStations(unittest.TestCase):
    def test_nearest_first_and_nothing_past_a_kilometre(self):
        conn = london(plaque("between", at(0, 100)),
                      plaque("just inside", at(3990, 0)),
                      plaque("just outside", at(4010, 0)),
                      plaque("never positioned"))
        plaque_stations.build(conn)

        assert [(uid, rank, station, round(metres)) for uid, rank, station, metres in conn.execute(
            "SELECT plaque_id, rank, station_uid, distance_m FROM plaque_stations "
            "ORDER BY plaque_id, rank")] == [("between", 1, "ANG", 100),
                                             ("between", 2, "BNK", 500),
                                             ("just inside", 1, "HUBEUS", 990)]

    def test_two_stations_with_one_name_keep_separate_keys(self):
        assert mapdata.station_keys({"BAK": {"name": "Edgware Road"}, "CIR": {"name": "Edgware Road"},
                                     "KX": {"name": "King's Cross"}}) == {
            "BAK": "EdgwareRoad_BAK", "CIR": "EdgwareRoad_CIR", "KX": "KingsCross"}


class Themes(unittest.TestCase):
    def test_any_rule_matches_and_an_exception_wins(self):
        conn = london(*({"id": uid, "lead_subject_primary_role": role, **columns}
                        for uid, role, columns in (
                            ("by role", "Composer", {}),
                            ("by role, curly apostrophe", "children\u2019s author", {}),
                            ("by role, numbered", "58th Prime Minister", {}),
                            ("by colour", "baker", {"colour": "green"}),
                            ("by occupation", "baker", {"lead_subject_wikipedia": "wiki/Ella"}),
                            ("by category", "baker", {"lead_subject_wikipedia": "wiki/Ronnie"}),
                            ("no rule", "baker", {"lead_subject_wikipedia": "wiki/Paul"}),
                            ("excepted", "composer", {"lead_subject_wikipedia": "wiki/Max"}),
                            ("not a person", "composer", {"lead_subject_type": "place"}))))
        conn.executemany("INSERT INTO subject_facts VALUES (?, ?, ?)", [
            ("wiki/Ella", "occupation", "musician"),
            ("wiki/Ronnie", "wikipedia", "British jazz saxophonists"),
            ("wiki/Paul", "occupation", "painter"),
            ("wiki/Max", "wikipedia", "Composers of film scores")])

        with tempfile.NamedTemporaryFile("w", suffix=".md") as file:
            file.write("## Arts\n- Music\n  - composer\n  - children's author\n  - prime minister\n"
                       "  - colour: green\n"
                       "  - occupation: musician\n  - wikipedia: jazz\n  - except: film scores\n")
            file.flush()
            music, = categories.parse(file.name)

        assert set(categories.plaques_for(conn, music)) == {
            "by role", "by role, curly apostrophe", "by role, numbered", "by colour",
            "by occupation", "by category"}

    def names(self, *plaques: dict) -> dict[str, str]:
        """Who each station gets when every one of `plaques` fits the theme."""
        conn = london(*plaques)
        plaque_stations.build(conn)
        chosen = categories.assign(conn, [p["id"] for p in plaques])
        return {uid: found["person"] for uid, found in chosen.items()}

    def test_a_taken_station_sends_the_next_person_to_their_second(self):
        # All three are nearest to Angel. Ada is closest to it, and of the other two
        # Cy is closer to Bank, which leaves Bob without a station.
        assert self.names(plaque("1", at(0, 200), "Bob"), plaque("2", at(0, 100), "Ada"),
                          plaque("3", at(0, 250), "Cy")) == {"ANG": "Ada", "BNK": "Cy"}

    def test_a_person_appears_once_however_many_plaques_they_have(self):
        # By Wikipedia page where there is one, so a second spelling is still the same
        # person, and two people who share a name are not. By name where there is none.
        assert self.names(plaque("1", at(0, 10), "Charles Dickens", "wiki/Dickens"),
                          plaque("2", at(3000, 20), "C. Dickens", "wiki/Dickens")) == {
            "ANG": "Charles Dickens"}
        assert self.names(plaque("1", at(0, 10), "Rowland Hill", "wiki/Hill"),
                          plaque("2", at(3000, 20), "Rowland Hill", "wiki/Hill_(preacher)")) == {
            "ANG": "Rowland Hill", "HUBEUS": "Rowland Hill"}
        assert self.names(plaque("1", at(0, 10), "Ada"), plaque("2", at(3000, 20), "Ada")) == {
            "ANG": "Ada"}

    def test_a_group_covers_everything_under_it_but_special_ones(self):
        def theme(name: str, group: str, *plaques: str) -> dict:
            return {"name": name, "group": group, "plaques": set(plaques)}

        arts, = categories.whole_groups([theme("Music", "Arts", "Holst", "Chaplin"),
                                         theme("Stage", "Arts", "Chaplin", "Garrick"),
                                         theme("Women", "Special", "Ada")])
        assert (arts["name"], arts["plaques"]) == ("Arts", {"Holst", "Chaplin", "Garrick"})

    def test_an_exception_in_one_category_leaves_the_rest_of_its_group_alone(self):
        conn = london(*({**plaque(uid, at(0, metres), wikipedia=f"wiki/{uid}"),
                         "lead_subject_primary_role": role}
                        for uid, metres, role in (("Chaplin", 10, "actor"), ("Korngold", 590, "composer"))))
        conn.executemany("INSERT INTO subject_facts VALUES (?, 'wikipedia', 'Composers of film scores')",
                         [("wiki/Chaplin",), ("wiki/Korngold",)])
        plaque_stations.build(conn)
        with tempfile.NamedTemporaryFile("w", suffix=".md") as file, \
                mock.patch.object(categories, "explain", return_value={}):
            file.write("## Arts\n- Music\n  - composer\n  - except: film scores\n- Stage\n  - actor\n")
            file.flush()
            built = {theme["name"]: [p["person"] for p in theme["stations"].values()]
                     for theme in categories.build(conn, file.name)}
        assert built == {"Arts": ["Chaplin"], "Stage": ["Chaplin"]}

    def test_wikipedias_portrait_comes_before_the_plaques_own(self):
        conn = london(*({**plaque(uid, at(0, metres), wikipedia=f"wiki/{uid}"),
                         "lead_subject_image": "deleted.jpg"}
                        for uid, metres in (("Nehru", 10), ("Nobody", 590))))
        plaque_stations.build(conn)
        db.replace_table(conn, person_articles.TABLE, person_articles.COLUMNS,
                         [("wiki/Nehru", "Nehru", "url", "current.jpg", None)])
        chosen = categories.assign(conn, {"Nehru", "Nobody"})
        assert {p["person"]: p["person_image"] for p in chosen.values()} == {
            "Nehru": "current.jpg", "Nobody": "deleted.jpg"}
