"""idle_worker: an SCV idle for `idle_s` is sent to mine (Steven: "no idle farmer").

Target: the nearest finished townhall with free mineral slots (assigned < ideal harvesters, the
counts burnysc2's `distribute_workers` also uses), else the nearest townhall; then the mineral
field nearest to the SCV among those within MINERAL_RADIUS of that townhall. One gather order
(the race's `gather`, HARVEST_GATHER_SCV) per lease; restore "keep" (it carries on mining).
The worker, the townhalls and `quick_return_after` are the race's (copilot/races/<race>.py).

An SCV the human ordered within `min_human_quiet_ms` (5 s) is left alone (rule 4): it may be
parked on purpose. Constructing SCVs are never idle (rule 0). An SCV within `escort_radius` of
an own mechanical army unit is on repair duty, not idle (Steven, 2026-11-22: miners pulled out
with the tanks focus on repairing); its repair autocast (auto_repair) does the work.
An SCV the human parked himself (his last order to it was a move or right-click to the ground,
stop, hold, patrol or attack-move) is left alone for `human_park_s` (60 s) after that order:
Steven's game 2026-11-22 showed SCVs moved to a build spot being pulled to mine just before he
placed the building. An SCV that went idle on its own (finished a building, new without a
rally) gets a job after `idle_s` (6 s), except a builder that just finished one of
`quick_return_after` (a supply depot): it goes back at once (Steven, G3 game 2026-11-22: "the
scv after build the supply should go back immediately"). "Just finished": idle within
QUICK_GRACE_S of the last step it had that build order (it keeps the order while it builds).
A newly trained SCV that is idle (no rally: auto_worker sets none) goes at once too (review
2026-11-22: otherwise every auto-trained SCV stood 6 s).
remind mode: "有农民闲着" while any SCV has been idle for `idle_s`.
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import IdleWorkerConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase, mech_army, nearest
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

# Human orders that park an SCV when they target the ground (or nothing).
PARKING = frozenset(
    a.value
    for a in (
        AbilityId.SMART,
        AbilityId.MOVE_MOVE,
        AbilityId.STOP_STOP,
        AbilityId.HOLDPOSITION_HOLD,
        AbilityId.PATROL_PATROL,
        AbilityId.ATTACK_ATTACK,
    )
)
MINERAL_RADIUS = 10.0
QUICK_GRACE_S = 1.0


class IdleWorker(MacroBase):
    id = "idle_worker"

    def __init__(self, cfg: IdleWorkerConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.idle_cfg = cfg
        self.gather = race.gather_id  # HARVEST_GATHER_SCV for Terran
        self.idle_loops = seconds_to_loops(cfg.idle_s)
        self.idle_since: dict[int, int] = {}
        self._observed_loop = -1
        self.park_loops = seconds_to_loops(cfg.human_park_s)
        self.parked_at: dict[int, int] = {}  # SCV tag -> loop of the human order that parked it
        self.quick = race.quick_return_ids
        self.quick_grace = seconds_to_loops(QUICK_GRACE_S)
        self.building_at: dict[int, int] = {}  # SCV tag -> last loop with a quick build order
        self.seen: set[int] | None = None  # workers seen before (None: no step yet)
        self._balance_to: dict[int, int] = {}  # this step's balance moves: worker -> base
        self._draining: set[int] = set()  # bases that went past ideal + slack, until at ideal

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """The pipeline reports every human order to an own unit (rule 4 keeps the time only)."""
        if observed.ability_id in PARKING and observed.target_tag is None:
            self.parked_at[tag] = loop
        else:
            self.parked_at.pop(tag, None)  # gather, build, repair...: not parked

    def parked(self, tag: int, snap: Snapshot) -> bool:
        at = self.parked_at.get(tag)
        if at is None:
            return False
        if snap.loop - at >= self.park_loops:
            del self.parked_at[tag]
            return False
        return True

    def observe(self, snap: Snapshot) -> None:
        """Track since when each worker has been idle (once per step)."""
        if snap.loop == self._observed_loop:
            return
        self._observed_loop = snap.loop
        for u in snap.own.values():
            if u.type_name in self.unit_types and u.order and u.order.ability_id in self.quick:
                self.building_at[u.tag] = snap.loop
        mech = [m.position for m in mech_army(snap)] if self.race.escorts else []
        idle = {
            u.tag
            for u in self.workers(snap)
            if u.is_idle and not self.escorting(u.position, mech) and not self.parked(u.tag, snap)
        }
        since = {}
        for tag in idle:
            if tag in self.idle_since:
                since[tag] = self.idle_since[tag]
            elif tag in self.building_at:  # just finished a depot: no waiting
                since[tag] = snap.loop - self.idle_loops
            else:
                since[tag] = snap.loop
        new = set() if self.seen is None else {t for t in idle if t not in self.seen}
        for tag in new:  # just trained (auto_worker has no rally): straight to mining
            since.setdefault(tag, snap.loop - self.idle_loops)
            since[tag] = min(since[tag], snap.loop - self.idle_loops)
        mine = {u.tag for u in snap.own.values() if u.type_name in self.unit_types}
        self.seen = (self.seen or set()) | mine  # building ones too
        self.idle_since = since
        self.building_at = {
            t: at for t, at in self.building_at.items() if snap.loop - at <= self.quick_grace
        }

    def escorting(self, p: tuple[float, float], mech: list[tuple[float, float]]) -> bool:
        return any(distance(p, m) <= self.idle_cfg.escort_radius for m in mech)

    def idle_workers(self, snap: Snapshot) -> list[UnitView]:
        self.observe(snap)
        return [
            snap.own[t]
            for t, since in self.idle_since.items()
            if snap.loop - since >= self.idle_loops and t in snap.own
        ]

    def mineral_for(self, unit: UnitView, snap: Snapshot) -> int | None:
        halls = self.townhalls(snap)
        with_room = [h for h in halls if h.assigned_harvesters < h.ideal_harvesters]
        hall = nearest(with_room or halls, unit.position)
        if hall is None:
            return None
        return self._field_at(hall, unit, snap)

    @staticmethod
    def _field_at(hall: UnitView, unit: UnitView, snap: Snapshot) -> int | None:
        """The mineral field at that base nearest the worker, a visible one when there is
        one: a snapshot (out of vision) gets a new tag when seen, and the gather's echo then
        names another target (Protoss session, 2026-11-23: three gathers read as human)."""
        near = [
            (distance(p, unit.position), tag)
            for tag, p in snap.mineral_fields.items()
            if distance(p, hall.position) <= MINERAL_RADIUS
        ]
        visible = [(d, tag) for d, tag in near if tag not in snap.snapshot_minerals]
        return min(visible or near)[1] if near else None

    def _seen_minerals(self, hall: UnitView, snap: Snapshot) -> bool:
        """The base has a visible mineral field (a base just finished may still show only
        snapshots for a step)."""
        return any(
            tag not in snap.snapshot_minerals and distance(p, hall.position) <= MINERAL_RADIUS
            for tag, p in snap.mineral_fields.items()
        )

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        found = []
        for unit in self.idle_workers(snap):
            mineral = self.mineral_for(unit, snap)
            if mineral is not None:
                found.append(self.request(unit.tag, reason=f"idle, to mineral {mineral}"))
        self._balance_to = {}
        if self.idle_cfg.balance:
            found += self.balance_requests(snap, {r.tag for r in found})
        return found

    # ------------------------------------------------------------ base balancing

    def base_counts(self, snap: Snapshot, halls: list[UnitView]) -> dict[int, int]:
        """Mineral workers per finished base, from the orders: gathering a mineral field at it,
        or returning cargo to it. A transferred worker counts at its new base as soon as it has
        the order (SC2's assigned_harvesters may lag while it walks)."""
        counts = {h.tag: 0 for h in halls}
        base_of = self._mineral_bases(snap, halls)
        for u in snap.own.values():
            if u.type_name not in self.unit_types or u.order is None:
                continue
            o = u.order
            if o.ability_id == self.gather and o.target_tag in base_of:
                counts[base_of[o.target_tag]] += 1
            elif o.ability_id in self.race.mining_ids and o.ability_id != self.gather:
                if o.target_tag in counts:  # returning cargo to that base
                    counts[o.target_tag] += 1
                elif (hall := self._hall_near(u.position, halls)) is not None:
                    counts[hall.tag] += 1
        return counts

    @staticmethod
    def _hall_near(p: tuple[float, float], halls: list[UnitView]) -> UnitView | None:
        close = [h for h in halls if distance(h.position, p) <= MINERAL_RADIUS]
        return nearest(close, p)

    def _mineral_bases(self, snap: Snapshot, halls: list[UnitView]) -> dict[int, int]:
        """mineral field tag -> the finished base it belongs to (within MINERAL_RADIUS)."""
        out = {}
        for tag, p in snap.mineral_fields.items():
            hall = self._hall_near(p, halls)
            if hall is not None:
                out[tag] = hall.tag
        return out

    def balance_requests(self, snap: Snapshot, taken: set[int]) -> list[LeaseRequest]:
        """Steven, 2026-11-23 ("27/16 workers"): once a base has more mineral workers than its
        ideal + balance_slack (than its ideal, while another base has balance_min_room or more),
        its surplus moves to bases with room (ideal - count), at most balance_per_step a step,
        until it is down to its ideal. Only workers gathering minerals
        there (never gas), not carrying if possible, not parked by the human; rule 4
        (min_human_quiet_ms) still
        applies in the lease manager. Flying, unfinished and mined-out-only bases have no
        room (townhalls() is finished and landed; a mined-out base has ideal 0)."""
        c = self.idle_cfg
        halls = self.townhalls(snap)
        if len(halls) < 2:
            return []
        counts = self.base_counts(snap, halls)
        # a base whose fields are all still snapshots waits a step (until they are seen)
        room = {
            h.tag: h.ideal_harvesters - counts[h.tag] for h in halls if self._seen_minerals(h, snap)
        }
        room = {tag: n for tag, n in room.items() if n > 0}
        # A base starts sending past ideal + slack and keeps sending until it is at its ideal
        # (expand scenario 2026-11-23: without that it stopped at 18/16, the natural at 4/16).
        # With a base well short (balance_min_room: a new base), it starts once over its ideal
        # at all (Steven's game 2026-11-23: the main at 17-18/16, the natural at 3/16).
        big_room = c.balance_min_room > 0 and any(n >= c.balance_min_room for n in room.values())
        for h in halls:
            limit = h.ideal_harvesters + (0 if big_room else c.balance_slack)
            if counts[h.tag] > limit:
                self._draining.add(h.tag)
            elif counts[h.tag] <= h.ideal_harvesters:
                self._draining.discard(h.tag)
        self._draining &= {h.tag for h in halls}
        # by (surplus, tag): two bases over by as much must not compare UnitViews (TypeError,
        # the Protoss session's protoss_build crashed at 3:00 with 8940bac)
        full = sorted(
            ((counts[h.tag] - h.ideal_harvesters, h) for h in halls if h.tag in self._draining),
            key=lambda pair: (pair[0], pair[1].tag),
        )
        if not room or not full:
            return []
        base_of = self._mineral_bases(snap, halls)
        left = c.balance_per_step
        out: list[LeaseRequest] = []
        for surplus, hall in reversed(full):  # the fullest base first
            movers = [
                u
                for u in self.workers(snap)
                if u.tag not in taken
                and u.order is not None
                and u.order.ability_id == self.gather
                and base_of.get(u.order.target_tag or -1) == hall.tag
                and not self.parked(u.tag, snap)
            ]
            movers.sort(key=lambda u: (u.is_carrying, u.tag))
            for unit in movers[: min(surplus, left)]:
                if not room:
                    break
                dest = max(room, key=lambda t: (room[t], -t))  # the base with the most room
                room[dest] -= 1
                if room[dest] <= 0:
                    del room[dest]
                self._balance_to[unit.tag] = dest
                ideal = hall.ideal_harvesters
                reason = f"balance: base {hall.tag} {counts[hall.tag]}/{ideal} to base {dest}"
                out.append(self.request(unit.tag, reason=reason))
                left -= 1
            if left <= 0 or not room:
                break
        return out

    def mineral_at(self, hall_tag: int, unit: UnitView, snap: Snapshot) -> int | None:
        """The mineral field at that base nearest the worker (a visible one first)."""
        hall = snap.own.get(hall_tag)
        return self._field_at(hall, unit, snap) if hall is not None else None

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        dest = self._balance_to.get(unit.tag)
        if dest is not None:
            mineral = self.mineral_at(dest, unit, snap)
        else:
            mineral = self.mineral_for(unit, snap)
        return Command(self.gather, target_tag=mineral) if mineral is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("idle_worker", snap) if self.idle_workers(snap) else None
