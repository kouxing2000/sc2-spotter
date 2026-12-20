"""auto_worker: an idle townhall trains an SCV, up to the worker target (Steven, 2026-11-22, after
game 3: the command center sat idle, 20 "补农民" reminders; he chose "Auto SCV production").

Trigger: a finished townhall (command center, orbital, planetary fortress), not flying, with no
orders for `idle_s`; fewer SCVs (alive plus in production) than the target, the same rule as
the coach's worker_idle (`per_base` 16 per finished townhall + `per_gas` 3 per finished
refinery, at most `max_workers` 70); minerals >= the SCV's cost (`min_minerals`, 50) for each
one ordered this step, after what the other macro behaviors hold this step (Budget: a depot
first); supply left >= 1.

The lease is on the townhall itself (it leases a building: `structures`);
one train command (the ability from burnysc2's TRAIN_INFO), done on the next step, restore
"keep". One SCV at a time and nothing queued: no minerals are locked up in a queue, and the
human can still queue an orbital or planetary upgrade behind it. A townhall the human ordered
within `min_human_quiet_ms` is left alone (rule 4), e.g. one he just cancelled.
remind mode: auto_worker says nothing itself; the coach's worker_idle speaks whenever
auto_worker is not on auto (as with auto_supply and supply_soon), with this behavior's
`target` and `worker_count` (the pipeline gives them to the coach; deviation 200).
The townhalls that train the worker and the gas buildings are the race's
(`worker_trainers`, `gas_buildings`); a race without such townhalls (Zerg: larva) subclasses
this one (copilot/races/zerg_macro.LarvaDrones) and keeps the rules below.

Every race (Steven, 2026-11-26: "我们很多逻辑不是只在同一个种族上起作用"; Zerg's Z37 and Z39,
made shared; deviation 188):
  building   a townhall being built counts in the target once it is done within
             idle_worker.lookahead_s (120 s): 2 workers a mineral field it will have
             (`BaseMinerals.future_ideal`, as idle_worker sends workers to it). Its build time
             is the game data's (`build_time`, the coach's GameFacts); unknown: done.
             `count_building` false: finished townhalls only
  gas        (deviation 212) a gas building being built (the race's `gas_buildings`, the rich
             ones too) counts the same way, once it is done within the look-ahead: what
             `gas_count` gives it once done (auto_gas's plan for a new one, workers_per_gas;
             without auto_gas SC2's ideal, 3). Steven's 3rax game (runs/20261206-210858):
             no SCV from 0:55 to 1:10, the 3 for the refinery came only once it was done.
             A Zerg drone that morphs into an extractor is gone (worker_count drops by one)
             and the extractor is the unit being built: nothing counted twice.
             `count_gas_building` false: finished gas buildings only
  next step  the build's current step (copilot.pipeline `_build_step`, NextStep): workers up
             to its supply as before; from there (a step by time: at its time) its minerals are
             yours, a worker only from the minerals above them; while they come in, and
             `build_react_s` (6 s) once they are there (you start it); never more than
             `build_yield_s` (20 s) after it is due (you are not following the build); not a
             step waiting for its gas; not one another assist makes itself (`copilot_makes`:
             Zerg's queen while auto_queens is on auto). `build_yield_s` 0: never
  opening    (Z46, deviation 203) a structure the race's worker builds (burnysc2's
             TRAIN_INFO), due by a supply no more than the game's first step's (the 12 pool:
             NextStep.at_start), keeps its minerals from the first frame with no
             build_yield_s, while the game time is within `opening_hold_s` (40 s): at 12
             workers the 200 take about 17 s, and Z39 counted its 20 s from 0:00, so drones
             came at 0:00 and 0:20 and the pool at 0:42. build_react_s still applies. The
             supply building waits for the minerals above them too (`opening_keep`, read by
             auto_supply, which looks first); it does not save up meanwhile
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import LOOPS_PER_SECOND, AutoWorkerConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase, NextStep
from copilot.micro.base import Services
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
        # the structures the race's worker builds (Z46: an opening step is one of them)
        self.worker_builds = frozenset(t.name for t in TRAIN_INFO.get(UnitTypeId[race.worker], {}))
        # wire(): the build's current step, the assists' modes, build times
        self.build_step: Callable[[], NextStep | None] | None = None
        self.assist_mode: Callable[[str], str] | None = None
        self.build_time: Callable[[str], float | None] | None = None
        self.react_loops = seconds_to_loops(cfg.build_react_s)
        self._affordable: dict[tuple[str, int | None, float | None], int] = {}  # step -> loop
        self.yielded_s = 0.0  # a worker waited for the build's step this long (the summary)
        self._yield_at: int | None = None
        self.trained = 0  # workers this behavior ordered (the summary)

    def wire(self, services: Services) -> None:
        """The build's next step keeps its minerals for a while; a townhall being built
        counts by its build time (deviation 188); a step another assist makes itself."""
        super().wire(services)
        self.build_step = services.build_step
        self.assist_mode = services.assist_mode
        self.build_time = services.build_time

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
        """The finished townhalls' and gas buildings' ideal_harvesters (0 once mined out), a
        drying base counted at its need idle_worker.lookahead_s from now (one worker per
        idle_worker.minerals_per_worker minerals left then, copilot/macro/bases.py; Steven,
        2026-11-24: "不用补过多的农民"; deviations 98, 162), a gas building at auto_gas's plan
        (`gas_count`, deviation 163), and a townhall or a gas building being built that is
        done within the look-ahead (module docstring, Z37, deviation 212). per_base / per_gas
        only when the game gives none
        of that: SC2's ideal is 0 everywhere and no mineral field is known (tests). A
        mined-out base counts 0, its need 0 too (deviation 160). At most max_workers."""
        c, gas, halls = self.worker_cfg, self.gas_buildings, self.race.townhalls
        need = reported = 0
        for u in snap.own.values():
            if u.build_progress < 1.0:
                continue
            if u.type_name in halls:
                need += self.bases.need_ahead(snap, u)  # what the drying bases will not free
                reported += u.ideal_harvesters
            elif u.type_name in gas:
                need += self.gas_count(u, snap)  # auto_gas's plan: fewer when gas is plenty
                reported += u.ideal_harvesters
        if reported > 0 or snap.mineral_fields:
            need += sum(self.bases.future_ideal(snap, h) for h in self.building(snap))
            need += sum(self.gas_count(g, snap) for g in self.gas_building(snap))
            return min(c.max_workers, need)
        done = [u for u in snap.own.values() if u.build_progress >= 1.0 and not u.is_flying]
        bases = sum(1 for u in done if u.type_name in halls)
        gases = sum(1 for u in done if u.type_name in gas)
        return min(c.max_workers, c.per_base * bases + c.per_gas * gases)

    # ------------------------------------------------------------ every race (Z37, Z39)

    def remaining_s(self, hall: UnitView) -> float:
        """Seconds until a structure being built (a townhall, a gas building) is done (0 once
        finished, or without its build time)."""
        seconds = self.build_time(hall.type_name) if self.build_time is not None else None
        return max(0.0, (seconds or 0.0) * (1.0 - hall.build_progress))

    def _done_ahead(self, snap: Snapshot, kinds: frozenset[str]) -> list[UnitView]:
        """Structures of these kinds being built that are done within idle_worker.lookahead_s."""
        ahead = self.bases.lookahead_s
        if ahead <= 0:
            return []
        return [
            u
            for u in snap.own.values()
            if u.type_name in kinds
            and u.is_structure
            and u.build_progress < 1.0
            and snap.alive(u.tag)
            and self.remaining_s(u) <= ahead
        ]

    def building(self, snap: Snapshot) -> list[UnitView]:
        """Townhalls being built that are done within idle_worker.lookahead_s (Z37)."""
        if not self.worker_cfg.count_building:
            return []
        return self._done_ahead(snap, self.race.townhalls)

    def gas_building(self, snap: Snapshot) -> list[UnitView]:
        """Gas buildings being built that are done within idle_worker.lookahead_s
        (deviation 212)."""
        if not self.worker_cfg.count_gas_building:
            return []
        return self._done_ahead(snap, self.gas_buildings)

    def next_step(self) -> NextStep | None:
        return self.build_step() if self.build_step is not None else None

    def copilot_makes(self, item: str) -> bool:
        """A step another assist makes itself, with money it holds on its own: no second
        hold for it here. None for the shared races (the coach skips the supply steps while
        auto_supply is on auto); Zerg: a queen while auto_queens is on auto."""
        return False

    def step_hold(self, snap: Snapshot) -> tuple[int, int] | None:
        """Z39: (workers before the build's current step is due, its minerals) while that
        step keeps its money: a step by supply is due once the supply gets there (the workers
        before it are free), a step by time at its time; for build_yield_s after it is due (you
        may not follow the build), and only once its gas is there (before that you cannot
        start it: the workers would only wait); once its minerals are there, for
        build_react_s more (you start it, or the workers go on). None without a build step,
        with a free step, or build_yield_s 0. An opening step (Z46) has no build_yield_s."""
        step = self.next_step()
        if step is None or step.minerals <= 0:
            return None
        if not self.opening_step(step, snap):
            yield_s = self.worker_cfg.build_yield_s
            if yield_s <= 0 or step.due_for_s > yield_s:
                return None
        if step.vespene > snap.vespene or self.copilot_makes(step.item):
            return None
        if snap.minerals >= step.minerals:  # its money is there: build_react_s to start it
            since = self._affordable.setdefault((step.item, step.supply, step.time_s), snap.loop)
            if snap.loop - since > self.react_loops:
                return None
        if step.supply is not None:
            return max(0, math.floor(step.supply - snap.supply_used + 1e-9)), step.minerals
        if snap.time < (step.time_s or 0.0):
            return None
        return 0, step.minerals

    def opening_step(self, step: NextStep, snap: Snapshot) -> bool:
        """Z46: a structure the race's worker builds, due from the game's first step (its
        supply at most the start's: the 12 pool), while the game time is within
        opening_hold_s (0: never)."""
        hold_s = self.worker_cfg.opening_hold_s
        return (
            hold_s > 0 and step.at_start and step.item in self.worker_builds and snap.time <= hold_s
        )

    def opening_keep(self, snap: Snapshot) -> int:
        """Z46: the minerals the build's opening structure keeps from the supply building this
        step (auto_supply asks: it looks before auto_worker); 0: none, or not an opening
        step (the 13 overlord before a 17 hatch is as before)."""
        step = self.next_step()
        if step is None or not self.opening_step(step, snap):
            return 0
        held = self.step_hold(snap)
        return held[1] if held is not None else 0

    def hold_limit(self, snap: Snapshot, limit: int, left: int, cost: int) -> int:
        """How many of `limit` workers may be ordered now, with the build's step keeping its
        minerals (`left`: the minerals after the other macro behaviors' holds)."""
        held = self.step_hold(snap)
        if held is None:
            self._note_yield(snap, False)
            return limit
        before, keep = held
        yours = min(limit, before + max(0, left - before * cost - keep) // cost)
        self._note_yield(snap, yours < limit)
        return yours

    def _note_yield(self, snap: Snapshot, held_back: bool) -> None:
        """The summary's seconds a worker waited for the build's step."""
        if held_back and self._yield_at is not None:
            self.yielded_s += (snap.loop - self._yield_at) / LOOPS_PER_SECOND
        self._yield_at = snap.loop if held_back else None

    def worker_count(self, snap: Snapshot) -> int:
        """Workers alive plus in production. A worker inside a gas building is not in the
        observation (protoss_build 2026-11-24: 2-3 of the 8 on gas at any moment, and 43
        probes trained for a target of 41): SC2's own worker supply (`food_workers`, without
        the ones in production) counts it, so the larger of the two (deviation 105)."""
        seen = sum(
            1 for u in snap.own.values() if u.type_name in self.worker_types and snap.alive(u.tag)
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
        limit = max(0, min(missing, affordable, int(snap.supply_left), len(ready)))
        count = self.hold_limit(snap, limit, self.budget.left(snap, self.id)[0], cost)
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
        if ability is None:
            return None
        self.trained += 1
        return Command(ability)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def report(self) -> dict[str, Any]:
        """The post-game summary's line (copilot.pipeline: behaviors' `report`)."""
        return {
            "line": f"workers: {self.trained} trained by the spotter; waited "
            f"{self.yielded_s:.0f} s for the build's next step",
            "trained": self.trained,
            "yielded_s": round(self.yielded_s, 1),
        }
