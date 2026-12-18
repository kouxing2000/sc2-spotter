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

Bases running dry (Steven, 2026-11-24: "主矿矿快干了, 就把农民拖到副矿, 不用补过多的农民";
deviation 98): the balancing counts each base at its need (copilot/macro/bases.py: SC2's ideal,
at most one worker per `minerals_per_worker` minerals left), so a drying base sends its extra on.
Pre-transfer: a townhall being built with at most `pre_transfer_s` left (from its build progress
over the last second) takes the extra of the finished bases (more mineral workers than their
need), up to 2 a field it will have. Each worker gets a move to one of its fields when its walk
(straight line / speed x `pre_transfer_path`) is as long as the time left; it waits there if
early and gets its gather order as the townhall finishes (a gather earlier would carry the
minerals back to the old base). Your order to it ends that (rule 4); a build that stalls (an SCV
pulled off) lets a waiting worker go back to mining. balance_per_step counts both. `report()`:
how many workers it moved between bases (the post-game summary).
Each worker's real path (deviation 363, `pre_transfer_ask_path`): the first time a worker
could go to a townhall being built, the game is asked how far it walks to its field there
(bot_query: one pathing query for all asked that step, read-only, after the pipeline; at most
PATH_ASKS a step). From the next step its walk is that path less how far it has moved since
(a path is never shorter: a lower bound, so it never arrives early), at least its straight
line; asked again once it has moved PATH_MOVE (it mines back and forth). Not sent in the step
it is first asked. With the 1.2 on every route, zerg_build's (Simple64) third took 8 drones
from the natural on a near-straight route 2-3 s early: they stood with no order (your
idle-worker count) until it finished, about 18 drone-seconds a game; the main's, down its
ramp (the path 1.8 to 2.2 x the line, by where a drone mines), came 4-8 s late. A path over
the straight line as a ratio, from where a drone was asked, sent some 1-4 s early. No path
(0), or no answer by the next step: `pre_transfer_path`.
"""

from __future__ import annotations

from collections import Counter
from functools import partial
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId

from copilot.config import LOOPS_PER_SECOND, IdleWorkerConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase, mech_army, nearest
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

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
RATE_WINDOW_S = 1.0  # a townhall's build rate: its progress over at least this long
WORKER_SPEED = 3.94  # an SCV's speed at faster (2.8125 x 1.4), when the view has none
MOVE = AbilityId.MOVE_MOVE.value
# deviation 363: a worker's path to its field at a townhall being built, asked of the game.
# The path's end: the field's spot this far towards that townhall (a field's middle is not
# pathable; a field is 2x1). At most PATH_ASKS workers in a step's query (the rest the next);
# a worker asked again once it is PATH_MOVE map units from where it was asked
PATH_END_OFF = 1.5
PATH_ASKS = 32
PATH_MOVE = 2.0

Way = tuple[int, int]  # (a worker, a townhall being built)
Path = tuple[Point, Point, float]  # (from, to, the path's length the game gave)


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
        self._draining: set[int] = set()  # bases that went past need + slack, until at need
        self.rate_loops = seconds_to_loops(RATE_WINDOW_S)
        self._built: dict[int, tuple[int, float]] = {}  # townhall being built -> (loop, progress)
        self._rate: dict[int, float] = {}  # townhall being built -> progress per loop
        self._pre_to: dict[int, tuple[int, tuple[float, float]]] = {}  # this step: -> (hall, spot)
        self._arriving: dict[int, int] = {}  # worker sent ahead -> the townhall being built
        # deviation 363: each worker's path to a townhall being built, as the game answered
        # (bot_query; None: no path, pre_transfer_path); the ones to ask this step: -> (from,
        # to); the loop each was first asked at (no answer by a later step: None)
        self._path: dict[Way, Path | None] = {}
        self._ask: dict[Way, tuple[Point, Point]] = {}
        self._asked_at: dict[Way, int] = {}
        self.moved: Counter[str] = Counter()  # "balance" / "pre_transfer": workers moved
        self.moved_to: dict[int, int] = {}  # worker -> the base it was last moved to

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """The pipeline reports every human order to an own unit (rule 4 keeps the time only)."""
        self._arriving.pop(tag, None)  # sent ahead to a new base: yours now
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
            if u.type_name in self.worker_types and u.order and u.order.ability_id in self.quick:
                self.building_at[u.tag] = snap.loop
        mech = [m.position for m in mech_army(snap)] if self.race.escorts else []
        idle = {
            u.tag
            for u in self.workers(snap)
            if u.is_idle
            and not self.escorting(u.position, mech)
            and not self.parked(u.tag, snap)
            and u.tag not in self._arriving  # waiting at a new base for it to finish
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
        mine = {u.tag for u in snap.own.values() if u.type_name in self.worker_types}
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
        with_room = [h for h in halls if h.assigned_harvesters < self.bases.need(snap, h)]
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
        self._balance_to, self._pre_to = {}, {}
        self._track_building(snap)
        found = self.arrived_requests(snap)
        for unit in self.idle_workers(snap):
            if self.left_alone(unit, snap):  # he has it selected: left idle until he does not
                continue
            mineral = self.mineral_for(unit, snap)
            if mineral is not None:
                found.append(self.request(unit.tag, reason=f"idle, to mineral {mineral}"))
        if self.idle_cfg.balance:
            found += self.balance_requests(snap, {r.tag for r in found})
        return found

    # ------------------------------------------------------------ a townhall being built

    def building_halls(self, snap: Snapshot) -> list[UnitView]:
        names = self.race.townhalls
        return [
            u
            for u in snap.own.values()
            if u.type_name in names and u.build_progress < 1.0 and not u.is_flying
        ]

    def _track_building(self, snap: Snapshot) -> None:
        """Each townhall being built: its progress per loop over the last RATE_WINDOW_S."""
        now = {u.tag: u for u in self.building_halls(snap)}
        for tag, u in now.items():
            first = self._built.get(tag)
            if first is None:
                self._built[tag] = (snap.loop, u.build_progress)
            elif snap.loop - first[0] >= self.rate_loops:
                self._rate[tag] = (u.build_progress - first[1]) / (snap.loop - first[0])
                self._built[tag] = (snap.loop, u.build_progress)
        self._built = {t: v for t, v in self._built.items() if t in now}
        self._rate = {t: v for t, v in self._rate.items() if t in now}
        self._path = {w: v for w, v in self._path.items() if w[1] in now}
        self._ask = {w: v for w, v in self._ask.items() if w[1] in now}
        self._asked_at = {w: v for w, v in self._asked_at.items() if w[1] in now}

    def time_left_s(self, hall: UnitView) -> float | None:
        """Game seconds until this townhall is finished; None until its rate is known, or
        while it does not progress (an SCV pulled off its command center)."""
        rate = self._rate.get(hall.tag)
        if rate is None or rate <= 0:
            return None
        return (1.0 - hall.build_progress) / rate / LOOPS_PER_SECOND

    def walk_s(self, unit: UnitView, spot: Point, path: Path | None = None) -> float:
        """Seconds the worker walks to `spot`: with the game's path (deviation 363), that
        path less how far the worker is from where it was asked (a lower bound), at least the
        straight line to the path's end; without, the straight line x pre_transfer_path."""
        speed = unit.speed if unit.speed > 0 else WORKER_SPEED
        if path is None:
            return distance(unit.position, spot) / speed * self.idle_cfg.pre_transfer_path
        start, end, length = path
        return max(distance(unit.position, end), length - distance(unit.position, start)) / speed

    def known_path(
        self, snap: Snapshot, unit: UnitView, spot: Point, new: UnitView
    ) -> tuple[bool, Path | None]:
        """(ready, path): the worker's path to `spot` at `new` once the game answered
        (bot_query), asked again when it has moved PATH_MOVE since (the old one still bounds
        its walk meanwhile); None (pre_transfer_path) with asking off, with no path, or with
        no answer by a later step. Not ready: first asked this step (or no room in its
        query), so not sent yet."""
        c = self.idle_cfg
        if not c.pre_transfer_ask_path:
            return True, None
        way = (unit.tag, new.tag)
        if way in self._path:
            path = self._path[way]
            moved = path is not None and distance(unit.position, path[0]) > PATH_MOVE
            if moved and way not in self._ask and len(self._ask) < PATH_ASKS:
                self._ask[way] = (unit.position, self.path_end(spot, new))
            return True, path
        at = self._asked_at.get(way)
        if at is not None and at < snap.loop:  # never answered (no bot_query): as before
            self._path[way] = None
            return True, None
        if at is None and len(self._ask) < PATH_ASKS:
            self._ask[way] = (unit.position, self.path_end(spot, new))
            self._asked_at[way] = snap.loop
        return False, None

    @staticmethod
    def path_end(spot: Point, new: UnitView) -> Point:
        """Where a worker sent to that field stops: PATH_END_OFF from it towards `new`."""
        gap = distance(spot, new.position)
        if gap <= 0:
            return spot
        t = min(1.0, PATH_END_OFF / gap)
        return (
            spot[0] + (new.position[0] - spot[0]) * t,
            spot[1] + (new.position[1] - spot[1]) * t,
        )

    async def bot_query(self, bot: BotAI) -> None:
        """Deviation 363: the workers asked about this step (known_path), each's path length
        from the game in one pathing query (read-only, never a command); nothing to ask: at
        once. No path (0), or the game would not answer: pre_transfer_path, unless an earlier
        answer is there."""
        if not self._ask:
            return
        from sc2.position import Point2
        from sc2.protocol import ProtocolError

        asked = list(self._ask.items())
        self._ask = {}
        try:
            lengths = await bot.client.query_pathings(
                [(Point2(a), Point2(b)) for _, (a, b) in asked]
            )
        except ProtocolError:  # the game would not answer: as with no path
            lengths = [0.0] * len(asked)
        for (way, (a, b)), length in zip(asked, lengths, strict=False):
            if length > 0:
                self._path[way] = (a, b, length)
            else:
                self._path.setdefault(way, None)

    def arrived_requests(self, snap: Snapshot) -> list[LeaseRequest]:
        """Workers sent ahead: once their townhall is finished, a gather there (walking or
        waiting); one whose townhall is gone, or stalled while it waits, is let go."""
        out = []
        for tag, hall_tag in list(self._arriving.items()):
            unit, hall = snap.own.get(tag), snap.own.get(hall_tag)
            if unit is None or not snap.alive(tag):
                del self._arriving[tag]
                continue
            walking = unit.order is not None and unit.order.ability_id == MOVE
            if hall is None or not (unit.is_idle or walking):
                del self._arriving[tag]  # gone, or the worker has another order
                continue
            if hall.build_progress >= 1.0:
                if self.left_alone(unit, snap):  # selected: its gather once he lets it go
                    continue
                self._balance_to[tag] = hall_tag
                out.append(self.request(tag, reason=f"pre-transfer: base {hall_tag} finished"))
                continue
            left = self.time_left_s(hall)
            if unit.is_idle and (left is None or left > self.idle_cfg.pre_transfer_s):
                del self._arriving[tag]  # the build stalled: back to mining (idle_s)
        return out

    def pre_transfer(
        self,
        snap: Snapshot,
        taken: set[int],
        halls: list[UnitView],
        surplus: dict[int, int],
        left: int,
    ) -> list[LeaseRequest]:
        """Extra workers to a townhall being built, timed to arrive as it finishes."""
        c = self.idle_cfg
        if c.pre_transfer_s <= 0 or left <= 0:
            return []
        out: list[LeaseRequest] = []
        base_of = self._mineral_bases(snap, halls)
        building = []
        for new in self.building_halls(snap):
            t_left = self.time_left_s(new)
            if t_left is not None and t_left <= c.pre_transfer_s:
                building.append((t_left, new.tag, new))
        for t_left, _, new in sorted(building, key=lambda b: (b[0], b[1])):
            fields = self.bases.fields(snap, new)
            sent = sum(1 for h in self._arriving.values() if h == new.tag)
            room = self.bases.future_ideal(snap, new) - sent
            spots = [snap.mineral_fields[t] for t in fields if t in snap.mineral_fields]
            if room <= 0 or not spots:
                continue
            movers = []
            for u in self.workers(snap):
                order = u.order
                if u.tag in taken or order is None or order.ability_id != self.gather:
                    continue
                base = base_of.get(order.target_tag or -1)
                if base is None or surplus.get(base, 0) <= 0 or self.parked(u.tag, snap):
                    continue
                spot = min(spots, key=partial(distance, u.position))
                ready, path = self.known_path(snap, u, spot, new)
                if not ready:  # its path asked this step: the answer first
                    continue
                walk = self.walk_s(u, spot, path)
                if walk >= t_left:  # it would arrive as the townhall finishes
                    movers.append((u.is_carrying, -surplus[base], u.tag, base, spot, walk))
            for _, _, tag, base, spot, walk in sorted(movers, key=lambda m: m[:3]):
                if room <= 0 or left <= 0:
                    break
                if surplus[base] <= 0 or self.left_alone(snap.own[tag], snap):  # selected: next
                    continue
                surplus[base] -= 1
                room -= 1
                left -= 1
                taken.add(tag)
                self._pre_to[tag] = (new.tag, spot)
                reason = (
                    f"pre-transfer: base {base} to new base {new.tag} "
                    f"({t_left:.0f} s left, a {walk:.0f} s walk)"
                )
                out.append(self.request(tag, reason=reason))
        return out

    # ------------------------------------------------------------ base balancing

    def base_counts(self, snap: Snapshot, halls: list[UnitView]) -> dict[int, int]:
        """Mineral workers per finished base, from the orders: gathering a mineral field at it,
        or returning cargo to it. A transferred worker counts at its new base as soon as it has
        the order (SC2's assigned_harvesters may lag while it walks)."""
        counts = {h.tag: 0 for h in halls}
        base_of = self._mineral_bases(snap, halls)
        for u in snap.own.values():
            if u.type_name not in self.worker_types or u.order is None:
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
        need + balance_slack (than its need, while another base has balance_min_room or more),
        its surplus moves to bases with room (need - count), at most balance_per_step a step,
        until it is down to its need. The need is SC2's ideal, less for a base running dry
        (copilot/macro/bases.py; Steven, 2026-11-24). Only workers gathering minerals
        there (never gas), not carrying if possible, not parked by the human; rule 4
        (min_human_quiet_ms) still applies in the lease manager. Flying, unfinished and
        mined-out-only bases have no room (townhalls() is finished and landed; a mined-out
        base has ideal 0). What balance_per_step leaves goes to a townhall being built
        (pre_transfer)."""
        c = self.idle_cfg
        halls = self.townhalls(snap)
        if not halls:
            return []
        counts = self.base_counts(snap, halls)
        need = {h.tag: self.bases.need(snap, h) for h in halls}
        out = self._balance(snap, taken, halls, counts, need) if len(halls) >= 2 else []
        taken = taken | {r.tag for r in out}
        base_of = self._mineral_bases(snap, halls)
        moved: Counter[int] = Counter()
        for tag in self._balance_to:
            order = snap.own[tag].order if tag in snap.own else None
            base = base_of.get(order.target_tag or -1) if order is not None else None
            if base is not None:
                moved[base] += 1
        surplus = {h.tag: counts[h.tag] - moved[h.tag] - need[h.tag] for h in halls}
        return out + self.pre_transfer(snap, taken, halls, surplus, c.balance_per_step - len(out))

    def _balance(
        self,
        snap: Snapshot,
        taken: set[int],
        halls: list[UnitView],
        counts: dict[int, int],
        need: dict[int, int],
    ) -> list[LeaseRequest]:
        c = self.idle_cfg
        # a base whose fields are all still snapshots waits a step (until they are seen)
        room = {h.tag: need[h.tag] - counts[h.tag] for h in halls if self._seen_minerals(h, snap)}
        room = {tag: n for tag, n in room.items() if n > 0}
        # A base starts sending past need + slack and keeps sending until it is at its need
        # (expand scenario 2026-11-23: without that it stopped at 18/16, the natural at 4/16).
        # With a base well short (balance_min_room: a new base), it starts once over its need
        # at all (Steven's game 2026-11-23: the main at 17-18/16, the natural at 3/16).
        big_room = c.balance_min_room > 0 and any(n >= c.balance_min_room for n in room.values())
        for h in halls:
            limit = need[h.tag] + (0 if big_room else c.balance_slack)
            if counts[h.tag] > limit:
                self._draining.add(h.tag)
            elif counts[h.tag] <= need[h.tag]:
                self._draining.discard(h.tag)
        self._draining &= {h.tag for h in halls}
        # by (surplus, tag): two bases over by as much must not compare UnitViews (TypeError,
        # the Protoss session's protoss_build crashed at 3:00 with 8940bac)
        full = sorted(
            ((counts[h.tag] - need[h.tag], h) for h in halls if h.tag in self._draining),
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
            for unit in self.first_free(movers, snap, min(surplus, left)):  # 348
                if not room:
                    break
                dest = max(room, key=lambda t: (room[t], -t))  # the base with the most room
                room[dest] -= 1
                if room[dest] <= 0:
                    del room[dest]
                self._balance_to[unit.tag] = dest
                shown = f"{counts[hall.tag]}/{hall.ideal_harvesters}"
                if need[hall.tag] < hall.ideal_harvesters:
                    shown += f" (needs {need[hall.tag]})"
                reason = f"balance: base {hall.tag} {shown} to base {dest}"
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
        pre = self._pre_to.get(unit.tag)
        if pre is not None:  # ahead to a townhall being built: walk to one of its fields
            self._arriving[unit.tag] = pre[0]
            self.moved["pre_transfer"] += 1
            self.moved_to[unit.tag] = pre[0]
            return Command(MOVE, target_point=pre[1])
        dest = self._balance_to.get(unit.tag)
        if dest is not None:
            mineral = self.mineral_at(dest, unit, snap)
            arrived = self._arriving.pop(unit.tag, None) is not None
            if mineral is not None and not arrived:
                self.moved["balance"] += 1
                self.moved_to[unit.tag] = dest
        else:
            mineral = self.mineral_for(unit, snap)
        return Command(self.gather, target_tag=mineral) if mineral is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("idle_worker", snap) if self.idle_workers(snap) else None

    def report(self) -> dict[str, Any]:
        """The post-game summary: workers it moved to another base (Steven, 2026-11-24)."""
        balance, ahead = self.moved["balance"], self.moved["pre_transfer"]
        return {
            "moved": balance + ahead,
            "balance": balance,
            "pre_transfer": ahead,
            "line": f"workers moved to another base: {balance + ahead} "
            f"({balance} balancing, {ahead} ahead of a new base)",
        }
