"""Spike S11b (reinforce, 2026-12-14): does the Computer's AI use units debug_create_unit gives
it, and does a beaten Computer surrender?

One game, Simple64, us Terran vs Computer Zerg (difficulty and build from argv; Harder Power by
default), not realtime, the map shown (debug_show_map: nobody plays; enemy positions are seen,
their orders never are). Phases, by game time:

  A  10 s   the Computer gets ARMY (roaches, zerglings) at its natural side of the main, 8 toward
            the map centre; we get 16 marines + 4 marauders + 2 medivacs at our ramp, held.
            Until 70 s: where do its new units go? (home, toward us, to the centre)
  B  70 s   our army attack-moves its main hatchery: do its units come to fight?
  C  after the fight (its army gone, or 130 s): every Computer unit but one hatchery and 4
            drones is killed (debug_kill_unit); our army stays 12 away from the hatchery, not
            attacking. Until 190 s: does it type anything (state.chat) or leave (the game ends
            with Victory while the hatchery lives)?
  end 200 s or the wall cap: we leave.

Run from the worktree: .venv\\Scripts\\python.exe docs\\reinforce-spikes\\s11b_spawned_units.py [Harder] [Power]
  [--away=D] (phase C: our army D from the hatchery, default 12) [--c-spawn] (C + 10 s: its
  army again, behind the hatchery: does that stop the surrender?)
Evidence: runs/spikes/s11b-spawned-<time>/samples.jsonl, result.json. Not a registered spike;
ruff and mypy do not check docs/. One game, <= 4 min wall.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race, Result
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import run_game
from sc2.player import Bot, Computer
from sc2.position import Point2

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from copilot.game_lock import GameLockHeld, game_lock  # noqa: E402


def wait_for_lock(label: str, wait_s: float = 600.0):  # noqa: ANN201
    """game_lock, waiting while another session's game holds it (spike only)."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            lock = game_lock(label=label)
            lock.__enter__()
            return lock
        except GameLockHeld as held:
            if time.monotonic() > deadline:
                raise
            print("waiting for the game lock:", str(held)[:120], flush=True)
            time.sleep(15)

WALL_CAP_S = 210.0
ARMY = [(UnitTypeId.ROACH, 10), (UnitTypeId.ZERGLING, 16)]
OURS = [(UnitTypeId.MARINE, 16), (UnitTypeId.MARAUDER, 4), (UnitTypeId.MEDIVAC, 2)]
T_SPAWN, T_ATTACK, T_FIGHT_MAX, T_END = 10.0, 70.0, 130.0, 230.0
C_SPAWN_AFTER = 10.0  # --c-spawn: this long into C, its army back behind the hatchery


