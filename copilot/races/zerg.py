"""Zerg: NOT SUPPORTED YET. The Zerg session fills in this module (docs/progress.md, "Per-race
files", says which files it owns).

Until `PROFILE` is a RaceProfile, `get_race("zerg")` raises RaceNotSupported: `copilot play
--race zerg` stops before SC2 starts instead of playing without macro and coach.

To do here (see copilot/races/terran.py for the shape):
  - PROFILE = RaceProfile(name="zerg", worker="DRONE", ...): the game facts, and `macro`, the
    factory of its auto-macro behaviors. Workers and overlords come from larva, not from a
    townhall or a builder: write those behaviors here (or subclass the ones in copilot/macro/);
    `worker_trainers` is then empty and `supply_footprint` 0 (overlords are not placed). Leave
    auto_repair out.
      builder_stays: a drone becomes the building (it disappears); the shared AutoSupply is
        not used for overlords anyway.
      non_army: start from OVERLORD, OVERLORDTRANSPORT, OVERSEER, OVERSEERSIEGEMODE, QUEEN,
        BROODLING, LOCUSTMP, LOCUSTMPFLYING, CHANGELING, CHANGELINGMARINE,
        CHANGELINGMARINESHIELD, CHANGELINGZEALOT, CHANGELINGZERGLING, CHANGELINGZERGLINGWINGS,
        BANELINGCOCOON, RAVAGERCOCOON, BROODLORDCOCOON, OVERLORDCOCOON,
        TRANSPORTOVERLORDCOCOON, LURKERMPEGG (all in burnysc2 7.3.0; there is no plain
        "LOCUST"). LARVA and EGG are in the shared set already. Kept out of the army count,
        auto_group's group, auto_join and low_hp_retreat (an enemy overlord is not a fight).
        Check in a game what SC2's select_army (auto_group) itself includes (queens?).
  - Hooks in shared code a race may use (no edits there needed):
      a Coach subclass (`coach`): idle larva instead of idle buildings, worker_idle without
        worker_trainers: override `_idle_production` / `_worker_idle`;
      an async `bot_query(bot)` on a behavior or the coach (copilot/bot.py);
      zerg.yaml `lease: { macro_max_concurrent: N }` when inject, overlords and drones need
        more macro leases at once; `macro:` / `behaviors:` / `autotest:` overrides;
      own units' `buffs` and `energy` in the snapshot; larva and eggs are own units.
  - auto_inject (Steven, 2026-11-22, asked whether the copilot should auto-cast Chrono Boost
    and Queen injects: "Yes, both"): a MacroBase behavior with id "auto_inject", returned by
    `macro`. Mode off / remind / auto, default auto (`!inject off|remind|auto`: chat_words
    {"inject": "auto_inject"}); it acts only through leases and the ledger (a lease on a queen
    with energy, EFFECT_INJECTLARVA on the nearest hatchery without the QUEENSPAWNLARVATIMER
    buff). Rule 7: its config (a field of SETTINGS, with defaults, in zerg.yaml), unit tests,
    a scenario (scenarios/zerg_*.py), an ASCII label and color (e.g. "AI-inject",
    [200, 255, 80]); voice name in zerg.zh.yaml `names:`; autotest:
    `autotest: { min_acquires: { auto_inject: N } }` in zerg.yaml.
  - SETTINGS: a RaceConfig subclass for the Zerg-only settings (auto_inject's config).
  - `coach`: a Coach subclass if a rule must differ (idle larva instead of idle buildings).
Names already checked in burnysc2 7.3.0: DRONE, LARVA, EGG, HATCHERY, LAIR, HIVE, EXTRACTOR,
EXTRACTORRICH, OVERLORD, QUEEN, HARVEST_GATHER_DRONE, HARVEST_RETURN_DRONE, LARVATRAIN_DRONE,
LARVATRAIN_OVERLORD, EFFECT_INJECTLARVA; TRAIN_INFO has LARVA (and HATCHERY: LAIR, QUEEN); BuffId
QUEENSPAWNLARVATIMER (the snapshot has own units' `buffs`).
"""

from __future__ import annotations

from copilot.config import RaceConfig
from copilot.races.base import RaceProfile

PROFILE: RaceProfile | None = None
SETTINGS = RaceConfig
