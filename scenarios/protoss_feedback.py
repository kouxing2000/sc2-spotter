"""protoss_feedback: high templar Feedback enemy casters that have energy (auto_feedback, the first
batch of Protoss casts, 2026-11-26). The rig: scenarios/trials.py, with
scenarios/protoss_casts.py's CastSpec.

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

from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import spawn
from scenarios.protoss_casts import HOLD, CastSpec, life, offset
from scenarios.trials import Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

TEMPLARS = 2
INFESTORS = 2
ENEMIES = INFESTORS + 1  # and a raven
GAP = 8.0
ENEMY_ENERGY = 150.0
DURATION_S = 4.0
CASTER_TYPES = (UnitTypeId.INFESTOR, UnitTypeId.RAVEN)


class FeedbackSpec(CastSpec):
    name = "protoss_feedback"
    behavior = "auto_feedback"
    duration_s = DURATION_S

    def __init__(self, plan: list[tuple[bool, str]]) -> None:
        super().__init__(plan)
        self.start_energy: dict[int, tuple[float, float]] = {}  # trial -> (templar, enemy energy)
        self.seen: dict[int, float] = {}  # enemy -> its energy when last seen

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.HIGHTEMPLAR, rig.center, TEMPLARS)
        await spawn(bot, UnitTypeId.INFESTOR, offset(rig.center, GAP), INFESTORS, own=False)
        await spawn(bot, UnitTypeId.RAVEN, offset(rig.center, GAP, 2.0), 1, own=False)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if not trial.own:
            templars = self.own_new(rig, bot, UnitTypeId.HIGHTEMPLAR)
            enemies = [u for kind in CASTER_TYPES for u in self.enemy_new(rig, bot, kind)]
            if len(templars) == TEMPLARS and len(enemies) == ENEMIES:
                trial.own = [u.tag for u in templars]
                trial.enemies = [u.tag for u in enemies]
                await self.set_energy(bot, trial.own, 100.0)
                await self.set_energy(bot, trial.enemies, ENEMY_ENERGY)
                assert rig.human is not None
                await rig.human.order(trial.own, HOLD)
            return
        if t >= 0:
            await self._note(bot, trial)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The run's first step, as auto_feedback's mode is set and before the copilot can cast
        (the old rig's first act)."""
        if trial.own:
            await self._note(bot, trial)

    async def _note(self, bot: CopilotBot, trial: Trial) -> None:
        """Rule 3's question, each enemy's energy seen, and what the trial starts with (the
        measure's base)."""
        templars = [u for u in bot.units(UnitTypeId.HIGHTEMPLAR) if u.tag in set(trial.own)]
        await self.ask_abilities(bot, templars)
        for u in bot.all_enemy_units:
            if u.tag in set(trial.enemies):
                self.seen[u.tag] = u.energy
        if trial.index not in self.start_energy:
            enemies = [u for u in bot.all_enemy_units if u.tag in set(trial.enemies)]
            self.start_energy[trial.index] = (
                sum(u.energy for u in templars),
                sum(u.energy for u in enemies),
            )

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        enemies = [u for u in bot.all_enemy_units if u.tag in set(trial.enemies)]
        templars = [u for u in bot.units(UnitTypeId.HIGHTEMPLAR) if u.tag in set(trial.own)]
        mine, theirs = self.start_energy.get(trial.index, (0.0, 0.0))
        return {
            "enemy_energy_start": round(theirs, 1),
            "enemy_energy": round(sum(self.seen.get(t, 0.0) for t in trial.enemies), 1),
            "enemy_life": round(life(enemies), 1),
            "enemies_left": float(len(enemies)),
            "templar_energy_start": round(mine, 1),
            "templar_energy": round(sum(u.energy for u in templars), 1),
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        if "FEEDBACK_FEEDBACK" not in self.abilities.get("HIGHTEMPLAR", []):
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

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("enemy energy left", "enemy_energy", "lower"),
            rig.row("enemy life left", "enemy_life", "lower"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> FeedbackSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return FeedbackSpec(alternating(trials, compare))


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
