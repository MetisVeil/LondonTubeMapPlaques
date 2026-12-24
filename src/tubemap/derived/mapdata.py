"""Assemble the map that d3-tube-map draws, and write it to src/web/data/map.json.

`export(conn)` is the entry point. `layout` does the geometry and `offsets` keeps
lines apart; this reads the network, applies config/layout_overrides.json, and
puts it all in the shape the library expects.
"""

import collections
import itertools
import json
import math
import re
import sqlite3
import textwrap
from pathlib import Path

from . import layout, offsets

ROOT = Path(__file__).resolve().parents[3]
OVERRIDES_PATH = ROOT / "config" / "layout_overrides.json"   # edited by hand
WEB_DATA = ROOT / "src" / "web" / "data"                     # written by the build
MAP_PATH = WEB_DATA / "map.json"

# Grid cells per unit of compressed distance: the smallest on which every branch
# still routes.
SCALE = 1.8

# Wider than this and a label starts colliding with its neighbours, so it wraps.
LABEL_WIDTH = 11


def station_key(name: str) -> str:
    """Turn a station name into a key usable as an SVG id and readable in a diff.

    Naptan ids start with a digit, which a CSS selector cannot, and nobody can
    hand-edit an overrides file full of 940GZZLUOXC.
    """
    # Apostrophes are dropped rather than split on: KingsCross, not KingSCross.
    plain = re.sub(r"[^0-9A-Za-z ]", " ", name.replace("'", "").replace("\u2019", ""))
    return "".join(word.capitalize() for word in plain.split())


def label(name: str) -> str:
    """Wrap a long station name, the way the library's own data does."""
    return "\n".join(textwrap.wrap(name, LABEL_WIDTH, break_long_words=False))


def station_keys(stations: dict) -> dict[str, str]:
    """Map each station to the key the map files use for it.

    A few names belong to two separate stations - there really are two Edgware
    Roads - so those keys carry the Naptan id as well.
    """
    named = collections.Counter(station_key(s["name"]) for s in stations.values())
    return {uid: station_key(s["name"]) + ("_" + uid if named[station_key(s["name"])] > 1 else "")
            for uid, s in stations.items()}


