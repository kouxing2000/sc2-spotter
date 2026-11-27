"""zerg_lowhp: a hurt roach under attack backs off (low_hp_retreat with a Zerg army).

The trial is `scenarios/lowhp.py` (5 own units, one hurt to 30 %, 3 enemy marines attack-moving
at them), played as Zerg with roaches: a roach has ground range 4 (game data), so it is one of
low_hp_retreat's ranged units (`min_range` 4). The whole Zerg copilot runs alongside it (drones,
overlords, inject), as in a real game. Pass: as lowhp, in every trial the roach was taken by
low_hp_retreat, ended further from the enemy than it started, within max_duration_s.
"""

from __future__ import annotations

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios import lowhp

MODE = "zerg_lowhp"


def spec(cfg: Config, *, trials: int = 1, **_: object) -> lowhp.LowHpSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    # lowhp's table of modes: own unit, expected behavior, race (added here, not in lowhp.py)
    lowhp.MODES.setdefault(MODE, (UnitTypeId.ROACH, "low_hp_retreat", "zerg"))
    return lowhp.LowHpSpec(MODE, trials, False)


def run(cfg: Config, *, trials: int, **_: object) -> int:
    lowhp.MODES.setdefault(MODE, (UnitTypeId.ROACH, "low_hp_retreat", "zerg"))
    return lowhp.run_mode(cfg, MODE, trials)
