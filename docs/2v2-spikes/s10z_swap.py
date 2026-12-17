"""Spike S10z-swap (2v4 on a 4v4 map, 2026-12-16): the Computers first, our pair last.

S10z: with only the far side's four start locations in the map, six players still get a game,
and players 1-4 take the four starts (in some order) while 5 and 6 get no units at all (two
seeds, Objects or MapInfo edited alike). So if the four Computers were players 1-4 and our
pair 5 and 6, every Computer would start across the map, any races, no seed. The map script
then makes our starting units on our side (MeleeInitUnitsForPlayer, a melee native).

The variant (Maps/Spikes/, removed after): Maps/Ladder2026-4v4/Slowdive with only the starts
of one side (46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5); at map init players 5
and 6 allied against 1-4 (libNtve_gf_SetAlliance, as copilot.team_maps), and after
MeleeInitUnits their starting units at (184.5, 37.5) and (202.5, 52.5), player 5's camera
there. The players in this order: four random-race Computers (Medium, Macro), us (Protoss,
only watching, the map revealed), a Terran Computer. One SC2 process, a 62-game-second game per
seed. Per player at 2 and 60 game seconds: units, workers, structures, its first town hall.
Questions: is the bot player 5; are 1-4 all across; are 5 and 6 alive with their units on
our side; do 1-4 play as usual (workers and buildings at 60 s), and player 6 (a melee AI
with no start location)?

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_swap.py [SEED ...]
Evidence: runs/spikes/s10z-swap-<time>/result.json. At most WALL_S of games (4 min).
"""

from __future__ import annotations

import asyncio
import json
import math
import re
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

NAME = "Slowdive_swap"
WALL_S = 200.0
FAR_SIDE = [(46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5)]
OURS = {5: (184.5, 37.5), 6: (202.5, 52.5)}
WORKERS = {"Probe", "SCV", "Drone"}
START_LOC = re.compile(
    rb'<ObjectPoint Id="(\d+)" Position="([-\d.]+),([-\d.]+)[^>]*Type="StartLoc"[^>]*/>\r?\n?'
)


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq
    from copilot.team_maps import alliance_lines

    files = mpq.read_all(maps_dir / "Ladder2026-4v4" / "Slowdive.SC2Map")

    def keep(m: re.Match[bytes]) -> bytes:
        return m.group(0) if (float(m.group(2)), float(m.group(3))) in FAR_SIDE else b""

    files["Objects"] = START_LOC.sub(keep, files["Objects"])
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    for anchor in ("    MeleeInitResources();", "    MeleeInitUnits();"):
        assert script.count(anchor) == 1, anchor
    teams = alliance_lines([[5, 6], [1, 2, 3, 4]])
    script = script.replace(
        "    MeleeInitResources();",
        nl.join(f"    {t}" for t in teams) + nl + "    MeleeInitResources();",
    )
    ours = [
        f"    MeleeInitUnitsForPlayer({p}, PlayerRace({p}), Point({x}, {y}));"
        for p, (x, y) in OURS.items()
    ]
    ours.append(f"    CameraPan(5, Point({OURS[5][0]}, {OURS[5][1]}), 0.0, -1, 10.0, false);")
    script = script.replace("    MeleeInitUnits();", "    MeleeInitUnits();" + nl + nl.join(ours))
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{NAME}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.looks: dict[str, Any] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()
        self.looks["player_id"] = self.player_id
        self.looks["sc2_starts"] = [[p.x, p.y] for p in self.game_info.start_locations]

    def _look(self) -> dict[str, Any]:
        per: dict[int, dict[str, Any]] = {}
        for u in self.all_units:
            if not 1 <= u.owner_id <= 8:
                continue
            row = per.setdefault(
                u.owner_id, {"units": 0, "workers": 0, "structures": 0, "hall": None}
            )
            row["units"] += 1
            name = u.type_id.name
            row["workers"] += name.title() in WORKERS or name in {"PROBE", "SCV", "DRONE"}
            row["structures"] += bool(u.is_structure)
            if name in {"NEXUS", "COMMANDCENTER", "HATCHERY"} and row["hall"] is None:
                row["hall"] = [round(u.position.x, 1), round(u.position.y, 1)]
        return {str(p): r for p, r in sorted(per.items())}

    async def on_step(self, iteration: int) -> None:
        if "t2" not in self.looks and self.time >= 2.0:
            self.looks["t2"] = self._look()
            self.looks["our_start"] = [self.start_location.x, self.start_location.y]
        if "t60" not in self.looks and self.time >= 60.0:
            self.looks["t60"] = self._look()


async def play(server: Any, seed: int) -> dict[str, Any]:
    bot = Watcher()
    players = [
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(4)],
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),
    ]
    game: dict[str, Any] = {"seed": seed}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(NAME), players, False, seed)
        game["result"] = str(await _play_game(players[4], client, False, None, 62))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    game.update(bot.looks)
    halls = {p: r.get("hall") for p, r in game.get("t2", {}).items()}
    computers = [h for p, h in halls.items() if int(p) <= 4 and h]
    game["computers_across"] = len(computers) == 4 and all(tuple(h) in FAR_SIDE for h in computers)
    ours = [h for p, h in halls.items() if int(p) >= 5 and h]
    game["nearest"] = (
        round(min(math.dist(a, c) for a in ours for c in computers), 1)
        if ours and computers
        else None
    )
    game["wall_s"] = round(time.monotonic() - t0, 1)
    print(json.dumps(game), flush=True)
    return game


async def run(seeds: list[int]) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for seed in seeds:
            if time.monotonic() - start > WALL_S - 40.0:
                log["cut"] = f"stopped before seed {seed} (wall)"
                break
            log["games"].append(await play(server, seed))
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    maps_dir = Path(require("Simple64").map_path).parents[1]
    seeds = [int(s) for s in sys.argv[1:]] or [1, 2, 3]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10z-swap-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir)
    log: dict[str, Any] = {}
    try:
        with game_lock(exclusive=False, label="s10z swap (2v4)"):
            log = asyncio.run(run(seeds))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10z-swap] wall={log.get('wall_s')}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
