"""Half-built Terran buildings that no SCV builds, finished where it is safe (deviations 299,
303). Terran only: a Protoss building finishes alone, a Zerg drone becomes the building.

Two behaviors use it, each for its own buildings:
  auto_supply  its depots, whoever placed them (Steven, 2026-12-15: "两个都修"; deviation 299)
  auto_step    only the buildings it placed itself (Steven, 2026-12-15, asked whether a half-built
               barracks whose SCV died should be finished: "Only the copilot's"; deviation 303)

Abandoned: being built, no SCV with an order on it (a build order at its spot, as a new one has,
or on its tag, as a resumed one has; a right-click on it), and its build progress not risen for
the behavior's `abandoned_after_s` (burnysc2's structures_without_construction_SCVs asks the
same two things). Safe (`safe_to_finish`): macro.placement's checks on its spot (copilot/macro/
danger.py: no building of ours lost near it lately, no visible enemy in reach; with
macro.placement.safe off too) and not hit within danger.HURT_S. A safe one gets the nearest
mining SCV the behavior picks, sent to right-click it (SMART), as a player resumes one: the game
turns that into the building's build order on its tag. The lease ends once the SCV builds; one
that never got there is asked again RESUME_RETRY_S later. What an unsafe one means is the
behavior's: auto_supply no longer counts it as on the way, auto_step leaves it and waits.
"""

from __future__ import annotations

from collections.abc import Callable

from sc2.constants import IS_CONSTRUCTING_SCV
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.danger import Danger
from copilot.snapshot import Point, Snapshot, UnitView, distance

__all__ = [
    "ORDER_SETTLE_S",
    "RESUME_RETRY_S",
    "SAME_SPOT",
    "SMART",
    "TERRAN_BUILDS",
    "TERRAN_WORKER",
    "Finisher",
    "safe_to_finish",
    "worked_on",
]

# an SCV's right-click on a building being made builds it on; the orders that build (burnysc2's
# is_constructing_scv): a new one's target is the spot, a resumed one's the structure's tag
SMART = AbilityId.SMART.value
TERRAN_BUILDS = frozenset(a.value for a in IS_CONSTRUCTING_SCV)
RESUME_RETRY_S = 5.0  # a building an SCV was sent to finish: not asked again for this long
ORDER_SETTLE_S = 2.0  # the SCV's order on it not there this long after it was sent: gone
SAME_SPOT = 1.0  # a build order's point this near a structure's center is for it
TERRAN_WORKER = "SCV"  # the one worker that builds a structure all along and can resume one


def worked_on(snap: Snapshot, worker: str) -> tuple[set[int], list[Point]]:
    """What the race's workers have orders on: units (a resumed build, a right-click) and the
    spots of their build orders (a new building's)."""
    tags: set[int] = set()
    points: list[Point] = []
    for w in snap.own.values():
        if w.type_name != worker:
            continue
        for o in w.orders:
            if o.target_tag is not None:
                tags.add(o.target_tag)
            elif o.ability_id in TERRAN_BUILDS and o.target_point is not None:
                points.append(o.target_point)
    return tags, points


def safe_to_finish(structure: UnitView, snap: Snapshot, danger: Danger | None, half: float) -> bool:
    """macro.placement's checks on its spot for a building `half` wide (no building of ours lost
    near it lately, no visible enemy in reach), and not hit within danger.HURT_S. Checked with
    macro.placement.safe off too (it is about where to place; safe_placement's off trial sent
    five SCVs one after another to a depot in a roach's range); safe without a Danger (a test)."""
    if danger is None:
        return True
    if danger.hurt_lately(structure.tag, snap.time):
        return False
    return danger.check(snap, half).why(structure.position) is None


