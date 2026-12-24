"""Entry point for the whole pipeline.

Run it from src/ as a module, so that `utils` is importable:

    cd src && python -m handler.main

Each source fetches its data and versions it into the database; the .sql files
in utils/sql/ then rebuild the derived views on top, and the map the web page
draws is written out last. Nothing under src/data/ is committed to git, so this
is also what you run after cloning the repo.
"""

import shutil
from pathlib import Path

import requests

from utils import db
from utils.derived import (mapdata, person_articles, plaque_stations,
                           station_articles, subject_facts)
from utils.sources import plaques, tfl_network, tfl_stations

# Every source exposes SOURCE and load(conn). Add new ones here.
SOURCES = [tfl_stations, tfl_network, plaques]

# What Wikipedia and Wikidata add. Each replaces its table only once its whole
# lookup has succeeded, so an outage there costs a day's freshness and nothing
# else: the build carries on with what the last one stored.
LOOKUPS = {"subjects": subject_facts, "people": person_articles, "stations": station_articles}


def build(db_path=db.DB_PATH) -> None:
    """Refresh every source into the database, then rebuild the derived views."""
    conn = db.get_connection(db_path)
    try:
        for source in SOURCES:
            print(f"{source.SOURCE}:")
            for table, counts in source.load(conn).items():
                print(f"  {table:16} {counts['inserted']:>5} new versions, {counts['closed']:>5} closed")

        print("\nviews:")
        for name in db.apply_sql(conn):
            print(f"  {name}")

        print("\nplaques:")
        for field, value in plaque_stations.build(conn).items():
            print(f"  {field:16} {value}")

        for name, lookup in LOOKUPS.items():
            print(f"\n{name}:")
            try:
                report = lookup.build(conn)
            except requests.RequestException as error:
                report = {"WARNING": f"keeping the last build's - {type(error).__name__}: "
                                     f"{str(error)[:120]}"}
            for field, value in report.items():
                print(f"  {field:16} {value}")

        for field, value in mapdata.export_stations(conn).items():
            print(f"  {field:16} {value}")

        print("\ncategories:")
        for field, value in mapdata.export_categories(conn).items():
            print(f"  {field:16} {value}")

        print("\nmap:")
        for field, value in mapdata.export(conn).items():
            print(f"  {field:16} {value}")

        print(f"\nbuilt {db_path}")

        # Clean up downloaded CSVs; they're now in the database.
        tmp_dir = Path(db_path).parent / "tmp"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
            print(f"cleaned {tmp_dir}")
    finally:
        conn.close()


if __name__ == "__main__":
    build()
