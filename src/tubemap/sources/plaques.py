"""The plaques: Open Plaques' London CSV, found on their data page.

`load(conn)` is the entry point.
"""

from pathlib import Path
from urllib.parse import urljoin, urlparse

import polars as pl
from bs4 import BeautifulSoup

from .. import db
from .retry import retrying_session

SOURCE = "openplaques_london"
BLUE_PLAQUES_PAGE = "https://openplaques.org/posts/data"
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "tmp"   # src/data/tmp
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; tube_map/1.0)"}

# The columns are pinned rather than read off the CSV so the table has a known
# shape: if OpenPlaques adds a field, it is ignored instead of failing the
# insert against a table that was created without it.
PLAQUES = {
    "table": "plaques",
    "key": ["id"],
    "attrs": [
        "machine_tag", "title", "inscription", "latitude", "longitude",
        "country", "area", "address", "erected", "main_photo", "colour",
        "organisations", "language", "series", "series_ref",
        "geolocated?", "photographed?",
        "number_of_subjects", "number_of_male_subjects",
        "number_of_female_subjects", "number_of_inanimate_subjects",
        "lead_subject_id", "lead_subject_machine_tag", "lead_subject_name",
        "lead_subject_surname", "lead_subject_sex", "lead_subject_born_in",
        "lead_subject_died_in", "lead_subject_type", "lead_subject_roles",
        "lead_subject_primary_role", "lead_subject_wikipedia",
        "lead_subject_dbpedia", "lead_subject_image", "subjects",
    ],
}

session = retrying_session()


def find_latest_london_csv(url: str = BLUE_PLAQUES_PAGE) -> str:
    """The address of the London CSV. The UK and worldwide ones sit beside it."""
    response = session.get(url, timeout=20, headers=HEADERS)
    response.raise_for_status()

    for link in BeautifulSoup(response.content, "html.parser").find_all("a", href=True):
        href = link["href"].lower()
        if "london" in href and ".csv" in href:
            return urljoin(url, link["href"])
    raise RuntimeError(f"Could not find the London CSV on {url}")


def download(dest_dir: Path = DATA_DIR) -> Path:
    """Download the London plaques CSV into `dest_dir` and return its path."""
    url = find_latest_london_csv()
    response = session.get(url, timeout=60, headers=HEADERS)
    response.raise_for_status()

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / Path(urlparse(url).path).name
    out_path.write_bytes(response.content)
    return out_path


def load(conn, dest_dir: Path = DATA_DIR) -> dict[str, dict]:
    """Download the latest London plaques and version them into the database."""
    csv_path = download(dest_dir)

    # The dump is dated in its filename, which makes a natural feed version.
    load_id = db.start_load(conn, SOURCE, csv_path.name)

    # Every column as text, for the reasons given in db.ingest_csv.
    frame = pl.read_csv(csv_path, infer_schema_length=0)

    # The dump writes an absent value as "", which would pass every IS NULL test
    # downstream, so it is made null here once for every column.
    frame = frame.with_columns(
        pl.when(pl.col(column).str.strip_chars() == "")
          .then(None).otherwise(pl.col(column)).alias(column)
        for column in frame.columns
    )

    counts = {"plaques": db.ingest(
        conn, frame, PLAQUES["table"], PLAQUES["key"], PLAQUES["attrs"], load_id)}
    conn.commit()
    return counts
