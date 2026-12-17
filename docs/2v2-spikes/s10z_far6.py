"""Spike S10z-far6 (2v4 on a 4v4 map, 2026-12-16): every start location on the far side.

S10z: SC2 gives the start locations to the lowest player numbers (four starts, six players:
players 1-4 got them, 5 and 6 nothing; we are always player 1, S10z-swap), and a melee AI with
no start location does not build. The team script already moves our pair (deviation 330). So
if every start were across the map, every Computer would start there, any races, any seed,
and the script would move us and the teammate to our side's mains, which have no StartLoc.
Slowdive has four mains a side, and six players need six starts: the far side's four mains
plus two of its expansions, (110.5, 202.5) and (67.5, 155.5) (burnysc2's expansion spots,
27-28 cells from a far main, 152-157 from ours). A Computer may start at one of those two.

The variant (Maps/Spikes/, removed after): Maps/Teams/Slowdive_2v4 with our side's four
StartLoc objects taken out and two added at those expansions ("obj": Objects only; "info":
MapInfo's start list too, the two new ids added with their pair bits off). The real lineup:
us (Protoss, watching, the map revealed), the teammate's slot (a Terran Computer), four
random-race Medium Macro Computers. One SC2 process, a 62-game-second game per seed. Per player
at 2 and 60 game seconds: units, workers, structures, its first town hall.
Questions: are all four Computers across in every game; is our pair moved to our side; does a
Computer starting at an expansion build as the others do?

Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_far6.py [obj|info] [SEED ...]
Evidence: runs/spikes/s10z-far6-<time>/result.json. At most WALL_S of games (4 min).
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

sys.path.insert(0, str(Path(__file__).parent))
from s10z_fewer_starts import START_LOC, start_list_at

SOURCE = "Slowdive_2v4"
WALL_S = 200.0
OUR_SIDE = [(163.5, 37.5), (184.5, 37.5), (201.5, 74.5), (202.5, 52.5)]
FAR_MAINS = [(46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5)]
EXTRA = [(110.5, 202.5), (67.5, 155.5)]
NEW_IDS = [1500000001, 1500000002]
HALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY"}


def make_map(maps_dir: Path, how: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    objects = files["Objects"]
    gone: list[int] = []

    def cut(m: re.Match[bytes]) -> bytes:
        if (float(m.group(2)), float(m.group(3))) in OUR_SIDE:
            gone.append(int(m.group(1)))
            return b""
        return m.group(0)

    objects = START_LOC.sub(cut, objects)
    assert len(gone) == 4, gone
    nl = b"\r\n" if b"\r\n" in objects else b"\n"
    added = b"".join(
        b'    <ObjectPoint Id="%d" Position="%.1f,%.1f,0" Scale="1,1,1" Type="StartLoc" '
        b'Name="Start Location 1%d" Color="0,0,0,0"/>' % (i, x, y, k) + nl
        for k, (i, (x, y)) in enumerate(zip(NEW_IDS, EXTRA, strict=True))
    )
    end = objects.rindex(b"</PlacedObjects>")
    files["Objects"] = objects[:end] + added + objects[end:]
    if how == "info":
        mi = files["MapInfo"]
        pos = start_list_at(mi)
        (n,) = struct.unpack_from("<I", mi, pos)
        ids = [i for i in struct.unpack_from(f"<{n}I", mi, pos + 4) if i not in gone] + NEW_IDS
        p2 = pos + 4 + 4 * n
        _, nb = struct.unpack_from("<II", mi, p2)
        m = len(ids)
        mb = m * (m + 1) // 2
        block = struct.pack(f"<I{m}I", m, *ids) + struct.pack("<II", m, mb)
        block += bytes((mb + 7) // 8)
        files["MapInfo"] = mi[:pos] + block + mi[p2 + 8 + (nb + 7) // 8 :]
    target = maps_dir / "Spikes" / f"{SOURCE}_far6{how}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.looks: dict[str, Any] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()
        self.looks["sc2_starts"] = [[p.x, p.y] for p in self.game_info.start_locations]

    def _look(self) -> dict[str, Any]:
        per: dict[int, dict[str, Any]] = {}
        for u in self.all_units:
            if not 1 <= u.owner_id <= 8:
                continue
            try:
                name = u.type_id.name
            except ValueError:  # the teammate map's signal critter (2009)
                continue
            row = per.setdefault(
                u.owner_id, {"units": 0, "workers": 0, "structures": 0, "hall": None}
            )
            row["units"] += 1
            row["workers"] += name in {"PROBE", "SCV", "DRONE"}
            row["structures"] += bool(u.is_structure)
            if name in HALLS and row["hall"] is None:
                row["hall"] = [round(u.position.x, 1), round(u.position.y, 1)]
        return {str(p): r for p, r in sorted(per.items())}

    async def on_step(self, iteration: int) -> None:
        if "t2" not in self.looks and self.time >= 2.0:
            self.looks["t2"] = self._look()
            self.looks["our_start"] = [self.start_location.x, self.start_location.y]
        if "t60" not in self.looks and self.time >= 60.0:
            self.looks["t60"] = self._look()


async def play(server: Any, name: str, seed: int) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(4)],
    ]
    game: dict[str, Any] = {"map": name, "seed": seed}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(name), players, False, seed)
        game["result"] = str(await _play_game(players[0], client, False, None, 62))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    game.update(bot.looks)
    halls = {int(p): r.get("hall") for p, r in game.get("t2", {}).items()}
    computers = {p: h for p, h in halls.items() if p >= 3 and h}
    ours = [h for p, h in halls.items() if p <= 2 and h]
    game["computers_at"] = {
        p: "extra" if tuple(h) in EXTRA else "main" if tuple(h) in FAR_MAINS else "other"
        for p, h in computers.items()
    }
    game["ours_on_our_side"] = len(ours) == 2 and all(tuple(h) in OUR_SIDE for h in ours)
    game["nearest"] = (
        round(min(math.dist(a, c) for a in ours for c in computers.values()), 1)
        if ours and computers
        else None
    )
    game["wall_s"] = round(time.monotonic() - t0, 1)
    print(json.dumps(game), flush=True)
    return game


async def run(name: str, seeds: list[int]) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for seed in seeds:
            if time.monotonic() - start > WALL_S - 40.0:
                log["cut"] = f"stopped before seed {seed} (wall)"
                break
            log["games"].append(await play(server, name, seed))
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    maps_dir = Path(require("Simple64").map_path).parents[1]
    args = sys.argv[1:]
    how = args.pop(0) if args and args[0] in ("obj", "info") else "obj"
    seeds = [int(s) for s in args] or [1, 2, 3, 4]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10z-far6-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir, how)
    log: dict[str, Any] = {}
    try:
        with game_lock(exclusive=False, label="s10z far6 (2v4)"):
            log = asyncio.run(run(made.stem, seeds))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10z-far6] {how} wall={log.get('wall_s')}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
