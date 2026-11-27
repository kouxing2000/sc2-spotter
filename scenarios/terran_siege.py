"""terran_siege: tanks siege as roaches come into reach, unsiege after the fight, and unsiege
for your move (auto_siege, deviation 181). Plays Terran on Simple64, unattended, without
realtime; about a minute of wall time.

Setup (debug): the map is shown (debug_show_map: the vision an army around the tanks would
give; a tank sees 11, less than it shoots sieged). Each trial: TANKS siege tanks at the map
center, idle; ROACHES roaches (the opponent's, under debug_control_enemy) ROACH_GAP away attack
them. A trial ends when one side is dead or after FIGHT_S.
  on    auto_siege on auto: a tank must be sieged before the first roach gets within
        CONTACT of one (a roach shoots 4: the tanks shot first)
  off   auto_siege off (--compare): the control, mobile tanks
Then `after` (on): two fresh tanks siege on a roach held at HELD_GAP, the roach is removed, and
  - the synthetic human moves tank A: it must unsiege and go (moved at least MOVED) within
    MOVE_S (unsiege_on_move)
  - tank B, left alone, must unsiege within quiet_s + QUIET_SLACK_S (no enemy near)
Rule 3: the game's own list of a tank's abilities has SIEGEMODE_SIEGEMODE (388) when mobile
and UNSIEGE_UNSIEGE (390) when sieged; the sieged tank's weapon range from the game data
(config siege_range 13, unverified) is recorded.
Checks: sieged_first, better (--compare: the tanks keep more life, or more roaches die),
quiet_unsiege, abilities_listed, no_refusal. `your_move` is recorded, not checked: the game
dropped the synthetic human's raw MOVE to a sieged tank without an echo or an error (run
2026-11-26), so the copilot never saw it; whether Steven's own click shows up is a manual
step (docs/manual-test.md).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import find_pathable, mean, spawn_spot
from scenarios.protoss_rig import spawn
from scenarios.synthetic_human import SyntheticHuman
from scenarios.terran_rig import (
    Arena,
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

SKILL = "auto_siege"
MOST = 2  # trials a side
TANKS = 2
ROACHES = 4
ROACH_GAP = 20.0
HELD_GAP = 11.0
CONTACT = 5.0  # a roach's range (4) + 1, edge to edge
FIGHT_S = 25.0
SETTLE_S = 1.5
MOVE_S = 8.0
MOVED = 2.0
QUIET_SLACK_S = 4.0
SIEGE_WAIT_S = 8.0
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
    sieges: int = 0


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    siege_range_data: float | None = None
    mobile_range_data: float | None = None
    siege_listed: bool | None = None
    unsiege_listed: bool | None = None
    your_move_s: float | None = None  # tank A mobile and moved, after the move
    quiet_unsiege_s: float | None = None  # tank B mobile, after the roach was removed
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
        self.human: SyntheticHuman | None = None
        self.center: Point2 | None = None
        self.roach_spot: Point2 | None = None
        self.held_spot: Point2 | None = None
        self.roach_tags: set[int] = set()
        self.dead: set[int] = set()
        self.after: list[int] = []  # tank A, tank B
        self.a_from: Point2 | None = None
        self.quiet_from = 0.0
        self.base_sieges = 0
        self.arena = Arena(keep_map=True)

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        # no bases, no workers; the map stays shown (scenarios/terran_rig.py)
        await self.arena.start(bot)
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.roach_spot = spawn_spot(bot, self.center, ROACH_GAP)
        self.held_spot = spawn_spot(bot, self.center, HELD_GAP)
        self.r.siege_range_data = weapon_range(bot, SIEGED)
        self.r.mobile_range_data = weapon_range(bot, TANK)

    def tanks(self, bot: CopilotBot, tags: list[int]) -> list[Unit]:
        return [u for u in bot.units if u.tag in tags]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        assert self.center is not None and self.roach_spot is not None and self.human is not None
        self.dead |= set(bot.state.dead_units)
        if self.phase == "start":
            if await self.arena.step(bot, self.center) and t > 1.0:
                self.phase, self.since = "next", t
            return
        if self.phase == "next":
            index = len(self.r.trials)
            if index == len(self.plan):
                self.phase, self.since = "after", t
                await self._after_start(bot)
                return
            on = self.plan[index]
            set_mode(bot, SKILL, on)
            self.r.trials.append(Trial(index, on))
            await spawn(bot, TANK, self.center, TANKS)
            self.phase, self.since = "settle", t
            return
        if self.phase in ("settle", "fight"):
            await self._fight_step(bot, t)
            return
        await self._after_step(bot, t)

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
                self.base_sieges = self._stat(bot, "sieges")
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
            trial.sieges = self._stat(bot, "sieges") - self.base_sieges
            await self._cleanup(bot)
            self.phase, self.since = "next", t

    def _stat(self, bot: CopilotBot, key: str) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "stats", {}).get(key, 0))

    async def _cleanup(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units if u.type_id in (TANK, SIEGED)]
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def _after_start(self, bot: CopilotBot) -> None:
        assert self.center is not None and self.held_spot is not None
        set_mode(bot, SKILL, True)
        await spawn(bot, TANK, self.center, 2)
        await spawn(bot, UnitTypeId.ROACH, self.held_spot, 1, own=False)

    async def _after_step(self, bot: CopilotBot, t: float) -> None:
        assert self.center is not None and self.human is not None
        roaches = bot.enemy_units(UnitTypeId.ROACH)
        for r in roaches:
            r.hold_position()
        if self.phase == "after":
            tanks = [u for u in bot.units if u.type_id in (TANK, SIEGED)]
            if len(tanks) >= 2 and all(k.type_id == SIEGED for k in tanks[:2]):
                self.after = [tanks[0].tag, tanks[1].tag]
                if roaches:
                    await bot.client.debug_kill_unit([r.tag for r in roaches])
                self.a_from = tanks[0].position
                target = self.center.towards(bot.start_location, 8)
                await self.human.move([self.after[0]], target)
                self.phase, self.since = "after_wait", t
                self.quiet_from = t
            elif t - self.since > SIEGE_WAIT_S:
                self.r.notes.append(
                    f"after: the tanks did not siege on the held roach ({len(tanks)})"
                )
                await self._end(bot)
            return
        if self.phase == "after_wait":
            a, b = (bot.units.find_by_tag(tag) for tag in self.after)
            moved = (
                a is not None
                and self.a_from is not None
                and a.type_id == TANK
                and a.position.distance_to(self.a_from) >= MOVED
            )
            if self.r.your_move_s is None and moved:
                self.r.your_move_s = round(t - self.since, 2)
            if self.r.quiet_unsiege_s is None and b is not None and b.type_id == TANK:
                self.r.quiet_unsiege_s = round(t - self.quiet_from, 2)
            quiet_s = bot.copilot.behaviors[SKILL].siege.quiet_s  # type: ignore[attr-defined]
            done = self.r.your_move_s is not None and self.r.quiet_unsiege_s is not None
            if done or t - self.since > max(MOVE_S, quiet_s + QUIET_SLACK_S) + 1:
                await self._end(bot)

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.stats = dict(getattr(behavior, "stats", {}))
        r.refusals = refusals(bot, SKILL)
        quiet_s = behavior.siege.quiet_s  # type: ignore[attr-defined]
        on = [x for x in r.trials if x.on]
        off = [x for x in r.trials if not x.on]
        r.checks = {
            "sieged_first": bool(on) and all((x.sieged_at_contact or 0) >= 1 for x in on),
            "quiet_unsiege": r.quiet_unsiege_s is not None
            and r.quiet_unsiege_s <= quiet_s + QUIET_SLACK_S,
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
            "your_move_seen": self.r.your_move_s is not None,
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
