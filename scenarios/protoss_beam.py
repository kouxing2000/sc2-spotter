"""protoss_beam: an oracle's Pulsar Beam goes off when it has nothing to shoot (auto_beam, the first
batch of Protoss casts, 2026-11-26). The rig: scenarios/trials.py, with
scenarios/protoss_casts.py's CastSpec.

Each trial: an oracle (200 energy) at the map center, nothing near; the synthetic human turns its
beam on (BEHAVIOR_PULSARBEAMON) as a player would. After DURATION_S: its energy left, whether the
beam is still on (the ORACLEWEAPON buff), and how long it was on. --compare: auto_beam on and off
alternating. Checks: with the beam on the oracle can cast BEHAVIOR_PULSARBEAMOFF (rule 3, asked
in the game); with auto_beam on the beam goes off within its idle_s + OFF_SLACK_S and the oracle
keeps more energy than with it off, where the beam stays on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import has_buff, spawn
from scenarios.protoss_casts import CastSpec
from scenarios.trials import Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

DURATION_S = 10.0
OFF_SLACK_S = 2.0
ON = BuffId.ORACLEWEAPON.value
BEAM_ON = AbilityId.BEHAVIOR_PULSARBEAMON


class BeamSpec(CastSpec):
    name = "protoss_beam"
    behavior = "auto_beam"
    duration_s = DURATION_S

    def __init__(self, plan: list[tuple[bool, str]], idle_s: float) -> None:
        super().__init__(plan)
        self.idle_s = idle_s
        self.on_at: dict[int, float] = {}  # trial -> when the beam showed on
        self.off_at: dict[int, float] = {}  # trial -> when it showed off again
        self.ordered: set[int] = set()

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.ORACLE, rig.center, 1)

    def oracle(self, bot: CopilotBot, trial: Trial) -> Unit | None:
        return next((u for u in bot.units(UnitTypeId.ORACLE) if u.tag in set(trial.own)), None)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if not trial.own:
            found = self.own_new(rig, bot, UnitTypeId.ORACLE)
            if found:
                trial.own = [found[0].tag]
                await self.set_energy(bot, trial.own, 200.0)
            return
        if t < 0:
            return
        oracle = self.oracle(bot, trial)
        if oracle is None:
            return
        assert rig.human is not None
        if trial.index not in self.ordered:
            self.ordered.add(trial.index)
            await rig.human.order(trial.own, BEAM_ON)
            return
        on = has_buff(oracle, ON)
        if on and trial.index not in self.on_at:
            self.on_at[trial.index] = bot.time
            await self.ask_abilities(bot, [oracle])
        elif not on and trial.index in self.on_at and trial.index not in self.off_at:
            self.off_at[trial.index] = bot.time

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        oracle = self.oracle(bot, trial)
        start = self.on_at.get(trial.index)
        end = self.off_at.get(trial.index, bot.time)
        return {
            "energy_left": round(oracle.energy, 1) if oracle is not None else 0.0,
            "beam_on_at_end": float(oracle is not None and has_buff(oracle, ON)),
            "beam_on_s": round(end - start, 1) if start is not None else 0.0,
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        if "BEHAVIOR_PULSARBEAMOFF" not in self.abilities.get("ORACLE", []):
            problems.append("an oracle with its beam on could not cast BEHAVIOR_PULSARBEAMOFF")
        for t in rig.trials:
            if not t.measures:
                continue
            if t.on and t.measures["beam_on_s"] > self.idle_s + OFF_SLACK_S:
                problems.append(
                    f"trial {t.index + 1}: the beam stayed on {t.measures['beam_on_s']} s"
                )
            if not t.on and not t.measures["beam_on_at_end"]:
                problems.append(f"trial {t.index + 1}: the beam went off with auto_beam off")
        on, off = rig.side("energy_left", True), rig.side("energy_left", False)
        if off is not None and (on is None or on <= off):
            problems.append(f"energy left {on} with it on vs {off} off: none saved")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [rig.row("oracle energy left", "energy_left", "higher")]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> BeamSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    from copilot.races.protoss import ProtossConfig

    settings = cfg.races.get("protoss")
    idle = settings.auto_beam.idle_s if isinstance(settings, ProtossConfig) else 4.0
    return BeamSpec(alternating(trials, compare), idle)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
