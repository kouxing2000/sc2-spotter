"""Shared parts of the Protoss assist scenarios (protoss_shield,
protoss_repower): placing debug buildings, watching own units get hit, buffs from the raw
protos, and the run / report wrapper. Test rig only: it orders the opponent's units (under
debug_control_enemy), never ours (the synthetic human does, as the human would).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Protocol

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import player

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

ENERGY, LIFE, SHIELDS = 1, 2, 3  # debug_set_unit_value


class Rig(Protocol):
    finished: bool

    async def on_start(self, bot: CopilotBot) -> None: ...

    async def on_step(self, bot: CopilotBot) -> None: ...

    def report(self, error: str | None) -> dict[str, Any]: ...


async def spawn(
    bot: CopilotBot, type_id: UnitTypeId, at: Point2, count: int = 1, own: bool = True
) -> None:
    owner = player(bot.player_id if own else 3 - bot.player_id)
    await bot.client.debug_create_unit([(type_id, count, at, owner)])


async def building_spot(
    bot: CopilotBot, type_id: UnitTypeId, near: Point2, max_distance: int = 10
) -> Point2 | None:
    return await bot.find_placement(
        type_id, near=near, max_distance=max_distance, random_alternative=False
    )


def has_buff(unit: Unit, buff_value: int) -> bool:
    return buff_value in unit._proto.buff_ids  # raw: burnysc2's Unit.buffs fails on newer ids


def vitality(unit: Unit) -> float:
    return float(unit.health + unit.shield)


class HitWatch:
    """Life + shields of own units per step: the loop of the first drop (the rig's own,
    independent of the copilot's DamageWatch)."""

    def __init__(self) -> None:
        self.last: dict[int, float] = {}
        self.first_hit: float | None = None  # game time

    def observe(
        self, units: list[Unit], t: float, counts: Callable[[Unit], bool] | None = None
    ) -> bool:
        """`counts`: which hits count (e.g. only with a marine near); None: every one."""
        hit = False
        for u in units:
            before = self.last.get(u.tag)
            value = vitality(u)
            if before is not None and value < before - 0.5 and (counts is None or counts(u)):
                hit = True
            self.last[u.tag] = value
        if hit and self.first_hit is None:
            self.first_hit = t
        return hit


def acquires(bot: CopilotBot, behavior: str) -> int:
    return int(bot.copilot.stats.acquires.get(behavior, 0))


def run_scenario(
    cfg: Config,
    name: str,
    rig: Rig,
    game_limit_s: int,
    overrides: dict[str, Any] | None = None,
    arena_keep: Iterable[str] | None = None,
) -> int:
    """One game, Protoss vs a VeryEasy Zerg on Simple64 without realtime; prints the report.
    `arena_keep`: play it in the arena (scenarios/arena.py) with these macro assists left on; None:
    on the usual map with the bases (protoss_repower: its pylons and buildings)."""
    changes: dict[str, Any] = {
        "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    }
    if overrides:
        changes.update(overrides)
    played = with_overrides(cfg, changes)
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix=f"scenario-{name}",
        scenario=rig if arena_keep is None else arena(rig, keep=arena_keep),
        game_time_limit=game_limit_s,
        random_seed=1,
    )
    results = rig.report(outcome.error)
    results["wall_s"] = outcome.wall_seconds
    results["details"] = str(outcome.run_dir / "scenario.json")
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{name}] result")
    for key, value in results.items():
        if key != "scenario":
            print(f"  {key}: {value}")
    print(flush=True)
    if outcome.error:
        return 1
    return 0 if results.get("verdict") == "PASS" else 1
