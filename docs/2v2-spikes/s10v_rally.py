"""Spike S10v (2v3 and 2v4 with the teammate, 2026-12-16): where do the workers a moved town
hall trains go?

Steven's 2v3 game on Slowdive_2v3, SC2 seed 9 (runs/20261216-092116): "又有农民远程采矿了",
"被我拉回来几个" + "后面又有去的". The map script moves our team's starting units (deviation 330)
and since 2026-12-15 orders the moved workers to mine at the new start (gf_CopilotFieldNear):
the starting workers mined at home (10-13 of 16), but each new probe walked off. Guess: the
melee start sets the town hall's worker rally to a mineral field at SC2's start, and moving the
town hall keeps that rally.

One SC2 process hosts one short game per case (Maps/Teams/<map>; we are player 1, player 2 a
Computer in the teammate's slot as in the real game, random-race Medium Macro Computers). At 1
game second: our town hall, its rally targets, how far the rally is from it. Then one worker is
trained; 2 game seconds after it appears: its order and how far that order's target is from our
town hall. Also the API's data names (link_name, link_index) of the rally and harvest
abilities, for the map script's AbilityCommand.
  PASS (after the fix): in every case the rally is a mineral field within HOME cells of our
  town hall and the new worker's order targets one there.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10v_rally.py [MAP]
Evidence: runs/spikes/s10v-rally-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

MAP = "Slowdive_2v3"
HOME = 12.0  # a main's mineral fields are 6-9 cells from its town hall
# (seed, our race): seed 9 is Steven's game (moved from 201.5, 74.5); seed 1 moves us across
CASES = ((9, Race.Protoss), (1, Race.Protoss), (9, Race.Terran), (9, Race.Zerg))
WORKERS = {Race.Protoss: UnitTypeId.PROBE, Race.Terran: UnitTypeId.SCV, Race.Zerg: UnitTypeId.DRONE}
TOWNHALLS = {UnitTypeId.NEXUS, UnitTypeId.COMMANDCENTER, UnitTypeId.HATCHERY}
ABILITIES = (
    AbilityId.RALLY_NEXUS,
    AbilityId.RALLY_COMMANDCENTER,
    AbilityId.RALLY_HATCHERY_WORKERS,
    AbilityId.RALLY_WORKERS,
    AbilityId.HARVEST_GATHER_PROBE,
    AbilityId.HARVEST_GATHER_SCV,
    AbilityId.HARVEST_GATHER_DRONE,
)


class Watcher(BotAI):
    def __init__(self, worker: UnitTypeId) -> None:
        super().__init__()
        self.worker = worker
        self.look: dict[str, Any] = {}
        self.old: set[int] = set()
        self.new_at: float | None = None
        self.done = False

    def _field_gap(self, tag: int | None, point: Any, hall: Any) -> dict[str, Any]:
        fields = {u.tag: u for u in self.mineral_field}
        field = fields.get(tag) if tag is not None else None
        at = field.position if field is not None else point
        return {
            "to": (round(at.x, 1), round(at.y, 1)),
            "mineral_field": field is not None,
            "from_hall": round(at.distance_to(hall.position), 1),
        }

    async def on_step(self, iteration: int) -> None:
        if self.done:
            return
        halls = self.structures.filter(lambda u: u.type_id in TOWNHALLS)
        if not halls:
            return
        hall = halls.first
        if not self.look and self.time >= 1.0:
            rallies = [self._field_gap(r.tag, r.point, hall) for r in hall.rally_targets]
            self.look = {"hall": (round(hall.position.x, 1), round(hall.position.y, 1))}
            self.look["rally"] = rallies
            self.look["data_names"] = {
                a.name: [
                    self.game_data.abilities[a.value]._proto.link_name,
                    self.game_data.abilities[a.value]._proto.link_index,
                ]
                for a in ABILITIES
                if a.value in self.game_data.abilities
            }
            self.old = {u.tag for u in self.workers}
            self.train(self.worker)
            return
        if not self.look:
            return
        new = [u for u in self.workers if u.tag not in self.old]
        if new and self.new_at is None:
            self.new_at = self.time
        if self.new_at is not None and self.time >= self.new_at + 2.0:
            w = new[0]
            order = w.orders[0] if w.orders else None
            target = order.target if order is not None else None
            tag = target if isinstance(target, int) else None
            point = target if order is not None and not isinstance(target, int) else w.position
            self.look["new_worker"] = {
                "at": round(self.time, 1),
                "order": order.ability.id.name if order is not None else None,
                **self._field_gap(tag, point, hall),
            }
            self.look["home"] = all(r["from_hall"] <= HOME for r in self.look["rally"]) and (
                self.look["new_worker"]["from_hall"] <= HOME
            )
            self.done = True


async def run(map_name: str) -> dict[str, Any]:
    log: dict[str, Any] = {"map": map_name, "home": HOME, "games": []}
    enemies = int(map_name[-1])  # <src>_2v3, <src>_2v4
    async with SC2Process() as server:
        for seed, race in CASES:
            bot = Watcher(WORKERS[race])
            players = [
                Bot(race, bot, name="us"),
                Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
                *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(enemies)],
            ]
            game: dict[str, Any] = {"seed": seed, "race": race.name}
            try:
                await server.ping()
                client = await _setup_host_game(server, maps.get(map_name), players, False, seed)
                await _play_game(players[0], client, False, None, 25)
                await client.leave()
            except Exception as e:
                game["error"] = f"{type(e).__name__}: {e}"
            game.update(bot.look)
            log["games"].append(game)
            print(json.dumps(game), flush=True)
    log["pass"] = all(g.get("home") for g in log["games"])
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    map_name = sys.argv[1] if len(sys.argv) > 1 else MAP
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10v-rally-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label=f"s10v rally ({map_name})"):
        log = asyncio.run(run(map_name))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    homes = [(g["seed"], g["race"], g.get("home")) for g in log["games"]]
    print(f"[s10v] pass={log['pass']} {homes} {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