class Finisher:
    """One behavior's abandoned buildings, this step, and the SCVs it sent to finish them."""

    def __init__(self, worker: str = TERRAN_WORKER) -> None:
        self.worker = worker
        self.loop = -1  # the loop of the last `scan`
        self.abandoned: list[UnitView] = []  # that scan's
        self.unsafe: frozenset[int] = frozenset()  # of them, the tags of those not safe now
        # structure tag -> (its build progress, game seconds it last rose)
        self._progress: dict[int, tuple[float, float]] = {}
        self.resume_for: dict[int, int] = {}  # SCV tag -> the structure it is sent to finish
        self._asked: dict[int, int] = {}  # structure tag -> loop an SCV was last asked for it
        self._refused: dict[int, int] = {}  # SCV tag -> loop the lease manager refused it
        self.resumes = 0  # SCVs sent to finish a building this game

    def scan(
        self,
        snap: Snapshot,
        building: list[UnitView],
        wait_s: float,
        safe: Callable[[UnitView], bool],
    ) -> list[UnitView]:
        """Of the structures being built that the behavior looks after (`building`; none while
        it is off, which forgets them), those abandoned: no worker with an order on it, its
        progress not risen for wait_s. Also which of them are not safe (`unsafe`)."""
        self.loop = snap.loop
        progress: dict[int, tuple[float, float]] = {}
        for u in building:
            before = self._progress.get(u.tag)
            if before is None or u.build_progress > before[0] + 1e-6:
                progress[u.tag] = (u.build_progress, snap.time)  # new, or it rose
            else:
                progress[u.tag] = (u.build_progress, before[1])
        self._progress = progress
        stalled = [u for u in building if snap.time - progress[u.tag][1] >= wait_s]
        if stalled:
            tags, points = worked_on(snap, self.worker)
            stalled = [
                u
                for u in stalled
                if u.tag not in tags and all(distance(p, u.position) >= SAME_SPOT for p in points)
            ]
        self.abandoned = stalled
        self.unsafe = frozenset(u.tag for u in stalled if not safe(u))
        return stalled

    def requests(
        self,
        snap: Snapshot,
        pick: Callable[[Point, set[int]], UnitView | None],
        ask: Callable[[int, str], LeaseRequest],
    ) -> list[LeaseRequest]:
        """A lease (`ask`) for the SCV `pick` finds nearest each safe abandoned building of the
        last scan that no SCV was sent to within RESUME_RETRY_S (not one refused lately, not one
        picked for another building)."""
        retry = seconds_to_loops(RESUME_RETRY_S)
        self._asked = {t: at for t, at in self._asked.items() if snap.loop - at < retry}
        self._refused = {t: at for t, at in self._refused.items() if snap.loop - at < retry}
        found: list[LeaseRequest] = []
        taken = set(self._refused)
        for structure in self.abandoned:
            if structure.tag in self.unsafe or structure.tag in self._asked:
                continue
            unit = pick(structure.position, taken)
            if unit is None:
                continue
            taken.add(unit.tag)
            self.resume_for[unit.tag] = structure.tag
            self._asked[structure.tag] = snap.loop
            reason = (
                f"finish {structure.type_name} {structure.tag} at "
                f"{structure.build_progress:.2f}: no SCV builds it"
            )
            found.append(ask(unit.tag, reason))
        return found

    def rejected(self, tag: int, loop: int) -> bool:
        """The lease manager refused an SCV sent to finish a building (the human ordered it just
        now, another behavior has it): another one is picked next step, not this one for
        RESUME_RETRY_S. False: it was not one of those."""
        structure = self.resume_for.pop(tag, None)
        if structure is None:
            return False
        self._asked.pop(structure, None)
        self._refused[tag] = loop
        return True

    def command(self, unit: UnitView, lease: Lease) -> Command | None:
        """The lease of an SCV sent to finish a building: right-click it, once."""
        if lease.last_issued is not None:
            return None
        self.resumes += 1
        return Command(SMART, target_tag=self.resume_for[unit.tag])

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """The SCV builds it (the lease's restore: keep), or it is done or gone; or the SCV's
        order on it is not there ORDER_SETTLE_S after it was sent (refused, or taken away): asked
        again after RESUME_RETRY_S."""
        tag = self.resume_for[unit.tag]
        finished = self._finished(unit, tag, lease, snap)
        if finished:
            del self.resume_for[unit.tag]
        return finished

    @staticmethod
    def _finished(unit: UnitView, tag: int, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if issued is None or snap.step <= issued.step:
            return False
        structure = snap.own.get(tag)
        if structure is None or structure.build_progress >= 1.0 or unit.is_constructing:
            return True
        if any(o.target_tag == tag for o in unit.orders):
            return False  # on its way
        return snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)
