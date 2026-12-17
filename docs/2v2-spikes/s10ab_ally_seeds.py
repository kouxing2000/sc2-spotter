"""Spike S10ab (2026-12-17): lineups with Computer allies, how often does SC2's seed put them on
one side of Slowdive and every enemy on the other?

Steven, 2026-12-17: "添加队友的时候能不能有两种队友? 一种是 Copilot 控制的队友……还有一种是普通
电脑队友". A Computer cannot be moved (S10s) nor its AI told a new home (S10y), and the API sets no
start location or team (S10z): a Computer ally on our side and the enemies on the other happens by
chance, fixed by SC2's seed for a lineup (S10u). Uniform chance over Slowdive's 8 starts (4 a
side): 3v3 (us, the teammate, one Computer ally against three) 1 in 8.8; 4v4 (us, the teammate,
two Computer allies against four) 1 in 35. S10y measured 2v4 at about 1 in 25 against 1 in 35.

One SC2 process hosts one 3-game-second game per seed on the melee Slowdive (Maps/Ladder2026-4v4;
no team script: start spots do not depend on it beyond the map file); we are player 1 and only
watch, the map revealed. 3v3: player 2 a Terran Computer (the teammate's slot), player 3 the
Computer ally; 3v3c (no teammate): players 2 and 3 Computer allies; 4v4: the teammate's slot and
two Computer allies. Then the enemies. The Computers other than the teammate's slot are random
race (--them fixed: Zerg each), Medium Macro (S10u: difficulty and style do not change the
spots; random or set races do). For each seed: each player's town hall at 2 game seconds, the
side of each (Slowdive's sides are 150 or more apart, one side's mains 21-53), and `good`: every
Computer ally on one side, every enemy on the other.
Answers (runs/spikes/s10ab-ally-seeds-20261217-*): with the teammate random 1, 6, 12, 13, 14 (of
1-20), set 13, 14, 19, 20 (of 1-22); two Computer allies random 24, 38, 41 (none of 1-23, then of
24-42), set 14, 19 (of 1-19; set races start alike in both lineups, so 20 too). Each again on
the made maps (--map, --seeds): all good, and the maps moved us (and the teammate) within
22-42 cells of the allies, 179-190 from the nearest enemy. The table: copilot/config.py
TEAM_SEEDS (deviation 357).
Stops starting games after WALL_S of wall time (the 4-minute rule).
Run from the worktree, with no other SC2 running:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10ab_ally_seeds.py LINEUP FIRST_SEED [--them fixed]
    [--map Slowdive_3v3_teammate --seeds 1,6,12]  (those seeds on a made map: `placed`, the map
    moved us (and the teammate) within SIDE of the first Computer ally)
    LINEUP: 3v3 (us, teammate, 1 ally vs 3), 3v3c (us, 2 allies vs 3) or 4v4 (us, teammate,
    2 allies vs 4)
Evidence: runs/spikes/s10ab-ally-seeds-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import math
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

MAP = "Slowdive"
SIDE = 80.0  # two town halls this near: the same side
WALL_S = 210.0
TOWNHALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY"}
# (the teammate's slot, Computer allies, enemies), beside us
LINEUPS = {"3v3": (True, 1, 3), "3v3c": (False, 2, 3), "4v4": (True, 2, 4)}


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.halls: dict[int, tuple[float, float]] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()

    async def on_step(self, iteration: int) -> None:
        if self.halls or self.time < 2.0:
            return
        for u in self.all_units:
            try:
                name = u.type_id.name
            except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
                continue
            if name in TOWNHALLS and u.owner_id not in self.halls:
                self.halls[u.owner_id] = (round(u.position.x, 1), round(u.position.y, 1))


def judge(halls: dict[int, tuple[float, float]], allies: list[int], enemies: list[int]) -> bool:
    if any(p not in halls for p in (*allies, *enemies)):
        return False
    first = halls[enemies[0]]
    same = [math.dist(halls[e], first) <= SIDE for e in enemies]
    away = [math.dist(halls[a], first) > SIDE for a in allies]
    mates = all(math.dist(halls[a], halls[allies[0]]) <= SIDE for a in allies)
    return all(same) and all(away) and mates


async def play(
    server: Any, seed: int, lineup: str, race: Race, map_name: str = MAP
) -> dict[str, Any]:
    mate, n_allies, n_enemies = LINEUPS[lineup]
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        *([Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro)] if mate else []),
        *[Computer(race, Difficulty.Medium, AIBuild.Macro) for _ in range(n_allies)],
        *[Computer(race, Difficulty.Medium, AIBuild.Macro) for _ in range(n_enemies)],
    ]
    first = 3 if mate else 2
    allies = list(range(first, first + n_allies))
    enemies = list(range(first + n_allies, first + n_allies + n_enemies))
    game: dict[str, Any] = {"seed": seed}
    began = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(map_name), players, False, seed)
        await _play_game(players[0], client, False, None, 3)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"
    game["halls"] = {str(o): h for o, h in sorted(bot.halls.items())}
    game["good"] = judge(bot.halls, allies, enemies)
    if map_name != MAP and allies and allies[0] in bot.halls:  # a 3v3 map: did it move us?
        ally = bot.halls[allies[0]]
        moved = [1, 2] if mate else [1]
        game["placed"] = all(
            p in bot.halls and math.dist(bot.halls[p], ally) <= SIDE for p in moved
        )
    game["wall_s"] = round(time.monotonic() - began, 1)
    print(json.dumps(game), flush=True)
    return game


async def run(
    lineup: str, first: int, race: Race, map_name: str = MAP, seeds: list[int] | None = None
) -> dict[str, Any]:
    log: dict[str, Any] = {"map": map_name, "lineup": lineup, "race": race.name, "side": SIDE}
    log["games"] = []
    start = time.monotonic()
    todo = list(seeds or [])
    async with SC2Process(fullscreen=False) as server:
        seed = first
        while time.monotonic() - start < WALL_S - 20.0:
            if seeds is not None:
                if not todo:
                    break
                seed = todo.pop(0)
            log["games"].append(await play(server, seed, lineup, race, map_name))
            seed += 1
    log["good_seeds"] = [g["seed"] for g in log["games"] if g.get("good")]
    log["placed"] = [g["seed"] for g in log["games"] if g.get("placed")]
    log["tried"] = len(log["games"])
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    args = sys.argv[1:]
    race = Race.Random
    if "--them" in args:
        at = args.index("--them")
        race = Race.Zerg if args[at + 1] == "fixed" else Race.Random
        del args[at : at + 2]
    map_name, seeds = MAP, None
    if "--map" in args:  # a 3v3 map of copilot maps make-team, and its seeds to check
        at = args.index("--map")
        map_name = args[at + 1]
        del args[at : at + 2]
    if "--seeds" in args:
        at = args.index("--seeds")
        seeds = [int(x) for x in args[at + 1].split(",")]
        del args[at : at + 2]
    lineup = args[0] if args else "3v3"
    first = int(args[1]) if len(args) > 1 else 1
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10ab-ally-seeds-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label=f"s10ab ally seeds ({lineup})"):
        log = asyncio.run(run(lineup, first, race, map_name, seeds))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(
        f"[s10ab] {lineup} {race.name} {map_name} good={log['good_seeds']} of {log['tried']} "
        f"placed={log['placed']} "
        f"wall={log['wall_s']}s "
        f"{run_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
