"""Zerg (docs/races/zerg.md): the game facts, the auto-macro behaviors and the coach for a Zerg
player, filled in by the Zerg session from the stub (docs/progress.md, "Per-race files").

Drones and overlords come from larva, not from a townhall or a builder, so Zerg brings its own
auto_worker and auto_supply (copilot/races/zerg_macro.py): `worker_trainers` is empty and
`supply_footprint` 0 (overlords are not placed). idle_worker is the shared one. There is no
auto_repair. auto_inject is Zerg's own (Steven, 2026-11-22, asked whether the copilot should
auto-cast Chrono Boost and Queen injects: "Yes, both"): mode off / remind / auto, default auto,
`!inject off|remind|auto`. So are auto_queens (copilot/races/zerg_queens.py: a queen per
hatchery for injects plus `creep_queens`, `!queens`) and auto_creep (copilot/races/zerg_creep.py:
the creep queens' tumors and the tumors' spread, `!creep`): Steven, 2026-11-23, wants inject
queens ("负责注卵") and creep queens ("负责去铺军毯"). The coach (copilot/races/zerg_coach.py)
says idle production as larva piling up, worker_idle from larva, and a queen's energy as a late
inject.

Tunable settings: config/races/zerg.yaml (`SETTINGS` = ZergSettings, with the larva rules and
the configs of auto_inject, auto_queens, auto_creep); voice words: zerg.zh.yaml; example
builds: builds/zerg/.

Names: all in burnysc2 7.3.0 (`PROFILE.problems()`, tests/test_races.py). There is no plain
LOCUST, only LOCUSTMP / LOCUSTMPFLYING. Checked as well: LARVA, EGG, QUEEN, SPAWNINGPOOL,
EFFECT_INJECTLARVA, LARVATRAIN_DRONE, LARVATRAIN_OVERLORD, BuffId QUEENSPAWNLARVATIMER; TRAIN_INFO
has LARVA (DRONE, OVERLORD, the army) and HATCHERY (QUEEN, LAIR); TRAINQUEEN_QUEEN,
BUILD_CREEPTUMOR_QUEEN, BUILD_CREEPTUMOR_TUMOR, CREEPTUMOR, CREEPTUMORQUEEN, CREEPTUMORBURROWED.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.races.base import RaceProfile
from copilot.races.zerg_coach import ZergCoach
from copilot.races.zerg_settings import ZergSettings

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.micro.base import Behavior

HATCHERIES = frozenset({"HATCHERY", "LAIR", "HIVE"})


def settings_of(cfg: Config) -> ZergSettings:
    """Zerg's settings in this config (the defaults when it has none)."""
    zerg = cfg.races.get("zerg")
    return zerg if isinstance(zerg, ZergSettings) else ZergSettings()


def macro_behaviors(cfg: Config, race: RaceProfile) -> list[Behavior]:
    """auto_inject, auto_queens, auto_creep, auto_supply (overlords), auto_worker (drones),
    idle_worker; no auto_repair. auto_supply and auto_worker share the step's larva
    (zerg_macro.Larva), auto_queens and auto_worker the step's supply (the same object); the
    three queen behaviors share the queens' roles (QueenRoles)."""
    from copilot.macro.idle_worker import IdleWorker
    from copilot.micro.home import HomeFights
    from copilot.races.zerg_casts import AutoBile, AutoTransfuse
    from copilot.races.zerg_creep import AutoCreep
    from copilot.races.zerg_macro import AutoInject, Larva, LarvaDrones, LarvaOverlords, QueenRoles
    from copilot.races.zerg_queens import AutoQueens

    m, zerg = cfg.macro, settings_of(cfg)
    larva = Larva()
    # a base out of every queen's reach takes one beyond creep_queens (Z31); your queens
    # are left alone for auto_creep's human_hold_s
    roles = QueenRoles(
        zerg.auto_inject.max_distance,
        race.townhalls,
        zerg.auto_queens.creep_queens,
        zerg.auto_creep.human_hold_s,
    )
    return [
        LarvaOverlords(m.auto_supply, race, larva, zerg.early_overlords, zerg.larva),
        IdleWorker(m.idle_worker, race),
        LarvaDrones(m.auto_worker, race, zerg.larva, larva),
        AutoInject(zerg.auto_inject, race, roles),
        AutoQueens(zerg.auto_queens, race, roles, larva),
        # it gives way to a fight at our base: auto_join's test and numbers (deviation 223)
        AutoCreep(
            zerg.auto_creep, race, roles, HomeFights.of_config(cfg.behaviors.auto_join, cfg.threats)
        ),
        AutoTransfuse(zerg.auto_transfuse, race, roles),  # Z40
        AutoBile(zerg.auto_bile, race),  # Z41
    ]


