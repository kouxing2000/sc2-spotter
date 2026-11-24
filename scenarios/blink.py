"""blink: a hurt, shieldless stalker under attack blinks back (blink_back's scenario, rule 7).

The trial is `scenarios/lowhp.py` with stalkers; the game is played as Protoss.
"""

from __future__ import annotations

from copilot.config import Config
from scenarios.lowhp import run_mode


def run(cfg: Config, *, trials: int, **_: object) -> int:
    return run_mode(cfg, "blink", trials)
