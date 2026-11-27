"""storm: an enemy caster drops a damage effect on idle marines (section 10, effect_dodge).

Each trial:
  1. spawn MARINES marines at the arena near the map center; the synthetic human puts them on
     hold position, so only the copilot can take them out of the effect (idle marines chase the
     caster out of it on their own: with effect_dodge and unseen_fire off, 7.3 of 8 lived)
  2. after SETTLE_S, spawn one enemy caster CASTER_GAP away (High Templar for --effect storm,
     Ravager for --effect bile), give it full energy, and order the spell at the marines' centroid
     (the opponent's unit, under debug_control_enemy)
  3. record the loop the effect is first observed, and the loop of the first effect_dodge command
     the copilot sends after it; wait until the effect is gone, count survivors, clean up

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
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, mean, player, spawn_spot
from scenarios.synthetic_human import SyntheticHuman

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
ENERGY = 1  # debug_set_unit_value: 1 energy, 2 life, 3 shields

EFFECTS: dict[str, tuple[UnitTypeId, AbilityId, str]] = {
    "storm": (UnitTypeId.HIGHTEMPLAR, AbilityId.PSISTORM_PSISTORM, "PSISTORMPERSISTENT"),
    "bile": (UnitTypeId.RAVAGER, AbilityId.EFFECT_CORROSIVEBILE, "RAVAGERCORROSIVEBILECP"),
}


@dataclass
class Trial:
    index: int
    effect: str
    marines: list[int] = field(default_factory=list)
    caster: int | None = None
    cast_loop: int | None = None
    effect_loop: int | None = None  # first observation of the effect
    dodge_loop: int | None = None  # first effect_dodge command after it
    frames: float | None = None  # (dodge_loop - effect_loop) / game_step
    leases: int = 0
    survivors: int | None = None
    no_effect: bool = False
    dodge_on: bool = True  # effect_dodge switched on for this trial (--compare: off trials)
    held: bool = False  # the synthetic human put the marines on hold position
    action_errors: list[str] = field(default_factory=list)


class StormScenario:
    def __init__(self, effect: str, trials: int, compare: bool = False) -> None:
        self.effect = effect
        self.caster_type, self.ability, self.effect_name = EFFECTS[effect]
        self.plan = [True, False] * trials if compare else [True] * trials
        self.planned = len(self.plan)
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.center = Point2((0, 0))
        self.caster_spot = Point2((0, 0))
        self.known_marines: set[int] = set()
        self.finished = False
        self._baseline = 0
        self._effect_gone_since: float | None = None
        self.human: SyntheticHuman | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        if self.effect == "storm":
            await bot.client.debug_tech_tree()
            await bot.client.debug_upgrade()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.caster_spot = spawn_spot(bot, self.center, CASTER_GAP)
        bot.telemetry.emit(
            "scenario_start",
            scenario="storm",
            effect=self.effect,
            trials=self.planned,
            center=tuple(self.center),
            caster_spot=tuple(self.caster_spot),
        )

    def _effect_present(self, bot: CopilotBot) -> bool:
        return any(
            e.is_enemy and not isinstance(e.id, str) and e.id.name == self.effect_name
            for e in bot.state.effects
        )

    def _first_dodge_loop(self, bot: CopilotBot, trial: Trial) -> int | None:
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

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, loop = bot.time, bot.state.game_loop
        if self.phase == "setup":
            on = self.plan[len(self.trials)]
            trial = Trial(index=len(self.trials), effect=self.effect, dodge_on=on)
            self.trials.append(trial)
            bot.copilot.queue_switch(BEHAVIOR, on)
            self.known_marines = {u.tag for u in bot.units(UnitTypeId.MARINE)}
            await bot.client.debug_create_unit(
                [(UnitTypeId.MARINE, MARINES, self.center, player(bot.player_id))]
            )
            state = "" if all(self.plan) else (" ON" if on else " off")
            print(
                f"[storm] trial {trial.index + 1}/{self.planned}: {self.effect}{state}", flush=True
            )
            self.phase, self.since = "settle", t
            return

        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.marines:
                trial.marines = sorted(
                    u.tag for u in bot.units(UnitTypeId.MARINE) if u.tag not in self.known_marines
                )
            if trial.marines and not trial.held and self.human is not None:
                await self.human.order(trial.marines, AbilityId.HOLDPOSITION)
                trial.held = True
            if t - self.since >= SETTLE_S and trial.marines:
                await bot.client.debug_create_unit(
                    [(self.caster_type, 1, self.caster_spot, player(3 - bot.player_id))]
                )
                self._baseline = bot.copilot.stats.acquires[BEHAVIOR]
                self.phase, self.since = "cast", t
            return

        if self.phase == "cast":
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
            for err in bot.state.action_errors:
                trial.action_errors.append(str(err))
            if self._effect_present(bot):
                trial.effect_loop = loop
                self.phase, self.since = "effect", t
                self._effect_gone_since = None
            elif t - self.since > CAST_WAIT_S:
                trial.no_effect = True
                await self._finish(bot, trial)
            return

        if self.phase == "effect":
            if trial.dodge_loop is None:
                trial.dodge_loop = self._first_dodge_loop(bot, trial)
            if self._effect_present(bot):
                self._effect_gone_since = None
            elif self._effect_gone_since is None:
                self._effect_gone_since = t
            elif t - self._effect_gone_since >= EFFECT_END_WAIT_S:
                await self._finish(bot, trial)
            return

        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < self.planned:
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(BEHAVIOR, True)
                await bot.client.leave()

    def _caster(self, bot: CopilotBot) -> Unit | None:
        casters = bot.enemy_units(self.caster_type)
        return casters.closest_to(self.caster_spot) if casters else None

    async def _finish(self, bot: CopilotBot, trial: Trial) -> None:
        alive = {u.tag for u in bot.units(UnitTypeId.MARINE)}
        trial.survivors = sum(1 for tag in trial.marines if tag in alive)
        trial.leases = bot.copilot.stats.acquires[BEHAVIOR] - self._baseline
        if trial.effect_loop is not None and trial.dodge_loop is not None:
            trial.frames = round((trial.dodge_loop - trial.effect_loop) / bot.client.game_step, 2)
        bot.telemetry.emit("trial", **asdict(trial))
        print(
            f"[storm]   effect seen {trial.effect_loop}, first dodge {trial.dodge_loop}, "
            f"frames {trial.frames}, leases {trial.leases}, survivors {trial.survivors}/{MARINES}"
            + (", NO EFFECT (cast failed)" if trial.no_effect else ""),
            flush=True,
        )
        leftovers = {tag for tag in trial.marines if tag in alive}
        leftovers |= {u.tag for u in bot.enemy_units(self.caster_type)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.survivors is not None]
        with_effect = [t for t in done if not t.no_effect]
        on = [t for t in with_effect if t.dodge_on]
        off = [t for t in with_effect if not t.dodge_on]
        frames = [t.frames for t in on if t.frames is not None]
        late = [t.index + 1 for t in on if t.frames is None or t.frames > MAX_FRAMES]
        missing = [t.index + 1 for t in done if t.no_effect]
        survivors = mean([t.survivors for t in on if t.survivors is not None])
        survivors_off = mean([t.survivors for t in off if t.survivors is not None])
        compare = not all(self.plan)
        gain = None
        if survivors is not None and survivors_off is not None:
            gain = round(survivors - survivors_off, 2)
        if len(done) < self.planned:
            verdict = "FAIL (not every trial finished)"
        elif missing:
            verdict = f"FAIL (no {self.effect} in trials {missing}: cast failed; try --effect bile)"
        elif late:
            verdict = f"FAIL (no dodge within {MAX_FRAMES} frames in trials {late})"
        elif survivors is None or survivors < MIN_SURVIVORS:
            verdict = f"FAIL (mean survivors {survivors} < {MIN_SURVIVORS} of {MARINES})"
        elif compare and (gain is None or gain <= 0):
            verdict = f"FAIL (effect_dodge saved no marines: {survivors} on, {survivors_off} off)"
        else:
            verdict = "PASS"
        return {
            "scenario": "storm",
            "effect": self.effect,
            "trials_planned": self.planned,
            "trials_done": len(done),
            "trials_without_effect": sum(1 for t in done if t.no_effect),
            "frames": frames,
            "max_frames": MAX_FRAMES,
            "mean_survivors": survivors,
            "min_survivors": MIN_SURVIVORS,
            "compare": compare,
            "mean_survivors_off": survivors_off,  # --compare: effect_dodge off
            "gain": gain,  # survivors saved a trial (on - off)
            "marines": MARINES,
            "verdict": verdict,
            "trials": [asdict(t) for t in self.trials],
        }


def run(
    cfg: Config, *, trials: int, effect: str | None = None, compare: bool = False, **_: object
) -> int:
    effect = effect or "storm"
    cfg = with_overrides(cfg, {"game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}})
    scenario = StormScenario(effect, trials, compare)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-{effect}",
        scenario=arena(scenario),
        game_time_limit=30 + 15 * scenario.planned,
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[storm] result ({effect})")
    keys = ["frames", "trials_without_effect", "mean_survivors"]
    if compare:
        keys += ["mean_survivors_off", "gain"]
    for key in [*keys, "verdict"]:
        print(f"  {key}: {results[key]}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"].startswith("FAIL") else 0
