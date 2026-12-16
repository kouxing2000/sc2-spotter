"""Spike S10t (2v3 and 2v4 with the teammate, 2026-12-15): does the teammate map put our team
on neighboring starts, away from the Computers?

Deviation 330: start locations stay random, and a Computer cannot be moved (spike S10s), so
the map's script moves our team (players 1 and 2) to the two neighboring start locations
(team_maps.PAIR_NEAR) no Computer has, farthest from the nearest Computer's start
(copilot/team_maps.py, place_funcs). This hosts Maps/Teams/<map>_2v3 and _2v4 (copilot maps
make-team MAP 2v3) a few times each; we are player 1 and only watch (the whole map shown). At 2
game seconds: each player's town hall, the starts no Computer has, the best pair by the same
measure, our camera, and burnysc2's start and enemy starts.
  PASS: in every game our town halls are on a best pair (or, with no free pair, player 2 at
  the free start nearest ours), our camera is at our town hall, and burnysc2's enemy starts
  leave out both of ours once copilot.teams.forget_own_start ran.
First run (the teammate alone moved, our start kept): every game had a Computer on our side.
Each game stops at 4 game seconds (about 20 s of wall time with the start).
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10t_teammate_start.py [MAP]
Evidence: runs/spikes/s10t-start-<time>/result.json.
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
from sc2.main import _host_game
from sc2.player import Bot, Computer

SOURCE = "Slowdive"
GAMES = (("2v3", 3), ("2v4", 3))  # (mode, games)
TOWNHALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY"}
RACES = (Race.Zerg, Race.Terran, Race.Protoss, Race.Random)


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.look: dict[str, Any] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()

    async def on_step(self, iteration: int) -> None:
        if self.look or self.time < 2.0:
            return
        from copilot.team_maps import PAIR_NEAR
        from copilot.teams import forget_own_start

        halls: dict[int, tuple[float, float]] = {}
        for u in self.all_units:
            try:
                name = u.type_id.name
            except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
                continue
            if name in TOWNHALLS and u.owner_id not in halls:
                halls[u.owner_id] = (round(u.position.x, 1), round(u.position.y, 1))
        ours = (self.start_location.x, self.start_location.y)
        api = [(p.x, p.y) for p in self.game_info.start_locations]
        starts = sorted({*api, ours, *(h for h in halls.values())})
        computers = [h for o, h in halls.items() if o > 2]
        free = [s for s in starts if all(math.dist(s, h) > 3.0 for h in computers)]

        def safe(s: tuple[float, float]) -> float:
            return min((math.dist(s, h) for h in computers), default=1000.0)

        pairs = [
            min(safe(a), safe(b))
            for a in free
            for b in free
            if a != b and math.dist(a, b) <= PAIR_NEAR
        ]
        best = max(pairs, default=None)
        mate = halls.get(2)
        got = min(safe(ours), safe(mate)) if mate else None
        camera = self.state.observation_raw.player.camera
        forget_own_start(self)
        left = [(p.x, p.y) for p in self.game_info.start_locations]
        self.look = {
            "ours": ours,
            "halls": {str(o): h for o, h in sorted(halls.items())},
            "pair_gap": round(math.dist(mate, ours), 1) if mate else None,
            "nearest_computer": round(got, 1) if got is not None else None,
            "best_possible": round(best, 1) if best is not None else None,
            "camera": (round(camera.x, 1), round(camera.y, 1)),
            "enemy_starts_left": len(left),
            "ours_in_enemy_starts": any(math.dist(p, ours) <= 3.0 for p in left),
            "ok": (
                mate is not None
                and got is not None
                and (best is None or got >= best - 0.01)
                and math.dist((camera.x, camera.y), ours) <= 8.0
                and not any(math.dist(p, ours) <= 3.0 for p in left)
            ),
        }


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    source = sys.argv[1] if len(sys.argv) > 1 else SOURCE
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10t-start-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log: dict[str, Any] = {"map": source, "games": []}
    with game_lock(exclusive=False, label="s10t teammate start (2v3, 2v4)"):
        for mode, n in GAMES:
            enemies = int(mode[-1])
            for k in range(n):
                bot = Watcher()
                players = [
                    Bot(Race.Protoss, bot, name="us"),
                    Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate
                    *[
                        Computer(RACES[(k + i) % len(RACES)], Difficulty.Medium, AIBuild.Macro)
                        for i in range(enemies)
                    ],
                ]
                game: dict[str, Any] = {"mode": mode}
                try:
                    game["outcome"] = repr(
                        asyncio.run(
                            _host_game(
                                maps.get(f"{source}_{mode}"),
                                players,
                                realtime=False,
                                game_time_limit=4,
                            )
                        )
                    )
                except Exception as e:
                    game["error"] = f"{type(e).__name__}: {e}"
                game.update(bot.look)
                log["games"].append(game)
                print(json.dumps(game), flush=True)
    log["pass"] = all(g.get("ok") for g in log["games"])
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10t] pass={log['pass']} {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