class Spike(BotAI):
    def __init__(self, out: Path, away: float = 12.0, c_spawn: bool = False) -> None:
        super().__init__()
        self.away = away
        self.c_spawn = c_spawn
        self.c_spawned = False
        self.out = out
        self.samples = (out / "samples.jsonl").open("w", encoding="utf-8")
        self.started = time.monotonic()
        self.phase = "start"
        self.spawned: set[int] = set()
        self.before: set[int] = set()
        self.spawn_point: Point2 | None = None
        self.chat: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.kept: set[int] = set()
        self.c_started: float | None = None
        self.result: Result | None = None
        self.capped = False
        self.last_t = 0.0

    async def on_start(self) -> None:
        self.client.game_step = 8
        await self.client.debug_show_map()

    def enemy_hall(self) -> Any:
        halls = self.enemy_structures.of_type({UnitTypeId.HATCHERY, UnitTypeId.LAIR, UnitTypeId.HIVE})
        start = self.enemy_start_locations[0]
        return halls.closest_to(start) if halls else None

    async def on_step(self, iteration: int) -> None:
        if time.monotonic() - self.started > WALL_CAP_S:
            self.capped = True
            await self.client.leave()
            return
        for m in self.state.chat:
            self.chat.append({"t": round(self.time, 1), "player": m.player_id, "message": m.message})
        t = self.time
        start = self.enemy_start_locations[0]
        center = self.game_info.map_center
        if self.phase == "start" and t >= T_SPAWN:
            self.before = {u.tag for u in self.enemy_units}
            self.spawn_point = start.towards(center, 8)
            await self.client.debug_create_unit([(u, n, self.spawn_point, 2) for u, n in ARMY])
            ramp = self.main_base_ramp.top_center
            await self.client.debug_create_unit([(u, n, ramp, 1) for u, n in OURS])
            self.phase = "A"
            self.notes.append(f"A at {t:.1f}: spawned for the Computer at {self.spawn_point}")
            return
        if self.phase == "A" and not self.spawned:
            self.spawned = {u.tag for u in self.enemy_units if u.tag not in self.before and u.type_id in {a for a, _ in ARMY}}
            self.notes.append(f"A: {len(self.spawned)} spawned units seen")
        if self.phase == "A" and t >= T_ATTACK:
            hall = self.enemy_hall()
            target = hall.position if hall is not None else start
            for u in self.units.of_type({a for a, _ in OURS}):
                u.attack(target)
            self.phase = "B"
            self.notes.append(f"B at {t:.1f}: our army attack-moves {target}")
        alive = self.enemy_units.tags_in(self.spawned) if self.spawned else []
        army_left = self.enemy_units.exclude_type({UnitTypeId.DRONE, UnitTypeId.LARVA, UnitTypeId.EGG, UnitTypeId.OVERLORD, UnitTypeId.QUEEN})
        if self.phase == "B" and t > T_ATTACK + 10 and (not army_left or t >= T_FIGHT_MAX):
            hall = self.enemy_hall()
            drones = self.enemy_units.of_type(UnitTypeId.DRONE).take(4)
            self.kept = {hall.tag} if hall is not None else set()
            self.kept |= {d.tag for d in drones}
            kill = [u.tag for u in self.enemy_units if u.tag not in self.kept]
            kill += [s.tag for s in self.enemy_structures if s.tag not in self.kept]
            if kill:
                await self.client.debug_kill_unit(kill)
            if hall is not None:
                away = hall.position.towards(center, self.away)
                for u in self.units.of_type({a for a, _ in OURS}):
                    u.move(away)
            self.phase = "C"
            self.c_started = t
            self.notes.append(
                f"C at {t:.1f}: killed {len(kill)}, kept hatchery+{len(drones)} drones; our army {len(self.units.of_type({a for a, _ in OURS}))}"
            )
        if self.phase == "C" and self.c_spawn and not self.c_spawned and t >= (self.c_started or t) + C_SPAWN_AFTER:
            hall = self.enemy_hall()
            if hall is not None:
                behind = hall.position.towards(center, -5)
                await self.client.debug_create_unit([(u, n, behind, 2) for u, n in ARMY])
                self.notes.append(f"C+{C_SPAWN_AFTER:g} at {t:.1f}: its army spawned behind the hatchery")
            self.c_spawned = True
        if self.phase == "C" and t >= T_END:
            self.notes.append(f"end at {t:.1f}: no surrender seen")
            await self.client.leave()
            return
        self.last_t = t
        if iteration % 3 == 0:
            sp = self.spawn_point or start
            row = {
                "t": round(t, 1),
                "phase": self.phase,
                "spawned_alive": len(alive),
                "spawned_mean_from_start": round(sum(u.distance_to(start) for u in alive) / len(alive), 1) if alive else None,
                "spawned_mean_from_spawn": round(sum(u.distance_to(sp) for u in alive) / len(alive), 1) if alive else None,
                "spawned_moving": sum(1 for u in alive if u.is_moving or u.is_attacking) if alive else 0,
                "spawned_near_our_army": sum(1 for u in alive if self.units and self.units.closest_distance_to(u) < 10) if alive else 0,
                "enemy_army": len(army_left),
                "enemy_structures": len(self.enemy_structures),
                "our_army": len(self.units.of_type({a for a, _ in OURS})),
                "our_mean_from_enemy_start": round(sum(u.distance_to(start) for u in self.units.of_type({a for a, _ in OURS})) / max(1, len(self.units.of_type({a for a, _ in OURS}))), 1),
            }
            self.samples.write(json.dumps(row) + "\n")

    async def on_end(self, game_result: Result) -> None:
        self.result = game_result
        self.samples.flush()


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    difficulty = Difficulty[args[0]] if len(args) > 0 else Difficulty.Harder
    build = AIBuild[args[1]] if len(args) > 1 else AIBuild.Power
    away = float(next((a.split("=")[1] for a in sys.argv if a.startswith("--away=")), "12"))
    c_spawn = "--c-spawn" in sys.argv
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = REPO / "runs" / "spikes" / f"s11b-spawned-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    ai = Spike(out, away=away, c_spawn=c_spawn)
    t0 = time.monotonic()
    lock = wait_for_lock("reinforce: S11b spawned units")
    ai.started = time.monotonic()
    try:
        result = run_game(
            maps.get("Simple64"),
            [Bot(Race.Terran, ai), Computer(Race.Zerg, difficulty, build)],
            realtime=False,
        )
    finally:
        lock.__exit__(None, None, None)
    ai.samples.close()
    summary = {
        "difficulty": difficulty.name,
        "away": away,
        "c_spawn": c_spawn,
        "last_t": ai.last_t,
        "build": build.name,
        "result": str(result),
        "on_end": str(ai.result),
        "capped": ai.capped,
        "wall_s": round(time.monotonic() - t0, 1),
        "notes": ai.notes,
        "chat": ai.chat,
    }
    (out / "result.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print("evidence", out)


if __name__ == "__main__":
    main()
