"""burnysc2 7.3.0 against SC2 5.0.17: ids newer than burnysc2's enums (2026-11-23, deviation 77).

The Protoss session's scenario died at 48 s when a gateway auto-morphed into a warpgate: the
gateway's order had ability 4115, which burnysc2 does not know, and `Unit.orders` looks every
order up in `game_data.abilities[...]` (KeyError). The snapshot now reads orders from the raw
protos (copilot/snapshot.py). What burnysc2 itself parses every step, before our code runs, is
made safe here:

  UpgradeId   GameState builds `{UpgradeId(id) for id in upgrade_ids}` every step: an unknown
              research would raise ValueError and stop the bot
  EffectId    `EffectData.id` converts the raw effect id

`install()` gives those enums a `_missing_` that records the raw value and returns NULL (as
burnysc2 already does for AbilityId and BuffId). The ids seen are reported once each
(`drain_unknown`, telemetry `unknown_ids`), id only.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

UNKNOWN: dict[str, set[int]] = {"upgrade": set(), "effect": set()}
_reported: dict[str, set[int]] = {kind: set() for kind in UNKNOWN}
_installed = False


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
    from sc2.ids.effect_id import EffectId
    from sc2.ids.upgrade_id import UpgradeId

    UpgradeId._missing_ = _fallback("upgrade")  # type: ignore[assignment,method-assign]
    EffectId._missing_ = _fallback("effect")  # type: ignore[assignment,method-assign]
    _installed = True


def note(kind: str, value: int) -> None:
    """An unknown id met elsewhere (the snapshot: abilities in orders, buffs)."""
    UNKNOWN.setdefault(kind, set()).add(value)
    _reported.setdefault(kind, set())


def drain_unknown() -> dict[str, list[int]]:
    """Unknown ids not reported yet, by kind (each id once per process)."""
    out: dict[str, list[int]] = {}
    for kind, ids in UNKNOWN.items():
        new = ids - _reported[kind]
        if new:
            out[kind] = sorted(new)
            _reported[kind] |= new
    return out
