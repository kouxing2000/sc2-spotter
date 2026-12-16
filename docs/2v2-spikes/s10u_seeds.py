"""Spike S10u (2v3 and 2v4 with the teammate, 2026-12-15): does SC2's random seed fix where
the Computers start, and which seeds put all of them on the far side?

The first 2v3 simtests on Slowdive_2v3 (seed 1): a Computer started 24 cells from the
teammate's main, on our side of the map, and harassed it from 2:11 on; the teammate lost its
natural and 24 SCVs by 6:00. A Computer cannot be moved (S10s) and our team is moved to the best
free pair (S10t), but on an eight-start 4v4 map each side's four mains are 21-35 apart: any
Computer on our side is next door. All of them on the far side happens by chance about 1 game
in 7 for 2v3, 1 in 35 for 2v4. SC2's random seed fixes the start locations (the scenarios and
simtest use it: docs/progress.md, 2026-11-27); if it fixes them for a lineup, a 2v3 or 2v4 game
can pick its seed from a list of seeds known to be good for the map and lineup.

One SC2 process hosts one 3-game-second game per seed (Maps/Teams/<map>_<mode>; we are player 1
and only watch, the map revealed; player 2 a Computer as in the real game). For each: every
town hall at 2 game seconds, the Computers' starts, the nearest Computer to our pair.
  search: seeds from FIRST_SEED up with the lineup RANDOM (Steven's usual: Protoss, the Terran
    teammate, random-race Medium Macro Computers) or FIXED, for the time left.
  --check SEED (first): that seed again with each VARIANT (one thing changed from BASE).
  PASS: the same lineup gives the same starts, and some seeds are good (every Computer more
  than FAR cells from both our town halls). The variants say what else a seed list depends on.
Answers: the same lineup, the same starts; Steven's race, the teammate's, the Computers'
difficulty and style do not change them; the Computers' races set instead of random do, but
which races they are set to does not (runs/spikes/s10u-seeds-20261215-223639, -224027,
-224454). Good seeds: 2v3 random 9, 12, 16, 17 (of 1-23), set 5, 9 (of 1-20); 2v4 random only
16 (of 1-60), set only 5 (of 1-20). The seed lists: copilot/config.py TEAM_SEEDS.
Stops starting games after WALL_S of wall time (the 4-minute rule).
Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10u_seeds.py MODE FIRST_SEED [--check SEED]
    [--them fixed]  (the Computers' races set: Zerg each; the variants other set races)
Evidence: runs/spikes/s10u-seeds-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

SOURCE = "Slowdive"
FAR = 80.0  # the two sides of Slowdive: 150 or more apart; one side's mains: 21-35
WALL_S = 210.0
TOWNHALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY"}


@dataclass(frozen=True)
class Lineup:
    us: Race = Race.Protoss
    mate: Race = Race.Terran
    them: tuple[Race, ...] = (Race.Random,)  # the Computers' races, repeated
    difficulty: Difficulty = Difficulty.Medium
    build: AIBuild = AIBuild.Macro

    def computers(self, n: int) -> list[Race]:
        return [self.them[i % len(self.them)] for i in range(n)]


RANDOM = Lineup()
VARIANTS = {
    "same": RANDOM,
    "steven_terran": replace(RANDOM, us=Race.Terran),
    "mate_protoss": replace(RANDOM, mate=Race.Protoss),
    "hard": replace(RANDOM, difficulty=Difficulty.Hard),
    "randombuild": replace(RANDOM, build=AIBuild.RandomBuild),
    "all_zerg": replace(RANDOM, them=(Race.Zerg,)),
}
# --them fixed: the Computers' races set (Zerg each); the variants other fixed races
FIXED = replace(RANDOM, them=(Race.Zerg,))
FIXED_VARIANTS = {
    "same": FIXED,
    "all_terran": replace(FIXED, them=(Race.Terran,)),
    "ztp": replace(FIXED, them=(Race.Zerg, Race.Terran, Race.Protoss)),
    "ptz": replace(FIXED, them=(Race.Protoss, Race.Terran, Race.Zerg)),
}


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.look: dict[str, Any] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()  # the Computers' town halls

    async def on_step(self, iteration: int) -> None:
        if self.look or self.time < 2.0:
            return
        halls: dict[int, tuple[float, float]] = {}
        for u in self.all_units:
            try:
                name = u.type_id.name
            except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
                continue
            if name in TOWNHALLS and u.owner_id not in halls:
                halls[u.owner_id] = (round(u.position.x, 1), round(u.position.y, 1))
        ours = [h for o, h in halls.items() if o <= 2]
        computers = sorted(h for o, h in halls.items() if o > 2)
        nearest = min((math.dist(a, c) for a in ours for c in computers), default=None)
        self.look = {
            "halls": {str(o): h for o, h in sorted(halls.items())},
            "computers": computers,
            "nearest": round(nearest, 1) if nearest is not None else None,
            "good": nearest is not None and nearest > FAR,
        }


async def play(server: Any, map_name: str, seed: int, lineup: Lineup, n: int) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(lineup.us, bot, name="us"),
        Computer(lineup.mate, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(r, lineup.difficulty, lineup.build) for r in lineup.computers(n)],
    ]
    game: dict[str, Any] = {"seed": seed, "lineup": repr(lineup)}
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(map_name), players, False, seed)
        await _play_game(players[0], client, False, None, 3)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"
    game.update(bot.look)
    print(json.dumps(game), flush=True)
    return game


async def run(mode: str, first: int, check: int | None, source: str, fixed: bool) -> dict[str, Any]:
    map_name = f"{source}_{mode}"
    n = int(mode[-1])
    base, variants = (FIXED, FIXED_VARIANTS) if fixed else (RANDOM, VARIANTS)
    log: dict[str, Any] = {"map": map_name, "far": FAR, "lineup": repr(base), "games": []}
    log["variants"] = []
    start = time.monotonic()
    async with SC2Process() as server:
        if check is not None:
            for name, lineup in variants.items():
                game = await play(server, map_name, check, lineup, n)
                game["variant"] = name
                log["variants"].append(game)
        seed = first
        while time.monotonic() - start < WALL_S - 15.0:
            log["games"].append(await play(server, map_name, seed, base, n))
            seed += 1
    if log["variants"]:
        base = log["variants"][0].get("computers")
        log["same_as_base"] = {g["variant"]: g.get("computers") == base for g in log["variants"]}
    log["good_seeds"] = [g["seed"] for g in log["games"] if g.get("good")]
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    args = sys.argv[1:]
    fixed = "--them" in args and args[args.index("--them") + 1] == "fixed"
    if "--them" in args:
        at = args.index("--them")
        del args[at : at + 2]
    check = None
    if "--check" in args:
        at = args.index("--check")
        check = int(args[at + 1])
        del args[at : at + 2]
    mode = args[0] if args else "2v3"
    first = int(args[1]) if len(args) > 1 else 1
    source = args[2] if len(args) > 2 else SOURCE
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10u-seeds-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label=f"s10u seeds ({mode})"):
        log = asyncio.run(run(mode, first, check, source, fixed))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(
        f"[s10u] {mode} good={log['good_seeds']} same={log.get('same_as_base')} "
        f"wall={log['wall_s']}s {run_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
