"""The coach's economy forecasts: gas soon, the production rate, what waits on gas, the supply an
idle burst would take, the army's gas a second (auto_gas and auto_supply read them through
Coach; the code audit's first batch).

Each function is the body of a Coach method of the same rule (Coach keeps a one-line forward, so
a race coach can override it).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from copilot.snapshot import Snapshot

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys


@dataclass(frozen=True)
class GasSoon:
    """The gas the build wants soon (auto_gas, deviation 163): each of its steps within the
    window with when it is wanted, and what the army mix's production buildings spend."""

    # (wanted in s, 0: due now; gas; ASCII label), soonest first
    items: tuple[tuple[float, int, str], ...]
    army_per_s: float  # the army mix: gas a second of the production buildings
    window_s: float

    @property
    def gas(self) -> int:
        """In all over the window."""
        return sum(g for _, g, _ in self.items) + round(self.army_per_s * self.window_s)


def gas_soon(coach: Coach, snap: Snapshot, window_s: float, supply_rate: float) -> GasSoon | None:
    """What the build wants within `window_s`, gas only (buildings, units, morphs and
    upgrades, the costs from the game data), each step with when it is wanted: a step by
    time at its time, a step by supply when the supply gets there at `supply_rate` a
    second; a step already due is wanted now (0). Plus the army mix's production. None
    without a build or once every step is done (auto_gas then keeps 3 a gas building)."""
    tracker = coach.tracker
    if tracker is None:
        return None
    left = [s for s in tracker.order.steps if s.index not in tracker.done]
    if not left:
        return None
    items = []
    for step in left:
        cost = coach.facts.costs.get(step.item, (0, 0))[1]
        if cost <= 0:
            continue
        if step.supply is not None:
            short = step.supply - snap.supply_used
            when = 0.0 if short <= 0 else short / supply_rate if supply_rate > 0 else 1e9
        else:
            when = max(0.0, (step.time_s or 0.0) - snap.time)
        if when <= window_s:
            items.append((round(when, 1), cost, step.label))
    items.sort(key=lambda i: i[0])
    return GasSoon(tuple(items), coach.army_gas_per_s(snap), window_s)


def production_rate(coach: Coach, snap: Snapshot) -> float:
    """Supply a second the production buildings take while they keep making what they
    make now (auto_supply's look ahead, deviation 169): for each finished building's
    units in production (two at a building with a reactor, else one; queued ones come
    after), its supply over its build time (the game data). Eggs and cocoons are not
    buildings: larva production is not counted. A Terran game at 4:50 (simtest
    2026-11-24) went 48 -> 53 of 54 in 5 s; the supply seen rising over the last 10-30 s
    said 0.2 a second, too late for a 21 s depot."""
    facts = coach.facts
    made = {ability: unit for unit, ability in facts.creation.items()}
    rate = 0.0
    for u in snap.own.values():
        if not u.is_structure or u.build_progress < 1.0 or not u.orders:
            continue
        slots = 2 if u.addon == "REACTOR" else 1
        for order in u.orders[:slots]:
            unit = made.get(order.ability_id)
            if unit is None:
                continue
            supply, seconds = facts.supply.get(unit, 0.0), facts.times.get(unit, 0.0)
            if supply > 0 and seconds > 0:
                rate += supply / seconds
    return rate


