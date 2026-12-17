"""Spike S10z (2v4 on a 4v4 map, 2026-12-16): fewer start locations in the generated map.

Steven kept random races and asked for a 4v4 map. The API cannot place a player (RequestCreateGame:
map, player setups, fog, seed, realtime; PlayerSetup: type, race, difficulty, name, AI build:
no start location, no team; s2clientprotocol 1.0.2), a Computer cannot be moved (S10s, S10y),
and on eight starts SC2 puts the four Computers on one side about 1 game in 25 (S10u, S10y). So
the map itself would have to leave SC2 no other choice. Variants of Maps/Teams/Slowdive_2v4
(written to Maps/Spikes/, removed after) with start locations taken out:
  six  : the two far ones of our usual side gone (163.5, 37.5 and 201.5, 74.5): 2 + 4
  four : our side gone: only the four of the far side, for six players
each with the Objects file edited alone ("obj") and with MapInfo's start list edited too
("info": the count, the ids, and the pair bits cut to the kept ones; what those bits mean is
not known). The team script is unchanged: it still knows all eight places and moves our pair.
One SC2 process, one 3-game-second game per variant and seed, the map revealed; per player:
its town hall, how many units it has and where they are, and SC2's start list as we see it.
Questions: does SC2 make the game; with six, how often are the four Computers across; with
four, who gets a start (and what does a player without one get)?

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_fewer_starts.py
  [VARIANT:SEED ...]  (default: obj6 and obj4 seeds 1-3, info6 and info4 seeds 1-2)
Evidence: runs/spikes/s10z-fewer-starts-<time>/result.json. At most WALL_S of games (4 min).
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

SOURCE = "Slowdive_2v4"
WALL_S = 200.0
FAR = 80.0
OUR_SIDE = [(163.5, 37.5), (184.5, 37.5), (201.5, 74.5), (202.5, 52.5)]
GONE = {
    "6": [(163.5, 37.5), (201.5, 74.5)],
    "4": OUR_SIDE,
}
# grp: MapInfo's start groups (empty on Slowdive; ConcordLE has them): six one-start groups, in
# this order: our pair's two neighbors, then the four across. grprev: the four across first
GROUP_ORDER = [
    (184.5, 37.5),
    (202.5, 52.5),
    (45.5, 195.5),
    (63.5, 210.5),
    (46.5, 173.5),
    (84.5, 210.5),
    (163.5, 37.5),
    (201.5, 74.5),
]
GROUPS = {"grp": [0, 1, 2, 3, 4, 5], "grprev": [2, 3, 4, 5, 0, 1]}
HALLS = {59, 18, 132, 130, 86, 100, 101}  # NEXUS, CC, ORBITAL, PF, HATCHERY, LAIR, HIVE
START_LOC = re.compile(
    rb'<ObjectPoint Id="(\d+)" Position="([-\d.]+),([-\d.]+)[^>]*Type="StartLoc"[^>]*/>\r?\n?'
)
PLAYER_ROW = 23


def start_list_at(map_info: bytes) -> int:
    """Where MapInfo's start list (count, ids) begins: right after the player table."""
    for at in range(8, len(map_info) - 4):
        (count,) = struct.unpack_from("<I", map_info, at)
        end = at + 4 + count * PLAYER_ROW
        last = at + 4 + (count - 1) * PLAYER_ROW
        if (
            2 <= count <= 16
            and end <= len(map_info)
            and map_info[at + 4 : at + 6] == bytes([0, 3])
            and map_info[last : last + 2] == bytes([15, 4])
        ):
            return end
    raise ValueError("no player table in MapInfo")


