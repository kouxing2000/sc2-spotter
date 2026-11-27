"""zerg_lurker: what the lurker's burrow is worth (the shared auto_deploy's lurker row,
docs/races/zerg.md Z42). Two lurkers stand, eight marines charge from 14 away; --compare:
auto_deploy on and off in turn (off, nobody burrows them: up, a lurker has no weapon).
scenarios/zerg_fight.py runs it."""

from __future__ import annotations

from copilot.config import Config
from scenarios.zerg_fight import LURKER, FightSpec, fight_spec, run_fight


def spec(cfg: Config, *, compare: bool = False, **_: object) -> FightSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return fight_spec(LURKER, compare)


def run(cfg: Config, *, compare: bool = False, **_: object) -> int:
    return run_fight(cfg, LURKER, compare)
