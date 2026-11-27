"""protoss_feedback: high templar Feedback enemy casters that have energy (auto_feedback, the first
batch of Protoss casts, 2026-11-26). The rig: scenarios/protoss_casts.py.

Each trial: TEMPLARS high templar (100 energy) hold position at the map center; INFESTORS infestors
and a raven (ENEMY_ENERGY each) stand GAP away, in Feedback's range (10). None of them shoots (a
ghost did, and killed a templar; a high templar has a weak attack of its own in 5.0.17). After
DURATION_S: the enemy energy left (each enemy's last seen: a raven drifts out of sight), the
life they lost; the templars' energy.
--compare: auto_feedback on and off alternating. Checks: the templar can cast FEEDBACK_FEEDBACK
(rule 3, asked in the game); with it on the enemy has clearly less energy left than with it off,
no enemy is Feedbacked twice in a trial (a templar with the energy casts again, at another),
and none with it off.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.protoss_casts import HOLD, CastRig, Trial, alternating, life, offset, run_spec
from scenarios.protoss_rig import spawn

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

TEMPLARS = 2
INFESTORS = 2
ENEMIES = INFESTORS + 1  # and a raven
GAP = 8.0
ENEMY_ENERGY = 150.0
DURATION_S = 4.0
CASTER_TYPES = (UnitTypeId.INFESTOR, UnitTypeId.RAVEN)


class FeedbackSpec:
    name = "protoss_feedback"
    behavior = "auto_feedback"
    duration_s = DURATION_S

    def __init__(self, plan: list[tuple[bool, str]]) -> None:
        self.plan = plan
        self.start: dict[int, tuple[float, float]] = {}  # trial -> (templar, enemy energy)
        self.seen: dict[int, float] = {}  # enemy -> its energy when last seen

    async def setup(self, rig: CastRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.HIGHTEMPLAR, rig.center, TEMPLARS)
        await spawn(bot, UnitTypeId.INFESTOR, offset(rig.center, GAP), INFESTORS, own=False)
        await spawn(bot, UnitTypeId.RAVEN, offset(rig.center, GAP, 2.0), 1, own=False)

    async def act(self, rig: CastRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if not trial.own:
            templars = rig.own_new(bot, UnitTypeId.HIGHTEMPLAR)
            enemies = [u for kind in CASTER_TYPES for u in rig.enemy_new(bot, kind)]
            if len(templars) == TEMPLARS and len(enemies) == ENEMIES:
                trial.own = [u.tag for u in templars]
                trial.enemies = [u.tag for u in enemies]
                await rig.set_energy(bot, trial.own, 100.0)
                await rig.set_energy(bot, trial.enemies, ENEMY_ENERGY)
                assert rig.human is not None
                await rig.human.order(trial.own, HOLD)
            return
        if t >= 0:
            templars = [u for u in bot.units(UnitTypeId.HIGHTEMPLAR) if u.tag in set(trial.own)]
            await rig.ask_abilities(bot, templars)
            for u in bot.all_enemy_units:
                if u.tag in set(trial.enemies):
                    self.seen[u.tag] = u.energy
            if trial.index not in self.start:  # what the trial starts with (the measure's base)
                enemies = [u for u in bot.all_enemy_units if u.tag in set(trial.enemies)]
                self.start[trial.index] = (
                    sum(u.energy for u in templars),
                    sum(u.energy for u in enemies),
                )

    def measure(self, rig: CastRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        enemies = [u for u in bot.all_enemy_units if u.tag in set(trial.enemies)]
        templars = [u for u in bot.units(UnitTypeId.HIGHTEMPLAR) if u.tag in set(trial.own)]
        mine, theirs = self.start.get(trial.index, (0.0, 0.0))
        return {
            "enemy_energy_start": round(theirs, 1),
            "enemy_energy": round(sum(self.seen.get(t, 0.0) for t in trial.enemies), 1),
            "enemy_life": round(life(enemies), 1),
            "enemies_left": float(len(enemies)),
            "templar_energy_start": round(mine, 1),
            "templar_energy": round(sum(u.energy for u in templars), 1),
        }

    def verdict(self, rig: CastRig) -> list[str]:
        problems = []
        if "FEEDBACK_FEEDBACK" not in rig.abilities.get("HIGHTEMPLAR", []):
            problems.append("the templar could not cast FEEDBACK_FEEDBACK (rule 3)")
        on, off = rig.side("enemy_energy", True), rig.side("enemy_energy", False)
        if off is not None and (on is None or on > off - 50.0):
            problems.append(f"enemy energy left {on} with it on vs {off} off: not drained")
        for t in rig.trials:
            if t.on and t.acquires > ENEMIES:  # one Feedback an enemy at most
                problems.append(f"trial {t.index + 1}: {t.acquires} Feedbacks for {ENEMIES}")
            if not t.on and t.acquires:
                problems.append(f"trial {t.index + 1}: Feedback with it off")
        return problems


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_spec(cfg, FeedbackSpec(alternating(trials, compare)), 2.0)
