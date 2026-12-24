"""Read Wikipedia: the opening and lead image of an article, many at a time.

Unlike the other sources this has no load(conn), as there is no feed to version:
the modules in `derived` call it, and store what they keep.
"""

import re
import time
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from .retry import retrying_session

# Wikipedia returns 429 to anonymous traffic that looks like a scraper, and asks
# for a User-Agent that says who to complain to.
HEADERS = {"User-Agent": "tube_map/1.0 (https://metisveil.github.io/LondonTubeMapPlaques/)"}
API = "https://en.wikipedia.org/w/api.php"
STATION_LIST = "List of London Underground stations"

# Titles per request. `extracts` silently truncates a list longer than this.
TITLE_BATCH = 20
PAUSE_S = 0.2

# Enough for the panel on a retina screen; the originals are often megabytes.
THUMB_PX = 800

session = retrying_session()
session.headers.update(HEADERS)


# What a stripped pronunciation leaves behind: `explaintext` drops the IPA, so
# "Aldgate (/ˈɔːldɡeɪt/) is a station" arrives as "Aldgate () is a station".
HOLLOW = [(re.compile(r"\s*\(\s*[;,]?\s*\)"), ""),      # ( ), (;)
          (re.compile(r"\(\s*[;,]\s*"), "("),             # (; also known as
          (re.compile(r"\s*[;,]\s*\)"), ")"),             # also known as X;)
          (re.compile(r"\s{2,}"), " ")]


def tidy(text: str) -> str:
    """Clean up after a stripped pronunciation."""
    for pattern, replacement in HOLLOW:
        text = pattern.sub(replacement, text)
    return text.strip()


def article_url(title: str) -> str:
    """The canonical URL of an article, from its title."""
    return "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))


def follow(title: str, renamed: dict[str, str], limit: int = 5) -> str:
    """Walk a title through however many normalisations and redirects the reply reported."""
    for _ in range(limit):
        if title not in renamed:
            break
        title = renamed[title]
    return title


def reply(response: requests.Response) -> dict:
    """The body of an API response, raising if the request failed.

    MediaWiki reports its own errors, rate limits included, with a 200 and an
    "error" in the body. Read as a result, that is a batch with no articles in it.
    """
    response.raise_for_status()
    body = response.json()
    if "error" in body:
        raise requests.RequestException(f"Wikipedia: {body['error']}")
    return body


def lookup(titles: list[str], size: int, **asking: str):
    """Ask about many titles, `size` at a time, yielding for each batch:

      * the title each one leads to, after any redirects
      * the pages that came back. Properties continue independently, so a page can
        arrive in several pieces, each with only some of them.
    """
    for start in range(0, len(titles), size):
        batch = titles[start:start + size]
        params = {"action": "query", "format": "json", "redirects": "1",
                  "titles": "|".join(batch), **asking}
        renamed, pieces = {}, []

        while True:
            body = reply(session.post(API, data=params, timeout=60))
            query = body.get("query", {})
            for hop in query.get("normalized", []) + query.get("redirects", []):
                renamed[hop["from"]] = hop["to"]
            pieces += query.get("pages", {}).values()

            if "continue" not in body:
                break
            params.update(body["continue"])

        yield {title: follow(title, renamed) for title in batch}, pieces
        time.sleep(PAUSE_S)


def fetch_articles(titles: list[str], paragraphs: int = 1,
                   licence: str = "free") -> dict[str, dict]:
    """Look up many articles at once: the opening, the lead image, and the URL.

    Keyed by the title asked for rather than the one it redirected to. A title
    with no article is absent, so this doubles as a test of whether a guessed
    name exists. Only free images are returned unless `licence` is "any".

    A failed request raises: a result missing a few batches would look whole.
    """
    found, resolved = {}, {}

    for leads_to, pieces in lookup(
            titles, TITLE_BATCH, prop="extracts|pageimages|pageprops",
            exintro="1", explaintext="1", ppprop="disambiguation",
            piprop="thumbnail", pithumbsize=str(THUMB_PX), pilimit="max", pilicense=licence):
        pages = {}
        for page in pieces:
            if "missing" in page:
                continue
            known = pages.setdefault(page["title"], {})
            if page.get("extract"):
                known["extract"] = page["extract"]
            if page.get("thumbnail"):
                known["image"] = page["thumbnail"]["source"]
            if "disambiguation" in page.get("pageprops", {}):
                known["disambiguation"] = True

        resolved |= leads_to
        found.update({asked: pages[title] for asked, title in leads_to.items() if title in pages})

    return {asked: {
        "title": resolved[asked],
        "url": article_url(resolved[asked]),
        "image": page.get("image"),
        "disambiguation": bool(page.get("disambiguation")),
        "extract": [tidy(p) for p in (page.get("extract") or "").split("\n")
                    if p.strip()][:paragraphs],
    } for asked, page in found.items()}


def station_titles(page: str = STATION_LIST) -> dict[str, list[str]]:
    """Every Underground station's article, read off the list of them.

    A name can appear twice - there really are two Edgware Roads - so each maps
    to every article listed under it. Empty if the list cannot be read.
    """
    try:
        html = reply(session.get(API, timeout=30, params={
            "action": "parse", "format": "json", "page": page, "prop": "text"}))["parse"]["text"]["*"]
    except (requests.RequestException, KeyError):
        return {}

    soup = BeautifulSoup(html, "html.parser")
    listed: dict[str, list[str]] = {}

    for row in soup.select("table.wikitable tr")[1:]:
        cell = row.find(["th", "td"])
        link = cell.find("a") if cell else None
        if link and link.get("title"):
            listed.setdefault(cell.get_text(strip=True), []).append(link["title"])

    return listed
