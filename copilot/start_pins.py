"""Every team game's start locations pinned per player, drawn at random at each launch
(deviation 359; Steven, 2026-12-17: change the map a little at each launch to set the start
locations, chosen at random first and then set; then "Fresh each launch").

A MapInfo player row (version 39, no AI name, no decal) is PLAYER_ROW bytes; the int32 at
START_LOC_AT is the player's start location: 0 random, else the ObjectPoint Id of a StartLoc in
Objects, and SC2 puts the player there in a game the API makes, whatever the seed or race
(spike S10ac: six players pinned on Slowdive with seeds 1, 12 and 2, all on their pins; their
place in MapInfo's start list did nothing). The Computers play normally from a pinned start.

`seat` draws the pins: the map's start locations split into two sides (`two_sides`: the split
into halves whose starts are closest together; a tie, such as a square map's two, drawn), which
side is ours drawn too; our players on starts of our side, the enemies on the far side's, then
(more enemies than far starts: a 1v3 on four) on the rest of ours. `launch_copy` writes the
team map with those pins into the run folder, and the game is made from that file.
"""

from __future__ import annotations

import math
import random
import re
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

from copilot import mpq
from copilot.map_preview import PLAYER_ROW, POSITION, Point, player_table

START_LOC_AT = 14  # a player row's start location (int32): an ObjectPoint Id, 0 random
AI_NAME_AT, DECAL_AT = 9, 22  # their strings' 0 in a 23-byte row (no AI name, no decal)
START_TAG = re.compile(rb'<ObjectPoint\b[^>]*\bType="StartLoc"[^>]*>')
OBJECT_ID = re.compile(rb'\bId="(\d+)"')
TIE = 0.01  # splits within 1% of the tightest are as good (a square map's two)
LAUNCH_LEVEL = 1  # zlib level of the launch copy: 0.3 s for a 4 MB map (9: 1.8 s), 5% larger


def starts_by_id(objects: bytes) -> dict[int, Point]:
    """Each start location's ObjectPoint Id and (x, y), in the file's order."""
    out: dict[int, Point] = {}
    for tag in START_TAG.findall(objects):
        found, ident = POSITION.search(tag), OBJECT_ID.search(tag)
        if found is None or ident is None:
            raise ValueError(f"a start location with no id or position: {tag[:80]!r}")
        out[int(ident.group(1))] = (float(found.group(1)), float(found.group(2)))
    return out


def _rows(map_info: bytes) -> dict[int, int]:
    """Player id -> where its row starts."""
    table = player_table(map_info)
    if table is None:
        raise ValueError("MapInfo's player table does not read")
    at, count = table
    rows = {}
    for i in range(count):
        row = at + 4 + i * PLAYER_ROW
        if map_info[row + AI_NAME_AT] or map_info[row + DECAL_AT]:
            raise ValueError(f"player {map_info[row]}: a row with an AI name or a decal")
        rows[map_info[row]] = row
    return rows


def read_pins(map_info: bytes) -> dict[int, int]:
    """Player id -> its start location's Id, for the players pinned (start_loc not 0)."""
    out = {}
    for player, row in _rows(map_info).items():
        (value,) = struct.unpack_from("<i", map_info, row + START_LOC_AT)
        if value:
            out[player] = value & 0xFFFFFFFF
    return out


def pinned(map_info: bytes, pins: Mapping[int, int]) -> bytes:
    """MapInfo with each player of `pins` on that start location (its Id)."""
    rows = _rows(map_info)
    out = bytearray(map_info)
    for player, ident in pins.items():
        if player not in rows:
            raise ValueError(f"MapInfo has no row for player {player}")
        struct.pack_into("<I", out, rows[player] + START_LOC_AT, ident)
    return bytes(out)


