"""plan: the coach's game plan weighs the armies (coach.plan, rule 7; Steven, 2026-11-26:
"不会根据我们的战术告诉我们什么时候该去进攻, 以及进攻部队大概怎么分"; deviation 178).

Plays Protoss with a test build whose plan is: defend from the start; attack once a zealot is
out (on the enemy's natural).
  1. STALKERS stalkers OWN_GAP from our main, and ENEMIES enemy roaches HOLD_GAP from it, on hold
     position: in the stalkers' sight, beyond the plan's home_radius (no home attack)
  2. a zealot: the attack phase is due, but the army is short (800 against 1200): the coach
     must say "兵力不够, 先守" (the hold line) and stay in defend
  3. the roaches are killed and an observer looks where they stood: the coach must say the
     attack ("援军到了, 进攻: 1队主力打对面分矿"), and the PLAN line must show ATTACK
(Roaches never seen hold nothing: the first try spawned them out of sight, and the attack went.)
The plan only advises: it is not a behavior and has no way to the ledger. kite and auto_join are
off here, so the stalkers do not start the fight on their own. The targets read from the map
are printed. Pass: both lines, in that order, each within WAIT_S.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.build_tracker import BuildOrder, BuildStep
from copilot.coach.plan import parse_plan
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

ENEMIES = 12  # roaches: 1200 against 4 stalkers and a zealot, 800 (hold_below 0.8)
STALKERS = 4
HOLD_GAP = 19.0  # the roaches from our main (home_radius is 15)
OWN_GAP = 10.0  # our stalkers: between, so the roaches are in vision
SETTLE_S = 2.0
WAIT_S = 4.0
PLAN = [
    {
        "posture": "defend",
        "label": "Hold the natural",
        "say": "先守分矿",
        "squads": [{"name": "main", "units": "rest", "group": 1, "target": "our_natural"}],
    },
    {
        "posture": "attack",
        "when": {"ZEALOT": 1},
        "label": "Stalker push",
        "say": "援军到了，进攻",
        "squads": [{"name": "main", "units": "rest", "group": 1, "target": "enemy_natural"}],
    },
]


def plan_build() -> BuildOrder:
    step = BuildStep(0, "PYLON", "unit", "水晶塔", "Pylon", supply=199)
    return BuildOrder(
        "plan test", "protoss", (step,), key="plantest", plan=parse_plan(PLAN, "plan")
    )


class PlanScenario:
    def __init__(self) -> None:
        self.phase = "setup"
        self.since = 0.0
        self.finished = False
        self.result: dict[str, Any] = {"lines": [], "screens": []}
        self.roaches: set[int] = set()

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        bot.copilot.coach.set_build(plan_build().localized(bot.copilot.messages.language))
        self.result["targets"] = {
            k: [round(c, 1) for c in v] for k, v in bot.copilot.coach.map_points.items()
        }
        print(f"[plan] targets: {self.result['targets']}", flush=True)

    def _plan_lines(self, bot: CopilotBot) -> list[tuple[float, str, str]]:
        plan = bot.copilot.coach.plan
        return list(plan.said) if plan is not None else []

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, plan = bot.time, bot.copilot.coach.plan
        start = bot.start_location
        toward = find_pathable(bot, bot.game_info.map_center)
        if self.phase == "setup":
            enemy_at = find_pathable(bot, start.towards(toward, HOLD_GAP))
            own_at = find_pathable(bot, start.towards(toward, OWN_GAP))
            await bot.client.debug_create_unit(
                [
                    (UnitTypeId.STALKER, STALKERS, own_at, player(bot.player_id)),
                    (UnitTypeId.ROACH, ENEMIES, enemy_at, player(3 - bot.player_id)),
                ]
            )
            self.phase, self.since = "enemies", t
            return
        if self.phase == "enemies" and t - self.since >= SETTLE_S:
            for roach in bot.enemy_units(UnitTypeId.ROACH):
                self.roaches.add(roach.tag)
                roach(AbilityId.HOLDPOSITION_HOLD)  # the opponent's, under debug_control_enemy
            await bot.client.debug_create_unit(
                [(UnitTypeId.ZEALOT, 1, start.towards(toward, 3.0), player(bot.player_id))]
            )
            seen = plan.theirs if plan is not None else 0.0
            print(f"[plan] {len(self.roaches)} roaches seen ({seen:.0f}); a zealot in", flush=True)
            self.phase, self.since = "short", t
            return
        if self.phase == "short":
            held = any(kind == "hold" for _, kind, _ in self._plan_lines(bot))
            if held or t - self.since >= WAIT_S:
                self.result["held"] = held
                self.result["posture_while_short"] = plan.phase.posture if plan else None
                self.result["screens"].append(plan.screen if plan else None)
                print(
                    f"[plan] short: hold said {held}; screen {plan.screen if plan else None}",
                    flush=True,
                )
                if self.roaches:
                    await bot.client.debug_kill_unit(self.roaches)
                # an observer looks where they stood: a debug kill is in no dead list, and the
                # plan forgets an enemy one of ours sees is not there any more
                spot = find_pathable(bot, start.towards(toward, HOLD_GAP))
                await bot.client.debug_create_unit(
                    [(UnitTypeId.OBSERVER, 1, spot, player(bot.player_id))]
                )
                self.phase, self.since = "clear", t
            return
        if self.phase == "clear":
            attacked = plan is not None and plan.phase.posture == "attack"
            if attacked or t - self.since >= WAIT_S:
                self.result["attack"] = attacked
                self.result["screens"].append(plan.screen if plan else None)
                self.result["lines"] = self._plan_lines(bot)
                print(
                    f"[plan] cleared: attack {attacked}; screen {plan.screen if plan else None}",
                    flush=True,
                )
                self.finished = True
                await bot.client.leave()

    def results(self) -> dict[str, Any]:
        r = self.result
        lines = r.get("lines") or []
        kinds = [kind for _, kind, _ in lines]
        ordered = (
            "hold" in kinds and "phase" in kinds and kinds.index("hold") < kinds.index("phase")
        )
        ok = (
            bool(r.get("held"))
            and r.get("posture_while_short") == "defend"
            and bool(r.get("attack"))
        )
        ok = ok and ordered and bool(r["screens"]) and "ATTACK" in str(r["screens"][-1])
        return {"scenario": "plan", "verdict": "PASS" if ok else "FAIL", **r}


def run(cfg: Config, **_: object) -> int:
    game = {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    quiet = {"kite": {"enabled": False}, "auto_join": {"enabled": False}}
    cfg = with_overrides(cfg, {"game": game, "behaviors": quiet})
    scenario = PlanScenario()
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-plan", scenario=scenario, game_time_limit=60
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for at, kind, words in results.get("lines") or []:
        print(f"[plan] said {at:6.1f}s {kind}: {words}", flush=True)
    print(f"\n[plan] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
