"""Protoss: the same copilot as Terran (docs/races/protoss.md has the progress, the deviations
P1, P2... and the manual steps). The shared code reads this through `copilot.races.get_race`.

Its tunable settings are config/races/protoss.yaml (default builds, hotkeys, labels, what
idle_production suggests, auto_chrono's settings, the Protoss numbers for the shared macro
behaviors and the autotest thresholds) and its voice words config/races/protoss.zh.yaml.

Macro (`macro_behaviors`):
  idle_worker   shared: idle probes back to minerals; a probe that just placed a pylon at once
  auto_supply   the shared one with `builder_stays=False`: a probe places a pylon in the main
                (away from the ramp and the mineral line, as Terran's depots) and its lease ends
                once the order is taken; restore "prior" sends it back to mining. Subclassed
                (copilot/races/protoss_supply.py): the opening pylon gets its minerals first,
                and the pylons spread out with room for gateways (protoss_placement.py)
  auto_worker   shared: a nexus trains probes up to the worker target (NEXUSTRAIN_PROBE)
  auto_chrono   Protoss only (copilot/races/protoss_chrono.py): Chrono Boost on busy buildings
  auto_shield   Protoss only (protoss_shield.py): Guardian Shield when the army is shot by
                ranged units
  auto_feedback Protoss only (protoss_feedback.py): a high templar Feedbacks an enemy caster
                with energy in range (the first batch of casts, 2026-11-26)
  auto_beam     Protoss only (protoss_beam.py): an oracle's Pulsar Beam off when nothing is near
  auto_shade    Protoss only (protoss_shade.py): your adepts' shade cancelled before it brings
                them into a fight they clearly lose
  auto_prismatic Protoss only (protoss_prismatic.py): void rays turn on Prismatic Alignment
                against armored targets (Steven, 2026-11-29)
auto_supply also repowers: a pylon for buildings that lost theirs (protoss_supply.py), and the
coach says so (protoss_coach.py).
No auto_repair: probes cannot repair (`!repair` says the race has none).

The coach is ProtossCoach (copilot/races/protoss_coach.py): warp gates are idle when off
cooldown (they never have train orders).
Every name below is checked against burnysc2 7.3.0 by `RaceProfile.problems` (tests).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import Field, field_validator
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import RaceConfig
from copilot.races.base import RaceProfile
from copilot.races.protoss_beam import AutoBeam, AutoBeamConfig
from copilot.races.protoss_chrono import AutoChrono, AutoChronoConfig
from copilot.races.protoss_coach import ProtossCoach, UnpoweredAlertConfig
from copilot.races.protoss_feedback import AutoFeedback, AutoFeedbackConfig
from copilot.races.protoss_placement import PylonPlacementConfig
from copilot.races.protoss_prismatic import AutoPrismatic, AutoPrismaticConfig
from copilot.races.protoss_shade import AutoShade, AutoShadeConfig
from copilot.races.protoss_shield import AutoShield, AutoShieldConfig
from copilot.races.protoss_supply import ProtossSupply, RepowerConfig
from copilot.races.protoss_warpgates import DEFAULT_COOLDOWNS

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.micro.base import Behavior

NEXUS = frozenset({"NEXUS"})


class ProtossConfig(RaceConfig):
    """config/races/protoss.yaml: the shared race settings plus auto_chrono's (rule 7) and the
    warp gate cooldowns the coach and auto_chrono count warp-ins with (protoss_warpgates.py).
    """

    auto_chrono: AutoChronoConfig = AutoChronoConfig()
    auto_shield: AutoShieldConfig = AutoShieldConfig()
    # the first batch of casts (2026-11-26): Feedback, the oracle's beam off, a safe shade
    auto_feedback: AutoFeedbackConfig = AutoFeedbackConfig()
    auto_beam: AutoBeamConfig = AutoBeamConfig()
    auto_shade: AutoShadeConfig = AutoShadeConfig()
    # void rays' Prismatic Alignment against armored targets (Steven, 2026-11-29)
    auto_prismatic: AutoPrismaticConfig = AutoPrismaticConfig()
    # unit -> warp gate cooldown after its warp-in, seconds (the zealot's 20 measured)
    warpgate_cooldowns: dict[str, float] = DEFAULT_COOLDOWNS
    # The opening pylon gets its minerals first once supply left is this low (0: off);
    # copilot/races/protoss_supply.py (Steven: "supply block should be avoided as much as possible")
    pylon_save_supply_left: int = Field(default=2, ge=0)
    # Where auto_supply's pylons go: spread out, room for gateways (protoss_placement.py)
    pylon_placement: PylonPlacementConfig = PylonPlacementConfig()
    # auto_supply's pylon for buildings that lost their power, and the coach's line about them
    repower: RepowerConfig = RepowerConfig()
    unpowered_alert: UnpoweredAlertConfig = UnpoweredAlertConfig()

    @field_validator("warpgate_cooldowns")
    @classmethod
    def _cooldowns(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = [n for n in v if n not in UnitTypeId.__members__]
        if unknown or any(s <= 0 for s in v.values()):
            raise ValueError(f"warpgate_cooldowns: UnitTypeId names, seconds > 0 ({unknown})")
        return v


def macro_behaviors(cfg: Config, race: RaceProfile) -> list[Behavior]:
    """auto_supply (pylons, and a pylon for buildings that lost power), idle_worker,
    auto_worker (probes), auto_chrono, auto_shield, auto_feedback, auto_beam, auto_shade,
    auto_prismatic; no auto_repair."""
    from copilot.macro.auto_worker import AutoWorker
    from copilot.macro.idle_worker import IdleWorker

    m = cfg.macro
    settings = cfg.races.get(race.name)
    protoss = settings if isinstance(settings, ProtossConfig) else ProtossConfig()
    supply = ProtossSupply(
        m.auto_supply,
        race,
        protoss.pylon_save_supply_left,
        protoss.pylon_placement,
        protoss.repower,
    )
    return [
        supply,
        IdleWorker(m.idle_worker, race),
        AutoWorker(m.auto_worker, race),
        AutoChrono(protoss.auto_chrono, race, protoss.warpgate_cooldowns),
        AutoShield(protoss.auto_shield, race),
        AutoFeedback(protoss.auto_feedback, race),
        AutoBeam(protoss.auto_beam, race),
        AutoShade(protoss.auto_shade, race),
        AutoPrismatic(protoss.auto_prismatic, race),
    ]


PROFILE = RaceProfile(
    name="protoss",
    worker="PROBE",
    gather="HARVEST_GATHER_PROBE",
    mining=("HARVEST_GATHER_PROBE", "HARVEST_RETURN_PROBE"),
    townhalls=NEXUS,
    worker_trainers=NEXUS,
    gas_buildings=frozenset({"ASSIMILATOR", "ASSIMILATORRICH"}),
    supply_item="PYLON",
    supply_build="PROTOSSBUILD_PYLON",
    # not nexuses: a nexus takes about 71 s and would silence supply_soon all along
    supply_providers=frozenset({"PYLON"}),
    supply_footprint=2.0,  # a pylon is 2x2
    # the probe that placed a pylon goes back to mining at once (Terran's rule for the depot)
    quick_return_after=frozenset({"PROTOSSBUILD_PYLON"}),
    # A gateway that became a warp gate still counts as a gateway built; a phasing prism or a
    # sieged observer is still one.
    aliases={
        "GATEWAY": ("WARPGATE",),
        "ASSIMILATOR": ("ASSIMILATORRICH",),
        "PYLON": ("PYLONOVERCHARGED",),
        "WARPPRISM": ("WARPPRISMPHASING",),
        "OBSERVER": ("OBSERVERSIEGEMODE",),
    },
    escorts=False,  # probes cannot repair: no escort duty
    # Never army: an adept's shade, a carrier's interceptors, a disruptor's nova, an oracle's
    # stasis ward (each a new tag every time: auto_group would regroup for it), and observers
    # (scouts and detectors: not in rule 5's army count; they cannot shoot, so auto_join and
    # low_hp_retreat leave them anyway).
    non_army=frozenset(
        {
            "ADEPTPHASESHIFT",
            "INTERCEPTOR",
            "DISRUPTORPHASED",
            "ORACLESTASISTRAP",
            "OBSERVER",
            "OBSERVERSIEGEMODE",
        }
    ),
    builder_stays=False,  # a probe places a pylon and is free
    macro=macro_behaviors,
    chat_words={
        "chrono": "auto_chrono",
        "probe": "auto_worker",
        "pylon": "auto_supply",
        "shield": "auto_shield",
        "guardian": "auto_shield",
        "feedback": "auto_feedback",
        "beam": "auto_beam",
        "oracle": "auto_beam",
        "shade": "auto_shade",
        "adept": "auto_shade",
        "prismatic": "auto_prismatic",
        "align": "auto_prismatic",
        "voidray": "auto_prismatic",
    },
    coach=ProtossCoach,
)

SETTINGS = ProtossConfig
