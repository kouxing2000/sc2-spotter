"""The coach's supply rules: blocked, soon, the money for it taken (section 8).

Each function is the body of a Coach method of the same rule (Coach keeps a one-line forward, so
a race coach can override it).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.snapshot import Snapshot

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys


def supply_blocked(coach: Coach, snap: Snapshot) -> Line | None:
    if 0 < snap.supply_cap < 200 and snap.supply_left <= 0:
        return coach.messages.reminder("supply_blocked"), None
    return None


def supply_threshold(coach: Coach, snap: Snapshot) -> int:
    """supply_soon's: early_supply_left in the opening, late_supply_left after it; after
    it also auto_supply's look ahead (`supply_ahead`, the pipeline gives it: the rate x
    the lead + margin), so the line comes in time for a depot at that rate (round 2,
    2026-11-25: said at 6 left while supply rose 0.4 a second, blocked 8 s; deviation
    171). The opening ends for good once the cap got there (`supply_opening`)."""
    c = coach.cfg.supply_soon
    if coach.supply_opening is not None:
        opening = coach.supply_opening(snap)
    else:
        opening = snap.supply_cap < c.late_from_cap
    if opening:
        return c.early_supply_left
    ahead = coach.supply_ahead(snap) if coach.supply_ahead is not None else 0
    return max(c.late_supply_left, ahead)


def provider_on_the_way(coach: Coach, snap: Snapshot) -> bool:
    creation = {
        coach.facts.creation[p] for p in coach._supply_providers if p in coach.facts.creation
    }
    for u in snap.own.values():
        if u.type_name in coach._providers and u.build_progress < 1.0:
            return True
        if any(o.ability_id in creation for o in u.orders):
            return True
    return False


def supply_soon(coach: Coach, snap: Snapshot) -> Line | None:
    if not 0 < snap.supply_cap < 200 or snap.supply_left <= 0:
        return None  # blocked is supply_blocked's
    if snap.supply_left > coach.supply_threshold(snap) or coach.provider_on_the_way(snap):
        return None
    return coach.messages.reminder("supply_soon"), None


def money_taken(coach: Coach, snap: Snapshot) -> Line | None:
    """Held money spent by you, supply soon: build the supply building first."""
    short = coach.money_short
    if short is None:
        return None
    occasion, item = short
    c = coach.cfg.money_taken
    said, last = coach.said_log.times("money", occasion), coach.said_log.last("money", occasion)
    if said > c.max_repeats or snap.time - last < c.repeat_after_s:
        return None
    name = coach.messages.unit_name(item)
    return coach.messages.reminder("money_taken").format(name=name), coach.hotkeys.get(item)