def gas_wait(coach: Coach, snap: Snapshot) -> tuple[bool, str | None]:
    """auto_gas's signal (Steven, 2026-11-24: "如果发现气矿总是不够用的, 就多拖; 如果发现气
    满了用不了了, 就少拖"; deviation 163). (anything to watch, what waits on gas now):
    watched while the build has a step left that costs gas, or the army mix has a unit
    that does. Waiting: the build's current step is due, or an army mix unit (the biggest
    share first) can be made now by a finished producer (its tech lab, its required
    building), and the minerals would pay for it but the gas would not. Its ASCII label."""
    costs = coach.facts.costs
    tracker, status = coach.tracker, coach.status
    left = (
        [st for st in tracker.order.steps if st.index not in tracker.done]
        if tracker is not None
        else []
    )
    by_share = sorted(coach.army, key=lambda u: -coach.army[u])
    army = [u for u in by_share if costs.get(u, (0, 0))[1] > 0]
    watched = bool(army) or any(costs.get(st.item, (0, 0))[1] > 0 for st in left)
    if not watched:
        return False, None
    step = status.current if status is not None and status.due else None
    if step is not None and step.index not in (tracker.done if tracker else set()):
        minerals, gas = costs.get(step.item, (0, 0))
        if gas > 0 and snap.minerals >= minerals and snap.vespene < gas:
            return True, step.label
    for unit in army:
        minerals, gas = costs[unit]
        if snap.minerals >= minerals and snap.vespene < gas and coach._can_make(unit, snap):
            return True, coach.label(unit)
    return True, None


def producer_ready(coach: Coach, unit: str, snap: Snapshot) -> bool:
    """A finished producer of `unit` (its tech lab where one is needed) and the building it
    requires (e.g. a roach warren)."""
    have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}
    for u in snap.own.values():
        table = coach.trains.get(u.type_name)
        if table is None or unit not in table or u.build_progress < 1.0 or u.is_flying:
            continue
        row = table[unit]
        if row.techlab and u.addon != "TECHLAB":
            continue
        if row.requires is None or row.requires in have:
            return True
    return False


def idle_burst(coach: Coach, snap: Snapshot) -> float:
    """Supply the idle production buildings could start right now with the money banked
    (auto_supply's look ahead, deviation 172): each finished building's free slots (two at
    a reactor, one otherwise, less what it makes now) take its cheapest unit it can make
    (its tech lab, its required building: the game data's cost and supply), cheapest
    first, while the minerals and gas last. Round 3, 2026-11-25: 79/93 with 320 minerals
    and the barracks idle, then 80 -> 86 in 5 s when the money came; the rate seen said
    0.2 a second, and the depot went out 6 s late."""
    costs, supply = coach.facts.costs, coach.facts.supply
    have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}
    picks: list[tuple[int, int, float]] = []  # (minerals, gas, supply) one per free slot
    for u in snap.own.values():
        table = coach.trains.get(u.type_name)
        if table is None or u.build_progress < 1.0 or u.is_flying:
            continue
        free = (2 if u.addon == "REACTOR" else 1) - len(u.orders)
        if free <= 0:
            continue
        options = [
            (*costs[name], supply[name])
            for name, row in table.items()
            if name in costs
            and supply.get(name, 0.0) > 0
            and (not row.techlab or u.addon == "TECHLAB")
            and (row.requires is None or row.requires in have)
        ]
        if options:
            picks += [min(options)] * free
    minerals, gas, total = snap.minerals, snap.vespene, 0.0
    for m, g, food in sorted(picks):
        if m > minerals or g > gas:
            continue
        minerals, gas, total = minerals - m, gas - g, total + food
    return total


def army_gas_per_s(coach: Coach, snap: Snapshot) -> float:
    """Gas a second the army mix would take: each finished production building that can
    make one of its units (a tech lab where one is needed) makes them by their shares, one
    at a time, at the game data's build time. Larva (Zerg) are left out: their army comes
    in bursts the build's steps already name, and most larva become drones early on."""
    if not coach.army:
        return 0.0
    costs, times = coach.facts.costs, coach.facts.times
    total = 0.0
    for u in snap.own.values():
        table = coach.trains.get(u.type_name)
        if table is None or u.type_name == "LARVA" or u.build_progress < 1.0 or u.is_flying:
            continue
        options = [
            (share, costs[unit][1] / times[unit])
            for unit, share in coach.army.items()
            if unit in table
            and unit in costs
            and times.get(unit, 0.0) > 0
            and (not table[unit].techlab or u.addon == "TECHLAB")
        ]
        weight = sum(share for share, _ in options)
        if weight > 0:
            total += sum(share * rate for share, rate in options) / weight
    return total
