"""burnysc2 7.3.0 against SC2 5.0.17: ids newer than burnysc2's enums (2026-11-23, deviation 77).

The Protoss session's scenario died at 48 s when a gateway auto-morphed into a warpgate: the
gateway's order had ability 4115, which burnysc2 does not know, and `Unit.orders` looks every
order up in `game_data.abilities[...]` (KeyError). The snapshot now reads orders from the raw
protos (copilot/snapshot.py). What burnysc2 itself parses every step, before our code runs, is
made safe here:

  UpgradeId   GameState builds `{UpgradeId(id) for id in upgrade_ids}` every step: an unknown
              research would raise ValueError and stop the bot
  EffectId    `EffectData.id` converts the raw effect id
  UnitTypeId  `Unit.type_id` is `UnitTypeId(proto.unit_type)`, and burnysc2 reads it for every
              own unit every step (`_prepare_units`, its unit-created and type-changed events),
              before our code runs; ours and the rig's code read it too. SC2 5.0.17 has types
              burnysc2 7.3.0 lacks: spike S8 died on a Battle.net map with "2009 is not a valid
              UnitTypeId" (XELNAGATOWERRANGEINDICATORDUMMY; INFESTORWEAPON 2008 and others in
              Phase 1's id diff). Deviation 107.
  Unit._type_data  `game_data.units[unit_type]`; burnysc2 keeps only the game's "available"
              types there, so a dummy type may be missing too (KeyError in is_structure, also
              in burnysc2's `_prepare_units`)

`install()` gives UpgradeId and EffectId a `_missing_` that records the raw value and returns
NULL (as burnysc2 already does for AbilityId and BuffId). UnitTypeId's `_missing_` returns a
pseudo-member that keeps the number, named UNKNOWN_<id> (one per id, so `is` and == hold), and a
unit type the game data lacks gets an inert stand-in (no attributes, weapons or speed: not a
structure, cannot attack, does not move). The snapshot leaves such units out (`unknown_unit`), so
no behavior counts, leases or targets them. The ids seen are reported once each
(`drain_unknown`, telemetry `unknown_ids`), id only.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

UNKNOWN: dict[str, set[int]] = {"upgrade": set(), "effect": set(), "unit": set()}
_reported: dict[str, set[int]] = {kind: set() for kind in UNKNOWN}
_installed = False
UNKNOWN_UNIT = "UNKNOWN_"  # the name of a unit type burnysc2 does not know: UNKNOWN_2009


def unknown_unit(type_name: str) -> bool:
    """A unit type burnysc2 does not know (its name from `UnitTypeId._missing_` below)."""
    return type_name.startswith(UNKNOWN_UNIT)


def _unit_missing(cls: type[Enum], value: object) -> Enum:
    """A UnitTypeId for a number burnysc2 lacks: one pseudo-member per number, kept in the
    value map (not in the members, so names in config still have to be real ones)."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{value!r} is not a valid {cls.__name__}")
    UNKNOWN.setdefault("unit", set()).add(value)
    member = cls._value2member_map_.get(value)
    if member is None:
        member = object.__new__(cls)
        member._name_ = f"{UNKNOWN_UNIT}{value}"
        member._value_ = value
        cls._value2member_map_[value] = member
    return member


def _stand_in_type_data(game_data: Any, unit_type: int) -> Any:
    """burnysc2 UnitTypeData for a type the game data lacks: no attributes, weapons, speed
    or cost (so not a structure, cannot attack, does not move)."""
    from s2clientprotocol import data_pb2
    from sc2.game_data import UnitTypeData

    proto = data_pb2.UnitTypeData(unit_id=unit_type, name=f"{UNKNOWN_UNIT}{unit_type}")
    return UnitTypeData(game_data, proto)


def _safe_type_data(self: Any) -> Any:
    """Unit._type_data that does not raise KeyError for a type the game data lacks."""
    game_data = self._bot_object.game_data
    unit_type = self._proto.unit_type
    data = game_data.units.get(unit_type)
    if data is None:
        UNKNOWN.setdefault("unit", set()).add(unit_type)
        data = game_data.units[unit_type] = _stand_in_type_data(game_data, unit_type)
    return data


def _fallback(kind: str) -> Any:
    def missing(cls: type[Enum], value: object) -> Enum:
        if isinstance(value, int):
            UNKNOWN[kind].add(value)
            return cls["NULL"]
        raise ValueError(f"{value!r} is not a valid {cls.__name__}")

    return classmethod(missing)


def install() -> None:
    """Idempotent; called by CopilotBot before the game starts."""
    global _installed
    if _installed:
        return
    from functools import cached_property

    from sc2.ids.effect_id import EffectId
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId
    from sc2.unit import Unit

    UpgradeId._missing_ = _fallback("upgrade")  # type: ignore[assignment,method-assign]
    EffectId._missing_ = _fallback("effect")  # type: ignore[assignment,method-assign]
    UnitTypeId._missing_ = classmethod(_unit_missing)  # type: ignore[assignment,method-assign]
    safe = cached_property(_safe_type_data)
    safe.__set_name__(Unit, "_type_data")
    Unit._type_data = safe  # type: ignore[method-assign,assignment]
    _installed = True


def note(kind: str, value: int) -> None:
    """An unknown id met elsewhere (the snapshot: abilities in orders, buffs)."""
    UNKNOWN.setdefault(kind, set()).add(value)
    _reported.setdefault(kind, set())


def drain_unknown() -> dict[str, list[int]]:
    """Unknown ids not reported yet, by kind (each id once per process)."""
    out: dict[str, list[int]] = {}
    for kind, ids in UNKNOWN.items():
        reported = _reported.setdefault(kind, set())
        new = ids - reported
        if new:
            out[kind] = sorted(new)
            reported |= new
    return out
