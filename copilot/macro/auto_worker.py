"""auto_worker: an idle townhall trains an SCV, up to the worker target (Steven, 2026-11-22, after
game 3: the command center sat idle, 20 "补农民" reminders; he chose "Auto SCV production").

Trigger: a finished townhall (command center, orbital, planetary fortress), not flying, with no
orders for `idle_s`; fewer SCVs (alive plus in production) than the target, the same rule as
the coach's worker_idle (`per_base` 16 per finished townhall + `per_gas` 3 per finished
refinery, at most `max_workers` 70); minerals >= the SCV's cost (`min_minerals`, 50) for each
one ordered this step, after what the other macro behaviors hold this step (Budget: a depot
first); supply left >= 1.

The lease is on the townhall itself (the only behavior that leases a building, `structures`);
one train command (the ability from burnysc2's TRAIN_INFO), done on the next step, restore
"keep". One SCV at a time and nothing queued: no minerals are locked up in a queue, and the
human can still queue an orbital or planetary upgrade behind it. A townhall the human ordered
within `min_human_quiet_ms` is left alone (rule 4), e.g. one he just cancelled.
remind mode: auto_worker says nothing itself; the coach's worker_idle speaks whenever
auto_worker is not on auto (as with auto_supply and supply_soon).
The townhalls that train the worker and the gas buildings are the race's
(`worker_trainers`, `gas_buildings`); a race without such townhalls (Zerg: larva) writes its
own auto_worker.
"""

from __future__ import annotations

from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import AutoWorkerConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView


def train_ability(townhall: str, worker: str) -> int | None:
    info = TRAIN_INFO.get(UnitTypeId[townhall], {}).get(UnitTypeId[worker])
    return info["ability"].value if info is not None else None  # type: ignore[union-attr]


class AutoWorker(MacroBase):
    id = "auto_worker"
    structures = True  # it leases townhalls

    def __init__(self, cfg: AutoWorkerConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.worker_cfg = cfg
        self.gas_buildings = race.gas_buildings
        self.idle_loops = seconds_to_loops(cfg.idle_s)
        self.idle_since: dict[int, int] = {}
        self.trains = {
            t: a
            for t in sorted(race.worker_trainers)
            if (a := train_ability(t, race.worker)) is not None
        }
        self._train_ids = set(self.trains.values())

    def halls(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.trains and u.build_progress >= 1.0 and not u.is_flying
        ]

    def has_room(self, hall: UnitView, snap: Snapshot) -> bool:
        """Fewer mineral workers than the base needs (SC2's ideal, less when running dry)."""
        return hall.assigned_harvesters < self.bases.need(snap, hall)

    def target(self, snap: Snapshot) -> int:
        """The townhalls' and refineries' ideal_harvesters (0 once mined out), a drying base
        counted at its need (one worker per idle_worker.minerals_per_worker minerals left,
        copilot/macro/bases.py: Steven, 2026-11-24, "不用补过多的农民"). per_base / per_gas
        only when the game gives none of that: SC2's ideal is 0 everywhere and no mineral
        field is known (tests). A mined-out base counts 0, its need 0 too (deviation 160)."""
        c, gas = self.worker_cfg, self.gas_buildings
        need = reported = 0
        for u in snap.own.values():
            if u.build_progress < 1.0:
                continue
            if u.type_name in self.trains:
                need += self.bases.need_ahead(snap, u)  # what the drying bases will not free
                reported += u.ideal_harvesters
            elif u.type_name in gas:
                need += self.gas_count(u, snap)  # auto_gas's plan: fewer when gas is plenty
                reported += u.ideal_harvesters
        if reported > 0 or snap.mineral_fields:
            return min(c.max_workers, need)
        gases = sum(1 for u in snap.own.values() if u.type_name in gas and u.build_progress >= 1.0)
        return min(c.max_workers, c.per_base * len(self.halls(snap)) + c.per_gas * gases)

    def worker_count(self, snap: Snapshot) -> int:
        """Workers alive plus in production. A worker inside a gas building is not in the
        observation (protoss_build 2026-11-24: 2-3 of the 8 on gas at any moment, and 43
        probes trained for a target of 41): SC2's own worker supply (`food_workers`, without
        the ones in production) counts it, so the larger of the two (deviation 105)."""
        seen = sum(
            1 for u in snap.own.values() if u.type_name in self.unit_types and snap.alive(u.tag)
        )
        alive = max(seen, int(snap.supply_workers))
        training = sum(
            1 for u in snap.own.values() for o in u.orders if o.ability_id in self._train_ids
        )
        return alive + training

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        halls = self.halls(snap)
        idle = {h.tag for h in halls if not h.orders}
        self.idle_since = {t: self.idle_since.get(t, snap.loop) for t in idle}
        if snap.supply_left < 1:
            return []
        missing = self.target(snap) - self.worker_count(snap)
        cost = max(1, self.worker_cfg.min_minerals)
        affordable = self.budget.left(snap, self.id)[0] // cost  # after auto_supply's (Budget)
        # A townhall whose base has room trains first (Steven, 2026-11-23, "27/16 workers": a
        # new worker mines where it is trained); a full one only when no base with room can,
        # and idle_worker's balancing moves its surplus on.
        ready = sorted(
            (not self.has_room(snap.own[tag], snap), since, tag)
            for tag, since in self.idle_since.items()
            if snap.loop - since >= self.idle_loops and tag in snap.own
        )
        count = max(0, min(missing, affordable, int(snap.supply_left)))
        requests = [
            self.request(tag, reason=f"{missing} workers short of {self.target(snap)}")
            for _, _, tag in ready[:count]
        ]
        self.budget.take(snap, self.id, len(requests) * cost)
        return requests

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        ability = self.trains.get(unit.type_name)
        return Command(ability) if ability is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step
