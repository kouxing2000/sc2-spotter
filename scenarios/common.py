"""Helpers shared by the scenarios: finding open ground, spawn points, debug owners; and the
rigs' tools every race's scenarios use (spawning, hits, leases, refusals, the game's own list of
abilities, game data, the on/off plan). The on/off trials themselves: scenarios/trials.py."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from sc2.position import Point2

if TYPE_CHECKING:
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.unit import Unit

    from copilot.bot import CopilotBot


def find_pathable(bot: CopilotBot, near: Point2, max_radius: int = 12) -> Point2:
    """The pathable grid point closest to `near` (rings of growing radius)."""
    if bot.in_pathing_grid(near):
        return near
    for r in range(1, max_radius + 1):
        for i in range(16):
            a = 2 * math.pi * i / 16
            p = Point2((near.x + r * math.cos(a), near.y + r * math.sin(a)))
            if bot.in_map_bounds(p) and bot.in_pathing_grid(p):
                return p
    raise RuntimeError(f"no pathable ground within {max_radius} of {near}")


# The gate runs (no `toward`) were measured with this order: +x, then -x (taken on Simple64).
SPAWN_DIRECTIONS_DEG = (0, 180, 90, 270, 45, 135, 225, 315)
# The drill fans out from `toward` (the map center) so banelings do not come from the base side.
TOWARD_DIRECTIONS_DEG = (0, 45, -45, 90, -90, 135, -135, 180)


def spawn_spot(bot: CopilotBot, center: Point2, gap: float, toward: Point2 | None = None) -> Point2:
    """A point exactly `gap` from center with pathable ground all the way between, so the
    banelings charge straight in (a nudged or walled-off spot changes the test: the first runs'
    "6.0" was really 7.0). Directions are tried from `toward` (or +x) round the compass."""
    base = 0.0
    if toward is not None and toward.distance_to(center) > 0.5:
        base = math.degrees(math.atan2(toward.y - center.y, toward.x - center.x))
    steps = max(2, int(gap / 0.5))
    directions = TOWARD_DIRECTIONS_DEG if toward is not None else SPAWN_DIRECTIONS_DEG
    for offset in directions:
        a = math.radians(base + offset)
        spot = Point2((center.x + gap * math.cos(a), center.y + gap * math.sin(a)))
        line = [
            Point2(
                (
                    center.x + (spot.x - center.x) * i / steps,
                    center.y + (spot.y - center.y) * i / steps,
                )
            )
            for i in range(steps + 1)
        ]
        if all(bot.in_map_bounds(p) and bot.in_pathing_grid(p) for p in line):
            return spot
    raise RuntimeError(f"no open straight line of length {gap} from {center}")


def player(player_id: int) -> Literal[1, 2]:
    """debug_create_unit's owner argument (a 1v1 game has players 1 and 2)."""
    if player_id not in (1, 2):
        raise ValueError(f"player id {player_id} in a 1v1 game")
    return cast(Literal[1, 2], player_id)


def mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


# ------------------------------------------------------------ the rigs' shared tools
# (docs/code-audit.md, the first batch, 2026-11-26: these were scenarios/protoss_rig.py's and
# scenarios/terran_rig.py's, used by every race's scenarios)

ENERGY, LIFE, SHIELDS = 1, 2, 3  # debug_set_unit_value


class Rig(Protocol):
    """A scenario's hooks and its report (scenarios.trials.run_scenario plays one)."""

    finished: bool

    async def on_start(self, bot: CopilotBot) -> None: ...

    async def on_step(self, bot: CopilotBot) -> None: ...

    def report(self, error: str | None) -> dict[str, Any]: ...


async def spawn(
    bot: CopilotBot, type_id: UnitTypeId, at: Point2, count: int = 1, own: bool = True
) -> None:
    owner = player(bot.player_id if own else 3 - bot.player_id)
    await bot.client.debug_create_unit([(type_id, count, at, owner)])


def has_buff(unit: Unit, buff_value: int) -> bool:
    return buff_value in unit._proto.buff_ids  # raw: burnysc2's Unit.buffs fails on newer ids


def vitality(unit: Unit) -> float:
    return float(unit.health + unit.shield)


def life(units: Iterable[Unit]) -> float:
    """Life + shields of the units together (protoss_casts' `life`, refactor batch 2)."""
    return sum(vitality(u) for u in units)


def offset(p: Point2, dx: float, dy: float = 0.0) -> Point2:
    """`p` moved by (dx, dy) (protoss_casts' `offset`, refactor batch 2)."""
    return Point2((p.x + dx, p.y + dy))


# the micro behaviors that would move a trial's units on their own: off in the cast and march
# scenarios (protoss_casts' OFF_BEHAVIORS)
OTHER_MICRO = ("auto_join", "kite", "low_hp_retreat", "blink_back", "unseen_fire")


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
    """The behavior's leases so far (the copilot's stats)."""
    return int(bot.copilot.stats.acquires.get(behavior, 0))


def refusals(bot: CopilotBot, behavior: str) -> dict[str, int]:
    """The game's refusals of this behavior's commands, by result."""
    out = {}
    for key, n in bot.copilot.ledger.stats.refused_by_game.items():
        who, _, result = key.partition("/")
        if who == behavior:
            out[result] = n
    return out


def plan(trials: int, compare: bool, most: int) -> list[bool]:
    """The trials, True = the behavior on: on, off, on, off... with --compare. At most `most` a
    side, so one scenario stays within 3 minutes (Steven, 2026-11-23)."""
    n = max(1, min(trials, most))
    return [True, False] * n if compare else [True] * n


def set_mode(bot: CopilotBot, behavior: str, on: bool) -> None:
    """A macro behavior's mode, auto or off (as `!stim off` would)."""
    bot.copilot.switches.set_mode(behavior, "auto" if on else "off")


async def available(bot: CopilotBot, tags: Iterable[int]) -> dict[int, list[int]]:
    """The abilities the game says each unit can use now (rule 3; raw ids: burnysc2's
    AbilityId fails on ids newer than it)."""
    from s2clientprotocol import query_pb2 as query_pb

    wanted = list(tags)
    if not wanted:
        return {}
    result = await bot.client._execute(
        query=query_pb.RequestQuery(
            abilities=[query_pb.RequestQueryAvailableAbilities(unit_tag=t) for t in wanted],
            ignore_resource_requirements=False,
        )
    )
    return {b.unit_tag: sorted(a.ability_id for a in b.abilities) for b in result.query.abilities}


def weapon_range(bot: CopilotBot, type_id: UnitTypeId) -> float | None:
    """The unit type's longest weapon range in the game data."""
    data = bot.game_data.units.get(type_id.value)
    weapons = list(data._proto.weapons) if data is not None else []
    return max((float(w.range) for w in weapons), default=None)


def effect_radius(bot: CopilotBot, name_part: str) -> dict[str, float]:
    """Effects in the game data whose name has `name_part`: name -> radius."""
    proto = getattr(bot.game_data, "_proto", None)
    effects = list(getattr(proto, "effects", [])) if proto is not None else []
    return {
        e.name: round(float(e.radius), 2) for e in effects if name_part.lower() in e.name.lower()
    }
