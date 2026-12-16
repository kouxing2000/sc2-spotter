"""storm: an enemy caster drops a damage effect on idle marines (section 10, effect_dodge).

Each trial:
  1. spawn MARINES marines at the arena near the map center; the synthetic human puts them on
     hold position, so only the copilot can take them out of the effect (idle marines chase the
     caster out of it on their own: with effect_dodge and unseen_fire off, 7.3 of 8 lived)
  2. after SETTLE_S, spawn one enemy caster CASTER_GAP away (High Templar for --effect storm,
     Ravager for --effect bile), give it full energy, and order the spell at the marines' centroid
     (the opponent's unit, under debug_control_enemy)
  3. record the loop the effect is first observed, and the loop of the first effect_dodge command
     the copilot sends after it; wait until the effect is gone, count survivors, clean up.
     Also measured, not judged (deviation 298, every marine in the storm dodging at once): the
     marines hit (lost at least HIT life since the cast) and their life lost together

Pass (section 10: "触发后 4 帧内发出躲闪指令"): the effect appeared in every trial, the first dodge
command went out within MAX_FRAMES steps of its first observation, and on average at least
MIN_SURVIVORS of the MARINES marines lived (test audit, 2026-11-25: a trial without the effect
used to be excused, and nothing checked that the dodge saved anyone).

--compare (the value report, 2026-11-25): the trials alternate effect_dodge on, off, on, off...
The off trials are the control: the same held marines, no dodge. The on trials are judged as
above, and their mean survivors must beat the off trials' (`gain`, survivors saved a trial).

Psionic storm needs the enemy to have researched it. The scenario turns on debug_tech_tree and
debug_upgrade first; if no storm appears, the trial reports `no_effect` and the summary says so.
Ravager bile needs no research.

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.

A spec of scenarios/trials.py's rig (the code audit's second batch, 2026-11-27), each step as
its own loop ran it (gap_style "next", auto_group on, no fixed seed). Value row: the marines
alive, on and off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import ENERGY, acquires, mean, player, spawn_spot, vitality
from scenarios.trials import Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BEHAVIOR = "effect_dodge"
MARINES = 8
CASTER_GAP = 6.0  # storm and bile both reach 9
SETTLE_S = 1.5
CAST_WAIT_S = 4.0  # no effect by then: the cast failed
EFFECT_END_WAIT_S = 1.0
CLEANUP_S = 1.0
MAX_FRAMES = 4
MIN_SURVIVORS = 6.0  # mean of 8, held marines; measured 2026-11-25, see docs/progress.md 173
HIT = 1.0  # life lost that counts as a hit (as air_dodge)

EFFECTS: dict[str, tuple[UnitTypeId, AbilityId, str]] = {
    "storm": (UnitTypeId.HIGHTEMPLAR, AbilityId.PSISTORM_PSISTORM, "PSISTORMPERSISTENT"),
    "bile": (UnitTypeId.RAVAGER, AbilityId.EFFECT_CORROSIVEBILE, "RAVAGERCORROSIVEBILECP"),
}


@dataclass
class StormTrial(Trial):
    effect: str = "storm"
    marines: list[int] = field(default_factory=list)
    caster: int | None = None
    cast_loop: int | None = None
    effect_loop: int | None = None  # first observation of the effect
    dodge_loop: int | None = None  # first effect_dodge command after it
    frames: float | None = None  # (dodge_loop - effect_loop) / game_step
    leases: int = 0  # effect_dodge's leases from the caster's spawn
    life: dict[int, float] = field(default_factory=dict)  # the marines' life at the cast
    hits: int | None = None  # marines that lost life (deviation 298: the side effect measured)
    damage: float | None = None  # life they lost together (a dead one: all it had)
    survivors: int | None = None
    dead: list[int] = field(default_factory=list)  # the marines that died (their tags)
    no_effect: bool = False
    held: bool = False  # the synthetic human put the marines on hold position
    action_errors: list[str] = field(default_factory=list)

    @property
    def dodge_on(self) -> bool:  # effect_dodge switched on for this trial (--compare: off ones)
        return self.on


class StormSpec(Spec):
    """The storm trials (the module docstring) as a spec of scenarios/trials.py: the setup
    spawns the marines, the settle holds them (SETTLE_S), the run is the cast and the effect."""

    name = "storm"
    behavior = BEHAVIOR
    race = None  # the configured one
    trial_type = StormTrial
    settle_s = 0.0  # ready(): SETTLE_S and the marines there
    cleanup_s = CLEANUP_S
    switch_at = "setup"
    gap_style = "next"
    group_off = False
    seed = None

    def __init__(self, effect: str, trials: int, compare: bool = False) -> None:
        self.effect = effect
        self.caster_type, self.ability, self.effect_name = EFFECTS[effect]
        self.plan = alternating(trials, compare)
        self.compare = compare
        self.caster_spot = Point2((0, 0))
        self.known_marines: set[int] = set()
        self._baseline = 0
        self._effect_gone_since: float | None = None
        self.step = ""  # the run's: cast, effect, over

    def game_limit_s(self) -> int:
        return 30 + 15 * len(self.plan)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        if self.effect == "storm":
            await bot.client.debug_tech_tree()
            await bot.client.debug_upgrade()
        assert rig.center is not None
        self.caster_spot = spawn_spot(bot, rig.center, CASTER_GAP)

    def _effect_present(self, bot: CopilotBot) -> bool:
        return any(
            e.is_enemy and not isinstance(e.id, str) and e.id.name == self.effect_name
            for e in bot.state.effects
        )

    def _first_dodge_loop(self, bot: CopilotBot, trial: StormTrial) -> int | None:
        loops = [
            lease.last_issued.loop
            for lease in bot.copilot.manager.leases.values()
            if lease.behavior == BEHAVIOR
            and lease.tag in trial.marines
            and lease.last_issued is not None
            and trial.effect_loop is not None
            and lease.last_issued.loop >= trial.effect_loop
        ]
        return min(loops) if loops else None

    def _caster(self, bot: CopilotBot) -> Unit | None:
        casters = bot.enemy_units(self.caster_type)
        return casters.closest_to(self.caster_spot) if casters else None

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, StormTrial) and rig.center is not None
        trial.effect = self.effect
        self.known_marines = {u.tag for u in bot.units(UnitTypeId.MARINE)}
        await bot.client.debug_create_unit(
            [(UnitTypeId.MARINE, MARINES, rig.center, player(bot.player_id))]
        )

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, StormTrial)
        return t - rig.since >= SETTLE_S and bool(trial.marines)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await bot.client.debug_create_unit(
            [(self.caster_type, 1, self.caster_spot, player(3 - bot.player_id))]
        )
        self._baseline = acquires(bot, BEHAVIOR)
        self.step = "cast"

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, StormTrial)
        if t < 0:  # the settle
            if not trial.marines:
                trial.marines = sorted(
                    u.tag for u in bot.units(UnitTypeId.MARINE) if u.tag not in self.known_marines
                )
            if trial.marines and not trial.held and rig.human is not None:
                await rig.human.order(trial.marines, AbilityId.HOLDPOSITION)
                trial.held = True
            return
        loop, now = bot.state.game_loop, bot.time
        if self.step == "cast":
            caster = self._caster(bot)
            if caster is not None and trial.caster is None:
                trial.caster = caster.tag
                await bot.client.debug_set_unit_value([caster.tag], ENERGY, 200)
                return
            if caster is not None and trial.cast_loop is None:
                marines = [u for u in bot.units(UnitTypeId.MARINE) if u.tag in set(trial.marines)]
                if marines:
                    caster(self.ability, target=Point2.center([m.position for m in marines]))
                    trial.cast_loop = loop
                    trial.life = {m.tag: vitality(m) for m in marines}
            for err in bot.state.action_errors:
                trial.action_errors.append(str(err))
            if self._effect_present(bot):
                trial.effect_loop = loop
                self.step = "effect"
                self._effect_gone_since = None
            elif t > CAST_WAIT_S:
                trial.no_effect = True
                self.step = "over"
            return
        if self.step == "effect":
            if trial.dodge_loop is None:
                trial.dodge_loop = self._first_dodge_loop(bot, trial)
            if self._effect_present(bot):
                self._effect_gone_since = None
            elif self._effect_gone_since is None:
                self._effect_gone_since = now
            elif now - self._effect_gone_since >= EFFECT_END_WAIT_S:
                self.step = "over"

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.step == "over"

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, StormTrial)
        alive = {u.tag: u for u in bot.units(UnitTypeId.MARINE)}
        trial.dead = [tag for tag in trial.marines if tag not in alive]
        trial.survivors = len(trial.marines) - len(trial.dead)
        trial.leases = acquires(bot, BEHAVIOR) - self._baseline
        if trial.effect_loop is not None and trial.dodge_loop is not None:
            trial.frames = round((trial.dodge_loop - trial.effect_loop) / bot.client.game_step, 2)
        lost = [
            max(0.0, before - (vitality(alive[tag]) if tag in alive else 0.0))
            for tag, before in trial.life.items()
        ]
        trial.hits = sum(1 for x in lost if x >= HIT)
        trial.damage = round(sum(lost), 1)
        print(
            f"[storm]   effect seen {trial.effect_loop}, first dodge {trial.dodge_loop}, "
            f"frames {trial.frames}, leases {trial.leases}, survivors {trial.survivors}/{MARINES}, "
            f"hit {trial.hits}, damage {trial.damage}"
            + (", NO EFFECT (cast failed)" if trial.no_effect else ""),
            flush=True,
        )
        # the on / off means count the trials with the effect only
        if trial.no_effect:
            return {}
        return {
            "survivors": float(trial.survivors),
            "hits": float(trial.hits),
            "damage": trial.damage,
        }

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, StormTrial)
        alive = {u.tag for u in bot.units(UnitTypeId.MARINE)}
        leftovers = {tag for tag in trial.marines if tag in alive}
        leftovers |= {u.tag for u in bot.enemy_units(self.caster_type)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)

    # ------------------------------------------------------------ the verdict

    def numbers(self, trials: list[Trial]) -> dict[str, Any]:
        """The verdict's numbers from the trials (also without a game: tests)."""
        done = [t for t in trials if isinstance(t, StormTrial) and t.survivors is not None]
        with_effect = [t for t in done if not t.no_effect]
        on = [t for t in with_effect if t.on]
        off = [t for t in with_effect if not t.on]
        survivors = mean([t.survivors for t in on if t.survivors is not None])
        survivors_off = mean([t.survivors for t in off if t.survivors is not None])
        gain = None
        if survivors is not None and survivors_off is not None:
            gain = round(survivors - survivors_off, 2)
        return {
            "done": done,
            "frames": [t.frames for t in on if t.frames is not None],
            "late": [t.index + 1 for t in on if t.frames is None or t.frames > MAX_FRAMES],
            "missing": [t.index + 1 for t in done if t.no_effect],
            "survivors": survivors,
            "survivors_off": survivors_off,
            "gain": gain,
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        n = self.numbers(rig.trials)
        survivors, gain = n["survivors"], n["gain"]
        if len(n["done"]) < len(self.plan):
            return ["not every trial finished"]
        if n["missing"]:
            return [f"no {self.effect} in trials {n['missing']}: cast failed; try --effect bile"]
        if n["late"]:
            return [f"no dodge within {MAX_FRAMES} frames in trials {n['late']}"]
        if survivors is None or survivors < MIN_SURVIVORS:
            return [f"mean survivors {survivors} < {MIN_SURVIVORS} of {MARINES}"]
        if self.compare and (gain is None or gain <= 0):
            off = n["survivors_off"]
            return [f"effect_dodge saved no marines: {survivors} on, {off} off"]
        return []

    def report(self, rig: TrialRig) -> dict[str, Any]:
        n = self.numbers(rig.trials)
        return {
            "effect": self.effect,
            "trials_planned": len(self.plan),
            "trials_done": len(n["done"]),
            "trials_without_effect": len(n["missing"]),
            "frames": n["frames"],
            "max_frames": MAX_FRAMES,
            "mean_survivors": n["survivors"],
            "min_survivors": MIN_SURVIVORS,
            "mean_survivors_off": n["survivors_off"],  # --compare: effect_dodge off
            "gain": n["gain"],  # survivors saved a trial (on - off)
            "marines": MARINES,
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        what = f"marines alive (of {MARINES})"
        return [rig.row(what, "survivors", "higher", scenario=self.effect)]


def spec(
    cfg: Config, *, trials: int = 1, effect: str | None = None, compare: bool = False, **_: object
) -> StormSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return StormSpec(effect or "storm", trials, compare)


def run(
    cfg: Config, *, trials: int, effect: str | None = None, compare: bool = False, **_: object
) -> int:
    played = spec(cfg, trials=trials, effect=effect, compare=compare)
    return run_trials(cfg, played, run_prefix=f"scenario-{played.effect}")