def tied_sides(starts: Mapping[int, Point]) -> list[tuple[list[int], list[int]]]:
    """The start locations (Ids) in two halves (one more in the second when odd): the splits
    whose starts are closest together within each half, all within TIE of the best (a square
    map's two)."""
    ids = list(starts)
    n = len(ids)
    if n < 2:
        raise ValueError(f"{n} start locations: no two sides")

    def spread(half: Sequence[int]) -> float:
        return sum(math.dist(starts[a], starts[b]) for a, b in combinations(half, 2))

    scored = []
    for half in combinations(ids, n // 2):
        if n % 2 == 0 and ids[0] not in half:
            continue  # the same split counted from its other half
        rest = [i for i in ids if i not in half]
        scored.append((spread(half) + spread(rest), list(half), rest))
    best = min(s for s, _, _ in scored)
    return [(a, b) for s, a, b in scored if s <= best * (1 + TIE) + 1e-9]


def two_sides(starts: Mapping[int, Point], rng: random.Random) -> tuple[list[int], list[int]]:
    """One of `tied_sides`, drawn."""
    return rng.choice(tied_sides(starts))


def seat(
    starts: Mapping[int, Point], ours: int, theirs: int, seed: int
) -> tuple[dict[int, int], list[int]]:
    """Player -> start location Id for players 1 to `ours` (our side: us first) and the next
    `theirs` (the enemies), drawn from `seed`; and our side's start locations. ValueError when
    the map has too few."""
    if ours + theirs > len(starts):
        raise ValueError(
            f"{ours}v{theirs} needs {ours + theirs} start locations, the map has {len(starts)}"
        )
    rng = random.Random(seed)
    side, far = two_sides(starts, rng)
    if rng.random() < 0.5:
        side, far = far, side
    if ours > len(side):
        side, far = far, side
        if ours > len(side):
            raise ValueError(f"{ours} on our side: a side has {len(side)} start locations")
    mine = rng.sample(side, ours)
    left = [i for i in side if i not in mine]
    enemies = rng.sample(far, min(theirs, len(far)))
    enemies += rng.sample(left, theirs - len(enemies))
    pins = {p: i for p, i in enumerate([*mine, *enemies], start=1)}
    return pins, side


def launch_copy(team_map: Path, folder: Path, pins: Mapping[int, int]) -> Path:
    """`team_map` with these pins, written into `folder` under the same name."""
    files = mpq.read_all(team_map)
    files["MapInfo"] = pinned(files["MapInfo"], pins)
    target = folder / team_map.name
    mpq.write(target, files, level=LAUNCH_LEVEL)
    return target


@dataclass(frozen=True)
class Pins:
    """A launch's start locations: `players` player -> (x, y) (players 1 to `ours` our side),
    drawn from `seed`; `copy` the map the game was made from (its replay opens only while that
    file is there: spike S10ad)."""

    seed: int
    ours: int
    players: dict[int, Point]
    side: tuple[Point, ...]  # every start location of our side
    starts: int  # the map's start locations
    copy: Path
    seconds: float  # the copy's read, draw and write

    def enemies(self) -> list[Point]:
        return [p for k, p in sorted(self.players.items()) if k > self.ours]

    def record(self) -> dict[str, Any]:
        """For summary.json and the `start_pins` event."""
        return {
            "seed": self.seed,
            "players": {str(k): list(p) for k, p in sorted(self.players.items())},
            "our_side": [list(p) for p in self.side],
            "map_copy": self.copy.name,
            "seconds": round(self.seconds, 2),
        }


def new_seed() -> int:
    """A seed for a launch given none (`copilot play`, the start window)."""
    return random.SystemRandom().randrange(1, 2**31)


def launch(team_map: Path, ours: int, theirs: int, folder: Path, seed: int) -> Pins:
    """The team map with every player pinned (`seat` from `seed`), written into `folder` (the
    run folder) for the game to be made from. ValueError: the map cannot seat the lineup."""
    import time

    t0 = time.perf_counter()
    files = mpq.read_all(team_map)
    starts = starts_by_id(files.get("Objects", b""))
    ids, side = seat(starts, ours, theirs, seed)
    files["MapInfo"] = pinned(files["MapInfo"], ids)
    target = folder / team_map.name
    mpq.write(target, files, level=LAUNCH_LEVEL)
    return Pins(
        seed=seed,
        ours=ours,
        players={k: starts[i] for k, i in ids.items()},
        side=tuple(starts[i] for i in side),
        starts=len(starts),
        copy=target,
        seconds=time.perf_counter() - t0,
    )
