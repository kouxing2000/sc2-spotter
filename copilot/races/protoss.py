"""Protoss: NOT SUPPORTED YET. The Protoss session fills in this module (docs/progress.md,
"Per-race files", says which files it owns).

Until `PROFILE` is a RaceProfile, `get_race("protoss")` raises RaceNotSupported: `copilot play
--race protoss` stops before SC2 starts instead of playing without macro and coach. (A
scenario that only tests micro, like `scenario blink`, runs with `micro_only`.)

To do here (see copilot/races/terran.py for the shape):
  - PROFILE = RaceProfile(name="protoss", worker="PROBE", ...): the game facts, and `macro`,
    the factory of its auto-macro behaviors. The shared classes in copilot/macro/ take the
    profile; subclass one here when Protoss works differently (a probe does not stay to build:
    AutoSupply's `done`), and leave auto_repair out (Protoss cannot repair).
  - auto_chrono (Steven, 2026-11-22, asked whether the copilot should auto-cast Chrono Boost
    and Queen injects: "Yes, both"): a MacroBase behavior with id "auto_chrono", returned by
    `macro`. Mode off / remind / auto, default auto (`!chrono off|remind|auto`: chat_words
    {"chrono": "auto_chrono"}); it acts only through leases and the ledger (a lease on the
    nexus, `structures = True`, EFFECT_CHRONOBOOSTENERGYCOST on a busy production building or
    nexus without the CHRONOBOOSTENERGYCOST buff). Rule 7: its config (a field of SETTINGS,
    with defaults, in protoss.yaml), unit tests, a scenario (scenarios/protoss_*.py), an ASCII
    label and color (e.g. "AI-chrono", [160, 120, 255]); voice name in protoss.zh.yaml
    `names:`; autotest: `autotest: { min_acquires: { auto_chrono: N } }` in protoss.yaml.
  - SETTINGS: a RaceConfig subclass for the Protoss-only settings (auto_chrono's config).
  - `coach`: a Coach subclass if a rule must differ (warpgates have no train orders).
Names already checked in burnysc2 7.3.0: PROBE, NEXUS, PYLON, ASSIMILATOR, ASSIMILATORRICH,
GATEWAY, WARPGATE, HARVEST_GATHER_PROBE, HARVEST_RETURN_PROBE, PROTOSSBUILD_PYLON,
NEXUSTRAIN_PROBE (TRAIN_INFO[NEXUS][PROBE]), EFFECT_CHRONOBOOSTENERGYCOST; BuffId
CHRONOBOOSTENERGYCOST (the snapshot has own units' `buffs`).
"""

from __future__ import annotations

from copilot.config import RaceConfig
from copilot.races.base import RaceProfile

PROFILE: RaceProfile | None = None
SETTINGS = RaceConfig
