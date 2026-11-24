"""mineout_moves: the copilot's side of a base mined down (scenarios/mineout.py, deviation 161):
the main's need falls, its extra workers move to the natural, none is trained for the main."""

from __future__ import annotations

from copilot.config import Config
from scenarios.mineout import run_part


def run(cfg: Config, **_: object) -> int:
    return run_part(cfg, "mineout_moves", time_limit=TIME_LIMIT_S)


TIME_LIMIT_S = 900
