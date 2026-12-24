"""Keep lines that share a corridor or a station from being drawn over each other.

The library draws a line `shiftNormal` line widths to one side of its own
coordinates. `side_by_side` chooses that offset for every line.
"""

import collections
import itertools
import math

from . import layout

# The offsets to hand out, nearest the centre line first. Capped at one width
# either side: each branch is offset along its own normal, so a line tears open
# at its junctions as the offset grows, and a gap reads as the line ending.
OFFSETS = [0, 1, -1]

# What an offset costs, against 1 for each cell shared with another line: seeming
# to stop at a station the line runs past, and leaving its own coordinates.
PHANTOM_COST = 5
DRIFT_COST = 1

# How far a line may be torn open at its own junctions, in grid cells. A limit
# rather than a cost, so a line that cannot move without tearing never moves.
MAX_BREAK = 1.2


def travel_axis(before: dict, after: dict) -> tuple[int, int]:
    """The axis a segment runs along, opposite directions folded together.

    Two lines share a corridor whichever way round they run it, so N and S are
    the same. The axis is what tells sharing a corridor from a plain crossing.
    """
    dx = after["coords"][0] - before["coords"][0]
    dy = after["coords"][1] - before["coords"][1]
    step = ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))
    return step if step > (0, 0) else (-step[0], -step[1])


def drawn_lanes(nodes: list[dict], shift: float):
    """Every (cell, axis) pair a branch is drawn through at `shift`."""
    for before, after in zip(nodes, nodes[1:]):
        along = travel_axis(before, after)
        for cell in layout.cells([before, after], shift):
            yield cell, along


def phantom_stops(branches: list, shift: float, stations: dict, served: set) -> int:
    """Count the stations a line is drawn beside but does not call at.

    A line passing within one cell of a station touches its marker, and so reads
    as stopping there.
    """
    drawn = {cell for nodes in branches for cell, _ in drawn_lanes(nodes, shift)}
    beside = {(x + dx, y + dy) for x, y in drawn
              for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return sum(1 for key, cell in stations.items()
               if cell in beside and key not in served)


def worst_junction_break(branches: list, shift: float) -> float:
    """The widest gap a line is torn open by at its own junctions.

    Each segment moves along its *own* normal, so where two branches meet on
    different bearings, their shifted ends no longer coincide.
    """
    drawn = collections.defaultdict(list)
    for nodes in branches:
        for index, node in enumerate(nodes):
            if not node.get("name"):
                continue
            for start in (index - 1, index):
                if 0 <= start < len(nodes) - 1:
                    (x, y) = nodes[start]["coords"]
                    (to_x, to_y) = nodes[start + 1]["coords"]
                    length = math.hypot(to_x - x, to_y - y) or 1.0
                    drawn[node["name"]].append((
                        node["coords"][0] + layout.LINE_WIDTH_MULTIPLIER * shift * (to_y - y) / length,
                        node["coords"][1] - layout.LINE_WIDTH_MULTIPLIER * shift * (to_x - x) / length))

    return max((max(math.dist(a, b) for a in points for b in points)
                for points in drawn.values() if len(points) > 1), default=0.0)


def side_by_side(routed: dict, stations: dict, rounds: int = 6) -> dict[str, int]:
    """Offset the lines that would otherwise be drawn on top of each other.

    This compares the cells lines are *drawn* on, not the track they share: the
    Bakerloo and the Victoria share none north of Oxford Circus, yet are both
    routed down the same column into it.

    Offsets are revisited a few times, because the cheapest place for an early
    line depends on where the later ones end up.
    """
    branches, served = collections.defaultdict(list), collections.defaultdict(set)
    for (line_id, _), nodes in routed.items():
        branches[line_id].append(nodes)
        served[line_id] |= {n["name"] for n in nodes if n.get("name")}

    intact = {line_id: [shift for shift in OFFSETS
                        if worst_junction_break(paths, shift) <= MAX_BREAK]
              for line_id, paths in branches.items()}
    footprint = {line_id: {shift: set(itertools.chain.from_iterable(
                     drawn_lanes(nodes, shift) for nodes in paths))
                 for shift in intact[line_id]}
                 for line_id, paths in branches.items()}
    ghosts = {line_id: {shift: phantom_stops(paths, shift, stations, served[line_id])
                        for shift in intact[line_id]}
              for line_id, paths in branches.items()}

    # Busiest first: a line with the most drawing on the map has the least room
    # to move once everything else is down.
    order = sorted(branches, key=lambda l: (-sum(map(len, branches[l])), l))
    offsets = {line_id: 0 for line_id in order}

    for _ in range(rounds):
        settled = True
        for line_id in order:
            taken = collections.Counter()
            for other in order:
                if other != line_id:
                    taken.update(footprint[other][offsets[other]])

            def cost(shift, line_id=line_id, taken=taken):
                return (sum(taken[key] for key in footprint[line_id][shift])
                        + ghosts[line_id][shift] * PHANTOM_COST
                        + abs(shift) * DRIFT_COST)

            # OFFSETS runs nearest the centre first, so a tie stays put.
            best = min(intact[line_id], key=cost)
            if best != offsets[line_id]:
                offsets[line_id], settled = best, False
        if settled:
            break

    return offsets


def hide_opposed_markers(drawn: list[dict]) -> int:
    """Drop the markers that would make the library place a station at the origin.

    The library divides by the cross product of the directions two lines cross a
    station in. For exactly opposite directions that is zero, and the marker
    silently lands in the top left corner. Hiding the later of the two avoids it,
    and the station keeps its ring, which is read from the first marker only.
    """
    kept = collections.defaultdict(list)
    hidden = 0

    for line in drawn:
        for node, direction in zip(line["nodes"], layout.directions(line["nodes"])):
            key = node.get("name")
            if not key:
                continue
            if any(layout.opposed(direction, other) for other in kept[key]):
                node["hide"] = True
                hidden += 1
            else:
                kept[key].append(direction)

    return hidden
