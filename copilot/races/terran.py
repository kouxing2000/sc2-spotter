"""Terran: the race the copilot was built for (Phases 1-3). Moved here from the shared code and
config (docs/progress.md, deviation 71); the behavior is unchanged.

Its tunable settings are config/races/terran.yaml (hotkeys, labels, default builds, what
idle_production suggests, casters) and its voice words config/races/terran.zh.yaml.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.config import RaceConfig
from copilot.races.base import RaceProfile

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.micro.base import Behavior

COMMAND_CENTERS = frozenset({"COMMANDCENTER", "ORBITALCOMMAND", "PLANETARYFORTRESS"})


def macro_behaviors(cfg: Config, race: RaceProfile) -> list[Behavior]:
    """idle_worker, auto_supply (depots), auto_repair (Terran only), auto_worker (SCVs)."""
    from copilot.macro.auto_repair import AutoRepair
    from copilot.macro.auto_supply import AutoSupply
    from copilot.macro.auto_worker import AutoWorker
    from copilot.macro.idle_worker import IdleWorker

    m = cfg.macro
    return [
        AutoSupply(m.auto_supply, race),
        IdleWorker(m.idle_worker, race),
        AutoRepair(m.auto_repair, race),
        AutoWorker(m.auto_worker, race),
    ]


PROFILE = RaceProfile(
    name="terran",
    worker="SCV",
    gather="HARVEST_GATHER_SCV",
    mining=("HARVEST_GATHER_SCV", "HARVEST_RETURN_SCV"),
    townhalls=COMMAND_CENTERS,
    worker_trainers=COMMAND_CENTERS,
    gas_buildings=frozenset({"REFINERY", "REFINERYRICH"}),
    supply_item="SUPPLYDEPOT",
    supply_build="TERRANBUILD_SUPPLYDEPOT",
    # not townhalls: a command center takes about 71 s and would silence supply_soon all along
    supply_providers=frozenset({"SUPPLYDEPOT"}),
    supply_footprint=2.0,  # a depot is 2x2
    quick_return_after=frozenset({"TERRANBUILD_SUPPLYDEPOT"}),
    # A CC that became an orbital still counts as a CC built; a lowered depot is a depot.
    aliases={
        "COMMANDCENTER": (
            "ORBITALCOMMAND",
            "PLANETARYFORTRESS",
            "COMMANDCENTERFLYING",
            "ORBITALCOMMANDFLYING",
        ),
        "ORBITALCOMMAND": ("ORBITALCOMMANDFLYING",),
        "SUPPLYDEPOT": ("SUPPLYDEPOTLOWERED",),
        "BARRACKS": ("BARRACKSFLYING",),
        "FACTORY": ("FACTORYFLYING",),
        "STARPORT": ("STARPORTFLYING",),
        "REFINERY": ("REFINERYRICH",),
        "SIEGETANK": ("SIEGETANKSIEGED",),
        "WIDOWMINE": ("WIDOWMINEBURROWED",),
        "VIKINGFIGHTER": ("VIKINGASSAULT",),
        "LIBERATOR": ("LIBERATORAG",),
        "THOR": ("THORAP",),
    },
    escorts=True,  # Steven: SCVs pulled out with the tanks are on repair duty
    # the MULE (also in the shared set), a raven's auto-turret and point defense drone, a
    # reaper's KD8 charge: units, never army
    non_army=frozenset({"MULE", "AUTOTURRET", "POINTDEFENSEDRONE", "KD8CHARGE"}),
    builder_stays=True,  # an SCV builds the whole time
    macro=macro_behaviors,
)

SETTINGS = RaceConfig  # Terran has no settings of its own beyond the shared RaceConfig
