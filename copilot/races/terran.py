"""Terran: the race the copilot was built for (Phases 1-3). Moved here from the shared code and
config (docs/progress.md, deviation 71); the behavior is unchanged.

Its tunable settings are config/races/terran.yaml (hotkeys, labels, default builds, what
idle_production suggests, casters, the skills below) and its voice words
config/races/terran.zh.yaml.

The skills the copilot casts (Steven, 2026-11-26: the first Terran batch), each off / remind /
auto, default auto:
  auto_mule    copilot/races/terran_mule.py: an orbital's MULE, a scan's energy kept once
               cloak may come (!mule)
  auto_scan    terran_scan.py: a scan where cloaked or unseen enemies hurt us (!scan)
  auto_stim    terran_stim.py: marines and marauders stim together as a fight starts (!stim)
  auto_yamato  terran_yamato.py: a Battlecruiser's Yamato Cannon at an enemy worth it, one BC a
               target unless one Yamato leaves a whole one's worth (Steven, 2026-12-10; !yamato)
Siege tanks and widow mines: the shared auto_deploy (copilot/micro/behaviors/auto_deploy.py,
config/default.yaml `macro.auto_deploy`; !deploy, or !siege / !tank here). It took over the
first batch's auto_siege (deviation 185).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.config import RaceConfig
from copilot.races.base import RaceProfile
from copilot.races.terran_mule import AutoMule, AutoMuleConfig
from copilot.races.terran_scan import AutoScan, AutoScanConfig
from copilot.races.terran_stim import AutoStim, AutoStimConfig
from copilot.races.terran_yamato import AutoYamato, AutoYamatoConfig

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.micro.base import Behavior

COMMAND_CENTERS = frozenset({"COMMANDCENTER", "ORBITALCOMMAND", "PLANETARYFORTRESS"})


class TerranConfig(RaceConfig):
    """config/races/terran.yaml: the shared race settings plus the Terran skills' (rule 7)."""

    auto_mule: AutoMuleConfig = AutoMuleConfig()
    auto_scan: AutoScanConfig = AutoScanConfig()
    auto_stim: AutoStimConfig = AutoStimConfig()
    auto_yamato: AutoYamatoConfig = AutoYamatoConfig()


def macro_behaviors(cfg: Config, race: RaceProfile) -> list[Behavior]:
    """idle_worker, auto_supply (depots), auto_repair (Terran only), auto_worker (SCVs), and
    the skills: auto_mule, auto_scan, auto_stim, auto_yamato (tanks and mines: the shared
    auto_deploy)."""
    from copilot.macro.auto_repair import AutoRepair
    from copilot.macro.auto_supply import AutoSupply
    from copilot.macro.auto_worker import AutoWorker
    from copilot.macro.idle_worker import IdleWorker

    m = cfg.macro
    settings = cfg.races.get(race.name)
    terran = settings if isinstance(settings, TerranConfig) else TerranConfig()
    return [
        AutoSupply(m.auto_supply, race),
        IdleWorker(m.idle_worker, race),
        AutoRepair(m.auto_repair, race),
        AutoWorker(m.auto_worker, race),
        AutoMule(terran.auto_mule, race),
        AutoScan(terran.auto_scan, race),
        AutoStim(terran.auto_stim, race),
        AutoYamato(terran.auto_yamato, race),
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
    chat_words={
        "mule": "auto_mule",
        "scan": "auto_scan",
        "stim": "auto_stim",
        "yamato": "auto_yamato",
        # the shared auto_deploy (!deploy) by its old words: tanks and mines alike (183)
        "siege": "auto_deploy",
        "tank": "auto_deploy",
    },
)

SETTINGS = TerranConfig
