"""join: idle marines near a fight join it, marines far away stay (auto_join's scenario, rule 7).

Each trial:
  1. spawn FRONT marines at the arena, NEAR marines NEAR_GAP away, FAR marines FAR_GAP away
     (all idle, no human)
  2. after SETTLE_S, spawn ZERGLINGS enemy zerglings next to the front marines and attack-move
     them at the front (the opponent's units, under debug_control_enemy)
  3. within JOIN_WAIT_S: every NEAR marine must have been taken by auto_join (an attack-move into
     the fight); no FAR marine may have been
Pass: every trial.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, player, spawn_spot

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

FRONT, NEAR, FAR, ZERGLINGS = 3, 4, 2, 4
NEAR_GAP = 9.0  # join_radius is 12 from the enemy, which is ~3 beyond the front
FAR_GAP = 25.0
LING_GAP = 3.0
SETTLE_S = 1.0
JOIN_WAIT_S = 2.0
CLEANUP_S = 1.0


@dataclass
class Trial:
    index: int
    front: list[int] = field(default_factory=list)
    near: list[int] = field(default_factory=list)
    far: list[int] = field(default_factory=list)
    joined: list[int] = field(default_factory=list)
    ok: bool = False


class JoinScenario:
    def __init__(self, trials: int) -> None:
        self.planned = trials
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.center = self.near_spot = self.far_spot = self.ling_spot = Point2((0, 0))
        self.known: set[int] = set()
        self.finished = False
        self._acquires_seen = 0

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.ling_spot = spawn_spot(bot, self.center, LING_GAP)
        self.near_spot = find_pathable(bot, self.center.towards(self.ling_spot, -NEAR_GAP))
        self.far_spot = find_pathable(bot, self.center.towards(self.ling_spot, -FAR_GAP))
        bot.telemetry.emit("scenario_start", scenario="join", trials=self.planned)

    def _new_marines(self, bot: CopilotBot, spot: Point2, count: int) -> list[int]:
        fresh = [u for u in bot.units(UnitTypeId.MARINE) if u.tag not in self.known]
        return sorted(u.tag for u in fresh if u.distance_to(spot) < 3)[:count]

    def _join_leases(self, bot: CopilotBot) -> set[int]:
        return {
            t for t, lease in bot.copilot.manager.leases.items() if lease.behavior == "auto_join"
        }

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "setup":
            self.trials.append(Trial(index=len(self.trials)))
            self.known = {u.tag for u in bot.units(UnitTypeId.MARINE)}
            me = player(bot.player_id)
            await bot.client.debug_create_unit(
                [
                    (UnitTypeId.MARINE, FRONT, self.center, me),
                    (UnitTypeId.MARINE, NEAR, self.near_spot, me),
                    (UnitTypeId.MARINE, FAR, self.far_spot, me),
                ]
            )
            print(f"[join] trial {len(self.trials)}/{self.planned}", flush=True)
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.near:
                trial.front = self._new_marines(bot, self.center, FRONT)
                trial.near = self._new_marines(bot, self.near_spot, NEAR)
                trial.far = self._new_marines(bot, self.far_spot, FAR)
            if t - self.since >= SETTLE_S and trial.near:
                await bot.client.debug_create_unit(
                    [(UnitTypeId.ZERGLING, ZERGLINGS, self.ling_spot, player(3 - bot.player_id))]
                )
                self.phase, self.since = "fight", t
            return
        if self.phase == "fight":
            for ling in bot.enemy_units(UnitTypeId.ZERGLING):
                ling.attack(self.center)  # the opponent's unit, under debug_control_enemy
            for tag in self._join_leases(bot):
                if tag not in trial.joined:
                    trial.joined.append(tag)
            if t - self.since >= JOIN_WAIT_S:
                trial.ok = set(trial.near) <= set(trial.joined) and not (
                    set(trial.far) & set(trial.joined)
                )
                bot.telemetry.emit("trial", **asdict(trial))
                print(
                    f"[join]   near joined {len(set(trial.near) & set(trial.joined))}/{NEAR}, "
                    f"far joined {len(set(trial.far) & set(trial.joined))}/{FAR}, "
                    f"{'ok' if trial.ok else 'NOT OK'}",
                    flush=True,
                )
                tags = set(trial.front) | set(trial.near) | set(trial.far)
                leftovers = {u.tag for u in bot.units(UnitTypeId.MARINE) if u.tag in tags}
                leftovers |= {u.tag for u in bot.enemy_units(UnitTypeId.ZERGLING)}
                if leftovers:
                    await bot.client.debug_kill_unit(leftovers)
                self.phase, self.since = "cleanup", t
            return
        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < self.planned:
                self.phase = "setup"
            else:
                self.finished = True
                await bot.client.leave()

    def results(self) -> dict[str, Any]:
        failed = [t.index + 1 for t in self.trials if not t.ok]
        done = len(self.trials) == self.planned
        verdict = "PASS" if done and not failed else f"FAIL (trials {failed or 'unfinished'})"
        return {"scenario": "join", "verdict": verdict, "trials": [asdict(t) for t in self.trials]}


def run(cfg: Config, *, trials: int, **_: object) -> int:
    cfg = with_overrides(cfg, {"game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}})
    scenario = JoinScenario(max(1, trials))
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-join",
        scenario=scenario,
        game_time_limit=30 + 8 * max(1, trials),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[join] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"].startswith("FAIL") else 0
