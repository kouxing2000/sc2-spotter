"""terran_siege: idle tanks are sieged before roaches reach them (auto_deploy, deviation 185;
first written for auto_siege, deviation 183). Plays Terran on Simple64, unattended, without
realtime; about half a minute of wall time.

Setup (debug): the map is shown (debug_show_map: the vision an army around the tanks would
give; a tank sees 11, less than it shoots sieged). Each trial: TANKS siege tanks at the map
center, idle; ROACHES roaches (the opponent's, under debug_control_enemy) ROACH_GAP away attack
them. A trial ends when one side is dead or after FIGHT_S.
  on    auto_deploy on auto: a tank must be sieged before the first roach gets within
        CONTACT of one (a roach shoots 4: the tanks shot first): stopped (settle_s) or as the
        roaches come into reach
  off   auto_deploy off (--compare): the control, mobile tanks
What auto_siege also did, unsiege when quiet and for your move, is auto_deploy's "on the way"
and "your order" now: scenario terran_deploy.
Rule 3: the game's own list of a tank's abilities has SIEGEMODE_SIEGEMODE (388) when mobile
and UNSIEGE_UNSIEGE (390) when sieged; the sieged tank's weapon range from the game data
(config reach 13, unverified) is recorded.
Checks: sieged_first, better (--compare: the tanks keep more life, or more roaches die),
abilities_listed, no_refusal.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.arena import Clearing
from scenarios.common import find_pathable, mean, spawn_spot
from scenarios.protoss_rig import spawn
from scenarios.terran_rig import (
    available,
    plan,
    refusals,
    run_scenario,
    set_mode,
    weapon_range,
)

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
MOST = 2  # trials a side
TANKS = 2
ROACHES = 4
ROACH_GAP = 20.0
CONTACT = 5.0  # a roach's range (4) + 1, edge to edge
FIGHT_S = 25.0
SETTLE_S = 1.5
SIEGE = AbilityId.SIEGEMODE_SIEGEMODE.value
UNSIEGE = AbilityId.UNSIEGE_UNSIEGE.value
TANK, SIEGED = UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED


@dataclass
class Trial:
    index: int
    on: bool
    tanks: list[int] = field(default_factory=list)
    sieged_at_contact: int | None = None  # tanks sieged when a roach first got within CONTACT
    contact_s: float | None = None
    roaches_killed: int = 0
    tanks_alive: int | None = None
    tank_life: float | None = None  # life left, all tanks together (dead ones 0)
    sieges: int = 0  # auto_deploy's sieges in this trial (stopped or on the way)


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    siege_range_data: float | None = None
    mobile_range_data: float | None = None
    siege_listed: bool | None = None
    unsiege_listed: bool | None = None
    stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class SiegeScenario:
    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = plan(trials, compare, MOST)
        self.r = Results()
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.center: Point2 | None = None
        self.roach_spot: Point2 | None = None
        self.roach_tags: set[int] = set()
        self.dead: set[int] = set()
        self.base_sieges = 0
        self.arena = Clearing(keep_map=True)

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        # no bases, no workers; the map stays shown (scenarios/arena.py)
        await self.arena.start(bot)
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.roach_spot = spawn_spot(bot, self.center, ROACH_GAP)
        self.r.siege_range_data = weapon_range(bot, SIEGED)
        self.r.mobile_range_data = weapon_range(bot, TANK)

    def tanks(self, bot: CopilotBot, tags: list[int]) -> list[Unit]:
        return [u for u in bot.units if u.tag in tags]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        assert self.center is not None and self.roach_spot is not None
        self.dead |= set(bot.state.dead_units)
        if self.phase == "start":
            if await self.arena.step(bot, self.center) and t > 1.0:
                self.phase, self.since = "next", t
            return
        if self.phase == "next":
            index = len(self.r.trials)
            if index == len(self.plan):
                await self._end(bot)
                return
            on = self.plan[index]
            set_mode(bot, SKILL, on)
            self.r.trials.append(Trial(index, on))
            await spawn(bot, TANK, self.center, TANKS)
            self.phase, self.since = "settle", t
            return
        if self.phase in ("settle", "fight"):
            await self._fight_step(bot, t)

    async def _fight_step(self, bot: CopilotBot, t: float) -> None:
        assert self.center is not None and self.roach_spot is not None
        trial = self.r.trials[-1]
        if self.phase == "settle":
            tanks = [u for u in bot.units if u.type_id in (TANK, SIEGED)]
            if len(tanks) >= TANKS and t - self.since > SETTLE_S:
                trial.tanks = [u.tag for u in tanks]
                if self.r.siege_listed is None:
                    abilities = await available(bot, trial.tanks[:1])
                    self.r.siege_listed = SIEGE in abilities.get(trial.tanks[0], [])
                await spawn(bot, UnitTypeId.ROACH, self.roach_spot, ROACHES, own=False)
                self.roach_tags = set()
                self.base_sieges = self._sieges(bot)
                self.phase, self.since = "fight", t
            return
        tanks = self.tanks(bot, trial.tanks)
        roaches = bot.enemy_units(UnitTypeId.ROACH)
        self.roach_tags |= {r.tag for r in roaches}
        for r in roaches:
            if tanks:
                r.attack(min(tanks, key=lambda m: m.distance_to(r)).position)
        if trial.sieged_at_contact is None and tanks and roaches:
            gap = min(r.distance_to(k) - r.radius - k.radius for r in roaches for k in tanks)
            if gap <= CONTACT:
                trial.sieged_at_contact = sum(1 for k in tanks if k.type_id == SIEGED)
                trial.contact_s = round(t - self.since, 2)
        if self.r.unsiege_listed is None:
            sieged = [k.tag for k in tanks if k.type_id == SIEGED]
            if sieged:
                abilities = await available(bot, sieged[:1])
                self.r.unsiege_listed = UNSIEGE in abilities.get(sieged[0], [])
        if not tanks or (self.roach_tags and not roaches) or t - self.since > FIGHT_S:
            trial.roaches_killed = len(self.roach_tags & self.dead)
            trial.tanks_alive = len(tanks)
            trial.tank_life = round(sum(k.health for k in tanks), 1)
            trial.sieges = self._sieges(bot) - self.base_sieges
            await self._cleanup(bot)
            self.phase, self.since = "next", t

    def _sieges(self, bot: CopilotBot) -> int:
        stats = getattr(bot.copilot.behaviors[SKILL], "stats", {})
        return int(stats.get("deploys", 0)) + int(stats.get("engaged", 0))

    async def _cleanup(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units if u.type_id in (TANK, SIEGED)]
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.stats = dict(getattr(behavior, "stats", {}))
        r.refusals = refusals(bot, SKILL)
        on = [x for x in r.trials if x.on]
        off = [x for x in r.trials if not x.on]
        r.checks = {
            "sieged_first": bool(on) and all((x.sieged_at_contact or 0) >= 1 for x in on),
            "abilities_listed": bool(r.siege_listed) and bool(r.unsiege_listed),
            "no_refusal": not r.refusals,
        }
        if off:
            r.checks["no_siege_off"] = all(x.sieges == 0 for x in off)
            life = self.life_gain()
            r.checks["better"] = (life is not None and life > 0) or (self.gain() or 0) > 0
        bot.telemetry.emit("terran_siege_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def killed(self, on: bool) -> float | None:
        return mean([x.roaches_killed for x in self.r.trials if x.on == on])

    def life(self, on: bool) -> float | None:
        values = [x.tank_life for x in self.r.trials if x.on == on and x.tank_life is not None]
        return round(sum(values) / len(values), 1) if values else None

    def life_gain(self) -> float | None:
        a, b = self.life(True), self.life(False)
        return None if a is None or b is None else round(a - b, 1)

    def gain(self) -> float | None:
        a, b = self.killed(True), self.killed(False)
        return None if a is None or b is None else round(a - b, 2)

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "terran_siege",
            "verdict": verdict,
            "roaches_killed_on": self.killed(True),
            "roaches_killed_off": self.killed(False),
            "gain": self.gain(),  # roaches more killed a fight
            "tank_life_on": self.life(True),
            "tank_life_off": self.life(False),
            "life_gain": self.life_gain(),  # tank life the siege saves a fight
            "tanks_alive_on": mean([x.tanks_alive or 0 for x in self.r.trials if x.on]),
            "tanks_alive_off": mean([x.tanks_alive or 0 for x in self.r.trials if not x.on]),
            "tanks": TANKS,
            "roaches": ROACHES,
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    scenario = SiegeScenario(trials, compare)
    limit = int(20 + (FIGHT_S + 4) * len(scenario.plan) + 30)
    return run_scenario(cfg, "terran_siege", scenario, SKILL, game_limit_s=limit)
