"""auto_supply: build a supply depot before supply runs out (Steven: "avoid life limit").

Trigger (all of them): supply_cap < 200; minerals >= `min_minerals` (100); a placement is known;
and, by phase:
  - the opening (supply_cap below `late_from_cap`, 31, before it first got there: a cap
    that drops back after losses is not the opening, deviation 171): the old rule. One
    depot at a time, when supply_left <= `early_supply_left` (3).
  - after it: fewer than `max_depots` (3) on the way, and
        supply_left + depot_supply x (on the way) <= max(late_supply_left, rate x lead_s + margin)
    i.e. at the rate seen, keep `margin` (2) free when a depot ordered now would land
    (`lead_s` 25 s: 21 s to build plus walking). Every depot on the way lands before that.
    Supply below what is used (supply buildings lost): as many on the way as the deficit plus
    that need, more than max_depots if it takes more (round 2, 2026-11-25: pylons killed,
    36/46 -> 29/23 with 5000 banked, one pylon at a time).
rate is how fast supply_used rose: the larger of the last `rate_window_s` (30 s) and its last
third (10 s), so a jump in production counts at once; and, with `production_rate`, at least the
supply a second the production buildings take while they keep making what they make now
(Coach.production_rate: a unit's supply over its build time; deviation 169), so a ramp counts
before the supply rises (simtest 2026-11-24: 48 -> 53 of 54 in 5 s at 4:50, blocked 8 s).
Urgent holds (Steven, 2026-11-24: "Yes, hold longer"; deviation 170): when the supply left
(and on the way) is less than the production will use before a supply building ordered now
gives its supply (the rate above x its build time from the game data, plus `urgent_walk_s`
for a builder; an overlord has no walk), a block is coming whatever happens next. Then the
money is saved up for it (held, even below the cost) with no max_hold_s limit, until the
supply building is ordered (or placed), at most `urgent_hold_max_s` (20 s) so it cannot stick;
the screen says `Save 100: Supply Depot (urgent)`, and money you spend from it brings the
coach's money_taken line. Not urgent: the holds are as before (max_hold_s). Not in the opening
(supply_cap below late_from_cap): there a depot's 24 s against an SCV every 12 s calls 2 left
urgent, and holding the money from 0:05 only kept auto_worker from training the SCVs
(scenario money, 2026-11-24); the opening keeps its own rule.
A build order the game dropped (you spent the money in the same step: no error, the SCV never
gets the order) ends the lease after ORDER_SETTLE_S, and the depot is asked for again; before,
the SCV was held for the whole max_duration_s (8 s) with nothing built.
Why (Steven's game 2026-11-22): one depot at a time, 5 blocks and 32 s from minute 5 on. The
macro scenario's load part (production ramping up to 0.5 supply/s) then showed: with margin 1
the rate seen ran a little behind a ramp and left short blocks, so margin 2; a projection
that also ordered for gaps before the depots on the way land only over-ordered (3 depots at
15/15 in the opening) without closing those gaps; and the opening keeps one depot at a time.
"On the way": unfinished depots or SCVs carrying the order (the larger of the two, since a
building SCV keeps its order), plus orders just sent that the observation does not show yet.

Placement: the bot (copilot/bot.py) answers `placement_wanted` near the main base,
`base_offset` from the start location away from both the ramp and the mineral line; it is an
awaited query, so it runs outside the pipeline and only when wanted. The spots are a grid
around that point with SPOT_GAP (1 cell) of free ground between a supply building and every
own structure, mineral field and geyser (`spaced_spots`): depots stand in rows with lanes
between them, so they never close a pocket (2026-11-26: seven depots flush on a 2-cell grid
walled an SCV in; it stood idle 11 times from 7:12 to 9:39 and idle_worker could not get it
out), never stand in the path between a townhall and its minerals, and leave a production
building's add-on spot free. The game answers which of them can be placed (one `can_place`
query for all), and the nearest one is taken. Spots of depots ordered but not yet started are
`reserved`: they count as taken. Depots are never lowered: with the lanes nothing is walled
in, and a lowered depot is no wall (Steven may build one on purpose).

The lease takes a mining SCV (not carrying, if possible) nearest the spot and sends one
TERRANBUILD_SUPPLYDEPOT. It ends as soon as the SCV is constructing (a Terran SCV builds for the
whole build time, much longer than a lease), with restore "keep"; when the depot is done the SCV
goes idle and idle_worker sends it back to mining.
remind mode (Phase 3): auto_supply says nothing itself; the coach's supply_soon /
supply_blocked rules speak whenever auto_supply is not on auto (copilot/coach/rules.py).

The building, its order and the worker are the race's (`supply_item`, `supply_build`,
`worker`, `mining` in copilot/races/<race>.py): Terran's depot, TERRANBUILD_SUPPLYDEPOT, SCV.
A race whose builder leaves (`builder_stays` False: a probe places a pylon and is free) ends the
lease once the order is taken (the building stands unfinished at the spot, or the worker's
build order is gone after it was seen, or never showed within ORDER_SETTLE_S), restore "prior":
back to mining. A race whose supply is made differently (larva) subclasses this in its module.

A human group order on the builder (Steven's rule: "No, keep helping"; 2026-11-23, the Protoss
session's protoss_cocontrol): the lease is kept, the build order is sent again, and the lease is
not done until the building is placed. Then the group order is restored: a probe follows it at
once; an SCV, which must stay for the whole build, gets it queued behind the build and goes
when the depot is done (not back to mining).
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence

from copilot.config import AutoSupplyConfig, seconds_to_loops
from copilot.lease.ledger import SPENDING
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

ORDER_SETTLE_S = 2.0  # a just-sent build order counts as "on the way" this long, seen or not
SPOT_GAP = 1.0  # cells of free ground around a supply building (the module docstring)
MAX_SPOTS = 64  # candidate spots in one placement query, nearest first
MINING_LANE = 1.5  # a spot this near the line from a townhall to its minerals is in the path
MINING_REACH = 12.0  # a mineral field this near a townhall is its (the path to it is kept)
RESERVE_S = 15.0  # a depot spot is held this long for an SCV walking to it
MIN_RATE_SPAN_S = 5.0  # less history than this: no rate yet
# SPENDING (now in copilot/lease/ledger.py, which also uses it): orders that cost money (rule 3:
# burnysc2's names): build, train (warp-ins and larva too), research, upgrade-to and morph
SPEND_SLACK_LOOPS = 4  # the human's order may show up a step before the money is seen gone


Footprint = tuple[float, float, float]  # center x, y and half the side (a square)


def _to_segment(p: Point, a: Point, b: Point) -> float:
    ab = (b[0] - a[0], b[1] - a[1])
    length = ab[0] ** 2 + ab[1] ** 2
    t = 0.0 if length == 0 else ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / length
    t = max(0.0, min(1.0, t))
    return math.dist(p, (a[0] + t * ab[0], a[1] + t * ab[1]))


def spaced_spots(
    near: Point,
    size: float,
    reach: float,
    taken: list[Footprint],
    mining: Sequence[tuple[Point, Point]] = (),
    gap: float = SPOT_GAP,
) -> list[Point]:
    """Spots for a size x size building on a grid around `near` (pitch size + gap; centers on
    whole cells for an even size, half cells for an odd one, as the game places them), within
    `reach`, nearest first, at most MAX_SPOTS: each at least `gap` cells from every `taken`
    footprint and MINING_LANE plus its half from every (townhall, mineral) line in `mining`."""
    half = size / 2
    offset = 0.0 if round(size) % 2 == 0 else 0.5
    cx = round(near[0] - offset) + offset
    cy = round(near[1] - offset) + offset
    pitch = size + gap
    steps = int(reach // pitch)
    out: list[Point] = []
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            p = (cx + i * pitch, cy + j * pitch)
            if math.dist(p, near) > reach:
                continue
            if any(max(abs(p[0] - x), abs(p[1] - y)) - half - h < gap for x, y, h in taken):
                continue
            if any(_to_segment(p, a, b) < half + MINING_LANE for a, b in mining):
                continue
            out.append(p)
    out.sort(key=lambda p: math.dist(p, near))
    return out[:MAX_SPOTS]


class AutoSupply(MacroBase):
    id = "auto_supply"

    def __init__(self, cfg: AutoSupplyConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.supply = cfg
        self.build_ability = race.supply_build_id  # TERRANBUILD_SUPPLYDEPOT
        self.depots = race.same_as(race.supply_item)  # SUPPLYDEPOT, SUPPLYDEPOTLOWERED
        self.mining = race.mining_ids
        if not race.builder_stays:
            self.restore = "prior"  # the builder is free at once: back to what it did (mining)
        self._order_seen: set[int] = set()  # builders whose build order the game has shown
        self.placement: Point | None = None  # filled in by the bot
        self.placement_wanted = False
        self._sent: dict[int, tuple[int, Point]] = {}  # builder tag -> (loop, spot) just ordered
        self._history: deque[tuple[float, float]] = deque()  # (time, supply_used)
        self._past_opening = False  # the cap once reached late_from_cap
        self.save_supply_left = cfg.save_supply_left  # P10 (0: never; Protoss sets its own)
        self._history_loop = -1
        # wire(): Coach.production_rate (supply a second the production takes)
        self.production: Callable[[Snapshot], float] | None = None
        # wire(): Coach.idle_burst (supply idle production could start with the bank)
        self.burst: Callable[[Snapshot], float] | None = None
        # wire(): the supply building's build time, game seconds (GameFacts.times)
        self.build_time: Callable[[], float | None] | None = None
        self._urgent_since: float | None = None  # the current urgent hold began
        self._urgent_capped = False  # it ran urgent_hold_max_s: not again until it ends
        self.urgent_now = False  # this step (the coach's money_taken, the summary)
        self.urgent_holds = 0  # urgent holds begun (the summary)
        # money the human spent (Steven, 2026-11-24): see _watch_money
        self._human_spent_at: int | None = None
        self._occasion: int | None = None  # loop the current occasion began (building wanted)
        self._taken = False  # in this occasion the human spent money held for it
        self._last_loop = -1  # the loop of the last find_triggers
        self.money_short: tuple[int, str] | None = None  # (occasion, item) for the coach

    def wire(self, services: Services) -> None:
        """It looks ahead at what the production buildings take (deviation 169) and could
        start now (172), with its supply building's build time (170)."""
        self.production = services.production_rate
        self.burst = services.idle_burst
        build_time = services.build_time
        if build_time is not None:
            item = self.race.supply_item
            self.build_time = lambda: build_time(item)

    walks = True  # the supply building is placed by a worker that walks there first

    def lead(self) -> float:
        """Game seconds from ordering a supply building to its supply: its build time (the
        game data) plus urgent_walk_s for a builder; lead_s without the game data."""
        seconds = self.build_time() if self.build_time is not None else None
        if not seconds:
            return self.supply.lead_s
        return seconds + (self.supply.urgent_walk_s if self.walks else 0.0)

    def urgent(self, snap: Snapshot) -> bool:
        """A supply block is coming even if a supply building were ordered now: supply left,
        plus on the way, below the production's use over lead() (and not past the safety cap
        urgent_hold_max_s; a capped one waits until the urgency ends)."""
        s = self.supply
        coming = self.on_the_way(snap)
        in_hand = snap.supply_left + s.depot_supply * coming
        now = (
            s.urgent_hold
            and not self.opening(snap)  # see the docstring
            and 0 < snap.supply_cap < 200
            and snap.supply_cap + s.depot_supply * coming < 200
            and in_hand < self.rate(snap) * self.lead()
        )
        if not now:
            self._urgent_since, self._urgent_capped = None, False
            return False
        if self._urgent_since is None:
            self._urgent_since = snap.time
            self.urgent_holds += 1
        if snap.time - self._urgent_since > s.urgent_hold_max_s:
            self._urgent_capped = True
        return not self._urgent_capped

    def urgent_step(self, snap: Snapshot, needed: bool) -> bool:
        """This step's urgency (`urgent_now`); a supply building no longer needed (ordered,
        placed) ends the urgent hold, and its safety cap starts again with the next one."""
        if not needed:
            self._urgent_since, self._urgent_capped = None, False
            self.urgent_now = False
        else:
            self.urgent_now = self.urgent(snap)
        return self.urgent_now

    def saving(self, snap: Snapshot) -> bool:
        """P10, every race (Protoss's since 2026-11-23; shared 2026-11-26): the opening,
        supply left at most `save_supply_left`, the supply building wanted and not affordable
        yet: every mineral is held for it, once it can be paid within max_hold_s (Steven,
        2026-11-24: hold money as short as possible). Without it the worker production spent
        each 50 first (Protoss: the first pylon at 17-19 s, 15 s blocked at 15/15)."""
        return (
            self.save_supply_left > 0
            and self.opening(snap)
            and snap.supply_left <= self.save_supply_left
            and self.budget.left(snap, self.id)[0] < self.supply.min_minerals
            and self.needed(snap)
        )

    def opening(self, snap: Snapshot) -> bool:
        """Below late_from_cap and never past it: a cap that drops back (supply buildings
        killed) is not the opening again."""
        if snap.supply_cap >= self.supply.late_from_cap:
            self._past_opening = True
        return not self._past_opening

    def threshold(self, snap: Snapshot) -> int:
        if self.opening(snap):
            return self.supply.early_supply_left
        return self.supply.late_supply_left

    def rate(self, snap: Snapshot) -> float:
        """Supply per second: the larger of the whole window and its last third (0 until there
        is MIN_RATE_SPAN_S of history)."""
        if snap.loop != self._history_loop:
            self._history_loop = snap.loop
            self._history.append((snap.time, snap.supply_used))
            while self._history and snap.time - self._history[0][0] > self.supply.rate_window_s:
                self._history.popleft()
        best = 0.0
        for window in (self.supply.rate_window_s, self.supply.rate_window_s / 3):
            since = [(t, used) for t, used in self._history if snap.time - t <= window]
            first_time, first_used = since[0]
            span = snap.time - first_time
            if span >= MIN_RATE_SPAN_S:
                best = max(best, (snap.supply_used - first_used) / span)
        if self.supply.production_rate and self.production is not None:
            best = max(best, self.production(snap))
        return best

    def on_the_way(self, snap: Snapshot) -> int:
        """Depots on the way: unfinished ones or SCVs carrying the order, the larger of the two
        (an SCV keeps the order while it builds, and `is_constructing` is set from the order, so
        walking and building look alike), plus orders just sent that the observation does not
        show yet. Also drops the reservation of a spot once a depot stands there."""
        settle, keep = seconds_to_loops(ORDER_SETTLE_S), seconds_to_loops(RESERVE_S)
        unfinished = [
            u.position
            for u in snap.own.values()
            if u.type_name in self.depots and u.build_progress < 1.0
        ]
        build = self.build_ability
        ordered = sum(1 for u in snap.own.values() if any(o.ability_id == build for o in u.orders))
        unseen = 0
        for tag, (loop, spot) in list(self._sent.items()):
            unit = snap.own.get(tag)
            has_order = unit is not None and any(
                o.ability_id == self.build_ability for o in unit.orders
            )
            placed = any(distance(p, spot) < 1.0 for p in unfinished)
            age = snap.loop - loop
            if placed or age > keep or (age >= settle and not has_order):
                del self._sent[tag]  # standing, gone, or given up: no longer reserved
            elif not has_order:
                unseen += 1
        return max(len(unfinished), ordered) + unseen

    def in_progress(self, snap: Snapshot) -> bool:
        return self.on_the_way(snap) > 0

    def ahead(self, snap: Snapshot) -> int:
        """After the opening: supply to have in hand (left + on the way) when a depot ordered now
        would land: rate x lead_s + margin, at least late_supply_left; with `idle_burst`, plus
        what the idle production could start right now with the money banked (Coach.idle_burst:
        a rate cannot see production that has not started; deviation 172)."""
        s = self.supply
        need = self.rate(snap) * s.lead_s + s.margin
        if s.idle_burst and self.burst is not None and not self.opening(snap):
            need += self.burst(snap)
        return max(self.threshold(snap), math.ceil(need - 1e-9))  # 3.0000000001 is 3

    def needed(self, snap: Snapshot) -> bool:
        """See the module docstring: the old rule in the opening, keeping ahead after it."""
        s = self.supply
        if snap.supply_cap >= 200:
            return False
        rate_ahead = self.ahead(snap)  # also keeps the rate history going in the opening
        coming = self.on_the_way(snap)
        opening = self.opening(snap)
        most = s.max_depots
        if snap.supply_left < 0:  # supply buildings lost: the deficit and the need, at once
            most = max(most, math.ceil((rate_ahead - snap.supply_left) / s.depot_supply))
        if coming >= (1 if opening else most):
            return False
        if snap.supply_cap + s.depot_supply * coming >= 200:
            return False
        in_hand = snap.supply_left + s.depot_supply * coming
        return in_hand <= (self.threshold(snap) if opening else rate_ahead)

    def reserved(self) -> list[Point]:
        """Spots of depots ordered but not started: the bot does not place another there."""
        return [spot for _, spot in self._sent.values()]

    def builder(self, snap: Snapshot, spot: Point) -> UnitView | None:
        mining = [u for u in self.workers(snap) if u.order and u.order.ability_id in self.mining]
        mining = self.off_gas(mining, snap)
        empty = [u for u in mining if not u.is_carrying]
        pool = empty or mining
        return min(pool, key=lambda u: distance(u.position, spot)) if pool else None

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        # The depot's minerals are held from the other macro behaviors (Budget) as soon as one
        # is wanted, also while the bot still looks for a spot: auto_worker runs after it. SC2
        # takes the money when the worker gets the build order (scenario money, 2026-11-24),
        # so nothing is held after that. A race's subclass may save up (hold less than the
        # cost): only when it can be paid within max_hold_s (Steven, 2026-11-24: hold money
        # as short as possible), and the spot is looked for meanwhile.
        cost = self.supply.min_minerals
        needed = self.needed(snap)
        self.urgent_step(snap, needed)
        self._watch_money(snap, needed, cost)
        if not needed:
            self.placement_wanted = False
            return []
        left = self.budget.left(snap, self.id)[0]
        if self.urgent_now:
            self.budget.mark_urgent(snap, self.id)
        if left < cost and self.urgent_now:
            # urgent: save up whatever it takes, until the supply building is ordered
            self.budget.allow_saving(snap, self.id, True)
            self.budget.take(snap, self.id, max(0, left))
            if self.placement is None:
                self.placement_wanted = True  # the spot is ready by the time the money is
            return []
        if left < cost:
            eta = (cost - left) / self.income(snap)
            soon = self.supply.max_hold_s <= 0 or eta <= self.supply.max_hold_s
            self.budget.allow_saving(snap, self.id, soon)
            if soon and self.saving(snap):  # P10: the opening's, paid within max_hold_s
                self.budget.take(snap, self.id, max(0, left))  # nothing left for a worker
            if self.placement is None:
                self.placement_wanted = soon  # the spot is ready by the time the money is
            return []
        self.budget.take(snap, self.id, cost)
        if self.placement is None:
            self.placement_wanted = True
            return []
        unit = self.builder(snap, self.placement)
        if unit is None:
            return []
        supply_left, coming = snap.supply_left, self.on_the_way(snap)
        item = self.race.supply_item.lower()  # "pylon at", not "depot at", for Protoss
        reason = f"supply {supply_left:.0f} left, {coming} on the way, {item} at {self.placement}"
        return [self.request(unit.tag, reason=reason)]

    def income(self, snap: Snapshot) -> float:
        """Minerals a second: mining workers x income_per_worker_s (at least one worker)."""
        miners = sum(1 for u in self.workers(snap) if u.order and u.order.ability_id in self.mining)
        return max(1, miners) * self.supply.income_per_worker_s

    # ------------------------------------------------------------ money the human spent

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """The pipeline reports every human order to an own unit: a build, train, research or
        morph spends money (Steven, 2026-11-24: "被我不小心花掉了")."""
        if observed.ability_id in SPENDING:
            self._human_spent_at = loop

    def _watch_money(self, snap: Snapshot, needed: bool, cost: int) -> None:
        """`money_short`: (occasion, item) while money held for the supply building is gone
        because the human spent it. One occasion: from the building wanted until it is ordered
        (SC2 takes the money then) or no longer needed. Taken: when the last step ended the
        Budget held some for it (saving up, or the whole cost while the spot was found), the
        human gave a spending order since, and less than that is here now. Said while short
        of the cost and supply will block soon (supply left at most the threshold): the
        coach's money_taken. Money spent that was not held is not taken."""
        held = self.budget.last.get(self.id, 0)
        last, self._last_loop = self._last_loop, snap.loop
        if not needed:
            self._occasion, self._taken, self.money_short = None, False, None
            return
        if self._occasion is None:
            self._occasion, self._taken = snap.loop, False
        spent = self._human_spent_at
        if held > 0 and snap.minerals < held and spent is not None:
            self._taken = self._taken or spent >= last - SPEND_SLACK_LOOPS
        close = snap.supply_left <= self.threshold(snap) or self.urgent_now
        short = snap.minerals < cost and close
        item = self.race.supply_item
        self.money_short = (self._occasion, item) if self._taken and short else None

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        issued = lease.last_issued
        if issued is not None:
            if lease.following_group_order() and not self.placed(issued.command, snap):
                return self.reassert(unit, lease)
            return None
        if self.placement is None:
            return None
        spot, self.placement = self.placement, None  # used once; find a fresh one next time
        self._sent[unit.tag] = (snap.loop, spot)
        self.placement_wanted = False
        return Command(self.build_ability, target_point=spot)

    def reassert(self, unit: UnitView, lease: Lease) -> Command | None:
        """A human group order (>= group_order_min_units) took the builder along: the lease
        is kept (Steven: "No, keep helping"), so send the same build order again; the group
        order is restored when the lease ends. The builder finishes placing the building
        first, then follows it: a probe at once, an SCV (builder_stays) only once the depot
        is done (the restore is queued behind the build)."""
        self._order_seen.discard(unit.tag)  # the human's order replaced it: watch it anew
        if self.race.builder_stays:
            lease.restore_queued = True
        return lease.last_issued.command if lease.last_issued is not None else None

    def placed(self, command: Command, snap: Snapshot) -> bool:
        """An unfinished supply building stands at the command's spot."""
        spot = command.target_point
        return spot is not None and any(
            u.type_name in self.depots
            and u.build_progress < 1.0
            and distance(u.position, spot) < 1.0
            for u in snap.own.values()
        )

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if issued is None or snap.step <= issued.step:
            return False
        if lease.following_group_order():  # the human's group order runs: until re-asserted,
            return self.placed(issued.command, snap)  # done only if the building stands
        if self.race.builder_stays:
            if unit.is_constructing:  # an SCV builds for the whole build time
                return True
            # never got the build order (the game dropped it: you spent the money in the same
            # step), or lost it (refused at the spot): free it, the depot is asked for again
            return snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)
        return self.order_taken(unit, lease, snap)

    def order_taken(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """Builder leaves (`builder_stays` False): the building stands unfinished at the spot,
        or the build order is gone after the game showed it (placed, or refused), or it never
        showed within ORDER_SETTLE_S. Before the order shows, a missing order means nothing:
        the observation may lag the command by a step."""
        if lease.last_issued is not None and self.placed(lease.last_issued.command, snap):
            self._order_seen.discard(unit.tag)
            return True
        if any(o.ability_id == self.build_ability for o in unit.orders):
            self._order_seen.add(unit.tag)
            return False
        if unit.tag in self._order_seen:
            self._order_seen.discard(unit.tag)
            return True
        issued = lease.last_issued
        return issued is not None and snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)
