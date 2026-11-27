"""terran_mule: an orbital at 50 energy calls a MULE down at once, on a good field, and keeps a
scan's energy once the enemy shows cloak (auto_mule, deviation 178). Plays Terran on Simple64,
unattended, without realtime; about a minute of wall time.

Setup (debug): an orbital command at the natural (its minerals in sight, no workers there);
auto_supply, auto_worker, auto_gas and auto_repair off, so only the MULE changes the mining.
Each trial: the leftover MULEs are removed, the orbital gets 50 energy, and the minerals
collected (the score) are counted for WINDOW_S.
  on    auto_mule on auto: it must call the MULE within CALL_SLACK_S of the first step the
        orbital shows 50 energy, and the MULE must land on a field with at least
        min_field_minerals (it lands about 3 s after the 50 energy was set: the debug step,
        the call, the drop)
  off   auto_mule off (--compare): the control; no MULE may land
Then `reserve`: an enemy banshee shows up near the orbital (cloak tech); at 50 energy no MULE
(the scan's 50 is kept), at 100 one MULE.
Rule 3: the game's own list of the orbital's abilities at 50 energy has CALLDOWNMULE (171).
Checks: called, on_a_good_field, no_mule_off, gain (--compare: on collects more), reserve,
ability_listed, no_refusal.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import mean
from scenarios.protoss_rig import spawn
from scenarios.terran_rig import (
    ENERGY,
    available,
    natural,
    plan,
    refusals,
    run_scenario,
    set_mode,
)

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

SKILL = "auto_mule"
MOST = 3  # trials a side: 6 x ~35 s of game time
SETTLE_S = 3.0
WINDOW_S = 30.0
CALL_SLACK_S = 0.2  # the step it sees the energy (game_step 2: 0.09 s a step)
RESERVE_S = 4.0
# debug_set_unit_value with energy 0 gives the orbital 200 (its maximum: run 2026-11-26), so
# "empty" is 1
EMPTY = 1
CALLDOWN = AbilityId.CALLDOWNMULE_CALLDOWNMULE.value


@dataclass
class Trial:
    index: int
    on: bool
    collected: int | None = None  # minerals collected in WINDOW_S
    energy_s: float | None = None  # the orbital first showed 50 energy
    called_after_s: float | None = None  # auto_mule called, after energy_s
    mule_after_s: float | None = None  # a MULE landed, after the energy was set
    mule_field_left: int | None = None  # minerals in the field it went to


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    ability_listed: bool | None = None
    reserve_at_50: int | None = None  # MULEs called with the banshee seen at 50 energy
    reserve_at_100: int | None = None
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class MuleScenario:
    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = plan(trials, compare, MOST)
        self.r = Results()
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.orbital: int | None = None
        self.spot: Point2 | None = None
        self.start_collected = 0
        self.known_mules: set[int] = set()
        self.calls_before = 0

    def _calls(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "calls", 0))

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        self.spot = natural(bot)
        await spawn(bot, UnitTypeId.ORBITALCOMMAND, self.spot)

    def mules(self, bot: CopilotBot) -> list[Any]:
        return list(bot.units(UnitTypeId.MULE))

    def collected(self, bot: CopilotBot) -> int:
        return int(bot.state.score.collected_minerals)

    async def _clear_mules(self, bot: CopilotBot) -> None:
        tags = [m.tag for m in self.mules(bot)]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            found = bot.structures(UnitTypeId.ORBITALCOMMAND)
            if found and t > SETTLE_S:
                self.orbital = found.first.tag
                await bot.client.debug_set_unit_value([self.orbital], ENERGY, EMPTY)
                self.phase, self.since = "next", t
            return
        assert self.orbital is not None
        if self.phase == "next":
            if t - self.since < 1.0:
                return
            index = len(self.r.trials)
            if index == len(self.plan):
                self.phase, self.since = "reserve", t
                return
            on = self.plan[index]
            set_mode(bot, SKILL, on)
            await self._clear_mules(bot)
            self.r.trials.append(Trial(index, on))
            await bot.client.debug_set_unit_value([self.orbital], ENERGY, 50)
            self.start_collected = self.collected(bot)
            self.known_mules = set()
            self.phase, self.since = "trial", t
            return
        if self.phase == "trial":
            trial = self.r.trials[-1]
            orbital = bot.structures.find_by_tag(self.orbital)
            if trial.energy_s is None and orbital is not None and orbital.energy >= 50:
                trial.energy_s = round(t - self.since, 2)
                self.calls_before = self._calls(bot)
            called = self._calls(bot) > self.calls_before
            if trial.energy_s is not None and trial.called_after_s is None and called:
                # the copilot called in the step it saw the energy (after this hook): seen here
                # one step later
                trial.called_after_s = round(t - self.since - trial.energy_s, 2)
            if self.r.ability_listed is None and orbital is not None and orbital.energy >= 50:
                # before the copilot's step (the rig's hook runs first): the MULE not called yet
                abilities = await available(bot, [self.orbital])
                self.r.ability_listed = CALLDOWN in abilities.get(self.orbital, [])
            for m in self.mules(bot):
                if m.tag in self.known_mules:
                    continue
                self.known_mules.add(m.tag)
                if trial.mule_after_s is None:
                    trial.mule_after_s = round(t - self.since, 2)
                    # raw: burnysc2's Unit.orders fails on ability ids newer than it
                    orders = m._proto.orders
                    target = orders[0].target_unit_tag if orders else 0
                    fields = {f.tag: f for f in bot.mineral_field}
                    if target in fields:
                        trial.mule_field_left = fields[target].mineral_contents
            if t - self.since >= WINDOW_S:
                trial.collected = self.collected(bot) - self.start_collected
                await bot.client.debug_set_unit_value([self.orbital], ENERGY, EMPTY)
                self.phase, self.since = "next", t
            return
        if self.phase == "reserve":
            # cloak tech shows: one scan is kept from now on
            set_mode(bot, SKILL, True)
            await self._clear_mules(bot)
            assert self.spot is not None
            await spawn(
                bot,
                UnitTypeId.BANSHEE,
                self.spot.towards(bot.game_info.map_center, 6),
                1,
                own=False,
            )
            self.phase, self.since = "reserve_wait", t
            return
        if self.phase == "reserve_wait":
            if t - self.since > 1.0 and bot.enemy_units(UnitTypeId.BANSHEE):
                await bot.client.debug_set_unit_value([self.orbital], ENERGY, 50)
                self.known_mules = {m.tag for m in self.mules(bot)}
                self.phase, self.since = "reserve50", t
            elif t - self.since > 6.0:
                self.r.notes.append("the banshee never showed")
                await self._end(bot)
            return
        if self.phase == "reserve50":
            if t - self.since >= RESERVE_S:
                self.r.reserve_at_50 = len({m.tag for m in self.mules(bot)} - self.known_mules)
                await bot.client.debug_set_unit_value([self.orbital], ENERGY, 100)
                self.phase, self.since = "reserve100", t
            return
        if self.phase == "reserve100":
            if t - self.since >= RESERVE_S:
                self.r.reserve_at_100 = len({m.tag for m in self.mules(bot)} - self.known_mules)
                await self._end(bot)
            return

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        r.refusals = refusals(bot, SKILL)
        on = [x for x in r.trials if x.on]
        off = [x for x in r.trials if not x.on]
        threshold = bot.copilot.behaviors[SKILL].mule.min_field_minerals  # type: ignore[attr-defined]
        r.checks = {
            "called": bool(on)
            and all(
                x.called_after_s is not None
                and x.called_after_s <= CALL_SLACK_S
                and x.mule_after_s is not None
                for x in on
            ),
            "no_call_off": all(x.called_after_s is None for x in off),
            "on_a_good_field": all(
                x.mule_field_left is None or x.mule_field_left >= threshold for x in on
            ),
            "no_mule_off": all(x.mule_after_s is None for x in off),
            "reserve": r.reserve_at_50 == 0 and r.reserve_at_100 == 1,
            "ability_listed": bool(r.ability_listed),
            "no_refusal": not r.refusals,
        }
        if off:
            r.checks["gain"] = (self.gain() or 0) > 0
        bot.telemetry.emit("terran_mule_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def gain(self) -> float | None:
        on = mean([x.collected for x in self.r.trials if x.on and x.collected is not None])
        off = mean([x.collected for x in self.r.trials if not x.on and x.collected is not None])
        return None if on is None or off is None else round(on - off, 1)

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        on = mean([x.collected for x in self.r.trials if x.on and x.collected is not None])
        off = mean([x.collected for x in self.r.trials if not x.on and x.collected is not None])
        return {
            "scenario": "terran_mule",
            "verdict": verdict,
            "collected_on": on,
            "collected_off": off,
            "gain": self.gain(),  # minerals a MULE adds in WINDOW_S
            "window_s": WINDOW_S,
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    scenario = MuleScenario(trials, compare)
    limit = int(20 + (WINDOW_S + 2) * len(scenario.plan) + 20)
    # the MULE mines: a normal start (the SCVs mine; of the macro behaviors only idle_worker)
    return run_scenario(cfg, "terran_mule", scenario, SKILL, game_limit_s=limit, arena=False)