def cut_map_info(map_info: bytes, keep: list[int]) -> bytes:
    """MapInfo with only the start ids in `keep` (the ids' order kept); the pair bits (n, bit
    count, bits) cut to the kept rows of the upper triangle. Only for maps whose start block
    ends there (Slowdive: then a zero count)."""
    pos = start_list_at(map_info)
    (n,) = struct.unpack_from("<I", map_info, pos)
    ids = list(struct.unpack_from(f"<{n}I", map_info, pos + 4))
    p2 = pos + 4 + 4 * n
    n2, nb = struct.unpack_from("<II", map_info, p2)
    assert n2 == n and nb == n * (n + 1) // 2, (n, n2, nb)
    nbytes = (nb + 7) // 8
    bits = int.from_bytes(map_info[p2 + 8 : p2 + 8 + nbytes], "little")
    kept = [i for i, x in enumerate(ids) if x in keep]
    k = 0
    cell = {}
    for i in range(n):
        for j in range(i, n):
            cell[(i, j)] = (bits >> k) & 1
            k += 1
    m = len(kept)
    new_bits = 0
    k = 0
    for a in range(m):
        for b in range(a, m):
            new_bits |= cell[(kept[a], kept[b])] << k
            k += 1
    mb = m * (m + 1) // 2
    block = struct.pack(f"<I{m}I", m, *[ids[i] for i in kept])
    block += struct.pack("<II", m, mb) + new_bits.to_bytes((mb + 7) // 8, "little")
    return map_info[:pos] + block + map_info[p2 + 8 + nbytes :]


def add_groups(map_info: bytes, objects: bytes, order: list[int]) -> bytes:
    """MapInfo with start groups: the start ids in GROUP_ORDER (the mask bits), then one mask
    per group (one start each, in `order`), then an empty third bit block. Only where the map
    has none (four zero counts after the pair bits: Slowdive)."""
    pos = start_list_at(map_info)
    (n,) = struct.unpack_from("<I", map_info, pos)
    p2 = pos + 4 + 4 * n
    _, nb = struct.unpack_from("<II", map_info, p2)
    after = p2 + 8 + (nb + 7) // 8
    assert map_info[after : after + 16] == bytes(16), map_info[after : after + 16].hex()
    ids = {
        (float(m.group(2)), float(m.group(3))): int(m.group(1)) for m in START_LOC.finditer(objects)
    }
    block = struct.pack(f"<I{len(GROUP_ORDER)}I", len(GROUP_ORDER), *[ids[q] for q in GROUP_ORDER])
    block += struct.pack(f"<I{len(order)}I", len(order), *[1 << i for i in order])
    block += struct.pack("<II", 0, 0)
    return map_info[:after] + block + map_info[after + 16 :]


def make_map(maps_dir: Path, variant: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    if variant in GROUPS:
        files["MapInfo"] = add_groups(files["MapInfo"], files["Objects"], GROUPS[variant])
        target = maps_dir / "Spikes" / f"{SOURCE}_{variant}.SC2Map"
        target.parent.mkdir(exist_ok=True)
        mpq.write(target, files)
        return target
    gone = GONE[variant[-1]]
    objects = files["Objects"]
    drop: list[int] = []

    def cut(m: re.Match[bytes]) -> bytes:
        if (float(m.group(2)), float(m.group(3))) in gone:
            drop.append(int(m.group(1)))
            return b""
        return m.group(0)

    files["Objects"] = START_LOC.sub(cut, objects)
    assert len(drop) == len(gone), drop
    if variant.startswith("info"):
        pos = start_list_at(files["MapInfo"])
        (n,) = struct.unpack_from("<I", files["MapInfo"], pos)
        ids = struct.unpack_from(f"<{n}I", files["MapInfo"], pos + 4)
        files["MapInfo"] = cut_map_info(files["MapInfo"], [i for i in ids if i not in drop])
    target = maps_dir / "Spikes" / f"{SOURCE}_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.look: dict[str, Any] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()

    async def on_step(self, iteration: int) -> None:
        if self.look or self.time < 2.0:
            return
        per: dict[int, dict[str, Any]] = {}
        for u in self.state.observation_raw.units:
            if not 1 <= u.owner <= 8:
                continue
            row = per.setdefault(u.owner, {"units": 0, "x": 0.0, "y": 0.0, "hall": None})
            row["units"] += 1
            row["x"] += u.pos.x
            row["y"] += u.pos.y
            if u.unit_type in HALLS and row["hall"] is None:
                row["hall"] = [round(u.pos.x, 1), round(u.pos.y, 1)]
        for row in per.values():
            row["at"] = [
                round(row.pop("x") / row["units"], 1),
                round(row.pop("y") / row["units"], 1),
            ]
        ours = [per[p]["hall"] or per[p]["at"] for p in (1, 2) if p in per]
        computers = {p: r["hall"] or r["at"] for p, r in per.items() if p > 2}
        nearest = min((math.dist(a, c) for a in ours for c in computers.values()), default=None)
        self.look = {
            "players": {str(p): r for p, r in sorted(per.items())},
            "our_start": [self.start_location.x, self.start_location.y],
            "sc2_starts": [[p.x, p.y] for p in self.game_info.start_locations],
            "nearest": round(nearest, 1) if nearest is not None else None,
            "good": nearest is not None and len(computers) == 4 and nearest > FAR,
        }


async def play(server: Any, variant: str, seed: int) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(4)],
    ]
    game: dict[str, Any] = {"variant": variant, "seed": seed}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(
            server, maps.get(f"{SOURCE}_{variant}"), players, False, seed
        )
        await _play_game(players[0], client, False, None, 3)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    game.update(bot.look)
    game["wall_s"] = round(time.monotonic() - t0, 1)
    print(json.dumps(game), flush=True)
    return game


async def run(plan: list[tuple[str, int]]) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for variant, seed in plan:
            if time.monotonic() - start > WALL_S - 20.0:
                log["cut"] = f"stopped before {variant}:{seed} (wall)"
                break
            log["games"].append(await play(server, variant, seed))
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    args = sys.argv[1:]
    plan = [(a.split(":")[0], int(a.split(":")[1])) for a in args] or [
        *[("obj6", s) for s in (1, 2, 3)],
        *[("obj4", s) for s in (1, 2, 3)],
        *[("info6", s) for s in (1, 2)],
        *[("info4", s) for s in (1, 2)],
    ]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10z-fewer-starts-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = [make_map(maps_dir, v) for v in sorted({v for v, _ in plan})]
    log: dict[str, Any] = {}
    try:
        with game_lock(exclusive=False, label="s10z fewer starts (2v4)"):
            log = asyncio.run(run(plan))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10z] wall={log.get('wall_s')}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
