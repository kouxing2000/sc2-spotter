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
no_refusal. Value rows: the seconds to kill the roaches, the marines alive.

A spec of scenarios/trials.py's rig (the code audit, 2026-11-26), in the arena: a trial's setup
spawns the marines, the settle waits for them (SETTLE_S), the run is the fight.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import available, has_buff, mean, refusals, spawn, spawn_spot
from scenarios.terran_rig import TerranSpec
from scenarios.trials import Trial, TrialRig, alternating, failed, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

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
class StimTrial(Trial):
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
    stimpack_researched: bool = False
    ability_listed: bool | None = None
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class StimSpec(TerranSpec):
    name = "terran_stim"
    behavior = SKILL
    trial_type = StimTrial

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = [*alternating(trials, compare, "fight", MOST), (True, "losing")]
        self.r = Results()
        self.roach_spot: Point2 | None = None
        self.base_stims = 0
        self.buffed: set[int] = set()
        self.mine: list[Unit] = []

    def game_limit_s(self) -> int:
        return int(20 + (TRIAL_S + 4) * len(self.plan) + 10)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        await bot.client.debug_upgrade()
        assert rig.center is not None
        self.roach_spot = spawn_spot(bot, rig.center, ROACH_GAP)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        if bot.time <= 2.0:
            return False
        self.r.stimpack_researched = "STIMPACK" in {u.name for u in bot.state.upgrades}
        return True

    def _stims(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "stims", 0))

    @staticmethod
    def _count(trial: Trial) -> int:
        return LOSING_MARINES if trial.kind == "losing" else MARINES

    def _marines(self, rig: TrialRig, bot: CopilotBot) -> list[Unit]:
        assert rig.center is not None
        center = rig.center
        return [u for u in bot.units(UnitTypeId.MARINE) if u.distance_to(center) < 6]

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.MARINE, rig.center, self._count(trial))

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        marines = self._marines(rig, bot)
        return len(marines) >= self._count(trial) and t - rig.since > SETTLE_S

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, StimTrial) and rig.human is not None
        assert self.roach_spot is not None
        trial.marines = [u.tag for u in self._marines(rig, bot)]
        if self.r.ability_listed is None:
            abilities = await available(bot, trial.marines[:1])
            self.r.ability_listed = bool(STIM_IDS & set(abilities.get(trial.marines[0], [])))
        count = LOSING_ROACHES if trial.kind == "losing" else ROACHES
        await spawn(bot, UnitTypeId.ROACH, self.roach_spot, count, own=False)
        await rig.human.order(trial.marines, ATTACK, self.roach_spot)
        self.base_stims = self._stims(bot)
        self.buffed = set()

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if t < 0:
            return
        assert isinstance(trial, StimTrial)
        mine = [u for u in bot.units if u.tag in trial.marines]
        roaches = bot.enemy_units(UnitTypeId.ROACH)
        for r in roaches:
            if mine:
                r.attack(min(mine, key=lambda m: m.distance_to(r)).position)
        stims = self._stims(bot) - self.base_stims
        if stims > trial.stims:
            trial.stim_steps += 1
            trial.stim_times.append(round(t, 2))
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
        if roaches.amount == 0 and trial.kill_s is None and t > 1.0:
            trial.kill_s = round(t, 2)
        trial.roaches_left = roaches.amount
        self.mine = mine

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, StimTrial)
        return not self.mine or trial.kill_s is not None or t > TRIAL_S

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, StimTrial)
        trial.survivors = len(self.mine)
        out = {"survivors": float(trial.survivors)}
        if trial.kill_s is not None:
            out["kill_s"] = trial.kill_s
        return out

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        tags = [u.tag for u in bot.units(UnitTypeId.MARINE)] + [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        r.refusals = refusals(bot, SKILL)
        need = bot.copilot.behaviors[SKILL].stim.min_group  # type: ignore[attr-defined]
        on = self.fights(rig, True)
        off = self.fights(rig, False)
        losing = self.trials(rig, kind="losing")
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
            gain, faster = self.gain(rig), self.faster(rig)
            # a stim trades life for speed: the roaches die sooner, at most one marine fewer
            # lives on average (10 life each; run 2026-11-26: 2.6 s sooner, 0.67 fewer)
            r.checks["better"] = (
                faster is not None and faster > 0 and gain is not None and gain >= -STIM_COST
            )
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_stim_results", **asdict(r), trials=trials)

    @staticmethod
    def trials(rig: TrialRig, on: bool | None = None, kind: str | None = None) -> list[StimTrial]:
        return [t for t in rig.of(on, kind) if isinstance(t, StimTrial)]

    def fights(self, rig: TrialRig, on: bool) -> list[StimTrial]:
        return self.trials(rig, on, "fight")

    @staticmethod
    def early_stims(trial: StimTrial) -> int:
        """Stims within STIM_LASTS_S of the first (the stim counter only says how many)."""
        if not trial.stim_times:
            return 0
        first = trial.stim_times[0]
        pairs = zip(trial.stim_times, trial.stim_counts, strict=True)
        return sum(n for at, n in pairs if at - first < STIM_LASTS_S)

    def mean_of(self, rig: TrialRig, on: bool, key: str) -> float | None:
        values = [getattr(x, key) for x in self.fights(rig, on) if getattr(x, key) is not None]
        return mean(values)

    def gain(self, rig: TrialRig) -> float | None:
        a, b = self.mean_of(rig, True, "survivors"), self.mean_of(rig, False, "survivors")
        return None if a is None or b is None else round(a - b, 2)

    def faster(self, rig: TrialRig) -> float | None:
        a, b = self.mean_of(rig, True, "kill_s"), self.mean_of(rig, False, "kill_s")
        return None if a is None or b is None else round(b - a, 2)

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "survivors_on": self.mean_of(rig, True, "survivors"),
            "survivors_off": self.mean_of(rig, False, "survivors"),
            "gain": self.gain(rig),  # marines stim saves a fight
            "kill_s_on": self.mean_of(rig, True, "kill_s"),
            "kill_s_off": self.mean_of(rig, False, "kill_s"),
            "faster_s": self.faster(rig),
            "marines": MARINES,
            "roaches": ROACHES,
            **asdict(self.r),
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        fight = f"{MARINES} marines A-moved into {ROACHES} roaches"
        return [
            rig.row(f"seconds to kill the roaches ({fight})", "kill_s", "lower", "fight"),
            rig.row(f"marines alive of {MARINES} ({fight})", "survivors", "higher", "fight"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> StimSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return StimSpec(trials, compare)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
