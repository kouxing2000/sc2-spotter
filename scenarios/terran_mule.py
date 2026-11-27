"""terran_mule: an orbital at 50 energy calls a MULE down at once, on a good field, and keeps a
scan's energy once the enemy shows cloak (auto_mule, deviation 180). Plays Terran on Simple64,
unattended, without realtime; about a minute of wall time.

Setup (debug): an orbital command at the natural (its minerals in sight, no workers there);
every macro assist off but auto_mule and idle_worker (the SCVs mine), so only the MULE changes
the mining. Each trial: the leftover MULEs are removed, the orbital gets 50 energy, and the
minerals collected (the score) are counted for WINDOW_S.
  on    auto_mule on auto: it must call the MULE within CALL_SLACK_S of the first step the
        orbital shows 50 energy, and the MULE must land on a field with at least
        min_field_minerals (it lands about 3 s after the 50 energy was set: the debug step,
        the call, the drop)
  off   auto_mule off (--compare): the control; no MULE may land
Then `reserve`: an enemy banshee shows up near the orbital (cloak tech); at 50 energy no MULE
(the scan's 50 is kept), at 100 one MULE.
Rule 3: the game's own list of the orbital's abilities at 50 energy has CALLDOWNMULE (171).
Checks: called, on_a_good_field, no_mule_off, gain (--compare: on collects more), reserve,
ability_listed, no_refusal. Value row: the minerals collected in WINDOW_S.

A spec of scenarios/trials.py's rig (the code audit, 2026-11-26), on the usual map (the SCVs
mine): a window trial runs from its setup (the energy set) for WINDOW_S, a second between
trials; the reserve is the last trial, its run the banshee's steps.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import ENERGY, available, mean, refusals, spawn
from scenarios.terran_rig import TerranSpec, natural
from scenarios.trials import Trial, TrialRig, alternating, failed, run_trials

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
WINDOW, RESERVE = "window", "reserve"


@dataclass
class MuleTrial(Trial):
    collected: int | None = None  # minerals collected in WINDOW_S
    energy_s: float | None = None  # the orbital first showed 50 energy
    called_after_s: float | None = None  # auto_mule called, after energy_s
    mule_after_s: float | None = None  # a MULE landed, after the energy was set
    mule_field_left: int | None = None  # minerals in the field it went to


@dataclass
class Results:
    ability_listed: bool | None = None
    reserve_at_50: int | None = None  # MULEs called with the banshee seen at 50 energy
    reserve_at_100: int | None = None
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class MuleSpec(TerranSpec):
    name = "terran_mule"
    behavior = SKILL
    trial_type = MuleTrial
    cleanup_s = 1.0
    keep = ("idle_worker",)  # the SCVs mine
    arena = None  # the usual start: the MULE needs the SCVs' mining to add to
    needs_start = True  # so first in a group (scenarios/together.py)

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = [*alternating(trials, compare, WINDOW, MOST), (True, RESERVE)]
        self.r = Results()
        self.orbital: int | None = None
        self.spot: Point2 | None = None
        self.start_collected = 0
        self.known_mules: set[int] = set()
        self.calls_before = 0
        self.step = ""  # the reserve's: wait, at50, at100, over
        self.step_since = 0.0

    def game_limit_s(self) -> int:
        return int(20 + (WINDOW_S + 2) * len(self.plan) + 20)

    def _calls(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "calls", 0))

    def mules(self, bot: CopilotBot) -> list[Any]:
        return list(bot.units(UnitTypeId.MULE))

    def collected(self, bot: CopilotBot) -> int:
        return int(bot.state.score.collected_minerals)

    async def _clear_mules(self, bot: CopilotBot) -> None:
        tags = [m.tag for m in self.mules(bot)]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def _energy(self, bot: CopilotBot, value: float) -> None:
        assert self.orbital is not None
        await bot.client.debug_set_unit_value([self.orbital], ENERGY, value)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.spot = natural(bot)
        await spawn(bot, UnitTypeId.ORBITALCOMMAND, self.spot)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        found = bot.structures(UnitTypeId.ORBITALCOMMAND)
        if not found or bot.time <= SETTLE_S:
            return False
        self.orbital = found.first.tag
        await self._energy(bot, EMPTY)
        return True

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await self._clear_mules(bot)
        if trial.kind == RESERVE:  # cloak tech shows: one scan is kept from now on
            assert self.spot is not None
            near = self.spot.towards(bot.game_info.map_center, 6)
            await spawn(bot, UnitTypeId.BANSHEE, near, 1, own=False)
            self.step, self.step_since = "wait", bot.time
            return
        await self._energy(bot, 50)
        self.start_collected = self.collected(bot)
        self.known_mules = set()

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if trial.kind == RESERVE:
            await self._reserve(rig, bot, trial)
            return
        assert isinstance(trial, MuleTrial) and self.orbital is not None
        orbital = bot.structures.find_by_tag(self.orbital)
        if trial.energy_s is None and orbital is not None and orbital.energy >= 50:
            trial.energy_s = round(t, 2)
            self.calls_before = self._calls(bot)
        called = self._calls(bot) > self.calls_before
        if trial.energy_s is not None and trial.called_after_s is None and called:
            # the copilot called in the step it saw the energy (after this hook): seen here one
            # step later
            trial.called_after_s = round(t - trial.energy_s, 2)
        if self.r.ability_listed is None and orbital is not None and orbital.energy >= 50:
            # before the copilot's step (the rig's hook runs first): the MULE not called yet
            abilities = await available(bot, [self.orbital])
            self.r.ability_listed = CALLDOWN in abilities.get(self.orbital, [])
        for m in self.mules(bot):
            if m.tag in self.known_mules:
                continue
            self.known_mules.add(m.tag)
            if trial.mule_after_s is None:
                trial.mule_after_s = round(t, 2)
                # raw: burnysc2's Unit.orders fails on ability ids newer than it
                orders = m._proto.orders
                target = orders[0].target_unit_tag if orders else 0
                fields = {f.tag: f for f in bot.mineral_field}
                if target in fields:
                    trial.mule_field_left = fields[target].mineral_contents

    async def _reserve(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        since = bot.time - self.step_since
        if self.step == "wait":
            if since > 1.0 and bot.enemy_units(UnitTypeId.BANSHEE):
                await self._energy(bot, 50)
                self.known_mules = {m.tag for m in self.mules(bot)}
                self.step, self.step_since = "at50", bot.time
            elif since > 6.0:
                self.r.notes.append("the banshee never showed")
                self.step = "over"
        elif self.step == "at50" and since >= RESERVE_S:
            self.r.reserve_at_50 = len({m.tag for m in self.mules(bot)} - self.known_mules)
            await self._energy(bot, 100)
            self.step, self.step_since = "at100", bot.time
        elif self.step == "at100" and since >= RESERVE_S:
            self.r.reserve_at_100 = len({m.tag for m in self.mules(bot)} - self.known_mules)
            self.step = "over"

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if trial.kind == RESERVE:
            return self.step == "over"
        return t >= WINDOW_S

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        if not isinstance(trial, MuleTrial) or trial.kind == RESERVE:
            return {}
        trial.collected = self.collected(bot) - self.start_collected
        return {"collected": float(trial.collected)}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        if trial.kind == WINDOW:
            await self._energy(bot, EMPTY)  # the MULEs go at the next setup

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        r.refusals = refusals(bot, SKILL)
        on, off = self.windows(rig, True), self.windows(rig, False)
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
            r.checks["gain"] = (self.gain(rig) or 0) > 0
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_mule_results", **asdict(r), trials=trials)

    @staticmethod
    def windows(rig: TrialRig, on: bool) -> list[MuleTrial]:
        return [t for t in rig.of(on, WINDOW) if isinstance(t, MuleTrial)]

    def collected_mean(self, rig: TrialRig, on: bool) -> float | None:
        return mean([x.collected for x in self.windows(rig, on) if x.collected is not None])

    def gain(self, rig: TrialRig) -> float | None:
        on, off = self.collected_mean(rig, True), self.collected_mean(rig, False)
        return None if on is None or off is None else round(on - off, 1)

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "collected_on": self.collected_mean(rig, True),
            "collected_off": self.collected_mean(rig, False),
            "gain": self.gain(rig),  # minerals a MULE adds in WINDOW_S
            "window_s": WINDOW_S,
            **asdict(self.r),
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        what = f"minerals collected in {WINDOW_S:.0f} s from 50 energy (an orbital, its SCVs)"
        return [rig.row(what, "collected", "higher", WINDOW)]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> MuleSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return MuleSpec(trials, compare)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