PROFILE = RaceProfile(
    name="zerg",
    worker="DRONE",
    gather="HARVEST_GATHER_DRONE",
    mining=("HARVEST_GATHER_DRONE", "HARVEST_RETURN_DRONE"),
    townhalls=HATCHERIES,
    worker_trainers=frozenset(),  # drones come from larva (zerg_macro.LarvaDrones)
    gas_buildings=frozenset({"EXTRACTOR", "EXTRACTORRICH"}),
    supply_item="OVERLORD",  # auto_supply makes them; the build's overlord steps are its own
    supply_build="LARVATRAIN_OVERLORD",
    # an overlord egg carries LARVATRAIN_OVERLORD: the coach's "one on the way". No townhalls
    # (a hatchery's 6 supply takes 71 s and would silence supply_soon all along, as for Terran)
    supply_providers=frozenset({"OVERLORD"}),
    supply_footprint=0.0,  # an overlord is not placed
    quick_return_after=frozenset(),  # a drone becomes the building: it never comes back
    # A lair is still a hatchery built, an overseer an overlord; burrowed units are the unit.
    aliases={
        "HATCHERY": ("LAIR", "HIVE"),
        "LAIR": ("HIVE",),
        "EXTRACTOR": ("EXTRACTORRICH",),
        "SPIRE": ("GREATERSPIRE",),
        "OVERLORD": (
            "OVERLORDTRANSPORT",
            "OVERSEER",
            "OVERSEERSIEGEMODE",
            "OVERLORDCOCOON",
            "TRANSPORTOVERLORDCOCOON",
        ),
        "OVERSEER": ("OVERSEERSIEGEMODE",),
        "DRONE": ("DRONEBURROWED",),
        "QUEEN": ("QUEENBURROWED",),
        "ZERGLING": ("ZERGLINGBURROWED",),
        "BANELING": ("BANELINGBURROWED",),
        "ROACH": ("ROACHBURROWED",),
        "RAVAGER": ("RAVAGERBURROWED",),
        "HYDRALISK": ("HYDRALISKBURROWED",),
        "LURKERMP": ("LURKERMPBURROWED",),
        "INFESTOR": ("INFESTORBURROWED",),
        "SWARMHOSTMP": ("SWARMHOSTBURROWEDMP",),
        "ULTRALISK": ("ULTRALISKBURROWED",),
        "SPINECRAWLER": ("SPINECRAWLERUPROOTED",),
        "SPORECRAWLER": ("SPORECRAWLERUPROOTED",),
    },
    escorts=False,  # drones do not repair
    # Never army (rule 5's army share, auto_group's group 2, auto_join, low_hp_retreat; an
    # enemy overlord or changeling is not a fight). LARVA, EGG, DRONE are in the shared set.
    non_army=frozenset(
        {
            "DRONEBURROWED",
            "QUEEN",  # injects and creep at home (Z5); auto_join's home_types: fights at home
            "QUEENBURROWED",
            "OVERLORD",
            "OVERLORDTRANSPORT",
            "OVERSEER",
            "OVERSEERSIEGEMODE",
            "OVERLORDCOCOON",
            "TRANSPORTOVERLORDCOCOON",
            "BROODLING",
            "LOCUSTMP",
            "LOCUSTMPFLYING",
            "CHANGELING",
            "CHANGELINGMARINE",
            "CHANGELINGMARINESHIELD",
            "CHANGELINGZEALOT",
            "CHANGELINGZERGLING",
            "CHANGELINGZERGLINGWINGS",
            "BANELINGCOCOON",
            "RAVAGERCOCOON",
            "BROODLORDCOCOON",
            "LURKERMPEGG",
        }
    ),
    builder_stays=True,  # a drone becomes the building: nothing to send back (no restore)
    macro=macro_behaviors,
    # !inject, !queens, !creep, and Zerg words for the shared ones (!scv, !supply work too)
    chat_words={
        "inject": "auto_inject",
        "queens": "auto_queens",
        "queen": "auto_queens",
        "creep": "auto_creep",
        "drone": "auto_worker",
        "overlord": "auto_supply",
        "transfuse": "auto_transfuse",
        "transfusion": "auto_transfuse",
        "bile": "auto_bile",
        # the shared auto_deploy with Zerg's rows (Z42): !lurker off, !crawler remind
        "lurker": "auto_deploy",
        "burrow": "auto_deploy",
        "crawler": "auto_deploy",
        "spine": "auto_deploy",
        "spore": "auto_deploy",
    },
    coach=ZergCoach,
)

SETTINGS = ZergSettings
