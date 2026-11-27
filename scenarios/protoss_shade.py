"""protoss_shade: a safe shade (auto_shade, the first batch of Protoss casts, 2026-11-26). The rig:
scenarios/protoss_casts.py.

Each trial: ADEPTS adepts at the map center; the synthetic human shades them (Psionic Transfer,
ADEPTPHASESHIFT_ADEPTPHASESHIFT) to SHADE_TO east, as a player would.
  danger  ROACHES roaches (the opponent's, standing still) wait ROACH_AT east: the adepts lose
          that fight clearly, so auto_shade cancels (CANCEL_ADEPTPHASESHIFT on the adept) and
          the adepts stay; with it off they go and fight
  safe    the first trial, nobody there: the shade goes on and the adepts move (no false cancel)
After DURATION_S (the shade's life and a fight): the adepts lost, how far from the center the
ones alive are (moved: the shift went on), the shade's life measured (seconds from its first
step to its last). --compare: auto_shade on and off alternating on the danger trials. Checks:
the adept can cast CANCEL_ADEPTPHASESHIFT while its shade lives (rule 3, asked in the game); the
safe trial moved; with it on the adepts stay and lose clearly fewer than with it off.
"""

from __future__ import annotations

from math import dist
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import spawn
from scenarios.protoss_casts import CastSpec, offset
from scenarios.trials import Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

ADEPTS = 3
ROACHES = 8
SHADE_TO = 15.0
ROACH_AT = 16.0  # out of the adepts' sight with their spread (13 was not: they walked over)
DURATION_S = 12.0
MOVED = 8.0  # an adept this far from the center went with its shade
HOLD_AGAIN_S = 1.0  # the roaches' hold position, sent again this often
SHIFT = AbilityId.ADEPTPHASESHIFT_ADEPTPHASESHIFT


class ShadeSpec(CastSpec):
    name = "protoss_shade"
    behavior = "auto_shade"
    duration_s = DURATION_S

    def __init__(self, plan: list[tuple[bool, str]]) -> None:
        super().__init__(plan)
        self.shaded: set[int] = set()
        self.held_at = -10.0
        self.shades: dict[int, list[float]] = {}  # shade tag -> [first seen, last seen]

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.ADEPT, rig.center, ADEPTS)
        if trial.kind == "danger":
            await spawn(bot, UnitTypeId.ROACH, self.spot(bot, rig, ROACH_AT), ROACHES, own=False)
            # vision there: the roaches stay seen and held (the opponent's AI moved them away
            # out of sight in the second run); the shade would see them too once there
            await spawn(bot, UnitTypeId.OBSERVER, self.spot(bot, rig, ROACH_AT), 1)

    @staticmethod
    def spot(bot: CopilotBot, rig: TrialRig, east: float) -> Point2:
        from scenarios.common import find_pathable

        assert rig.center is not None
        return find_pathable(bot, offset(rig.center, east))

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert rig.center is not None and rig.human is not None
        if not trial.own:
            adepts = self.own_new(rig, bot, UnitTypeId.ADEPT)
            roaches = self.enemy_new(rig, bot, UnitTypeId.ROACH)
            want = ROACHES if trial.kind == "danger" else 0
            if len(adepts) == ADEPTS and len(roaches) == want:
                trial.own = [u.tag for u in adepts]
                trial.enemies = [u.tag for u in roaches]
            return
        if bot.time - self.held_at >= HOLD_AGAIN_S:
            self.held_at = bot.time
            for r in bot.enemy_units(UnitTypeId.ROACH):
                if r.tag in set(trial.enemies):
                    r.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0:
            return
        if trial.index not in self.shaded:
            self.shaded.add(trial.index)
            await rig.human.order(trial.own, SHIFT, self.spot(bot, rig, SHADE_TO))
            return
        for s in bot.units(UnitTypeId.ADEPTPHASESHIFT):
            seen = self.shades.setdefault(s.tag, [bot.time, bot.time])
            seen[1] = bot.time
            if "ADEPTPHASESHIFT" not in self.abilities:
                await self.ask_abilities(bot, [s])
        if self.shades and "ADEPT" not in self.abilities:
            adepts = [u for u in bot.units(UnitTypeId.ADEPT) if u.tag in set(trial.own)]
            await self.ask_abilities(bot, adepts[:1])

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert rig.center is not None
        alive = [u for u in bot.units(UnitTypeId.ADEPT) if u.tag in set(trial.own)]
        moved = [dist((u.position.x, u.position.y), rig.center) for u in alive]
        lives = [last - first for first, last in self.shades.values() if last > trial.start]
        self.shades = {}
        roaches = [u for u in bot.enemy_units(UnitTypeId.ROACH) if u.tag in set(trial.enemies)]
        far = [dist((u.position.x, u.position.y), rig.center) for u in roaches]
        return {
            "roaches_at": round(sum(far) / len(far), 1) if far else 0.0,
            "adepts_lost": float(ADEPTS - len(alive)),
            "moved": round(sum(moved) / len(moved), 1) if moved else 0.0,
            "shade_life_s": round(max(lives), 2) if lives else 0.0,
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        if "CANCEL_ADEPTPHASESHIFT" not in self.abilities.get("ADEPT", []):
            problems.append("an adept with its shade out could not cast CANCEL_ADEPTPHASESHIFT")
        for t in rig.trials:
            if t.kind == "safe" and t.measures and t.measures["moved"] < MOVED:
                problems.append(f"safe trial {t.index + 1}: the adepts did not move (cancelled?)")
            if t.kind == "danger" and t.on and t.measures and t.measures["moved"] >= MOVED:
                problems.append(f"trial {t.index + 1}: the adepts went into the roaches")
        on = rig.side("adepts_lost", True, "danger")
        off = rig.side("adepts_lost", False, "danger")
        if off is not None and (on is None or on >= off):
            problems.append(f"adepts lost {on} with it on vs {off} off: none saved")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("adepts lost (of 3)", "adepts_lost", "lower", "danger"),
            rig.row("adepts moved in (cells)", "moved", "lower", "danger"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> ShadeSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return ShadeSpec([(True, "safe"), *alternating(trials, compare, "danger")])


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
