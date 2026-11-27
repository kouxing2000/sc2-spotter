"""terran_stim: marines attack-moved into roaches stim together as the fight starts, and not in
a fight they cannot win (auto_stim, deviation 182). Plays Terran on Simple64, unattended,
without realtime; about a minute of wall time.

Setup (debug): every upgrade (debug_upgrade: Stimpack, also combat shields and +3, the same in
every trial). Each trial: MARINES marines at the map center; ROACHES roaches (the opponent's,
under debug_control_enemy) ROACH_GAP away attack them, and the synthetic human attack-moves the
marines at the roaches. A trial ends when one side is dead or after TRIAL_S.
  on    auto_stim on auto: the marines must stim, at least min_group of them in one step
        (together), each at most once, and keep the human's attack-move (a stim is instant)
  off   auto_stim off (--compare): the control
Then `losing`: LOSING_MARINES marines against LOSING_ROACHES roaches (auto_join weighs it
losing): no stim at all (kept for the retreat).
Rule 3: the game's own list of a marine's abilities has a stim (EFFECT_STIM_MARINE 380, or the
general EFFECT_STIM 3675), and the STIMPACK buff (27) shows on the stimmed marines.
Checks: stimmed, together, buff, order_kept, held_losing, better (--compare: the roaches die
sooner, and at most STIM_COST marines fewer live: a stim costs 10 life), ability_listed,
no_refusal.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.arena import Clearing
from scenarios.common import find_pathable, mean, spawn_spot
from scenarios.protoss_rig import has_buff, spawn
from scenarios.synthetic_human import SyntheticHuman
from scenarios.terran_rig import available, plan, refusals, run_scenario, set_mode

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

SKILL = "auto_stim"
MOST = 3  # trials a side
MARINES = 10
ROACHES = 4  # the marines win (auto_join: even); with 6 they lost either way (run 2026-11-26)
ROACH_GAP = 12.0
LOSING_MARINES = 3
LOSING_ROACHES = 8
TRIAL_S = 20.0
STIM_COST = 1.0  # marines fewer alive a fight that the stim's life may cost
STIM_LASTS_S = 10.0  # a stim lasts about 11 s (unverified): a second one after this is right
SETTLE_S = 1.5
STIM_IDS = {AbilityId.EFFECT_STIM_MARINE.value, AbilityId.EFFECT_STIM.value}
STIM_BUFF = BuffId.STIMPACK.value
ATTACK = AbilityId.ATTACK_ATTACK


@dataclass
class Trial:
    index: int
    on: bool
    kind: str = "fight"  # fight | losing
    marines: list[int] = field(default_factory=list)
    stims: int = 0  # units auto_stim stimmed
    first_stim_count: int = 0  # how many in the first step it stimmed in
    stim_steps: int = 0
    stim_times: list[float] = field(default_factory=list)  # since the fight began
    stim_counts: list[int] = field(default_factory=list)  # units stimmed at each of them
    buffed: int = 0  # marines seen with the STIMPACK buff
    orders_after_stim: list[int] = field(default_factory=list)
    survivors: int | None = None
    roaches_left: int | None = None
    kill_s: float | None = None  # all roaches dead after this long


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    stimpack_researched: bool = False
    ability_listed: bool | None = None
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class StimScenario:
    def __init__(self, trials: int, compare: bool) -> None:
        self.plan: list[tuple[bool, str]] = [(on, "fight") for on in plan(trials, compare, MOST)]
        self.plan.append((True, "losing"))
        self.r = Results()
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.center: Point2 | None = None
        self.roach_spot: Point2 | None = None
        self.base_stims = 0
        self.buffed: set[int] = set()
        self.arena = Clearing()

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        await bot.client.debug_upgrade()
        await self.arena.start(bot)  # no bases, no workers (scenarios/arena.py)
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.roach_spot = spawn_spot(bot, self.center, ROACH_GAP)

    def _stims(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "stims", 0))

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        assert self.center is not None and self.roach_spot is not None and self.human is not None
        if self.phase == "start":
            if await self.arena.step(bot, self.center) and t > 2.0:
                self.r.stimpack_researched = "STIMPACK" in {u.name for u in bot.state.upgrades}
                self.phase, self.since = "next", t
            return
        if self.phase == "next":
            index = len(self.r.trials)
            if index == len(self.plan):
                await self._end(bot)
                return
            on, kind = self.plan[index]
            set_mode(bot, SKILL, on)
            self.r.trials.append(Trial(index, on, kind))
            n = LOSING_MARINES if kind == "losing" else MARINES
            await spawn(bot, UnitTypeId.MARINE, self.center, n)
            self.phase, self.since = "settle", t
            return
        trial = self.r.trials[-1]
        if self.phase == "settle":
            n = LOSING_MARINES if trial.kind == "losing" else MARINES
            marines = [u for u in bot.units(UnitTypeId.MARINE) if u.distance_to(self.center) < 6]
            if len(marines) >= n and t - self.since > SETTLE_S:
                trial.marines = [u.tag for u in marines]
                if self.r.ability_listed is None:
                    abilities = await available(bot, trial.marines[:1])
                    self.r.ability_listed = bool(
                        STIM_IDS & set(abilities.get(trial.marines[0], []))
                    )
                count = LOSING_ROACHES if trial.kind == "losing" else ROACHES
                await spawn(bot, UnitTypeId.ROACH, self.roach_spot, count, own=False)
                await self.human.order(trial.marines, ATTACK, self.roach_spot)
                self.base_stims = self._stims(bot)
                self.buffed = set()
                self.phase, self.since = "fight", t
            return
        if self.phase == "fight":
            mine = [u for u in bot.units if u.tag in trial.marines]
            roaches = bot.enemy_units(UnitTypeId.ROACH)
            for r in roaches:
                if mine:
                    r.attack(min(mine, key=lambda m: m.distance_to(r)).position)
            stims = self._stims(bot) - self.base_stims
            if stims > trial.stims:
                trial.stim_steps += 1
                trial.stim_times.append(round(t - self.since, 2))
                trial.stim_counts.append(stims - trial.stims)
                if trial.stims == 0:
                    trial.first_stim_count = stims
                trial.stims = stims
            for u in mine:
                if has_buff(u, STIM_BUFF) and u.tag not in self.buffed:
                    self.buffed.add(u.tag)
                    if not trial.orders_after_stim:
                        trial.orders_after_stim = [o.ability_id for o in u._proto.orders]
            trial.buffed = len(self.buffed)
            if roaches.amount == 0 and trial.kill_s is None and t - self.since > 1.0:
                trial.kill_s = round(t - self.since, 2)
            if not mine or (trial.kill_s is not None) or t - self.since > TRIAL_S:
                trial.survivors = len(mine)
                trial.roaches_left = roaches.amount
                await self._cleanup(bot)
                self.phase, self.since = "next", t
            return

    async def _cleanup(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units(UnitTypeId.MARINE)] + [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        r.refusals = refusals(bot, SKILL)
        need = bot.copilot.behaviors[SKILL].stim.min_group  # type: ignore[attr-defined]
        fights = [x for x in r.trials if x.kind == "fight"]
        on = [x for x in fights if x.on]
        off = [x for x in fights if not x.on]
        losing = [x for x in r.trials if x.kind == "losing"]
        r.checks = {
            "stimpack_researched": r.stimpack_researched,
            "stimmed": bool(on) and all(x.stims > 0 for x in on),
            "together": all(x.first_stim_count >= need for x in on),
            # each marine once per stim: no more stims than marines before the first wore off
            "once_per_stim": all(self.early_stims(x) <= len(x.marines) for x in on),
            "buff": all(x.buffed > 0 for x in on),
            "order_kept": all(ATTACK.value in x.orders_after_stim for x in on),
            "held_losing": all(x.stims == 0 for x in losing),
            "ability_listed": bool(r.ability_listed),
            "no_refusal": not r.refusals,
        }
        if off:
            r.checks["no_stim_off"] = all(x.stims == 0 for x in off)
            gain, faster = self.gain(), self.faster()
            # a stim trades life for speed: the roaches die sooner, at most one marine fewer
            # lives on average (10 life each; run 2026-11-26: 2.6 s sooner, 0.67 fewer)
            r.checks["better"] = (
                faster is not None and faster > 0 and gain is not None and gain >= -STIM_COST
            )
        bot.telemetry.emit("terran_stim_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    @staticmethod
    def early_stims(trial: Trial) -> int:
        """Stims within STIM_LASTS_S of the first (the stim counter only says how many)."""
        if not trial.stim_times:
            return 0
        first = trial.stim_times[0]
        pairs = zip(trial.stim_times, trial.stim_counts, strict=True)
        return sum(n for at, n in pairs if at - first < STIM_LASTS_S)

    def mean_of(self, on: bool, key: str) -> float | None:
        values = [
            getattr(x, key)
            for x in self.r.trials
            if x.kind == "fight" and x.on == on and getattr(x, key) is not None
        ]
        return mean(values)

    def gain(self) -> float | None:
        a, b = self.mean_of(True, "survivors"), self.mean_of(False, "survivors")
        return None if a is None or b is None else round(a - b, 2)

    def faster(self) -> float | None:
        a, b = self.mean_of(True, "kill_s"), self.mean_of(False, "kill_s")
        return None if a is None or b is None else round(b - a, 2)

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "terran_stim",
            "verdict": verdict,
            "survivors_on": self.mean_of(True, "survivors"),
            "survivors_off": self.mean_of(False, "survivors"),
            "gain": self.gain(),  # marines stim saves a fight
            "kill_s_on": self.mean_of(True, "kill_s"),
            "kill_s_off": self.mean_of(False, "kill_s"),
            "faster_s": self.faster(),
            "marines": MARINES,
            "roaches": ROACHES,
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    scenario = StimScenario(trials, compare)
    limit = int(20 + (TRIAL_S + 4) * len(scenario.plan) + 10)
    return run_scenario(cfg, "terran_stim", scenario, SKILL, game_limit_s=limit)
