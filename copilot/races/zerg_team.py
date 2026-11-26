"""Team games for the Zerg code (Steven, 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4",
"start 2 v2 is fine"; Z33): who is an ally, where the enemies may start.

burnysc2 keeps no list of allies: an ally's units are in `bot.all_units` with alliance 2
(s2clientprotocol Alliance.Ally), and in neither the copilot's own units nor its enemies (the
snapshot takes all_own_units and enemy_units), so they never count as threats. Its
`enemy_start_locations` is every start location but ours: in a team game the ally's too. The
ally's start is the one with an ally's townhall near it (allies see each other's bases from the
start in a melee team game); until one is seen, every other start may be an enemy's.

auto_creep (its geography: a front toward each enemy start, a base nearer an enemy start is
not a goal, a base an ally has taken is not one either, an ally's building is kept off like
yours) and the coach (a free base for a hatchery: not an ally's, not nearer an enemy start)
read these in their bot_query. Phase 1's shared helpers can replace these once merged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from copilot.snapshot import Point, distance

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

ALLY = 2  # Unit.alliance of an ally's unit (1 yours, 3 neutral, 4 an enemy's)
ALLY_START_WITHIN = 15.0  # a start location with an ally's townhall this close is the ally's
# every race's townhalls: an ally's or an enemy's base is taken
TOWNHALLS = frozenset(
    {
        "COMMANDCENTER",
        "COMMANDCENTERFLYING",
        "ORBITALCOMMAND",
        "ORBITALCOMMANDFLYING",
        "PLANETARYFORTRESS",
        "NEXUS",
        "HATCHERY",
        "LAIR",
        "HIVE",
    }
)


def point(p: Any) -> Point:
    return (float(p.x), float(p.y))


def ally_units(bot: BotAI) -> list[Any]:
    """The allies' units and buildings (none in a 1v1, nor from a bot stub without units)."""
    return [u for u in getattr(bot, "all_units", ()) if u.alliance == ALLY]


def ally_halls(bot: BotAI) -> list[Point]:
    """Where the allies' townhalls stand."""
    return [point(u.position) for u in ally_units(bot) if u.type_id.name in TOWNHALLS]


def ally_buildings(bot: BotAI) -> list[tuple[Point, float]]:
    """The allies' buildings: (center, radius), kept off as your own (auto_creep)."""
    return [(point(u.position), float(u.radius)) for u in ally_units(bot) if u.is_structure]


def enemy_starts(starts: list[Point], allied: list[Point]) -> list[Point]:
    """The start locations an enemy may have: every other one (burnysc2's
    enemy_start_locations), less those with an ally's townhall within ALLY_START_WITHIN."""
    return [s for s in starts if all(distance(s, a) > ALLY_START_WITHIN for a in allied)]


def nearest(p: Point, points: list[Point] | tuple[Point, ...]) -> Point | None:
    return min(points, key=lambda q: distance(p, q)) if points else None
