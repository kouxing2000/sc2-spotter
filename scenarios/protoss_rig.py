"""Shared parts of the Protoss assist scenarios (protoss_shield, protoss_repower): placing debug
buildings, and the run wrapper for a Protoss game. Test rig only: it orders the opponent's units
(under debug_control_enemy), never ours (the synthetic human does, as the human would).

The tools every race's scenarios use (spawn, HitWatch, Rig, has_buff, vitality, acquires, the
debug value keys) are scenarios/common.py's now, and the run wrapper scenarios/trials.py's (the
code audit's first batch, docs/code-audit.md, 2026-11-26); their old names here stay for the
Protoss scenarios until they move (the second batch).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from copilot.config import Config
from scenarios.common import (  # noqa: F401 (the old names, for the Protoss scenarios)
    ENERGY,
    LIFE,
    SHIELDS,
    HitWatch,
    Rig,
    acquires,
    has_buff,
    spawn,
    vitality,
)
from scenarios.trials import ArenaSetup, versus
from scenarios.trials import run_scenario as run_game

if TYPE_CHECKING:
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    from copilot.bot import CopilotBot


async def building_spot(
    bot: CopilotBot, type_id: UnitTypeId, near: Point2, max_distance: int = 10
) -> Point2 | None:
    return await bot.find_placement(
        type_id, near=near, max_distance=max_distance, random_alternative=False
    )


def run_scenario(
    cfg: Config,
    name: str,
    rig: Rig,
    game_limit_s: int,
    overrides: dict[str, Any] | None = None,
    arena_keep: Iterable[str] | None = None,
) -> int:
    """One game, Protoss vs a VeryEasy Zerg on Simple64 without realtime (scenarios/trials.py's
    run_scenario). `arena_keep`: played in the arena (scenarios/arena.py) with these macro
    assists left on; None: on the usual map with the bases (protoss_repower: its pylons and
    buildings)."""
    changes: dict[str, Any] = versus("protoss")
    if overrides:
        changes.update(overrides)
    arena = None if arena_keep is None else ArenaSetup()
    return run_game(cfg, name, rig, game_limit_s, changes, arena=arena, keep=arena_keep or ())
