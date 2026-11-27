"""march_deploy: march and auto_deploy in one attack-move, and they do not fight over units
(the coordinator, 2026-11-26: deploy goes first; march must not touch what deploy holds and does
not count sieged units in its group; unsieged, the tanks walk your order and march may pace
them; at the end, placing and sieging is deploy's). Terran, unattended, without realtime, micro
only, in the shared arena (scenarios/arena.py): about half a minute of wall time.

Two trials, each an F2 and an attack-move of the whole army from A to B, GAP away:
  move  TANKS siege tanks, MARINES marines, HELLIONS hellions and a medivac at A; the tanks are
        sieged first (auto_deploy, once they stop). Then the A-move: the tanks undeploy and walk
        it as the core (a tank is as fast as a marine), march holds the hellions and the
        medivac to them, and deploy sieges the tanks again near B, behind the marines.
  way   THORS thors (the core: slower than a tank), the tanks (mobile, TANK_AHEAD ahead: past
        march's lead + slack, so it holds them at once), the hellions, the medivac and 2
        marines; two roaches held beyond B. Tanks are fast against thors: march holds them at
        its line. A roach comes within a tank's reach before it is within
        march's engage_radius of the thors, so deploy sieges a tank march holds: its cast rides
        on march's lease, and march, given the lease back, sees holding() and lets go (restore
        keep: no attack-move sent over the siege). The handoff the coordination is about.
Measured every step:
  - march's leases on a unit auto_deploy holds (AutoDeploy.holding) or in a deployed form: the
    longest run of steps of one (the handoff is a step or two);
  - march's leases on a tank (walking your order: allowed);
  - how far a fast unit led the core's front while a march was on (march: lead 3 + slack 1);
  - auto_deploy's lease requests the manager refused (none: its casts ride on march's lease);
  - the casts that rode on march's lease (lease_cast_over, from the run's events);
  - the tanks: undeployed and sieged again near B behind the marines (move), sieged on the way
    (way).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.micro.behaviors.auto_deploy import AutoDeploy
from copilot.micro.behaviors.march import Marcher
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, spawn_spot
from scenarios.protoss_rig import spawn
from scenarios.synthetic_human import SyntheticHuman
from scenarios.terran_rig import refusals

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

TANKS, MARINES, HELLIONS, THORS = 2, 6, 2, 2
GAP = 26.0  # A -> B (march: min_distance 20)
TANK_AHEAD = 5.0  # way: the tanks this far ahead of the thors (march: lead 3 + slack 1)
SIEGE_WAIT_S = 10.0  # spawned: sieged by now
LIMIT_S = 40.0  # the A-move: the trial's end by now
NEAR_B = 10.0
HANDOFF_STEPS = 2  # march may still hold a unit deploy took this many steps in a row
LEAD_MOST = 7.0  # a fast unit ahead of the core's front while marching (lead 3 + slack 1 + 3)
TANK, SIEGED, THOR = UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED, UnitTypeId.THOR
BUSY = {AbilityId.SIEGEMODE_SIEGEMODE.value, AbilityId.UNSIEGE_UNSIEGE.value}
OTHERS = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back", "auto_join")


@dataclass
class Trial:
    kind: str  # move | way
    siege_s: float | None = None  # move: spawned -> both sieged by themselves
    undeploy_s: float | None = None  # move: the A-move -> both tanks mobile
    end_s: float | None = None  # the A-move -> both sieged (again near B / on the way)
    tanks_from_b: list[float] = field(default_factory=list)
    tank_along: list[float] = field(default_factory=list)  # where they sieged, along A -> B
    marine_rear: float | None = None  # move: the marines' rear then, along A -> B
    march_on_tanks: int = 0  # steps march held a lease on a tank (walking: allowed)
    march_on_deploy_longest: int = 0  # longest run of steps march held a unit deploy held
    march_on_deploy_tags: list[int] = field(default_factory=list)
    lead_most: float | None = None  # the fast units' most ahead of the core, while marching
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    marches: int = 0
    paced: int = 0  # units march held back (its report)
    rejections: dict[str, int] = field(default_factory=dict)  # behavior/rule -> refused
    rides: int = 0  # deploy's casts that rode on march's lease (lease_cast_over under march)
    deploy_stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)


class MarchDeployScenario:
    micro_only = True  # the arena: auto_deploy and march are the copilot's micro here

    def __init__(self) -> None:
        self.r = Results()
        self.plan = ["move", "way"]
        self.phase = "next"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.a = Point2((0.0, 0.0))
        self.b = Point2((0.0, 0.0))
        self.order_t = 0.0
        self.tanks: list[int] = []
        self.mobile_seen: set[int] = set()
        self.runs: dict[int, int] = {}  # tag -> steps in a row march held it while deploy did

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.copilot.auto_group.enabled = False  # its feature layer is for the F2 only
        await bot.client.debug_control_enemy()
        self.a = find_pathable(bot, bot.game_info.map_center.offset((-GAP / 2, 0)))
        self.b = spawn_spot(bot, self.a, GAP, toward=bot.game_info.map_center.offset((GAP, 0)))
        self.since = bot.time

    def along(self, p: Point2) -> float:
        d = (self.b - self.a) / max(self.a.distance_to(self.b), 1e-6)
        return float((p.x - self.a.x) * d.x + (p.y - self.a.y) * d.y)

    def tank_units(self, bot: CopilotBot) -> list[Unit]:
        return [u for u in bot.units if u.tag in self.tanks]

    # ------------------------------------------------------------ the steps

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        for e in bot.enemy_units:
            e.hold_position()  # the rig's (debug_control_enemy): they stay where they are
        if self.phase == "next":
            if t - self.since < 1.0:  # the last trial's units gone
                return
            if len(self.r.trials) == len(self.plan):
                await self._end(bot)
                return
            trial = Trial(self.plan[len(self.r.trials)])
            self.r.trials.append(trial)
            await self._spawn(bot, trial)
            self.tanks, self.mobile_seen, self.runs = [], set(), {}
            self.phase, self.since = "spawned", t
            return
        trial = self.r.trials[-1]
        if self.phase == "spawned":
            tanks = [u for u in bot.units if u.type_id in (TANK, SIEGED)]
            self.tanks = [u.tag for u in tanks]
            if len(tanks) < TANKS:
                return
            if trial.kind == "way":  # at once: mobile, before they siege by themselves
                await self._a_move(bot, t)
            elif all(u.type_id == SIEGED and not _busy(u) for u in tanks):
                trial.siege_s = round(t - self.since, 2)
                await self._a_move(bot, t)
            elif t - self.since > SIEGE_WAIT_S:
                trial.notes.append(f"not sieged in {SIEGE_WAIT_S} s")
                await self._cleanup(bot)
            return
        self._watch(bot, trial)
        tanks = self.tank_units(bot)
        self.mobile_seen |= {u.tag for u in tanks if u.type_id == TANK}
        if trial.undeploy_s is None and len(self.mobile_seen) == TANKS:
            trial.undeploy_s = round(t - self.order_t, 2)
        done = [u for u in tanks if u.type_id == SIEGED and not _busy(u)]
        if trial.kind == "move":
            done = [
                u for u in done if u.tag in self.mobile_seen and u.distance_to(self.b) <= NEAR_B
            ]
        if len(done) == TANKS:
            trial.end_s = round(t - self.order_t, 2)
            self._where(bot, trial, tanks)
            await self._cleanup(bot)
        elif t - self.order_t > LIMIT_S:
            trial.notes.append(f"not sieged ({trial.kind}) in {LIMIT_S} s")
            self._where(bot, trial, tanks)
            await self._cleanup(bot)

    async def _spawn(self, bot: CopilotBot, trial: Trial) -> None:
        if trial.kind == "move":
            await spawn(bot, TANK, self.a.towards(self.b, -2.0), TANKS)
            await spawn(bot, UnitTypeId.MARINE, self.a, MARINES)
        else:
            await spawn(bot, THOR, self.a, THORS)
            await spawn(bot, TANK, self.a.towards(self.b, TANK_AHEAD), TANKS)
            await spawn(bot, UnitTypeId.MARINE, self.a, 2)
            beyond = self.b.towards(self.a, -4.0)
            await spawn(bot, UnitTypeId.ROACH, beyond, 2, own=False)
        await spawn(bot, UnitTypeId.HELLION, self.a.towards(self.b, 1.0), HELLIONS)
        await spawn(bot, UnitTypeId.MEDIVAC, self.a, 1)

    async def _a_move(self, bot: CopilotBot, t: float) -> None:
        assert self.human is not None
        await self.human.select_army()  # F2: the sieged tanks selected too
        army = [u.tag for u in bot.units if not u.is_structure]
        await self.human.order(army, AbilityId.ATTACK_ATTACK, self.b)
        self.order_t, self.phase = t, "march"

    def _watch(self, bot: CopilotBot, trial: Trial) -> None:
        """Who holds what this step, and the fast units' lead while a march is on."""
        copilot = bot.copilot
        deploy, march = copilot.behaviors["auto_deploy"], copilot.behaviors["march"]
        assert isinstance(deploy, AutoDeploy) and isinstance(march, Marcher)
        loop = bot.state.game_loop
        leases = copilot.manager.leases.items()
        held_by_march = {tag for tag, lease in leases if lease.behavior == "march"}
        own = {u.tag: u for u in bot.units}
        for tag in held_by_march:
            u = own.get(tag)
            if tag in self.tanks:
                trial.march_on_tanks += 1
            if (u is not None and u.type_id == SIEGED) or deploy.holding(tag, loop):
                self.runs[tag] = self.runs.get(tag, 0) + 1
                if tag not in trial.march_on_deploy_tags:
                    trial.march_on_deploy_tags.append(tag)
            else:
                self.runs.pop(tag, None)
        for tag in list(self.runs):
            if tag not in held_by_march:
                self.runs.pop(tag)
        longest = max(self.runs.values(), default=0)
        trial.march_on_deploy_longest = max(trial.march_on_deploy_longest, longest)
        if not any(not m.over for m in march.marches):
            return
        if trial.kind == "move":
            core = [u for u in bot.units if u.type_id == UnitTypeId.MARINE or u.type_id == TANK]
            fast = list(bot.units(UnitTypeId.HELLION))
        else:
            core = list(bot.units(THOR))
            fast = [u for u in bot.units if u.type_id in (UnitTypeId.HELLION, TANK)]
        if core and fast:
            front = max(self.along(u.position) for u in core)
            lead = max(self.along(h.position) for h in fast) - front
            most = trial.lead_most
            trial.lead_most = round(lead if most is None else max(most, lead), 2)

    def _where(self, bot: CopilotBot, trial: Trial, tanks: list[Unit]) -> None:
        trial.tanks_from_b = sorted(round(u.distance_to(self.b), 2) for u in tanks)
        trial.tank_along = sorted(round(self.along(u.position), 2) for u in tanks)
        marines = bot.units(UnitTypeId.MARINE)
        if marines and trial.kind == "move":
            trial.marine_rear = round(min(self.along(m.position) for m in marines), 2)

    async def _cleanup(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units] + [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)
        self.phase, self.since = "next", bot.time

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        march = bot.copilot.behaviors["march"]
        r.marches = int(getattr(march, "started", 0))
        r.paced = len(getattr(march, "paced", ()))
        r.deploy_stats = dict(getattr(bot.copilot.behaviors["auto_deploy"], "stats", {}))
        r.rejections = {
            f"{b}/{rule}": n
            for (b, rule), n in bot.copilot.manager.rejections.items()
            if b in ("march", "auto_deploy")
        }
        r.refusals = {
            **{f"deploy/{k}": n for k, n in refusals(bot, "auto_deploy").items()},
            **{f"march/{k}": n for k, n in refusals(bot, "march").items()},
        }
        self.finished = True
        await bot.client.leave()

    # ------------------------------------------------------------ the verdict

    def verdict(self) -> None:
        r = self.r
        by = {x.kind: x for x in r.trials}
        move, way = by.get("move"), by.get("way")
        far = 3.0  # auto_deploy's far: sieged farther than this from B was on the way
        r.checks = {
            "both_trials": move is not None and way is not None,
            "march_started": r.marches >= 2,
            "move_sieged_first": move is not None and move.siege_s is not None,
            "move_undeployed": move is not None and move.undeploy_s is not None,
            "move_sieged_again_near_b": move is not None and move.end_s is not None,
            "move_tanks_behind_marines": move is not None
            and bool(move.tank_along)
            and move.marine_rear is not None
            and max(move.tank_along) <= move.marine_rear + 1.0,
            "way_tanks_paced_by_march": way is not None and way.march_on_tanks > 0,
            "way_sieged_on_the_way": way is not None
            and way.end_s is not None
            and min(way.tanks_from_b, default=0.0) > far,
            "handoff_rode_on_march": r.rides >= 1,
            "march_lets_deploy_have_them": all(
                x.march_on_deploy_longest <= HANDOFF_STEPS for x in r.trials
            ),
            "deploy_never_refused": not any(k.startswith("auto_deploy/") for k in r.rejections),
            "fast_units_kept": all(
                x.lead_most is not None and x.lead_most <= LEAD_MOST for x in r.trials
            ),
            "no_refusal": not r.refusals,
        }

    def report(self, error: str | None) -> dict[str, Any]:
        self.verdict()
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {"scenario": "march_deploy", "verdict": verdict, **asdict(self.r), "checks": checks}


