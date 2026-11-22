"""auto_supply: build a supply depot before supply runs out (Steven: "avoid life limit").

Trigger (all of them): supply_cap < 200; supply_left <= `early_supply_left` (3) while supply_cap is
below `late_from_cap`, else <= `late_supply_left` (6) (section 8's supply_soon thresholds); no
depot under construction or ordered; minerals >= `min_minerals` (100); a placement is known.

Placement: the bot (copilot/bot.py) answers `placement_wanted` with burnysc2's `find_placement`
near the main base, `base_offset` from the start location away from both the ramp and the
mineral line; it is an awaited query, so it runs outside the pipeline and only when wanted.

The lease takes a mining SCV (not carrying, if possible) nearest the spot and sends one
TERRANBUILD_SUPPLYDEPOT. It ends as soon as the SCV is constructing (a Terran SCV builds for the
whole build time, much longer than a lease), with restore "keep"; when the depot is done the SCV
goes idle and idle_worker sends it back to mining.
remind mode: the "supply_blocked" line at 0 supply left, "supply_soon" at the threshold
(section 8's wording, in config/messages.zh.yaml).
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoSupplyConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.snapshot import Point, Snapshot, UnitView, distance

TERRANBUILD_SUPPLYDEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
GATHERING = frozenset({AbilityId.HARVEST_GATHER_SCV.value, AbilityId.HARVEST_RETURN_SCV.value})
DEPOTS = frozenset({"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED"})
ORDER_SETTLE_S = 2.0  # a just-sent build order counts as "in progress" this long


class AutoSupply(MacroBase):
    id = "auto_supply"

    def __init__(self, cfg: AutoSupplyConfig) -> None:
        super().__init__(cfg)
        self.supply = cfg
        self.placement: Point | None = None  # filled in by the bot
        self.placement_wanted = False
        self._ordered_loop: int | None = None

    def threshold(self, snap: Snapshot) -> int:
        if snap.supply_cap < self.supply.late_from_cap:
            return self.supply.early_supply_left
        return self.supply.late_supply_left

    def in_progress(self, snap: Snapshot) -> bool:
        if self._ordered_loop is not None:
            if snap.loop - self._ordered_loop < seconds_to_loops(ORDER_SETTLE_S):
                return True
            self._ordered_loop = None
        for u in snap.own.values():
            if u.type_name in DEPOTS and u.build_progress < 1.0:
                return True
            if u.order is not None and u.order.ability_id == TERRANBUILD_SUPPLYDEPOT:
                return True
        return False

    def needed(self, snap: Snapshot) -> bool:
        return (
            snap.supply_cap < 200
            and snap.supply_left <= self.threshold(snap)
            and not self.in_progress(snap)
        )

    def builder(self, snap: Snapshot, spot: Point) -> UnitView | None:
        mining = [u for u in self.workers(snap) if u.order and u.order.ability_id in GATHERING]
        empty = [u for u in mining if not u.is_carrying]
        pool = empty or mining
        return min(pool, key=lambda u: distance(u.position, spot)) if pool else None

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        if not self.needed(snap) or snap.minerals < self.supply.min_minerals:
            self.placement_wanted = False
            return []
        if self.placement is None:
            self.placement_wanted = True
            return []
        unit = self.builder(snap, self.placement)
        if unit is None:
            return []
        left = snap.supply_left
        return [self.request(unit.tag, reason=f"supply {left:.0f} left, depot at {self.placement}")]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None or self.placement is None:
            return None
        spot, self.placement = self.placement, None  # used once; find a fresh one next time
        self._ordered_loop = snap.loop
        self.placement_wanted = False
        return Command(TERRANBUILD_SUPPLYDEPOT, target_point=spot)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step and unit.is_constructing

    def remind(self, snap: Snapshot) -> str | None:
        if snap.supply_cap >= 200 or self.in_progress(snap):
            return None
        if snap.supply_left <= 0:
            return self.reminder("supply_blocked", snap, self.supply.blocked_cooldown_s)
        if snap.supply_left <= self.threshold(snap):
            return self.reminder("supply_soon", snap)
        return None
