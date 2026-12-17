"""Spike S10z (b): where SC2 seats the players of an API game on a map with start groups.

Five of the seven 4v4 ladder maps list, in MapInfo after the start locations, the start
location ids again (the bit order) and masks over them: the starts a team may take (ConcordLE:
each side's four, three and two of a side for 3v3 and 2v2, and one start a side for 1v1). A
1v1 through the API there starts on those two only (s10z_map_game.py). The API has no teams
(every player its own), so how does SC2 seat six on such a map? One SC2 process, one
3-game-second game per seed, the map revealed: every player's town hall.

Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_seats.py MAP PLAYERS SEED...
  (MAP as maps.get finds it; PLAYERS: us plus Computers, 2-8)
Evidence: runs/spikes/s10z-seats-<map>-<time>/result.json. At most WALL_S of games (4 min).
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

sys.path.insert(0, str(Path(__file__).parent))
from s10z_fewer_starts import Watcher

WALL_S = 200.0


async def play(server: Any, name: str, players_n: int, seed: int) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        *[Computer(Race.Random, Difficulty.VeryEasy, AIBuild.Macro) for _ in range(players_n - 1)],
    ]
    game: dict[str, Any] = {"map": name, "players": players_n, "seed": seed}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(name), players, False, seed)
        await _play_game(players[0], client, False, None, 3)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    look = dict(bot.look)
    look.pop("good", None)
    look.pop("nearest", None)
    game.update(look)
    game["wall_s"] = round(time.monotonic() - t0, 1)
    halls = {p: r.get("hall") for p, r in look.get("players", {}).items()}
    print(
        json.dumps(
            {
                "seed": seed,
                "halls": halls,
                "sc2_starts": look.get("sc2_starts"),
                "error": game.get("error"),
            }
        ),
        flush=True,
    )
    return game


async def run(name: str, players_n: int, seeds: list[int]) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for seed in seeds:
            if time.monotonic() - start > WALL_S - 20.0:
                log["cut"] = f"stopped before seed {seed} (wall)"
                break
            log["games"].append(await play(server, name, players_n, seed))
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    name, players_n, *seeds = sys.argv[1:]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime(f"s10z-seats-{name}-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label=f"s10z seats ({name})"):
        log = asyncio.run(run(name, int(players_n), [int(s) for s in seeds]))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10z] wall={log['wall_s']}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
