"""auto_gas: finished gas buildings get their workers (Steven, 2026-11-23, after a Protoss game:
"the miner/worker auto build/assign seems not works for gas"). Shared by every race: the gas
buildings (refinery, assimilator, extractor) and the worker are the race's RaceProfile
(deviation 83).

auto_worker already trains 3 workers per finished gas building, but nothing sent them there:
the surplus stayed on minerals (a 23/16 base next to 0/3 assimilators in his game).

Trigger: a finished gas building with gas left (ideal_harvesters > 0) within GAS_BASE_RADIUS of
a finished townhall, with fewer workers than `workers_per_gas` (and the game's ideal, 3). A
worker on it is one whose order is gathering that building, or returning cargo since it was,
or one that went into it (a worker inside a gas building is not in the observation) and has
not come out yet; SC2's assigned_harvesters when that is higher. After a pause (!gas off, then
auto) it watches WARMUP_S before sending anyone; a gas building that just finished waits
`finished_grace_s` (the SCV that built a refinery mines it by itself). Each missing worker is a
mineral worker of that base (gathering a field within MINERAL_RADIUS of its townhall; one not
carrying minerals first, then the nearest to the gas; when none is free it waits), or the
nearest mineral worker anywhere when that base has no mineral workers at all. At most
`per_step` a step; one gather order per lease, done the next step, restore keep (it carries on
mining gas).

The human comes first:
  - rule 4: a worker you ordered within `min_human_quiet_ms` (5 s) is not taken
  - you take a worker off a gas building (any order to it but that gas, a group order
    included): that building is left at what you left it for `human_hold_s` (60 s); your own
    order to put a worker on it ends the wait. Sending a gas worker to build something is not
    taking it off: its place is filled at once
  - !gas off|remind|auto (chat), and workers_per_gas 0-3 in config/default.yaml
With `fix_overfill`, a gas building with more workers than the game's ideal (3) sends the extra
back to the minerals of its base (Steven's game had a 6/3 assimilator for ten minutes).
remind mode: "气矿缺农民" while a gas building is short.

How many (Steven, 2026-11-24: "根据现在剩余气的情况, 你来决定安排多少个农民. 哪怕我把他拖走了,
但是你发现气不够了, 你就把他拖进去", then "如果发现气矿总是不够用的, 就多拖; 如果发现气满了用不了了,
就少拖"; deviation 163): a target per gas building, from how the gas is used, watched every
PLAN_S over the last `watch_s`:
  - short: in at least `waiting_share` of that time something waited on gas (Coach.gas_wait:
    the build's due step, or a gas unit of the army mix a finished producer could make, that
    the minerals would pay for and the gas would not): one worker more (up to workers_per_gas
    a gas building); a gas building you took workers off is filled again first, at once,
    `short_hold_s` after your order (rule 4 holds the worker itself for min_human_quiet_ms),
    however long ago that was (simtest 2026-11-24: pulled at 3:13, the 60 s hold over, gas
    short at 4:40 and only one a min_change_s came back; deviation 166)
  - piling up: the bank stayed at `bank_high` or more all that time, was not spent, nothing
    waited, and minerals are short (below `minerals_short`): one worker less, the one on the
    emptiest gas building; it goes to the minerals of its base (the overfill path). Not while
    the build's next `window_s` wants more gas than the bank has (Coach.gas_soon: a hint only)
  - neither: as it is; a gas building you took workers off stays so, one you put one on is
    not lowered for human_hold_s
One change at most every `min_change_s`; one more (gas short) every `min_change_up_s` (5 s),
but not within min_change_s of taking one off, so a flapping signal changes nothing faster
(simtest round 2, 2026-11-25: a Lair waited on gas 15 s with an extractor empty while the
plan put one back every 15 s; deviation 171).

The spending (value runs 2026-11-25, deviation 176: with the copilot on the player waited on
gas longer than alone, Protoss 1v1 44 s against 0 a 10 minutes, Zerg 2v2 27 against 0; the
bank sat at ~250 unspent, workers came off, then the build's colossus or a roach wave spent it
and everything waited): gas spent a second is measured, what came in (the game's income, a
minute's rate) less what the bank grew, over `spend_window_s` and over its last 30 s (a
burst); the pace wanted is the most of those and the army mix's production (Coach.gas_soon,
which leaves Zerg larva out). With the build's gas in the window to pay first:
  - one less only if the bank still lasts `keep_s` at that pace with one worker fewer (a
    worker's share: the income over the workers on gas)
  - one more as soon as the bank would not last `window_s` with what is on gas now (before
    anything waits), or something waited waiting_share of the last `short_watch_s`
  - none less for `up_hold_s` after one more With nothing to watch (no build step and no army mix
unit that costs gas): workers_per_gas each, one less each time while the bank piles up, one
more below `bank_low`; your take-off holds human_hold_s as before. auto_worker counts the gas
buildings at these targets (no worker trained for a gas place left empty on purpose). remind
mode: "气不够了, 派农民去采气" / "气太多了, 可以拉几个去采矿", and the numbers on screen
(`screen`). `plan: false` is the old way.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from itertools import pairwise
from typing import TYPE_CHECKING

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoGasConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import GAS_IDEAL, MacroBase, nearest
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

if TYPE_CHECKING:
    from copilot.coach.rules import GasSoon

GasDemand = Callable[[Snapshot, float, float], "GasSoon | None"]  # (snap, window, supply/s)
GasWait = Callable[[Snapshot], "tuple[bool, str | None]"]  # (anything to watch, what waits)

GAS_BASE_RADIUS = 12.0  # a gas building this close to a finished townhall is that base's
MINERAL_RADIUS = 10.0  # idle_worker's: a mineral field this close to a townhall is its
LOST_S = 4.0  # a gas worker unseen this long (dead out of sight?) is forgotten
SENT_S = 2.0  # a worker sent to gas counts there this long before its order shows it
REJECTED_S = 2.0  # a worker the lease manager refused is not asked for again this long
# Switched back on (!gas auto) after a pause: watch this long before sending anyone, so the
# workers inside a gas building come out and are seen (otherwise SC2's count and the copilot's
# could each miss different workers, and one too many is sent)
WARMUP_S = 4.0
PLAN_S = 1.0  # the targets are worked out this often
MIN_WATCH_S = 10.0  # watched at least this long before gas is called short
SPEND_SHORT_S = 30.0  # the recent spending: a burst (a Zerg wave from larva) shows here first
MIN_SPEND_S = 10.0  # spending measured over at least this long
SUPPLY_S = 60.0  # the supply pace: over this long
ACTING_S = 2.0  # auto_worker counts the targets while the plan was used this recently
SMART = AbilityId.SMART.value
# A gas worker you send to build is borrowed, not taken off gas: no hold (its place is filled)
BUILDS = frozenset(
    a.value for a in AbilityId if a.name.startswith(("TERRANBUILD_", "PROTOSSBUILD_", "ZERGBUILD_"))
)


class AutoGas(MacroBase):
    id = "auto_gas"

    def __init__(self, cfg: AutoGasConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.gas_cfg = cfg
        self.gather = race.gather_id
        self.returns = race.mining_ids - {race.gather_id}
        self.gas_types = race.gas_buildings
        self.hold_loops = seconds_to_loops(cfg.human_hold_s)
        self.quiet_loops = cfg.min_human_quiet_loops
        self.lost_loops = seconds_to_loops(LOST_S)
        self.sent_loops = seconds_to_loops(SENT_S)
        self.rejected_loops = seconds_to_loops(REJECTED_S)
        self.warmup_loops = seconds_to_loops(WARMUP_S)
        self.grace_loops = seconds_to_loops(cfg.finished_grace_s)
        self.finished_at: dict[int, int] = {}  # gas building -> loop first seen finished
        self._warm_until = -1
        self.on_gas: dict[int, int] = {}  # worker tag -> the gas building it works
        self.last_seen: dict[int, int] = {}  # gas worker -> last loop it was in the observation
        self.held_until: dict[int, int] = {}  # gas building -> loop: you took a worker off it
        self.last_human: dict[int, int] = {}  # worker -> loop of your last order to it
        self.sent: dict[int, tuple[int, int]] = {}  # worker -> (gas building, loop sent)
        self.skip_until: dict[int, int] = {}  # worker -> loop: refused by the lease manager
        self._gas_seen: set[int] = set()  # every gas building tag seen (your orders to them)
        self._plan: dict[int, int] = {}  # this step's requests: worker -> target tag
        self._observed = -1
        # the plan (deviation 163)
        self.demand: GasDemand | None = None  # wire(): Coach.gas_soon (a hint)
        self.watch: GasWait | None = None  # wire(): Coach.gas_wait
        self.watching = False  # something to watch (else the old 3 each)
        self.waiting_for: str | None = None  # what waits on gas now (ASCII)
        self.before: dict[int, int] = {}  # gas building -> its target before you took one off
        self._seen: deque[tuple[float, int, bool]] = deque()  # (time, bank, something waited)
        self._changed_at = -(10**9)  # loop of the plan's last change
        self._up_at = -(10**9)  # loop of its last one more
        self._down_at = -(10**9)  # loop of its last one less
        self.target: dict[int, int] = {}  # gas building -> workers wanted on it
        self.lowered_at: dict[int, int] = {}  # gas building -> loop its target last went down
        self.took_at: dict[int, int] = {}  # gas building -> loop you last took a worker off it
        self.put_at: dict[int, int] = {}  # gas building -> loop you last put a worker on it
        self.kept_until: dict[int, int] = {}  # gas building -> loop: you put one on, not lowered
        self.gas_short = False
        self.gas_plenty = False
        self.soon: GasSoon | None = None
        self.screen: str | None = None  # ASCII: the plan's numbers (remind mode's screen line)
        self._next_plan = -1
        self._acting = -1  # loop the plan was last used on auto
        self._supply: deque[tuple[float, float]] = deque()  # (game seconds, supply used)
        # the spending (deviation 176): (game seconds, bank, the game's gas income a minute)
        self._flow: deque[tuple[float, int, float]] = deque()
        self.spend_s = 0.0  # gas a second spent lately (the most of the long and short views)
        self.need_s = 0.0  # gas a second wanted: that, or the army mix's production
        self.lasts = True  # the bank lasts keep_s at that pace with one worker fewer
        self.runs_dry = False  # the bank does not last window_s with the workers on gas now
        self.plan_loops = seconds_to_loops(PLAN_S)
        self.change_loops = seconds_to_loops(cfg.min_change_s)
        self.up_loops = seconds_to_loops(cfg.min_change_up_s)
        self.up_hold_loops = seconds_to_loops(cfg.up_hold_s)
        self.short_hold_loops = seconds_to_loops(cfg.short_hold_s)

    def wire(self, services: Services) -> None:
        """What waits on gas, with the build's coming gas as a hint (deviation 163)."""
        super().wire(services)
        self.demand = services.gas_soon
        self.watch = services.gas_wait

    # ------------------------------------------------------------ the human

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        self.last_human[tag] = loop
        target = observed.target_tag
        to_gas = observed.ability_id in (self.gather, SMART) and target in self._gas_seen
        if to_gas and target is not None:
            self.held_until.pop(target, None)  # you put a worker on it: no waiting
            self.put_at[target] = loop
            self.kept_until[target] = loop + self.hold_loops
        gas = self.on_gas.get(tag)
        stays = (to_gas and target == gas) or observed.ability_id in self.returns  # its cargo
        if gas is not None and not stays:
            if observed.ability_id not in BUILDS:
                self.held_until[gas] = loop + self.hold_loops
                self.took_at[gas] = loop
            del self.on_gas[tag]
        self.sent.pop(tag, None)

    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None:
        """The lease manager refused this worker (leased, cooldown...): ask for another. Rule 5
        (no macro lease slot left this step) is not about the worker: it is asked again."""
        if rule != 5:
            self.skip_until[request.tag] = loop + self.rejected_loops

    # ------------------------------------------------------------ who is on gas

    def gas_buildings(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.gas_types and u.build_progress >= 1.0
        ]

    def observe(self, snap: Snapshot) -> None:
        """Track each gas worker from its orders (once per step)."""
        if snap.loop == self._observed:
            return
        if self._observed >= 0 and snap.loop - self._observed > self.warmup_loops // 4:
            self._warm_until = snap.loop + self.warmup_loops  # not watched for a while
        self._observed = snap.loop
        mine = [u for u in snap.own.values() if u.type_name in self.gas_types]
        if not mine and not self.on_gas:
            return  # no gas building yet (the opening): nothing to track
        gases = {u.tag for u in mine if u.build_progress >= 1.0}
        self._gas_seen |= {u.tag for u in mine}
        self.finished_at = {g: self.finished_at.get(g, snap.loop) for g in gases}
        for u in snap.own.values():
            if u.type_name not in self.worker_types:
                continue
            o = u.order
            if o is not None and o.ability_id == self.gather and o.target_tag in gases:
                self.on_gas[u.tag] = o.target_tag  # type: ignore[assignment]
                self.sent.pop(u.tag, None)
            elif u.tag in self.on_gas and not (o is not None and o.ability_id in self.returns):
                del self.on_gas[u.tag]  # it does something else now
            if u.tag in self.on_gas:
                self.last_seen[u.tag] = snap.loop
        for tag in list(self.on_gas):
            gone = tag in snap.dead or self.on_gas[tag] not in gases
            unseen = (
                tag not in snap.own and snap.loop - self.last_seen.get(tag, 0) > self.lost_loops
            )
            if gone or unseen:
                del self.on_gas[tag]
        self.last_seen = {t: at for t, at in self.last_seen.items() if t in self.on_gas}
        self.sent = {
            t: (g, at) for t, (g, at) in self.sent.items() if snap.loop - at <= self.sent_loops
        }
        self.held_until = {g: at for g, at in self.held_until.items() if at > snap.loop}
        self.last_human = {
            t: at for t, at in self.last_human.items() if snap.loop - at <= self.quiet_loops
        }
        self.skip_until = {t: at for t, at in self.skip_until.items() if at > snap.loop}

    def count(self, gas: UnitView) -> int:
        tracked = sum(1 for g in self.on_gas.values() if g == gas.tag)
        sent = sum(1 for g, _ in self.sent.values() if g == gas.tag)
        return max(tracked, gas.assigned_harvesters) + sent

    def cap(self, gas: UnitView) -> int:
        return min(self.gas_cfg.workers_per_gas, gas.ideal_harvesters)

    def wanted(self, gas: UnitView) -> int:
        """The plan's target for this gas building (workers_per_gas without a plan)."""
        cap = self.cap(gas)
        return min(cap, self.target.get(gas.tag, cap)) if self.gas_cfg.plan else cap

    def slots(self, gas: UnitView, snap: Snapshot) -> int:
        """auto_worker's count for this gas building: the plan's target while auto_gas acts on
        it (on auto, within ACTING_S), else the game's ideal (deviation 163: no worker trained
        for a gas place left empty on purpose). One being built (SC2's ideal 0 until it is
        done; deviation 212): what it will have once done, the plan's start for a new one
        (`plan`: the cap, workers_per_gas) while acting, else the game's ideal then (3)."""
        acting = self._acting >= 0 and snap.loop - self._acting <= seconds_to_loops(ACTING_S)
        if gas.build_progress < 1.0:
            return min(GAS_IDEAL, self.gas_cfg.workers_per_gas) if acting else GAS_IDEAL
        if acting:
            return min(gas.ideal_harvesters, self.wanted(gas))
        return gas.ideal_harvesters

    # ------------------------------------------------------------ the plan

    def _supply_rate(self, snap: Snapshot) -> float:
        """Supply a second at the last minute's pace (at least min_supply_rate): when the
        build's steps by supply come."""
        self._supply.append((snap.time, snap.supply_used))
        while self._supply and snap.time - self._supply[0][0] > SUPPLY_S:
            self._supply.popleft()
        first_t, first_s = self._supply[0]
        span = snap.time - first_t
        rate = (snap.supply_used - first_s) / span if span >= 10.0 else 0.0
        return max(rate, self.gas_cfg.min_supply_rate)

    def plan(self, snap: Snapshot) -> None:
        """The targets (every PLAN_S): see the module docstring."""
        if snap.loop < self._next_plan:
            return
        self._next_plan = snap.loop + self.plan_loops
        self.observe(snap)
        c = self.gas_cfg
        sites = [gas for gas, _ in self.sites(snap)]
        caps = {g.tag: self.cap(g) for g in sites}
        self.target = {t: min(self.target.get(t, n), n) for t, n in caps.items()}
        supply_rate = self._supply_rate(snap)
        if not c.plan or not sites:
            self.soon, self.gas_short, self.gas_plenty, self.screen = None, False, False, None
            self.waiting_for = None
            return
        watched, waiting = self.watch(snap) if self.watch is not None else (False, None)
        self.watching, self.waiting_for = watched, waiting
        self._seen.append((snap.time, snap.vespene, waiting is not None))
        while self._seen and snap.time - self._seen[0][0] > c.watch_s:
            self._seen.popleft()
        span = snap.time - self._seen[0][0]
        banks = [b for _, b, _ in self._seen]
        waits = sum(1 for _, _, w in self._seen if w)
        lately = [w for t, _, w in self._seen if snap.time - t <= c.short_watch_s]
        count = {g.tag: self.count(g) for g in sites}
        have, bank = sum(count.values()), snap.vespene
        piling = (
            span >= c.watch_s - PLAN_S
            and min(banks) >= c.bank_high
            and bank >= banks[0]  # not spent
            and waits == 0
            and snap.minerals < c.minerals_short
            and have > 0
        )
        self.soon = soon = self.demand(snap, c.window_s, supply_rate) if self.demand else None
        self._weigh_spending(snap, have, soon)
        room = sum(self.target.values()) < sum(caps.values())
        if watched:
            long_wait = span >= MIN_WATCH_S and waits >= c.waiting_share * len(self._seen)
            # the last short_watch_s alone (value runs 2026-11-25: 30 % of 30 s came late)
            watched_lately = len(lately) * PLAN_S >= c.short_watch_s - PLAN_S
            short_wait = watched_lately and sum(lately) >= c.waiting_share * len(lately)
            short = long_wait or short_wait or (self.runs_dry and room)
            self._follow_you(snap, sites, count, short)
        else:  # nothing to watch: 3 each, back up below bank_low
            short = (bank < c.bank_low or self.runs_dry) and room
        coming = soon is not None and soon.gas > 0 and bank < soon.gas + c.margin
        self.gas_short, self.gas_plenty = short, piling and not coming and self.lasts
        loop = snap.loop
        may_up = loop - self._up_at >= self.up_loops and loop - self._down_at >= self.change_loops
        may_down = (
            loop - self._changed_at >= self.change_loops
            and loop - self._up_at >= self.up_hold_loops
        )
        if short and may_up and self._up(sites, caps):
            self._changed_at = self._up_at = loop
        elif self.gas_plenty and may_down and self._down(snap, sites):
            self._changed_at = self._down_at = loop
        wanted = sum(self.target.values())
        why = ", short" if short else ", piling up" if self.gas_plenty else ""
        self.screen = (
            f"Gas: bank {bank}"
            + (f", waiting for {waiting}" if waiting else "")
            + ("" if watched else ", no build")
            + f", {have} on gas{why}"
            + (f" -> {wanted}" if wanted != have else "")
        )

    def _spent(self, since: float) -> float | None:
        """Gas a second spent since `since` (game seconds): what came in (the game's income,
        a minute's rate, between the samples) less what the bank grew; None over less than
        MIN_SPEND_S."""
        points = [p for p in self._flow if p[0] >= since]
        if len(points) < 2 or points[-1][0] - points[0][0] < MIN_SPEND_S:
            return None
        came = sum((b[0] - a[0]) * b[2] / 60.0 for a, b in pairwise(points))
        grew = points[-1][1] - points[0][1]
        return max(0.0, came - grew) / (points[-1][0] - points[0][0])

    def _weigh_spending(self, snap: Snapshot, have: int, soon: GasSoon | None) -> None:
        """The spending against the income (deviation 176). The bank at the pace wanted (the
        most of the spending over spend_window_s, over its last 30 s, and the army mix's
        production), with the build's gas in the window to pay too:
          runs_dry  it does not last window_s with what is on gas now: one more
          lasts     it still lasts keep_s with one worker fewer: one less allowed
        A worker's share is the game's income over the workers on gas (no fixed number)."""
        c = self.gas_cfg
        self._flow.append((snap.time, snap.vespene, snap.income_vespene))
        while self._flow and snap.time - self._flow[0][0] > c.spend_window_s:
            self._flow.popleft()
        rates = [
            r
            for r in (
                self._spent(snap.time - c.spend_window_s),
                self._spent(snap.time - SPEND_SHORT_S),
            )
            if r is not None
        ]
        self.spend_s = max(rates, default=0.0)
        army = soon.army_per_s if soon is not None else 0.0
        items = sum(g for _, g, _ in soon.items) if soon is not None else 0
        self.need_s = need = max(self.spend_s, army)
        income = snap.income_vespene / 60.0
        one = income / have if have > 0 else 0.0
        bank = snap.vespene - items
        wanted = need > 0 or items > 0
        self.runs_dry = wanted and bank + (income - need) * c.window_s < 0
        self.lasts = bank + (income - one - need) * c.keep_s >= c.margin

    def _follow_you(
        self, snap: Snapshot, sites: list[UnitView], count: dict[int, int], short: bool
    ) -> None:
        """A gas building you took workers off: while gas is not short, set to what you left on
        it for as long as you hold it (each plan: SC2's count may still have the one you took);
        gas short, back to what it had, short_hold_s after your order, also once the hold is
        over (what it had is kept until then). One you put a worker on keeps at least that
        many."""
        since = snap.loop - self.plan_loops
        for gas in sites:
            tag = gas.tag
            if tag in self.held_until and not short:
                self.before.setdefault(tag, self.target[tag])
                self.target[tag] = min(self.target[tag], count[tag])
            took = self.took_at.get(tag, snap.loop)
            if short and tag in self.before and snap.loop - took >= self.short_hold_loops:
                self.target[tag] = max(self.target[tag], self.before.pop(tag))
            if self.put_at.get(tag, -1) >= since:
                self.target[tag] = max(self.target[tag], min(count[tag], self.cap(gas)))
        alive = {g.tag for g in sites}
        self.before = {t: n for t, n in self.before.items() if t in alive}

    def _up(self, sites: list[UnitView], caps: dict[int, int]) -> bool:
        """One worker more, on the fullest gas building not full (one is filled before the
        next starts)."""
        room = [g for g in sites if self.target[g.tag] < caps[g.tag]]
        if not room:
            return False
        gas = min(room, key=lambda g: (-self.target[g.tag], g.tag))
        self.target[gas.tag] += 1
        return True

    def _down(self, snap: Snapshot, sites: list[UnitView]) -> bool:
        """One worker less, off the emptiest gas building with one (not one you hold)."""
        mine = [
            g
            for g in sites
            if self.target[g.tag] > 0
            and g.tag not in self.held_until
            and self.kept_until.get(g.tag, -1) <= snap.loop
        ]
        if not mine:
            return False
        gas = min(mine, key=lambda g: (self.target[g.tag], g.tag))
        self.target[gas.tag] -= 1
        self.lowered_at[gas.tag] = snap.loop
        return True

    def sites(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(gas building, its finished townhall) for each finished gas building with gas left
        at a finished base, by tag."""
        halls = self.townhalls(snap)
        out = []
        for gas in sorted(self.gas_buildings(snap), key=lambda u: u.tag):
            if gas.ideal_harvesters <= 0:
                continue  # mined out
            close = [h for h in halls if distance(h.position, gas.position) <= GAS_BASE_RADIUS]
            hall = nearest(close, gas.position)
            if hall is not None:
                out.append((gas, hall))
        return out

    def short(self, snap: Snapshot) -> list[tuple[UnitView, UnitView, int]]:
        """(gas, hall, workers missing) for each site short of workers and not on hold."""
        self.observe(snap)
        out = []
        for gas, hall in self.sites(snap):
            if gas.tag in self.held_until and not self._refill_now(gas, snap):
                continue
            if snap.loop - self.finished_at.get(gas.tag, snap.loop) < self.grace_loops:
                continue  # just finished: its builder may be about to mine it
            missing = self.wanted(gas) - self.count(gas)
            if missing > 0:
                out.append((gas, hall, missing))
        return out

    def _refill_now(self, gas: UnitView, snap: Snapshot) -> bool:
        """Gas short with a build: a gas building you took workers off is filled again
        short_hold_s after your order (Steven: "哪怕我把他拖走了...你就把他拖进去")."""
        at = self.took_at.get(gas.tag, snap.loop)
        return self.watching and self.gas_short and snap.loop - at >= self.short_hold_loops

    # ------------------------------------------------------------ choosing workers

    def free(self, u: UnitView, snap: Snapshot, taken: set[int]) -> bool:
        return (
            u.tag not in taken
            and u.tag not in self.on_gas
            and u.tag not in self.sent
            and u.tag not in self.last_human
            and u.tag not in self.skip_until
            and snap.alive(u.tag)
            and not u.is_constructing
        )

    def mineral_workers(self, snap: Snapshot) -> list[tuple[UnitView, tuple[float, float]]]:
        """Workers gathering a mineral field, with that field's position."""
        out = []
        for u in snap.own.values():
            o = u.order
            if u.type_name not in self.worker_types or o is None or o.ability_id != self.gather:
                continue
            field = snap.mineral_fields.get(o.target_tag or -1)
            if field is not None:
                out.append((u, field))
        return out

    def pick(
        self,
        gas: UnitView,
        hall: UnitView,
        miners: list[tuple[UnitView, tuple[float, float]]],
        snap: Snapshot,
        taken: set[int],
    ) -> UnitView | None:
        home = [u for u, field in miners if distance(field, hall.position) <= MINERAL_RADIUS]
        # a base with miners gives its own (it waits for one to be free); only a base without
        # any takes the nearest from elsewhere
        pool = [u for u in (home or [u for u, _ in miners]) if self.free(u, snap, taken)]
        pool.sort(key=lambda u: (u.is_carrying, distance(u.position, gas.position), u.tag))
        # one he has selected is his: the next one (deviation 348)
        return next(iter(self.first_free(pool, snap)), None)

    def overfilled(
        self, snap: Snapshot, taken: set[int]
    ) -> list[tuple[UnitView, UnitView, UnitView]]:
        """(worker, its gas, the base's hall): visible workers beyond the game's ideal on a gas
        building, not carrying gas first."""
        out = []
        for gas, hall in self.sites(snap):
            extra = self.count(gas) - min(gas.ideal_harvesters, self.wanted(gas))
            if extra <= 0:
                continue
            visible = [
                snap.own[t]
                for t, g in self.on_gas.items()
                if g == gas.tag and t in snap.own and t not in taken and t not in self.last_human
            ]
            visible.sort(key=lambda u: (u.is_carrying, -distance(u.position, gas.position), u.tag))
            out += [(u, gas, hall) for u in self.first_free(visible, snap, extra)]  # 348
        return out

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._plan = {}
        left = self.gas_cfg.per_step
        found: list[LeaseRequest] = []
        self.plan(snap)
        self._acting = snap.loop
        short = self.short(snap)
        if snap.loop < self._warm_until:
            return []
        miners = self.mineral_workers(snap) if short else []
        for gas, hall, missing in short:
            for _ in range(missing):
                if left <= 0:
                    break
                unit = self.pick(gas, hall, miners, snap, set(self._plan))
                if unit is None:
                    break
                self._plan[unit.tag] = gas.tag
                have = self.count(gas) + sum(1 for g in self._plan.values() if g == gas.tag) - 1
                reason = f"gas {gas.type_name} {gas.tag} {have}/{self.wanted(gas)}"
                found.append(self.request(unit.tag, reason=reason))
                left -= 1
        if self.gas_cfg.fix_overfill and left > 0:
            for unit, gas, hall in self.overfilled(snap, set(self._plan))[:left]:
                field = self._field(hall, unit, snap)
                if field is None:
                    continue
                self._plan[unit.tag] = field
                over = "over ideal" if self.wanted(gas) >= gas.ideal_harvesters else "plenty"
                reason = f"gas {gas.tag} {over}: {self.count(gas)}/{self.wanted(gas)}"
                found.append(self.request(unit.tag, reason=reason))
        return found

    @staticmethod
    def _field(hall: UnitView, unit: UnitView, snap: Snapshot) -> int | None:
        """The base's mineral field nearest the worker, a visible one first (idle_worker's)."""
        near = [
            (distance(p, unit.position), tag)
            for tag, p in snap.mineral_fields.items()
            if distance(p, hall.position) <= MINERAL_RADIUS
        ]
        visible = [(d, tag) for d, tag in near if tag not in snap.snapshot_minerals]
        return min(visible or near)[1] if near else None

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        target = self._plan.get(unit.tag)
        if target is None:
            return None
        if target in self._gas_seen:
            self.sent[unit.tag] = (target, snap.loop)
        else:  # back to minerals (overfill)
            self.on_gas.pop(unit.tag, None)
        return Command(self.gather, target_tag=target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        """ "气太多了..." while the bank piles up and workers are on gas; with something to
        watch, "气不够了..." while gas is short and the gas buildings are not full; with
        nothing to watch, the old "气矿缺农民"."""
        self.plan(snap)
        sites = [gas for gas, _ in self.sites(snap)]
        have = sum(self.count(g) for g in sites)
        if self.gas_plenty and have > 0:
            return self.reminder("gas_plenty", snap)
        if self.watching:
            full = have >= sum(self.cap(g) for g in sites)
            return self.reminder("gas_needed", snap) if self.gas_short and not full else None
        return self.reminder("gas_short", snap) if self.short(snap) else None
