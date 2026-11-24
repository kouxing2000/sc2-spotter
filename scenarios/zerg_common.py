"""Helpers the Zerg scenarios share (scenarios/zerg_*.py).

Orders are read from the raw protos, not burnysc2's `Unit.orders`: that looks every order up in
its ability table and raises on ids newer than burnysc2 7.3 (the Protoss session's warpgate
morph, 4115; a Zerg morph may have one too). The copilot's snapshot does the same (38da8d4).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sc2.position import Point2

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot


def natural(bot: CopilotBot) -> Point2:
    """The expansion nearest to the start location (not the start itself)."""
    start = bot.start_location
    # burnysc2's cached property hides the element type from mypy: list[Point2]
    every = cast(list[Point2], bot.expansion_locations_list)
    spots = [p for p in every if p.distance_to(start) > 5]
    return min(spots, key=lambda p: p.distance_to(start))


def order_ids(unit: Unit) -> list[int]:
    """The unit's orders as raw ability ids, first order first."""
    return [o.ability_id for o in unit._proto.orders]


def first_target_point(unit: Unit) -> Point2 | None:
    """The target point of the unit's first order, if it has one."""
    orders = unit._proto.orders
    if not orders or not orders[0].HasField("target_world_space_pos"):
        return None
    p = orders[0].target_world_space_pos
    return Point2((p.x, p.y))
