# London Tube Map: Blue Plaques

**[View the live map](https://metisveil.github.io/LondonTubeMapPlaques/)**

[![The tube map of central London on a dark background, with stations renamed after women commemorated near them, for International Women's Day](docs/map.png)](https://metisveil.github.io/LondonTubeMapPlaques/)

London has thousands of commemorative plaques, scattered in a way that makes them
hard to visit on purpose. This project attributes each one to its nearest
stations and draws the result as a tube map, where themed maps swap the station
names for the people commemorated nearby.

The data is live from [Open Plaques](https://openplaques.org/posts/data),
[TfL](https://api.tfl.gov.uk), Wikipedia and Wikidata. The diagram is generated
here; it is not TfL's. [How this map is made](src/web/methodology.html) explains
the method in full.

## Run it

View the map from a fresh clone, no build needed:

```sh
cd src/web && python3 -m http.server 8000     # then open http://localhost:8000
```

Rebuild it from the live feeds (Python 3.12):

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m tubemap.build
```

Run the tests, which need no network:

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover tests
```

TfL allows 50 requests a minute without a key and a build makes about 40. Set
`TFL_APP_KEY` to avoid waiting when you build twice in a row.

## Where things are

```
config/
  role_categories.md      the themed maps: edit this to add or change one
  layout_overrides.json   hand-placed stations, applied over the generated layout
src/
  tubemap/build.py        the build, start to finish
  tubemap/sources/        downloads: Open Plaques, TfL stations, TfL routes, Wikipedia
  tubemap/db.py           SQLite storage that keeps every past version of a row
  tubemap/sql/            views over that database
  tubemap/derived/        everything worked out from it: distances, layout, themes, articles
  web/                    the page, plain HTML and JavaScript with no build step
  web/data/               written by the build and committed: do not edit by hand
tests/
```

A build downloads the feeds into `src/data/london.db`, matches each plaque to its
three nearest stations within a kilometre, looks up the people and stations on
Wikipedia, and writes the five files in `src/web/data/`. If Wikipedia or Wikidata
is down it keeps what the last build found; if TfL or Open Plaques is, or sends a
file with a whole line or more than a tenth of its rows missing, it stops and
changes nothing on the site.

## Add a themed map

Edit `config/role_categories.md`. No code changes are needed.

```
## Arts & Literature                        a group, which also gets a map of its own
- Music                                     a themed map
  - composer                                a role, as the plaque words it
  - occupation: musician                    or any rule from the table below
  - when: 31 August - Notting Hill Carnival
```

A map takes every man or woman who matches **any** of its rules.

| Rule | Matches |
| --- | --- |
| `subject_type`, `gender`, `colour`, `area`, `series` | that column of the plaque, exactly |
| `organisation` | part of the name of a body that put the plaque up |
| `occupation` | what Wikidata says the person did, from the list in `subject_facts.py` |
| `wikipedia` | part of the name of a Wikipedia category the person is in |
| `except` | leaves out anyone in a matching Wikipedia category |
| `when` | not a match, but when the map opens by itself: a day (`8 March - note`) or a whole month (`June - note`) |
| `about` | the Wikipedia article that explains the occasion |

A month-long map takes its whole month, ahead of any single day inside it.

## Move a station

Add it to `config/layout_overrides.json`, keyed as in `src/web/data/map.json`.
`labelPos` is the side its name goes on, as a compass point, and `shiftNormal`
holds a line to one side where it shares track with another. The build stops if a
name is not on the map, or two stations are put in the same place.

```json
{
  "stations": { "Bank": { "coords": [104, -66], "labelPos": "E" } },
  "lines": { "circle": { "shiftNormal": 1 } }
}
```

## Query the data

After a build, `station_plaques` is the view to start from:

```sql
SELECT station_name, person, role, distance_m
FROM station_plaques
WHERE rank = 1 AND role = 'composer'
ORDER BY distance_m;
```

Every downloaded table also has a `current_<table>` view of its live rows. The
table itself keeps the old ones, and `loads` lists each download.

## Deployment

`.github/workflows/deploy.yml` publishes `src/web/` to GitHub Pages. A push
runs the tests and deploys what is committed. Every day at 04:00 UTC it also
rebuilds the data, commits it and deploys that.

To run your own copy: fork it, set Pages to deploy from GitHub Actions, optionally
add a `TFL_APP_KEY` secret, and put your own contact address in `HEADERS` in
`src/tubemap/sources/wikipedia.py`. To count visits, put your
[GoatCounter](https://www.goatcounter.com) code and the address of your site in
`src/web/analytics.js`.

The database is kept in the Actions cache, with a 90-day backup as the
`london-db` artifact. To fetch it:
`gh run download --name london-db --dir src/data`.

## Credits and licences

The code is under the [MIT licence](LICENSE). What it builds on has its own terms:

* **[Open Plaques](https://openplaques.org)** - the plaques, public domain under
  [PDDL 1.0](https://opendatacommons.org/licenses/pddl/1-0/). They are volunteers:
  [add a missing plaque](https://openplaques.org/plaques/new).
* **Transport for London** - Powered by TfL Open Data. Contains OS data © Crown
  copyright and database rights 2016, and Geomni UK Map data © and database
  rights 2019. Used under the Open Government Licence v2.0 with TfL's amendments.
* **[d3-tube-map](https://github.com/johnwalley/d3-tube-map)** by John Walley and
  **[D3](https://d3js.org)** v6 by Mike Bostock, both BSD-3-Clause. d3-tube-map
  does not work with D3 v7.
* **Wikipedia** - article text and images. Each image has its own licence and
  some are not free to reuse, so check before republishing them.