def read(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    """Read the network out of the views: stations, lines, and each branch's stops."""
    # The routes and the positions are separate feeds, and a new station can reach
    # the routes first.
    unplaced = [name for (name,) in conn.execute("""
        SELECT DISTINCT n.api_name FROM tfl_network_stops n
        LEFT JOIN tfl_coordinates c ON c.StationUniqueId = n.station_uid
        WHERE c.latitude IS NULL ORDER BY n.api_name""")]
    if unplaced:
        raise ValueError(f"TfL's routes call at {', '.join(unplaced)}, "
                         "but its station data gives no position there")

    stations = {
        uid: {"name": name, "lat": lat, "lon": lon, "n_lines": n_lines}
        for uid, name, lat, lon, n_lines in conn.execute(
            "SELECT uid, name, latitude, longitude, n_lines FROM tfl_network_stations")
    }
    lines = {
        line_id: {"name": name, "colour": colour, "mode": mode}
        for line_id, name, colour, mode in conn.execute(
            "SELECT line_id, name, colour, mode FROM current_lines")
    }

    branches = collections.defaultdict(list)
    for line_id, branch, _, uid in conn.execute(
            "SELECT line_id, branch, seq, station_uid FROM tfl_network_stops "
            "ORDER BY line_id, branch, seq"):
        path = branches[(line_id, branch)]
        if not path or path[-1] != uid:      # the two halves of an interchange
            path.append(uid)

    # The API describes routes, not track, so one stretch can arrive under two
    # branch ids, or once in each direction. Only one of them is worth drawing.
    seen, kept = set(), {}
    for (line_id, branch), path in branches.items():
        if len(path) < 2:
            continue
        shape = (line_id, min(tuple(path), tuple(reversed(path))))
        if shape not in seen:
            seen.add(shape)
            kept[(line_id, branch)] = path

    return stations, lines, kept


def overrides(path: Path = OVERRIDES_PATH) -> dict:
    """Read the hand-tuning file, which is optional and may be empty."""
    if not path.exists():
        return {}
    return json.loads(path.read_text() or "{}")


def check_overrides(tuning: dict, stations: set[str], lines: set[str]) -> None:
    """Raise on a name the map does not have, which would otherwise do nothing."""
    unknown = (set(tuning.get("stations", {})) - stations) | (set(tuning.get("lines", {})) - lines)
    if unknown:
        raise ValueError(f"layout overrides name {sorted(unknown)}, which are not on the map")


def build(conn: sqlite3.Connection, scale: float = SCALE) -> dict:
    """Lay the network out and return it in the shape d3-tube-map expects."""
    stations, lines, branches = read(conn)
    keys = station_keys(stations)
    by_key = {key: uid for uid, key in keys.items()}
    if len(by_key) != len(keys):
        raise ValueError("station keys are not unique")

    tuning = overrides()
    check_overrides(tuning, set(by_key), set(lines))
    by_hand = tuning.get("stations", {})

    edges = [(path[i], path[i + 1]) for path in branches.values() for i in range(len(path) - 1)]
    coords = layout.place({uid: (s["lat"], s["lon"]) for uid, s in stations.items()},
                          edges, scale)

    # Hand-placed stations win over the generated position.
    for key, tuned in by_hand.items():
        if "coords" in tuned:
            coords[by_key[key]] = tuple(tuned["coords"])

    at = collections.defaultdict(list)
    for uid, cell in coords.items():
        at[cell].append(keys[uid])
    if clashes := [sorted(sharing) for sharing in at.values() if len(sharing) > 1]:
        raise ValueError(f"layout overrides put stations in the same place: {clashes}")

    # Routed before choosing offsets, which depend on the cells lines are drawn on.
    routed = {}
    for branch, path in sorted(branches.items()):
        nodes = layout.chain([coords[uid] for uid in path], [keys[uid] for uid in path])
        layout.directions(nodes)      # raises if the library would refuse to draw it
        routed[branch] = nodes

    shifts = offsets.side_by_side(routed, {keys[uid]: tuple(coords[uid]) for uid in stations})
    numbering = collections.Counter()
    drawn, occupied = [], set()

    for (line_id, _), nodes in sorted(routed.items()):
        shift = tuning.get("lines", {}).get(line_id, {}).get(
            "shiftNormal", shifts.get(line_id, 0))
        occupied |= set(layout.cells(nodes, shift))

        numbering[line_id] += 1
        drawn.append({
            "name": f"{line_id}-{numbering[line_id]}",
            "label": lines[line_id]["name"],
            "color": lines[line_id]["colour"],
            "mode": lines[line_id]["mode"],
            "shiftCoords": [0, 0],
            "shiftNormal": shift,
            "nodes": nodes,
        })

    offsets.hide_opposed_markers(drawn)

    # A station takes its label settings from the first line that mentions it,
    # so that is the line whose shift the label has to be corrected for.
    anchor = {}
    for line in drawn:
        for node, direction in zip(line["nodes"], layout.directions(line["nodes"])):
            if node.get("name") and node["name"] not in anchor:
                anchor[node["name"]] = (direction, line["shiftNormal"])

    label_at = layout.label_positions(
        {uid: (coords[uid], label(station["name"])) for uid, station in stations.items()},
        occupied)

    for line in drawn:
        for node in line["nodes"]:
            key = node.get("name")
            if not key:
                continue
            uid = by_key[key]
            side, extra = label_at[uid]
            if "labelPos" in by_hand.get(key, {}):
                side, extra = by_hand[key]["labelPos"], (0.0, 0.0)   # the nudge was for the old side
            direction, shift = anchor[key]
            node["labelPos"] = side
            node["labelShiftCoords"] = layout.label_shift(extra, direction, shift)
            if stations[uid]["n_lines"] > 1:
                node["marker"] = "interchange"

    return {
        "stations": {
            keys[uid]: {
                "label": label(station["name"]),
                "uid": uid,
                "lat": station["lat"],
                "lon": station["lon"],
            }
            for uid, station in stations.items()
        },
        "lines": drawn,
    }


def label_report(built: dict) -> dict[str, int]:
    """Count the labels the finished map draws close to a line, or over each other.

    The overlap count is exact. The line count reads high, because a line is
    treated as filling every cell it crosses.
    """
    occupied, anchor = set(), {}
    for line in built["lines"]:
        occupied |= set(layout.cells(line["nodes"], line["shiftNormal"]))
        for node, direction in zip(line["nodes"], layout.directions(line["nodes"])):
            if node.get("name") and node["name"] not in anchor:
                anchor[node["name"]] = (direction, line["shiftNormal"])

    boxes = {}
    for line in built["lines"]:
        for node in line["nodes"]:
            key = node.get("name")
            if not key or key in boxes:
                continue
            direction, shift = anchor[key]
            tangent = layout.COMPASS[direction]
            length = math.hypot(*tangent)
            shift_x, shift_y = node["labelShiftCoords"]
            extra = ((shift_x + shift * tangent[1] / length) * layout.LINE_WIDTH_MULTIPLIER,
                     (shift_y - shift * tangent[0] / length) * layout.LINE_WIDTH_MULTIPLIER)
            boxes[key] = layout.label_box(tuple(node["coords"]),
                                          layout.COMPASS[node["labelPos"]],
                                          built["stations"][key]["label"], extra, padding=0.0)

    over_lines = sum(any(c in occupied for c in layout.box_cells(box))
                     for box in boxes.values())

    covering = collections.defaultdict(list)
    for key, box in boxes.items():
        for cell in layout.box_cells(box):
            covering[cell].append(key)

    clashes = set()
    for keys in covering.values():
        for a, b in itertools.combinations(sorted(set(keys)), 2):
            if not (boxes[a][2] <= boxes[b][0] or boxes[b][2] <= boxes[a][0]
                    or boxes[a][3] <= boxes[b][1] or boxes[b][3] <= boxes[a][1]):
                clashes.add((a, b))

    return {"close to a line": over_lines, "overlapping": len(clashes)}


def export(conn: sqlite3.Connection, path: Path = MAP_PATH, scale: float = SCALE) -> dict:
    """Write the map out for the web page, and report what went into it."""
    built = build(conn, scale)

    # The library lets whichever line is drawn last decide where a station sits,
    # so any disagreement would quietly misplace it rather than fail.
    placed = {}
    for line in built["lines"]:
        for node in line["nodes"]:
            key = node.get("name")
            if key and placed.setdefault(key, node["coords"]) != node["coords"]:
                raise ValueError(f"{key} is in two places: {placed[key]} and {node['coords']}")
    if set(placed) != set(built["stations"]):
        raise ValueError("some stations were never drawn on a line")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(built, indent=1))

    cells = [node["coords"] for line in built["lines"] for node in line["nodes"]]
    labels = label_report(built)

    return {
        "stations": len(built["stations"]),
        "paths": len(built["lines"]),
        "nodes": sum(len(line["nodes"]) for line in built["lines"]),
        "labels": f'{labels["overlapping"]} overlapping, {labels["close to a line"]} close to a line',
        "grid": (max(c[0] for c in cells) - min(c[0] for c in cells),
                 max(c[1] for c in cells) - min(c[1] for c in cells)),
        "path": str(path),
    }
