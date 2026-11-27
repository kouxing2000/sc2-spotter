"""Helpers the Zerg scenarios share (scenarios/zerg_*.py).

Orders are read from the raw protos, not burnysc2's `Unit.orders`: that looks every order up in
its ability table and raises on ids newer than burnysc2 7.3 (the Protoss session's warpgate
morph, 4115; a Zerg morph may have one too). The copilot's snapshot does the same (38da8d4).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

# The zergling's baneling morph by its name in SC2's data. In 5.0.17 it is 4124 (found by the
# scenario baneling_morph, since replaced by zerg_morphs' BANELING row; Z26, Z27): burnysc2's
# enum calls 4124 MOTHERSHIPCLOAK_ORACLECLOAKFIELD and names 4121 MORPHTOBANELING_BANELING
# (its ids are another build's: 4121 is an observer's morph here), and the game data still
# gives 80 (MorphZerglingToBaneling) as the BANELING's creation ability, not available: SC2
# answers NotSupported to 80 and 4121, with no action error.
BANELING_MORPH = "MorphToBaneling"
# the probes' (zerg_morphs, drone_count): the plain commands every unit lists
PLAIN = frozenset({1, 4, 16, 17, 18, 23})  # smart, stop, move, patrol, hold, attack
# The micro behaviors a Zerg scenario switches off besides the rig's `quiet` (scenarios/trials.py:
# every macro mode and the coach off): they would move the units the scenario measures
MICRO_OFF = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back", "auto_join", "kite")
# the probes' config: the copilot stays out of it (its macro would spend the bank, its micro
# move the units)
ASSISTS_OFF: dict[str, Any] = {
    "macro": {
        k: {"mode": "off"} for k in ("auto_worker", "auto_supply", "idle_worker", "auto_gas")
    },
    "races": {
        "zerg": {
            k: {"mode": "off"}
            for k in (
                "auto_inject",
                "auto_queens",
                "auto_creep",
                "auto_transfuse",
                "auto_bile",
            )
        }
    },
    "behaviors": {
        k: {"enabled": False}
        for k in (
            "effect_dodge",
            "baneling_split",
            "low_hp_retreat",
            "blink_back",
            "auto_join",
            "kite",
        )
    },
    "coach": {"enabled": False},
}
_MORPHS: dict[int, tuple[Any, AbilityId]] = {}  # id(game data) -> (it, the morph): once a game


def ability_name(raw: int) -> str:
    """burnysc2's name for a raw ability id (another build's for some: 4124 is called
    MOTHERSHIPCLOAK_ORACLECLOAKFIELD), or "unknown N"."""
    try:
        return AbilityId(raw).name
    except ValueError:
        return f"unknown {raw}"


def baneling_morph(bot: CopilotBot) -> AbilityId:
    """The ability that morphs a zergling into a baneling in this SC2 (rule 3: from the game
    data): the available one named BANELING_MORPH, else the BANELING's creation ability if it
    is available, else burnysc2's table. One command on the zergling, no target; it becomes a
    BANELINGCOCOON (same tag) carrying this order, a BANELING 14 s later; 25/25, no supply."""
    data = bot.game_data
    cached = _MORPHS.get(id(data))
    if cached is not None and cached[0] is data:
        return cached[1]
    named = sorted(
        raw
        for raw, a in data.abilities.items()
        if a._proto.available and a._proto.link_name == BANELING_MORPH
    )
    unit = data.units.get(UnitTypeId.BANELING.value)
    made = unit.creation_ability if unit is not None else None
    if named:
        found = AbilityId(named[0])
    elif made is not None and made._proto.available:
        found = made.exact_id
    else:
        found = AbilityId.MORPHTOBANELING_BANELING
    _MORPHS[id(data)] = (data, found)  # holding it: its id is not reused while cached
    return found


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