def _busy(u: Unit) -> bool:
    return any(o.ability_id in BUSY for o in u._proto.orders)


def _rides(events: Path) -> int:
    """deploy's casts that rode on march's lease (the run's events)."""
    if not events.exists():
        return 0
    n = 0
    with events.open(encoding="utf-8") as f:
        for line in f:
            if '"lease_cast_over"' in line and json.loads(line).get("under") == "march":
                n += 1
    return n


def run(cfg: Config, **_: object) -> int:
    scenario = MarchDeployScenario()
    played = with_overrides(
        cfg,
        {
            "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {"auto_deploy": {"mode": "auto"}},
            "behaviors": {b: {"enabled": False} for b in (*OTHERS, "kite", "unseen_fire")},
            "auto_group": {"enabled": True},  # its feature layer: the synthetic human's F2
        },
    )
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix="scenario-march_deploy",
        scenario=arena(scenario, keep=("auto_deploy",), keep_map=True),
        game_time_limit=int(20 + SIEGE_WAIT_S + 2 * (LIMIT_S + 2) + 10),
        random_seed=1,
    )
    scenario.r.rides = _rides(outcome.run_dir / "events.jsonl")
    results = scenario.report(outcome.error)
    results["wall_s"] = outcome.wall_seconds
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[march_deploy] {results['verdict']}")
    for key, value in results.items():
        if key not in ("scenario", "verdict", "trials"):
            print(f"  {key}: {value}")
    for trial in results["trials"]:
        print(f"  trial: {trial}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
