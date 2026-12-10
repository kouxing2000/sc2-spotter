"""plan: the coach's game plan weighs the armies (coach.plan, rule 7; Steven, 2026-11-26:
"不会根据我们的战术告诉我们什么时候该去进攻, 以及进攻部队大概怎么分"; deviation 178).

Plays Protoss with a test build whose plan is: defend from the start; attack once a zealot is
out (on the enemy's natural).
  1. STALKERS stalkers OWN_GAP from our main, and ENEMIES enemy roaches HOLD_GAP from it, on hold
     position: in the stalkers' sight, beyond the plan's home_radius (no home attack)
  2. a zealot: the attack phase is due, but the army is short (800 against 1200): the coach
     must say "兵力不够, 先守" (the hold line) and stay in defend
  3. the roaches are killed and an observer looks where they stood: the coach must say the
     attack ("援军到了, 进攻: 主力打对面分矿"), and the PLAN line must show ATTACK
  4. (deviation 230) our army goes away: the stalkers and the zealot die, AWAY_STALKERS new
     ones stand at the base nearest our main beyond the plan's away_radius; a pylon and
     CANNONS photon cannons by our nexus, RAIDERS enemy roaches RAID_GAP from it on hold
     position (out of the cannons' reach: the numbers stay). Home is attacked (300 against
     4 cannons, 600: home_holds_at 1.5): for HOLD_S the coach must not say
     "家里被打了, 主力回防" and the PLAN line must show HOME
  5. the cannons are killed: now "主力回防" within WAIT_S
(Roaches never seen hold nothing: the first try spawned them out of sight, and the attack went.)
The plan only advises: it is not a behavior and has no way to the ledger. kite and auto_join are
off here, so the stalkers do not start the fight on their own. The targets read from the map
are printed. Pass: the hold and attack lines, in that order, each within WAIT_S; no home_away
while the cannons hold home, home_away once they are gone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.build_tracker import BuildOrder, BuildStep
from copilot.coach.plan import parse_plan
from copilot.config import Config, with_overrides
from scenarios.common import find_pathable, player
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

ENEMIES = 12  # roaches: 1200 against 4 stalkers and a zealot, 800 (hold_below 0.8)
STALKERS = 4
HOLD_GAP = 19.0  # the roaches from our main (home_radius is 15)
OWN_GAP = 10.0  # our stalkers: between, so the roaches are in vision
SETTLE_S = 2.0
WAIT_S = 4.0
# 4-5 (deviation 230): a raid on our nexus while the army is away
AWAY_STALKERS = 6
AWAY_SLACK = 3.0  # the away army's spot: this far beyond away_radius from our main
CANNONS = 4  # 600 against 3 roaches, 300: home holds at 1.5
CANNON_SIDE = 6.0  # the pylon from our nexus, across the way to the middle
RAIDERS = 3
RAID_GAP = 9.0  # in the nexus' sight, out of the roaches' reach of it and of the cannons'
HOLD_S = 3.0  # home held this long (game seconds) without "主力回防"
PLAN = [
    {
        "posture": "defend",
        "label": "Hold the natural",
        "say": "先守分矿",
        "squads": [{"name": "main", "units": "rest", "target": "our_natural"}],
    },
    {
        "posture": "attack",
        "when": {"ZEALOT": 1},
        "label": "Stalker push",
        "say": "援军到了，进攻",
        "squads": [{"name": "main", "units": "rest", "target": "enemy_natural"}],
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
        self.raiders: set[int] = set()  # 4: the enemy's roaches at our nexus, held
        self.cannons: set[int] = set()
        self.raid_seen: float | None = None  # game seconds: home attacked (min_threat)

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
                await self._raid(bot)
                self.phase, self.since = "raid", t
            return
        if self.phase == "raid":
            self._hold_raiders(bot)
            seen = plan is not None and plan.home_theirs >= plan.cfg.min_threat
            if seen and self.raid_seen is None:
                self.raid_seen = t
            waited = self.raid_seen is not None and t - self.raid_seen >= HOLD_S
            if waited or t - self.since >= WAIT_S + HOLD_S:
                kinds = [kind for _, kind, _ in self._plan_lines(bot)]
                self.result["raid"] = {
                    "seen": self.raid_seen is not None,
                    "holds": bool(plan is not None and plan.home_holds),
                    "home": [round(plan.home_ours), round(plan.home_theirs)] if plan else None,
                    "home_away": "home_away" in kinds,
                    "screen": plan.screen if plan else None,
                }
                print(f"[plan] raid with the cannons: {self.result['raid']}", flush=True)
                await bot.client.debug_kill_unit(self.cannons)
                self.phase, self.since = "unguarded", t
            return
        if self.phase == "unguarded":
            self._hold_raiders(bot)
            kinds = [kind for _, kind, _ in self._plan_lines(bot)]
            if "home_away" in kinds or t - self.since >= WAIT_S:
                self.result["unguarded"] = {
                    "home_away": "home_away" in kinds,
                    "home": [round(plan.home_ours), round(plan.home_theirs)] if plan else None,
                    "screen": plan.screen if plan else None,
                }
                self.result["lines"] = self._plan_lines(bot)
                print(f"[plan] the cannons gone: {self.result['unguarded']}", flush=True)
                self.finished = True
                await bot.client.leave()

    async def _raid(self, bot: CopilotBot) -> None:
        """4: our army away (the base nearest our main beyond away_radius), cannons by our
        nexus, the enemy's roaches at it (held next steps)."""
        plan = bot.copilot.coach.plan
        start = bot.start_location
        toward = find_pathable(bot, bot.game_info.map_center)
        far = (plan.cfg.away_radius if plan else 30.0) + AWAY_SLACK
        enemy = bot.enemy_start_locations[0] if bot.enemy_start_locations else None
        known: list[Point2] = list(bot.expansion_locations_list)
        bases = [
            p
            for p in known
            if p.distance_to(start) >= far and (enemy is None or p.distance_to(enemy) >= far)
        ]
        away = min(bases, key=lambda p: p.distance_to(start)) if bases else toward
        if not bases:
            print(f"[plan] no base {far:.0f} from both mains: the army at the middle", flush=True)
        mine = [u.tag for u in bot.units if u.type_id in (UnitTypeId.STALKER, UnitTypeId.ZEALOT)]
        await bot.client.debug_kill_unit(mine)
        to_middle = toward - start
        across = Point2((-to_middle.y, to_middle.x)).normalized
        pylon = find_pathable(bot, start + across * CANNON_SIDE)
        me, foe = player(bot.player_id), player(3 - bot.player_id)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.STALKER, AWAY_STALKERS, find_pathable(bot, away), me),
                (UnitTypeId.PYLON, 1, pylon, me),
                (UnitTypeId.PHOTONCANNON, CANNONS, pylon.towards(start, -2.0), me),
                (
                    UnitTypeId.ROACH,
                    RAIDERS,
                    find_pathable(bot, start.towards(toward, RAID_GAP)),
                    foe,
                ),
            ]
        )
        self.result["raid_spots"] = {
            "away": [round(away.x, 1), round(away.y, 1)],
            "pylon": [round(pylon.x, 1), round(pylon.y, 1)],
        }
        print(f"[plan] the army away at {away}, cannons by {pylon}", flush=True)

    def _hold_raiders(self, bot: CopilotBot) -> None:
        """The raid's roaches (the opponent's, under debug_control_enemy) on hold position;
        our cannons noted."""
        for roach in bot.enemy_units(UnitTypeId.ROACH):
            if roach.tag not in self.raiders:
                self.raiders.add(roach.tag)
                roach(AbilityId.HOLDPOSITION_HOLD)
        self.cannons |= {c.tag for c in bot.structures(UnitTypeId.PHOTONCANNON)}

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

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
        raid, unguarded = r.get("raid") or {}, r.get("unguarded") or {}
        held_home = (
            bool(raid.get("seen"))
            and bool(raid.get("holds"))
            and not raid.get("home_away")
            and "HOME" in str(raid.get("screen"))
        )
        ok = ok and held_home and bool(unguarded.get("home_away"))
        return {"scenario": "plan", "verdict": "PASS" if ok else "FAIL", **r}


def run(cfg: Config, **_: object) -> int:
    game = {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    quiet = {"kite": {"enabled": False}, "auto_join": {"enabled": False}}
    cfg = with_overrides(cfg, {"game": game, "behaviors": quiet})
    return run_scenario(cfg, "plan", PlanScenario(), 60, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: the plan's lines, when."""
    return [f"said {at:6.1f}s {kind}: {words}" for at, kind, words in results.get("lines") or []]
