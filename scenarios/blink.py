"""blink: a hurt, shieldless stalker under attack blinks back (blink_back's scenario, rule 7).

The trial is `scenarios/lowhp.py` with stalkers; the game is played as Protoss. --compare:
blink_back on and off, as lowhp's.
"""

from __future__ import annotations

from copilot.config import Config
from scenarios.lowhp import LowHpSpec, run_mode


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> LowHpSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return LowHpSpec("blink", trials, compare)


def run(cfg: Config, *, trials: int, compare: bool = False, **_: object) -> int:
    return run_mode(cfg, "blink", trials, compare)
