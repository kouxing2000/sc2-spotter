"""Shared parts of the auto-macro behaviors (Steven, 2026-11-22; docs/progress.md deviation 36).

A macro behavior is a Behavior (find_triggers / step / done, through leases and the ledger) with
three differences:
  - its leases are `macro`: they count against `lease.macro_max_concurrent`, not rule 5's army
    share (SCVs are not army, so the share would block every SCV lease)
  - its mode is off / remind / auto (ModedBehavior, copilot/micro/base.py): in auto it acts; in
    remind `remind(snap)` returns the key of a voice line (config/messages.zh.yaml), at most
    once per `remind_cooldown_s`
  - its restore is usually "keep": at the end the unit carries on (mining, building)
The race's names (its worker, townhalls, supply building) come from its RaceProfile
(copilot/races/<race>.py), given to every macro behavior.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from copilot.config import MacroBehaviorConfig
from copilot.macro.bases import BaseMinerals
from copilot.micro.base import ModedBehavior, Services
from copilot.races.base import RaceProfile
from copilot.snapshot import WORKERS, Point, Snapshot, UnitView, distance

# SC2's ideal_harvesters of a finished gas building with gas left (a rich one too); it says 0
# for one being built (deviation 212 counts that one at this)
GAS_IDEAL = 3


@dataclass(frozen=True)
class NextStep:
    """The build's current step as a behavior sees it (copilot.pipeline `_build_step`: the
    coach's last update, a step old). Zerg's auto_worker leaves it its minerals (Z39) and keeps
    your larva share while it is a larva unit (Z36)."""

    item: str  # UnitTypeId or UpgradeId name
    supply: int | None  # the step is due at this supply...
    time_s: float | None  # ...or at this game time
    minerals: int  # its cost (the game data's)
    vespene: int
    due_for_s: float  # how long it has been due (0 while not)
    index: int = -1  # its index in the build (auto_step tells the coach which one it made)
    supply_cost: float = 0.0  # a unit's supply (the game data's)
    # by supply, at most the supply of the game's first step: due from the first frame (the
    # 12 pool; auto_worker keeps its minerals from then, Z46)
    at_start: bool = False


@dataclass(frozen=True)
class Hold:
    """Money a macro behavior holds this step, and what for (the screen's `Save 100: Pylon`)."""

    who: str
    item: str  # UnitTypeId name
    cost: int  # what the item costs (minerals)
    held: int  # what is held this step (less than cost while saving up)
    since: float  # game seconds: when this hold began (it may last many steps)
    urgent: bool = False  # a supply block is close: held until placed (deviation 170)


class Budget:
    """What the macro behaviors have promised to spend this step, shared by all of them
    (build_behaviors gives them one). They look for triggers in priority order, auto_supply
    before auto_worker, so the depot's 100 is held before an SCV's 50 is counted: they can no
    longer both spend the same minerals in one step, which SC2 refused (the SCV order, never
    echoed: autotest 2026-11-23, deviation 74). Each step starts from nothing; a race's own
    behavior that spends (an overlord, a drone) takes from it too. Holds are per behavior: one
    that asks again in the same step replaces its own hold.

    Steven, 2026-11-24 ("如果前面想预留的钱, 结果被我不小心花掉了怎么办"; deviation 97): what a
    behavior's hold is for (`describe`: auto_supply's is the race's supply building), so the
    screen can show it (`holds`) and each hold's length is kept (`end_step`, `finished`). A hold
    below the item's cost is saving up; a behavior may forbid that for a step (`allow_saving`:
    auto_supply when the money is further off than macro.auto_supply.max_hold_s)."""

    def __init__(self) -> None:
        self._loop = -1
        self._held: dict[str, tuple[int, int]] = {}  # behavior id -> (minerals, gas) this step
        self.items: dict[str, tuple[str, int]] = {}  # behavior id -> (item, its minerals)
        self._no_saving: set[str] = set()  # this step: who may not hold less than its cost
        self._urgent: set[str] = set()  # this step: whose hold is urgent (the screen)
        self._since: dict[str, float] = {}  # who -> game seconds its current hold began
        self.finished: list[tuple[str, str, float]] = []  # (who, item, seconds held)
        self.last: dict[str, int] = {}  # who -> minerals it held when the last step ended

    def _start(self, snap: Snapshot) -> None:
        if snap.loop != self._loop:
            self._loop, self._held, self._no_saving, self._urgent = snap.loop, {}, set(), set()

    def mark_urgent(self, snap: Snapshot, who: str) -> None:
        """This step's hold by `who` is urgent: a supply block is close (the screen says so)."""
        self._start(snap)
        self._urgent.add(who)

    def describe(self, who: str, item: str, cost: int) -> None:
        """A hold by `who` is for `item`, which costs `cost` minerals."""
        self.items[who] = (item, cost)

    def allow_saving(self, snap: Snapshot, who: str, allowed: bool) -> None:
        """This step, may `who` hold less than its item's cost (save up)?"""
        self._start(snap)
        if allowed:
            self._no_saving.discard(who)
        else:
            self._no_saving.add(who)
            held = self._held.get(who)
            cost = self.items.get(who, ("", 0))[1]
            if held is not None and held[0] < cost:
                del self._held[who]

    def left(self, snap: Snapshot, who: str = "") -> tuple[int, int]:
        """Minerals and gas not held this step by the other behaviors (not `who`)."""
        self._start(snap)
        others = [v for k, v in self._held.items() if k != who]
        return (
            snap.minerals - sum(m for m, _ in others),
            snap.vespene - sum(g for _, g in others),
        )

    def take(self, snap: Snapshot, who: str, minerals: int, vespene: int = 0) -> bool:
        """Hold this much for `who` this step if it is there (replacing its earlier hold);
        False, and no hold, when it is not, or when it is saving up and may not this step."""
        have_m, have_v = self.left(snap, who)
        cost = self.items.get(who, ("", 0))[1]
        saving = 0 < minerals < cost
        if have_m < minerals or have_v < vespene or (saving and who in self._no_saving):
            self._held.pop(who, None)
            return False
        self._held[who] = (minerals, vespene)
        return True

    def holds(self, snap: Snapshot) -> list[Hold]:
        """The described holds of this step (none when nobody took anything this step)."""
        if snap.loop != self._loop:
            return []
        out = []
        for who, (minerals, _) in self._held.items():
            if minerals <= 0 or who not in self.items:
                continue
            item, cost = self.items[who]
            since = self._since.get(who, snap.time)
            out.append(Hold(who, item, cost, minerals, since, who in self._urgent))
        return out

    def end_step(self, snap: Snapshot) -> list[tuple[str, str, float]]:
        """After every behavior looked this step: holds that began, those that ended
        ((who, item, seconds), also kept in `finished`), and what each one holds (`last`,
        read in the next step: auto_supply's money the human may spend)."""
        now = {h.who: h for h in self.holds(snap)}
        ended = []
        for who in list(self._since):
            if who not in now:
                item = self.items.get(who, ("?", 0))[0]
                ended.append((who, item, round(snap.time - self._since.pop(who), 2)))
        for who in now:
            self._since.setdefault(who, snap.time)
        self.last = {who: h.held for who, h in now.items()}
        self.finished += ended
        return ended


class MacroBase(ModedBehavior):
    macro = True

    def __init__(self, cfg: MacroBehaviorConfig, race: RaceProfile) -> None:
        super().__init__(cfg)
        self.race = race
        # the race's worker: workers() and the worker counts (code audit 2026-11-26: no longer
        # the same attribute as what it leases, `lease_types`, which a behavior that leases
        # other units sets for itself: larva, queens, a caster)
        self.worker_types = frozenset({race.worker})
        self.lease_types = self.worker_types
        self.budget = Budget()  # its own; build_behaviors shares one among them
        # each base's minerals left and need (its own: SC2's ideal; build_behaviors shares one
        # with idle_worker.minerals_per_worker)
        self.bases = BaseMinerals(race.townhalls)
        # how many workers a gas building is counted for: auto_gas's plan (build_behaviors
        # gives every macro behavior auto_gas's `slots`); None: the game's ideal
        self.gas_slots: Callable[[UnitView, Snapshot], int] | None = None
        # wire(): the lease manager's `leaves` (a worker he has selected; deviation 348)
        self.leaves: Callable[[str, int, Snapshot], bool] | None = None

    def wire(self, services: Services) -> None:
        """A subclass that takes more calls this too (super().wire)."""
        self.leaves = services.leaves

    def workers(self, snap: Snapshot) -> list[UnitView]:
        """The race's workers, alive and not inside a building being made."""
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.worker_types and snap.alive(u.tag) and not u.is_constructing
        ]

    def left_alone(self, unit: UnitView, snap: Snapshot) -> bool:
        """The copilot leaves this unit alone now (a worker he has selected; the lease manager
        counts it for this behavior): pick another (deviation 348). False when not wired."""
        return self.leaves is not None and self.leaves(self.id, unit.tag, snap)

    def first_free(
        self, units: Iterable[UnitView], snap: Snapshot, count: int = 1
    ) -> list[UnitView]:
        """The first `count` of `units`, in their order, not left alone (`left_alone`): a worker
        he has selected is passed over for the next one, not given up on (deviation 348)."""
        out: list[UnitView] = []
        for u in units:
            if len(out) >= count:
                break
            if not self.left_alone(u, snap):
                out.append(u)
        return out

    def off_gas(self, units: list[UnitView], snap: Snapshot) -> list[UnitView]:
        """Those not gathering gas, when there are any: a gas worker pulled away (a depot, a
        repair) makes auto_gas send another, and one back when it returns (deviation 83)."""
        gas = {u.tag for u in snap.own.values() if u.type_name in self.race.gas_buildings}
        minerals = [u for u in units if u.order is None or u.order.target_tag not in gas]
        return minerals or units

    def gas_count(self, gas: UnitView, snap: Snapshot) -> int:
        """Workers this gas building is counted for (auto_worker's target, deviation 163); one
        being built at what it will have once done (deviation 212: SC2 says 0 until then)."""
        if self.gas_slots is not None:
            return self.gas_slots(gas, snap)
        return gas.ideal_harvesters if gas.build_progress >= 1.0 else GAS_IDEAL

    def townhalls(self, snap: Snapshot) -> list[UnitView]:
        """Finished bases of the race (workers mine at them)."""
        halls = self.race.townhalls
        return [u for u in snap.own.values() if u.type_name in halls and u.build_progress >= 1.0]


def mech_army(snap: Snapshot) -> list[UnitView]:
    """Own mechanical army units: tanks, hellions, thors... (not structures, not workers)."""
    return [
        u
        for u in snap.own.values()
        if u.is_mechanical and not u.is_structure and u.type_name not in WORKERS
    ]


def nearest(units: list[UnitView], p: Point) -> UnitView | None:
    return min(units, key=lambda u: distance(u.position, p)) if units else None
