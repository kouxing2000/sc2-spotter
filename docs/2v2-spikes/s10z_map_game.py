"""Spike S10z (d), in the game: the seven 4v4 ladder maps (Maps/Ladder2026-4v4) as burnysc2 sees
them. One SC2 process, one short game per map (us and one Computer, 1 game second): the start
locations, the ground distance between every pair of them (query_pathing, from the pathable
cell nearest each start 5 cells out, so a town hall does not block it), our main's ramp (the
upper cells) and natural (the nearest expansion: straight and ground), and the expansion count.

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_map_game.py [MAP ...]
Evidence: runs/spikes/s10z-map-game-<time>/result.json. At most WALL_S of games (4 min).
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
from sc2.position import Point2
from sc2.sc2process import SC2Process

MAPS = ["Slowdive", "ConcordLE", "Floodplain", "OldEstate", "Riptide", "TropicShores", "TuonelaLE"]
WALL_S = 210.0


def two_sides(starts: list[tuple[float, float]]) -> tuple[list[int], list[int]]:
    a, b = max(((p, q) for p in starts for q in starts), key=lambda pq: math.dist(*pq))
    side_a = [i for i, p in enumerate(starts) if math.dist(p, a) <= math.dist(p, b)]
    return side_a, [i for i in range(len(starts)) if i not in side_a]


class Surveyor(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.look: dict[str, Any] = {}

    def _out(self, s: Point2) -> Point2:
        """The pathable cell nearest `s`, 5 to 9 cells out."""
        grid = self.game_info.pathing_grid
        best = None
        for r in (5, 6, 7, 8, 9):
            for k in range(24):
                a = 2 * math.pi * k / 24
                p = Point2((round(s.x + r * math.cos(a)) + 0.5, round(s.y + r * math.sin(a)) + 0.5))
                if grid[p.rounded]:
                    best = p
                    break
            if best is not None:
                return best
        return s

    async def on_step(self, iteration: int) -> None:
        if self.look:
            return
        ours = self.start_location
        starts = [ours, *self.enemy_start_locations]
        pts = [(round(p.x, 1), round(p.y, 1)) for p in starts]
        outs = [self._out(p) for p in starts]
        pairs = [(i, j) for i in range(len(starts)) for j in range(i + 1, len(starts))]
        ground = await self.client.query_pathings([(outs[i], outs[j]) for i, j in pairs])
        dist = {f"{i}-{j}": round(g, 1) for (i, j), g in zip(pairs, ground, strict=True)}
        a, b = two_sides(pts)
        same = [dist[f"{min(i, j)}-{max(i, j)}"] for s in (a, b) for i in s for j in s if i < j]
        cross = [dist[f"{min(i, j)}-{max(i, j)}"] for i in a for j in b]
        exps = [
            e for e in self.expansion_locations_list if all(e.distance_to(s) > 6 for s in starts)
        ]
        natural = min(exps, key=lambda e: e.distance_to(ours))
        nat_ground = await self.client.query_pathing(outs[0], natural)
        try:
            ramp = self.main_base_ramp
            ramp_info = {"top": [ramp.top_center.x, ramp.top_center.y], "upper": len(ramp.upper)}
        except Exception as e:
            ramp_info = {"error": repr(e)[:120]}
        self.look = {
            "starts": pts,
            "side_a": a,
            "side_b": b,
            "ground": dist,
            "ground_same_side": [min(same), max(same)] if same else None,
            "ground_across": [min(cross), max(cross)] if cross else None,
            "unreachable_pairs": [k for k, v in dist.items() if v == 0],
            "expansions": len(self.expansion_locations_list),
            "expansion_points": [[e.x, e.y] for e in self.expansion_locations_list],
            "our_natural": {
                "at": [natural.x, natural.y],
                "straight": round(natural.distance_to(ours), 1),
                "ground": round(nat_ground or 0.0, 1),
            },
            "our_ramp": ramp_info,
            "map_size": [self.game_info.map_size.width, self.game_info.map_size.height],
        }


async def play(server: Any, name: str) -> dict[str, Any]:
    bot = Surveyor()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
    ]
    game: dict[str, Any] = {"map": name}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(name), players, False, 1)
        await _play_game(players[0], client, False, None, 2)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:300]
    game.update(bot.look)
    game["wall_s"] = round(time.monotonic() - t0, 1)
    skip = ("ground", "expansion_points")
    print(json.dumps({k: v for k, v in game.items() if k not in skip}), flush=True)
    return game


async def run(names: list[str]) -> dict[str, Any]:
    log: dict[str, Any] = {"maps": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for name in names:
            if time.monotonic() - start > WALL_S - 25.0:
                log["cut"] = f"stopped before {name} (wall)"
                break
            log["maps"].append(await play(server, name))
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    names = sys.argv[1:] or MAPS
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10z-map-game-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label="s10z map survey (4v4)"):
        log = asyncio.run(run(names))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10z] wall={log['wall_s']}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
