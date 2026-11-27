"""zerg_bile: auto_bile's fight (scenarios/zerg_fight.py BILE; docs/races/zerg.md).
--compare: the behavior on and off in turn, the same fight."""

from __future__ import annotations

from copilot.config import Config
from scenarios.zerg_fight import BILE, run_fight


def run(cfg: Config, *, compare: bool = False, **_: object) -> int:
    return run_fight(cfg, BILE, compare)
