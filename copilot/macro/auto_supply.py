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

Placement (copilot/macro/placement.py): the bot answers `placement_wanted` after the
pipeline, near the main base, `base_offset` from the start location away from both the ramp
and the mineral line: a grid of spots with a lane of free ground around each supply building,
out of the mining paths and the add-on spots; spots of depots ordered but not yet started are
`reserved` and count as taken. None within `placement_distance`: a wider ring in the main out
to `placement_distance_max` (deviation 285). Depots are never lowered: with the lanes nothing
is walled in, and a lowered depot is no wall (Steven may build one on purpose).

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

Abandoned depots (Steven, 2026-12-15: "两个都修"; deviation 299; `finish_abandoned`), Terran
only: a Protoss building finishes alone, a Zerg drone becomes the building. A depot being built
whose SCV died or was pulled away stood half-built, counted as on the way, so no new depot came
and nobody finished it: a supply block in a fight (seen in safe_placement's run -214603). Now a
depot being built is abandoned when no SCV has an order on it (a build order at its spot, as a
new one has, or on its tag, as a resumed one has; a right-click on it) and its build progress
has not risen for `abandoned_after_s` (3 s; burnysc2's structures_without_construction_SCVs
asks the same two things). Then, by macro.placement's checks on its spot (copilot/macro/
danger.py: no building of ours lost near it lately, no visible enemy in reach; with
macro.placement.safe off too), and not hit within danger.HURT_S:
  safe     still on the way; the nearest mining SCV (not carrying, if one is) is sent to finish
           it: a right-click (SMART) on it, as a player resumes one. The lease ends once the
           SCV builds (restore keep, as a new depot's); one that never got there is asked
           again RESUME_RETRY_S later
  unsafe   not on the way, so a new depot is wanted as if it were not there (and goes to a
           safe spot); the shell is left (auto_cancel cancels it if it is dying), and finished
           once it is safe again
An SCV the human ordered within min_human_quiet_ms is not taken (the lease manager's rule 4).
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable

from sc2.constants import IS_CONSTRUCTING_SCV
from sc2.ids.ability_id import AbilityId

from copilot.config import AutoSupplyConfig, seconds_to_loops
from copilot.lease.ledger import SPENDING
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.base import MacroBase
from copilot.macro.danger import Danger
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

ORDER_SETTLE_S = 2.0  # a just-sent build order counts as "on the way" this long, seen or not
RESERVE_S = 15.0  # a depot spot is held this long for an SCV walking to it
MIN_RATE_SPAN_S = 5.0  # less history than this: no rate yet
# Abandoned depots (deviation 299): an SCV's right-click on a building being made builds it on;
# the orders that build (burnysc2's is_constructing_scv): a new one's target is the spot, a
# resumed one's the structure's tag
SMART = AbilityId.SMART.value
TERRAN_BUILDS = frozenset(a.value for a in IS_CONSTRUCTING_SCV)
RESUME_RETRY_S = 5.0  # a depot an SCV was sent to finish: not asked again for this long
SAME_SPOT = 1.0  # a build order's point this near a structure's center is for it
TERRAN_WORKER = "SCV"  # the one worker that builds a structure all along and can resume one
# SPENDING (now in copilot/lease/ledger.py, which also uses it): orders that cost money (rule 3:
# burnysc2's names): build, train (warp-ins and larva too), research, upgrade-to and morph
SPEND_SLACK_LOOPS = 4  # the human's order may show up a step before the money is seen gone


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
        self.ask_after = 0  # the bot found no spot: not asked again before this loop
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
        # wire(): auto_worker's opening_keep, the minerals the build's opening structure keeps
        # (Z46: the 12 pool before the 13 overlord)
        self.build_keep: Callable[[Snapshot], int] | None = None
        # abandoned depots (deviation 299): depot tag -> (its build progress, game seconds it
        # last rose); this step's abandoned ones and, of them, the unsafe ones' tags
        self._progress: dict[int, tuple[float, float]] = {}
        self._abandoned_loop = -1
        self._abandoned: list[UnitView] = []
        self._unsafe: frozenset[int] = frozenset()
        self._resume_for: dict[int, int] = {}  # SCV tag -> the depot it is sent to finish
        self._resume_asked: dict[int, int] = {}  # depot tag -> loop an SCV was last asked for it
        self._refused: dict[int, int] = {}  # SCV tag -> loop the lease manager refused it
        self.resumes = 0  # SCVs sent to finish a depot this game
        self.danger: Callable[[], Danger] | None = None  # wire(): Copilot.danger

    def wire(self, services: Services) -> None:
        """It looks ahead at what the production buildings take (deviation 169) and could
        start now (172), with its supply building's build time (170); the build's opening
        structure goes first (Z46, auto_worker's opening_keep); an abandoned depot is finished
        only where it is safe (299)."""
        self.danger = services.danger
        self.production = services.production_rate
        self.burst = services.idle_burst
        build_time = services.build_time
        if build_time is not None:
            item = self.race.supply_item
            self.build_time = lambda: build_time(item)
        worker = services.behavior("auto_worker")
        if isinstance(worker, AutoWorker):
            self.build_keep = worker.opening_keep

    def opening_first(self, snap: Snapshot, have: int) -> bool:
        """Z46: the build's opening structure (the 12 pool) keeps its minerals: the supply
        building waits for money above them, and saves up none of them meanwhile (what it
        held, the simulated player keeps whole: 300 for the pool and an overlord). Not while
        a block is urgent (never in the opening)."""
        keep = self.build_keep(snap) if self.build_keep is not None else 0
        return keep > 0 and not self.urgent_now and have - keep < self.supply.min_minerals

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
        show yet. Also drops the reservation of a spot once a depot stands there. An abandoned
        depot where it is not safe is not on the way (deviation 299)."""
        settle, keep = seconds_to_loops(ORDER_SETTLE_S), seconds_to_loops(RESERVE_S)
        standing = [
            u for u in snap.own.values() if u.type_name in self.depots and u.build_progress < 1.0
        ]
        unsafe = self.unsafe_abandoned(snap)
        unfinished = [u.position for u in standing]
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
        counted = sum(1 for u in standing if u.tag not in unsafe)
        return max(counted, ordered) + unseen

    # ------------------------------------------------------------ abandoned depots (299)

    def finishes(self) -> bool:
        """finish_abandoned is on and the race's worker builds all along (Terran's SCV)."""
        return self.supply.finish_abandoned and self.race.worker == TERRAN_WORKER

    def abandoned(self, snap: Snapshot) -> list[UnitView]:
        """This step's abandoned depots (the module docstring): being built, no SCV with an
        order on it, its progress not risen for abandoned_after_s. Also works out which of
        them are not safe (`unsafe_abandoned`). None while finishes() is off."""
        if snap.loop == self._abandoned_loop:
            return self._abandoned
        self._abandoned_loop = snap.loop
        if not self.finishes():
            self._progress, self._abandoned, self._unsafe = {}, [], frozenset()
            return self._abandoned
        building = [
            u
            for u in snap.own.values()
            if u.type_name in self.depots and u.build_progress < 1.0 and snap.alive(u.tag)
        ]
        progress: dict[int, tuple[float, float]] = {}
        for u in building:
            before = self._progress.get(u.tag)
            if before is None or u.build_progress > before[0] + 1e-6:
                progress[u.tag] = (u.build_progress, snap.time)  # new, or it rose
            else:
                progress[u.tag] = (u.build_progress, before[1])
        self._progress = progress
        wait = self.supply.abandoned_after_s
        stalled = [u for u in building if snap.time - progress[u.tag][1] >= wait]
        if stalled:
            tags, points = self._worked_on(snap)
            stalled = [
                u
                for u in stalled
                if u.tag not in tags and all(distance(p, u.position) >= SAME_SPOT for p in points)
            ]
        self._abandoned = stalled
        self._unsafe = frozenset(u.tag for u in stalled if not self.safe(u, snap))
        return stalled

    def unsafe_abandoned(self, snap: Snapshot) -> frozenset[int]:
        """Tags of this step's abandoned depots that are not safe to finish now."""
        self.abandoned(snap)
        return self._unsafe

    def _worked_on(self, snap: Snapshot) -> tuple[set[int], list[Point]]:
        """What the race's workers have orders on: units (a resumed build, a right-click) and
        the spots of their build orders (a new building's)."""
        tags: set[int] = set()
        points: list[Point] = []
        for w in snap.own.values():
            if w.type_name != self.race.worker:
                continue
            for o in w.orders:
                if o.target_tag is not None:
                    tags.add(o.target_tag)
                elif o.ability_id in TERRAN_BUILDS and o.target_point is not None:
                    points.append(o.target_point)
        return tags, points

    def safe(self, depot: UnitView, snap: Snapshot) -> bool:
        """macro.placement's checks on its spot (no building of ours lost near it lately, no
        visible enemy in reach), and not hit within danger.HURT_S. Checked with
        macro.placement.safe off too (it is about where to place; safe_placement's off trial
        sent five SCVs one after another to a depot in a roach's range); safe when not wired
        (a test)."""
        danger = self.danger() if self.danger is not None else None
        if danger is None:
            return True
        if danger.hurt_lately(depot.tag, snap.time):
            return False
        half = self.race.supply_footprint / 2
        return danger.check(snap, half).why(depot.position) is None

    def resume_requests(self, snap: Snapshot) -> list[LeaseRequest]:
        """A lease for the nearest mining SCV to each safe abandoned depot no SCV was sent to
        within RESUME_RETRY_S."""
        abandoned = self.abandoned(snap)
        retry = seconds_to_loops(RESUME_RETRY_S)
        self._resume_asked = {
            t: at for t, at in self._resume_asked.items() if snap.loop - at < retry
        }
        self._refused = {t: at for t, at in self._refused.items() if snap.loop - at < retry}
        found: list[LeaseRequest] = []
        taken = set(self._refused)
        for depot in abandoned:
            if depot.tag in self._unsafe or depot.tag in self._resume_asked:
                continue
            unit = self.builder(snap, depot.position, taken)
            if unit is None:
                continue
            taken.add(unit.tag)
            self._resume_for[unit.tag] = depot.tag
            self._resume_asked[depot.tag] = snap.loop
            reason = (
                f"finish {depot.type_name} {depot.tag} at {depot.build_progress:.2f}: "
                f"no SCV builds it"
            )
            found.append(self.request(unit.tag, reason=reason))
        return found

    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None:
        """The lease manager refused an SCV sent to finish a depot (the human ordered it just
        now, another behavior has it): another one is picked next step, not this one for
        RESUME_RETRY_S."""
        depot = self._resume_for.pop(request.tag, None)
        if depot is not None:
            self._resume_asked.pop(depot, None)
            self._refused[request.tag] = loop

    def resume_done(self, unit: UnitView, depot_tag: int, lease: Lease, snap: Snapshot) -> bool:
        """The SCV builds it (restore keep), or it is done or gone; or the SCV's order on it is
        not there ORDER_SETTLE_S after it was sent (refused, or taken away): asked again after
        RESUME_RETRY_S."""
        issued = lease.last_issued
        if issued is None or snap.step <= issued.step:
            return False
        depot = snap.own.get(depot_tag)
        if depot is None or depot.build_progress >= 1.0 or unit.is_constructing:
            return True
        if any(o.target_tag == depot_tag for o in unit.orders):
            return False  # on its way
        return snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)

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

    def builder(
        self, snap: Snapshot, spot: Point, taken: set[int] | frozenset[int] = frozenset()
    ) -> UnitView | None:
        """The mining worker nearest the spot, not carrying if one is (not one in `taken`)."""
        mining = [
            u
            for u in self.workers(snap)
            if u.order and u.order.ability_id in self.mining and u.tag not in taken
        ]
        mining = self.off_gas(mining, snap)
        empty = [u for u in mining if not u.is_carrying]
        pool = empty or mining
        return min(pool, key=lambda u: distance(u.position, spot)) if pool else None

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        """SCVs to finish the abandoned depots (deviation 299), then a new supply building."""
        resume = self.resume_requests(snap) if self.finishes() else []
        found = self.new_supply(snap)
        if any(r.tag == f.tag for r in resume for f in found):
            return resume  # the same SCV: the new depot's builder is picked next step
        for request in found:
            self._resume_for.pop(request.tag, None)  # an old resume's SCV builds a new depot
        return resume + found

    def new_supply(self, snap: Snapshot) -> list[LeaseRequest]:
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
        if self.opening_first(snap, left):  # Z46: the build's 12 pool (or 12 rax) first
            self.placement_wanted = self.placement is None
            return []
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
        depot = self._resume_for.get(unit.tag)
        if depot is not None:  # sent to finish an abandoned depot: right-click it, once
            if issued is not None:
                return None
            self.resumes += 1
            return Command(SMART, target_tag=depot)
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
        depot = self._resume_for.get(unit.tag)
        if depot is not None:
            finished = self.resume_done(unit, depot, lease, snap)
            if finished:
                del self._resume_for[unit.tag]
            return finished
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
