"""Zerg's auto-macro behaviors (docs/races/zerg.md): built by copilot/races/zerg.py `macro`.

Drones, overlords and the army all come from larva, not from a townhall or a builder, so Zerg has
its own versions of the shared auto_worker and auto_supply; idle_worker is the shared one (a
drone mines like an SCV); auto_inject is Zerg's own (Steven, 2026-11-22: "Yes, both"). There is
no auto_repair. Each is a MacroBase: mode off / remind / auto, macro leases, the CommandLedger.

  auto_supply  (LarvaOverlords) the shared AutoSupply's rule for when (the opening: one at a
               time at `early_supply_left`; after it, keep ahead of the supply rate), but an
               overlord is a larva morph: no placement, no builder. Once one is wanted it
               saves for it: it holds the minerals there are, up to its cost, so auto_worker
               does not spend them on a drone first (Z3). On the way: eggs morphing one, and
               morphs just sent that the observation does not show yet. After the opening,
               with at most `early_overlords.scarce_larva` (1) idle larva (your units take the
               rest), it also wants an overlord the rule would want within `extra_lead_s`
               (12 s) more, so it saves for it and takes the next larva before your next unit
               does (Steven, 2026-11-24; Z19). The same cap of overlords on the way.
  auto_worker  (LarvaDrones) a larva morphs a drone while drones (alive, plus eggs, plus just
               sent) are below the target (like the shared one: each hatchery at its need
               120 s ahead, each extractor at auto_gas's plan; Z23-Z25), there is a drone's
               cost after what the others hold this step, and 1 supply. Larva is shared with
               your army, so it keeps a share for you (`larva.share`, Z2): it morphs one only
               while the drone eggs, the new one included, are at most that share of all larva
               and eggs. Before a spawning pool is finished larva can only be drones or
               overlords: `larva.opening_share`. After you morph larva yourself it waits
               `larva.human_pause_s` (Z4).
  auto_inject  (AutoInject) an idle inject queen (QueenRoles) with `min_energy` injects her
               own hatchery, or the nearest finished hatchery (lair, hive) within
               `max_distance` that has no inject queen of its own, when it has no inject
               running (its QUEENSPAWNLARVATIMER buff) and none on the way. One queen per
               hatchery. Your group order to the walking queen keeps the lease: the inject is
               sent again, and she follows your order once it lands ("No, keep helping").
               A queen QueenRoles fetched to a hatchery out of reach (below) is walked there
               when she is idle, not yours within auto_creep's human_hold_s: one move to
               WALK_TO from it, a lease of one step (Z31); then she injects as above.
  auto_queens  (copilot/races/zerg_queens.py) queens up to one per hatchery plus creep queens
  auto_creep   (copilot/races/zerg_creep.py) creep queens and tumors spread creep

QueenRoles (shared by auto_inject, auto_queens and auto_creep): each finished hatchery has at
most one inject queen, the queen nearest to it within auto_inject's max_distance, kept while
she lives and stays in reach (moved away and no other queen near: still hers). A hatchery
still without one (a new base: no queen near it; Steven, 2026-11-25, "not every base has
queen"; Z31) takes the nearest queen beyond auto_queens' `creep_queens`, at any distance and
not one you commanded within auto_creep's human_hold_s: she is its inject queen from then on
(`fetching` while she walks, so no queen nearer by takes it meanwhile) and auto_inject walks
her there. Every other queen is a creep queen: creep_queens is how many stay creep queens
while a hatchery lacks one, the rest is theirs as before. A queen hatches next to the
hatchery that trained her, so auto_queens trains first at a hatchery that has no inject
queen, and also when one has none and no queen can be fetched (`uncovered`).

A larva lease lasts one step and never restores your group order (`morph_done`): the larva is
an egg by then. A larva in one of your commands within min_human_quiet_ms is not offered.

auto_supply (priority 30) looks for triggers before auto_worker (25): it claims its larva first
(`Larva`, shared by the two for one step) and holds its minerals first (the shared Budget).

remind mode: none of them speak themselves. The coach does (copilot/races/zerg_coach.py):
supply_soon / supply_blocked while auto_supply is not on auto, worker_idle while auto_worker is
not, and energy_ready ("注卵") whenever an inject is late, in every mode (in auto only when the
copilot could not inject: a busy queen, no lease slot).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from typing import Any

from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import AutoSupplyConfig, AutoWorkerConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.base import MacroBase, NextStep
from copilot.races.base import RaceProfile
from copilot.races.zerg_settings import AutoInjectConfig, EarlyOverlordsConfig, LarvaConfig
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

LARVA = UnitTypeId.LARVA.name
EGG = UnitTypeId.EGG.name
QUEEN = UnitTypeId.QUEEN.name
QUEENS = frozenset({QUEEN, UnitTypeId.QUEENBURROWED.name})  # a burrowed queen still counts
SPAWNING_POOL = UnitTypeId.SPAWNINGPOOL.name
DRONES = frozenset({UnitTypeId.DRONE.name, UnitTypeId.DRONEBURROWED.name})
INJECT_BUFF = BuffId.QUEENSPAWNLARVATIMER.name  # an injected hatchery has it (snapshot buffs)
INJECT = AbilityId.EFFECT_INJECTLARVA.value
MOVE = AbilityId.MOVE_MOVE.value
WALK_TO = 4.0  # a fetched queen is walked to this far from her new hatchery (in reach: Z31)
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value
# Every ability that morphs a larva (burnysc2's TRAIN_INFO): you using larva pauses auto_worker
LARVA_MORPHS = frozenset(
    info["ability"].value  # type: ignore[union-attr]
    for info in TRAIN_INFO[UnitTypeId.LARVA].values()
)
# What larva can become but a drone: a build step for one of these wants your larva (Z36)
LARVA_UNITS = frozenset(t.name for t in TRAIN_INFO[UnitTypeId.LARVA] if t is not UnitTypeId.DRONE)
ORDER_SETTLE_S = 2.0  # a morph or inject just sent counts as on the way this long, seen or not
LOOPS_PER_S = 22.4  # game loops a second at faster speed (the game data's times are in loops)


def own_count(snap: Snapshot, types: str | frozenset[str]) -> int:
    names = frozenset({types}) if isinstance(types, str) else types
    return sum(1 for u in snap.own.values() if u.type_name in names and snap.alive(u.tag))


def drones_alive(snap: Snapshot) -> int:
    """The drones there: the ones seen, or SC2's worker supply when it is more. A drone inside
    an extractor is not in the observation (scenario drone_count: with 3 on gas the drones seen
    go 12-13 while food_workers stays 13); food_workers counts it, and not the drone eggs (they
    are on the way: LarvaDrones counts them itself) nor a drone that became a building (gone
    from both). As the shared auto_worker (ec2ffe8, deviation 105); Z28, deviation 135."""
    return max(own_count(snap, DRONES), int(snap.supply_workers))


def finished(snap: Snapshot, types: frozenset[str]) -> list[UnitView]:
    return [u for u in snap.own.values() if u.type_name in types and u.build_progress >= 1.0]


class Larva:
    """The larva auto_supply and auto_worker share in one step. The one that looks first
    (auto_supply, higher priority) claims its larva; a claimed larva is not offered again in
    that step. Larva comes from the hatchery with the most larva first: SC2 stops a hatchery's
    natural larva at 3 (unverified), so using those keeps every hatchery spawning. A larva in a
    command of yours within the behavior's min_human_quiet_ms is not offered at all: the lease
    manager would refuse it (rule 4) every step while other larva are free (review, 2026-11-23).

    The supply they take in the step, too: auto_queens (priority 28) claims a queen's 2 before
    auto_worker (25) counts what is left for drones (zerg_cocontrol 2026-11-23: two queens and
    two drones were ordered against 4 supply left; the game dropped the drones)."""

    def __init__(self) -> None:
        self._loop = -1
        self._claimed: set[int] = set()
        self._supply = 0.0  # supply claimed this step
        self._human: dict[int, int] = {}  # larva tag -> loop of your last command to it
        self.hatch_build_s: float | None = None  # the game data's (read_game_data); None: not yet

    def read_game_data(self, bot: Any) -> None:
        """A hatchery's build time from the game data, once (rule 3; the behaviors' bot_query).
        Without it 0: a hatchery being built counts as done (Z37, Z38)."""
        if self.hatch_build_s is not None:
            return
        self.hatch_build_s = 0.0
        try:
            data = bot.game_data.units.get(UnitTypeId.HATCHERY.value)
        except Exception:  # no game data: 0 stays
            return
        if data is not None and data.cost.time:
            self.hatch_build_s = float(data.cost.time) / LOOPS_PER_S

    def remaining_s(self, hall: UnitView) -> float:
        """Seconds until a townhall being built is done (0 once finished, or without the game
        data's build time)."""
        return max(0.0, (self.hatch_build_s or 0.0) * (1.0 - hall.build_progress))

    def _start(self, snap: Snapshot) -> None:
        if snap.loop != self._loop:
            self._loop, self._claimed, self._supply = snap.loop, set(), 0.0

    def supply_left(self, snap: Snapshot) -> float:
        """Supply left after what was claimed this step."""
        self._start(snap)
        return snap.supply_left - self._supply

    def claim_supply(self, snap: Snapshot, amount: float) -> None:
        self._start(snap)
        self._supply += amount

    def note_human(self, tag: int, loop: int) -> None:
        self._human[tag] = loop

    def all(self, snap: Snapshot) -> list[UnitView]:
        return [u for u in snap.own.values() if u.type_name == LARVA and snap.alive(u.tag)]

    def free(
        self,
        snap: Snapshot,
        townhalls: frozenset[str],
        quiet_loops: int = 0,
        room_first: bool = False,
    ) -> list[UnitView]:
        """Unclaimed larva with no order and none of your commands within `quiet_loops`, from
        the fullest hatchery first. `room_first` (drones): larva at a finished hatchery whose
        base still has room (assigned < ideal harvesters) before the others: a drone hatches
        at its larva and mines at that base (the coordinator's base balancing, 2026-11-23)."""
        self._start(snap)
        self._human = {t: at for t, at in self._human.items() if t in snap.own}
        touched = {t for t, at in self._human.items() if snap.loop - at <= quiet_loops}
        larva = [
            u
            for u in self.all(snap)
            if u.tag not in self._claimed and not u.orders and u.tag not in touched
        ]
        halls = {u.tag: u for u in snap.own.values() if u.type_name in townhalls}
        if not halls:
            return sorted(larva, key=lambda u: u.tag)

        def home(u: UnitView) -> int:
            return min(halls.values(), key=lambda h: distance(h.position, u.position)).tag

        def room(hall: UnitView) -> bool:
            done = hall.build_progress >= 1.0
            return done and hall.assigned_harvesters < hall.ideal_harvesters

        homes = {u.tag: home(u) for u in larva}
        per_hall = Counter(homes.values())

        def key(u: UnitView) -> tuple[bool, int, int]:
            hall = homes[u.tag]
            crowded = room_first and not room(halls[hall])
            return crowded, -per_hall[hall], u.tag

        return sorted(larva, key=key)

    def claim(self, snap: Snapshot, tag: int) -> None:
        self._start(snap)
        self._claimed.add(tag)


class _Morphs:
    """Larva morphs one behavior sent, until the observation shows them (an egg, or the larva
    carrying the order) or ORDER_SETTLE_S has passed."""

    def __init__(self, ability: int) -> None:
        self.ability = ability
        self._sent: dict[int, int] = {}  # larva tag -> loop the morph was sent

    def sent(self, tag: int, loop: int) -> None:
        self._sent[tag] = loop

    def coming(self, snap: Snapshot) -> int:
        """Units morphing into it (any unit with the order: eggs), plus unseen ones just sent."""
        settle = seconds_to_loops(ORDER_SETTLE_S)
        ordered = sum(
            1 for u in snap.own.values() for o in u.orders if o.ability_id == self.ability
        )
        unseen = 0
        for tag, loop in list(self._sent.items()):
            unit = snap.own.get(tag)
            shown = unit is None or unit.type_name != LARVA or bool(unit.orders)
            if shown or snap.loop - loop > settle:
                del self._sent[tag]
            else:
                unseen += 1
        return ordered + unseen


def morph_done(lease: Lease, snap: Snapshot) -> bool:
    """A larva lease ends on the step after its morph was sent, and never restores a human
    group order that reached the larva in that step (review, 2026-11-23): the larva is an egg
    now, or your morph took it; sending your morph to it again would be refused by the game, or
    morph a second larva you did not ask for."""
    issued = lease.last_issued
    if issued is None or snap.step <= issued.step:
        return False
    lease.group_order_step = None  # restore "keep": nothing is sent
    return True


class LarvaOverlords(AutoSupply):
    """auto_supply for Zerg: an overlord from a larva (module docstring)."""

    id = "auto_supply"
    walks = False  # a larva morphs where it is: the urgent lead is the morph time

    def __init__(
        self,
        cfg: AutoSupplyConfig,
        race: RaceProfile,
        larva: Larva,
        early: EarlyOverlordsConfig | None = None,
        larva_cfg: LarvaConfig | None = None,
    ) -> None:
        super().__init__(cfg, race)
        self.restore = "keep"  # the larva is an egg now: nothing to put back
        self.unit_types = frozenset({LARVA})
        self.larva = larva
        self.larva_cfg = larva_cfg or LarvaConfig()
        self.waited_s = 0.0  # an overlord the rules wanted waited for the larva (Z38, summary)
        self._wait_at: int | None = None  # the loop of the last step it waited
        self.morph = race.supply_build_id  # LARVATRAIN_OVERLORD
        self.morphs = _Morphs(self.morph)
        self.early_cfg = early or EarlyOverlordsConfig()
        self._early_now = False  # this step's need came from the scarce-larva rule
        self._early_for: dict[int, bool] = {}  # larva tag -> requested early
        self.made = 0  # overlord morphs sent (the summary)
        self.early = 0  # of them, early because larva was scarce

    def on_the_way(self, snap: Snapshot) -> int:
        return self.morphs.coming(snap)

    def scarce(self, snap: Snapshot) -> bool:
        """At most early_overlords.scarce_larva larva idle: your units take the rest."""
        idle = sum(1 for u in self.larva.all(snap) if not u.orders)
        return idle <= self.early_cfg.scarce_larva

    async def bot_query(self, bot: Any) -> None:
        """A hatchery's build time from the game data (Larva.read_game_data, once)."""
        self.larva.read_game_data(bot)

    def larva_room(self, snap: Snapshot) -> int | None:
        """Before a spawning pool is finished, larva can only be drones (a supply each) or
        overlords: the most supply the larva can add before an overlord ordered now is out.
        That is the idle larva but the one it takes, plus each hatchery's natural larva within
        lead_s (one every larva.spawn_s; a hatchery being built from when it is done). None
        once a pool is finished (queens, units: Z3's rule alone) or with overlord_bound off."""
        c = self.larva_cfg
        if not c.overlord_bound or finished(snap, frozenset({SPAWNING_POOL})):
            return None
        idle = sum(1 for u in self.larva.all(snap) if not u.orders)
        spawns = 0
        for h in snap.own.values():
            if h.type_name in self.race.townhalls and h.is_structure and not h.is_flying:
                window = self.supply.lead_s - self.larva.remaining_s(h)
                if window > 0:
                    spawns += math.ceil(window / c.spawn_s - 1e-9)
        return max(0, idle - 1) + spawns

    def needed(self, snap: Snapshot) -> bool:
        """The rules below; before a pool, only once the larva could fill the supply left
        before the overlord is out (Z38: else the 2nd overlord came at 16/22, 100 minerals
        before the natural, which the larva could not fill for a minute). It only ever waits:
        an overlord the rules do not want is never made for it."""
        want = self._wanted(snap)
        room = self.larva_room(snap) if want else None
        in_hand = snap.supply_left + self.supply.depot_supply * self.on_the_way(snap)
        if room is None or in_hand <= room:
            self._wait_at = None
            return want
        if self._wait_at is not None:
            self.waited_s += (snap.loop - self._wait_at) / LOOPS_PER_S
        self._wait_at = snap.loop
        self._early_now = False
        return False

    def _wanted(self, snap: Snapshot) -> bool:
        """The shared rule; after the opening, with scarce larva, also an overlord the rule
        would want within extra_lead_s more (Z19). The same cap on overlords on the way."""
        self._early_now = False
        if super().needed(snap):
            return True
        c, s = self.early_cfg, self.supply
        late = not self.opening(snap) and snap.supply_cap < 200
        if not c.enabled or not late or not self.scarce(snap):
            return False
        coming = self.on_the_way(snap)
        if coming >= s.max_depots or snap.supply_cap + s.depot_supply * coming >= 200:
            return False
        in_hand = snap.supply_left + s.depot_supply * coming
        need = self.rate(snap) * (s.lead_s + c.extra_lead_s) + s.margin
        self._early_now = in_hand <= max(self.threshold(snap), math.ceil(need - 1e-9))
        return self._early_now

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        cost = self.supply.min_minerals
        needed = self.needed(snap)
        self.urgent_step(snap, needed)  # the shared urgent hold (deviation 170)
        self._watch_money(snap, needed, cost)  # the coach's money_taken (Z21)
        if not needed:
            return []
        if self.urgent_now:
            self.budget.mark_urgent(snap, self.id)
        have = self.budget.left(snap, self.id)[0]
        if have < cost:
            # Save for it (Z3) only when the money is there within max_hold_s (the shared rule,
            # Steven 2026-11-24: hold money as short as possible; Zerg's 10 s keeps the 13
            # overlord, Z21), or while a block is close (urgent, deviation 170): hold what
            # there is, so no drone spends it first.
            eta = (cost - have) / self.income(snap)
            s = self.supply
            soon = self.urgent_now or s.max_hold_s <= 0 or eta <= s.max_hold_s
            self.budget.allow_saving(snap, self.id, soon)
            self.budget.take(snap, self.id, max(0, have))  # refused when it may not save
            return []
        self.budget.take(snap, self.id, cost)  # held while no larva is free (Z19)
        free = self.larva.free(snap, self.race.townhalls, self.cfg.min_human_quiet_loops)
        if not free:
            return []
        unit = free[0]
        self.larva.claim(snap, unit.tag)
        self._early_for[unit.tag] = self._early_now
        left, coming = snap.supply_left, self.on_the_way(snap)
        early = ", early: larva scarce" if self._early_now else ""
        reason = f"supply {left:.0f} left, {coming} on the way{early}"
        return [self.request(unit.tag, reason=reason)]

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        super().note_human_command(tag, observed, loop)  # money you spent (money_taken)
        self.larva.note_human(tag, loop)

    def income(self, snap: Snapshot) -> float:
        """Minerals a second from the mining drones (the shared one counts this behavior's own
        units: larva)."""
        miners = sum(
            1
            for u in snap.own.values()
            if u.type_name in DRONES and u.order is not None and u.order.ability_id in self.mining
        )
        return max(1, miners) * self.supply.income_per_worker_s

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        self.morphs.sent(unit.tag, snap.loop)
        self.made += 1
        self.early += int(self._early_for.pop(unit.tag, False))
        return Command(self.morph)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return morph_done(lease, snap)

    def report(self) -> dict[str, Any]:
        """The post-game summary's line (copilot.pipeline: behaviors' `report`)."""
        return {
            "line": f"overlords: {self.made} morphed by the copilot, {self.early} early "
            f"(larva scarce); before the pool one waited {self.waited_s:.0f} s for the larva "
            "to need it (Z38)",
            "made": self.made,
            "early": self.early,
            "waited_s": round(self.waited_s, 1),
        }


class LarvaDrones(MacroBase):
    """auto_worker for Zerg: drones from larva, keeping a share of the larva for you."""

    id = "auto_worker"

    def __init__(
        self, cfg: AutoWorkerConfig, race: RaceProfile, larva_cfg: LarvaConfig, larva: Larva
    ) -> None:
        super().__init__(cfg, race)
        self.worker_cfg = cfg
        self.larva_cfg = larva_cfg
        self.larva = larva
        self.unit_types = frozenset({LARVA})  # it leases larva
        self.morphs = _Morphs(MORPH_DRONE)
        self.pause_loops = seconds_to_loops(larva_cfg.human_pause_s)
        self.paused_until = -1
        self.release_loops = seconds_to_loops(larva_cfg.share_release_s)
        self._human_larva_at = 0  # loop of your last larva morph (none yet: the game's start)
        self._released: set[int] = set()  # larva leased with your share (Z36)
        self.morphed = 0  # drones the copilot morphed (the summary)
        self.morphed_released = 0  # ...of them with your share
        # the build's current step (copilot.pipeline `_build_step`; Z36, Z39)
        self.build_step: Callable[[], NextStep | None] | None = None
        self.assist_mode: Callable[[str], str] | None = None  # the switches' (the pipeline)
        self.react_loops = seconds_to_loops(larva_cfg.build_react_s)
        self._affordable: dict[tuple[str, int | None, float | None], int] = {}  # step -> loop
        self.yielded_s = 0.0  # a drone waited for the build's step this long (the summary)
        self._yield_at: int | None = None

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """You morphed larva (rule 4 in spirit, Z4): leave the larva to you for a moment, and
        your share is yours again (Z36)."""
        self.larva.note_human(tag, loop)
        if observed.ability_id in LARVA_MORPHS:
            self.paused_until = max(self.paused_until, loop + self.pause_loops)
            self._human_larva_at = max(self._human_larva_at, loop)

    def step_hold(self, snap: Snapshot) -> tuple[int, int] | None:
        """Z39: (drones before the build's current step is due, its minerals) while that
        step keeps its money: a step by supply is due once the supply gets there (the drones
        before it are free), a step by time at its time; for larva.build_yield_s after it is
        due (you may not follow the build), and only once its gas is there (before that you
        cannot start it: the drones would only wait); once its minerals are there, for
        larva.build_react_s more (you start it, or the drones go on). None without a build
        step, with a free step, or build_yield_s 0."""
        yield_s = self.larva_cfg.build_yield_s
        step = self.next_step() if yield_s > 0 else None
        if step is None or step.minerals <= 0 or step.due_for_s > yield_s:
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

    def copilot_makes(self, item: str) -> bool:
        """A step another assist makes itself: a queen while auto_queens is on auto (it holds
        its own 175 in the Budget; keeping them again here held the same queen twice)."""
        mode = self.assist_mode
        return item in QUEENS and mode is not None and mode("auto_queens") == "auto"

    def next_step(self) -> NextStep | None:
        return self.build_step() if self.build_step is not None else None

    def _note_yield(self, snap: Snapshot, held_back: bool) -> None:
        """The summary's seconds a drone waited for the build's step."""
        if held_back and self._yield_at is not None:
            self.yielded_s += (snap.loop - self._yield_at) / LOOPS_PER_S
        self._yield_at = snap.loop if held_back else None

    def worker_count(self, snap: Snapshot) -> int:
        """The drones there (inside extractors too, Z28) and on the way: what find_triggers
        counts against the target, as the shared auto_worker's `worker_count`. The value report
        reads it (scenarios/simtest.py `_workers_enough`); without it, it counted the drones
        seen and the eggs, so one inside an extractor read as short while this behavior was
        at its target: 54 of the 78 s of worker production idle in a game (Z36)."""
        return drones_alive(snap) + self.morphs.coming(snap)

    def released(self, snap: Snapshot) -> bool:
        """You have not morphed a larva for share_release_s: your share is used too (Z36).
        Not while the build's current step is a larva unit (zerglings...): you may be waiting
        for the money or a larva for it (value seed 1, 2026-11-26: the build's two zerglings
        waited 2:26 to 3:29, 2:13 with the copilot off, and every later step with them)."""
        if self.release_loops <= 0 or snap.loop - self._human_larva_at < self.release_loops:
            return False
        step = self.next_step()
        return step is None or step.item not in LARVA_UNITS

    def target(self, snap: Snapshot) -> int:
        """The finished townhalls' and extractors' ideal_harvesters (0 once mined out), a base
        running dry counted at its need `idle_worker.lookahead_s` (120 s) from now: without the
        fields two drones would empty by then, one drone per idle_worker.minerals_per_worker
        (250) minerals left then (copilot/macro/bases.py `need_ahead`, deviations 98 and 162;
        Steven, 2026-11-24: "不用补过多的农民", "主矿的农民可以少一点, 毕竟快要挖光了"; Z23, Z24).
        Only the target looks ahead: the drones on a dying field stay until it is done
        (idle_worker moves them by the need now). per_base / per_gas only when the game gives
        none of that: SC2's ideal is 0 everywhere and no mineral field is known (tests), as
        the shared auto_worker; a mined-out base (need 0, SC2 16 or 0) gets no drones. An
        extractor counts what the shared auto_gas plans for it (`gas_count`: fewer while gas
        piles up, deviation 163; Steven, 2026-11-24: "如果发现气满了用不了了, 就少拖"; Z25), SC2's
        ideal while auto_gas is not acting. A hatchery being built counts too once it is done
        within the same look-ahead (larva.count_building, Z37): 2 drones a mineral field it
        will have (`future_ideal`, as idle_worker sends drones to it), so the drones are made
        while it builds and mine at home until it is done; else they stopped at the main's
        ideal with the money piling up. At most max_workers."""
        c, race = self.worker_cfg, self.race
        halls = finished(snap, race.townhalls)
        gases = finished(snap, race.gas_buildings)
        if sum(u.ideal_harvesters for u in (*halls, *gases)) <= 0 and not snap.mineral_fields:
            return min(c.max_workers, c.per_base * len(halls) + c.per_gas * len(gases))
        need = sum(self.bases.need_ahead(snap, h) for h in halls)  # what dying fields won't free
        need += sum(self.bases.future_ideal(snap, h) for h in self.building(snap))
        return min(c.max_workers, need + sum(self.gas_count(g, snap) for g in gases))

    def building(self, snap: Snapshot) -> list[UnitView]:
        """Hatcheries being built that are done within idle_worker.lookahead_s (Z37)."""
        ahead = self.bases.lookahead_s
        if not self.larva_cfg.count_building or ahead <= 0:
            return []
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.race.townhalls
            and u.is_structure
            and u.build_progress < 1.0
            and snap.alive(u.tag)
            and self.larva.remaining_s(u) <= ahead
        ]

    async def bot_query(self, bot: Any) -> None:
        """A hatchery's build time from the game data (Larva.read_game_data, once)."""
        self.larva.read_game_data(bot)

    def share(self, snap: Snapshot) -> float:
        """Z2: the share of larva and eggs drone eggs may be; all of it before a pool, and
        while you have not used larva for share_release_s (Z36)."""
        if self.released(snap):
            return 1.0
        pool = finished(snap, frozenset({SPAWNING_POOL}))
        return self.larva_cfg.share if pool else self.larva_cfg.opening_share

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        supply = self.larva.supply_left(snap)  # after the queens ordered this step
        if snap.loop < self.paused_until or supply < 1:
            return []
        coming = self.morphs.coming(snap)
        target = self.target(snap)
        missing = target - drones_alive(snap) - coming  # inside extractors too (Z28)
        if missing <= 0:
            return []
        cost = max(1, self.worker_cfg.min_minerals)
        left = self.budget.left(snap, self.id)[0]  # after auto_supply's (Budget)
        affordable = left // cost
        quiet = self.cfg.min_human_quiet_loops
        free = self.larva.free(snap, self.race.townhalls, quiet, room_first=True)
        limit = min(missing, affordable, int(supply), len(free))
        held = self.step_hold(snap)
        if held is not None:  # the build's next step is yours: its minerals stay (Z39)
            before, keep = held
            yours = min(limit, before + max(0, left - before * cost - keep) // cost)
            self._note_yield(snap, yours < limit)
            limit = yours
        else:
            self._note_yield(snap, False)
        # Z2: drone eggs (with this one) <= share x (larva + eggs): the rest is yours
        pool = len(self.larva.all(snap)) + own_count(snap, EGG)
        allowed = self.share(snap) * pool
        count = 0
        while count < limit and coming + count + 1 <= allowed + 1e-9:
            count += 1
        picked = free[:count]
        if picked and self.released(snap):  # the ones past Z2's share were yours (the summary)
            pool_share = (
                self.larva_cfg.share
                if finished(snap, frozenset({SPAWNING_POOL}))
                else (self.larva_cfg.opening_share)
            )
            within = max(0, math.floor(pool_share * pool - coming + 1e-9))
            self._released |= {u.tag for u in picked[within:]}
        for u in picked:
            self.larva.claim(snap, u.tag)
        self.larva.claim_supply(snap, count)
        self.budget.take(snap, self.id, count * cost)
        reason = f"{missing} drones short of {target}"
        return [self.request(u.tag, reason=reason) for u in picked]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        self.morphs.sent(unit.tag, snap.loop)
        self.morphed += 1
        if unit.tag in self._released:
            self._released.discard(unit.tag)
            self.morphed_released += 1
        return Command(MORPH_DRONE)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return morph_done(lease, snap)

    def report(self) -> dict[str, Any]:
        """The post-game summary's line (copilot.pipeline: behaviors' `report`)."""
        return {
            "line": (
                f"drones: {self.morphed} morphed by the copilot, {self.morphed_released} of them "
                f"with your share of the larva (you had used none for "
                f"{self.larva_cfg.share_release_s:.0f} s, Z36); waited {self.yielded_s:.0f} s "
                "for the build's next step (Z39)"
            ),
            "morphed": self.morphed,
            "morphed_released": self.morphed_released,
            "yielded_s": round(self.yielded_s, 1),
        }


class QueenRoles:
    """Inject queens and creep queens (module docstring), worked out once per step by whichever
    behavior asks first (auto_queens, auto_inject, auto_creep: any mode)."""

    def __init__(
        self,
        reach: float,
        townhalls: frozenset[str],
        creep_queens: int | None = None,
        hold_s: float = 0.0,
    ) -> None:
        """`creep_queens` None: no queen is fetched to a hatchery out of reach (the roles
        before Z31; tests of the other rules)."""
        self.reach = reach
        self.townhalls = townhalls
        self.creep_queens = creep_queens
        self.hold_loops = seconds_to_loops(hold_s)
        self._loop = -1
        self.inject: dict[int, int] = {}  # hatchery tag -> its inject queen
        self.creep: list[int] = []  # the other queens (not burrowed)
        self.fetching: dict[int, int] = {}  # queen -> the hatchery she walks to (Z31)
        self.uncovered: list[int] = []  # finished hatcheries with no inject queen (auto_queens)
        self.fetched = 0  # queens fetched to a hatchery out of reach (the summary)
        self._held: dict[int, int] = {}  # queen -> loop you last commanded her
        self.total = 0  # queens alive, burrowed ones too
        self.peak = 0  # most queens at once this game (the summary)

    def note_human(self, tag: int, loop: int) -> None:
        """You commanded this unit (auto_inject passes every human command on)."""
        self._held[tag] = loop

    def held(self, loop: int) -> set[int]:
        """Queens you commanded within hold_s: not fetched, not walked."""
        self._held = {t: at for t, at in self._held.items() if loop - at <= self.hold_loops}
        return set(self._held)

    def update(self, snap: Snapshot) -> QueenRoles:
        if snap.loop == self._loop:
            return self
        self._loop = snap.loop
        queens = {u.tag: u for u in snap.own.values() if u.type_name == QUEEN and snap.alive(u.tag)}
        halls = sorted(
            (h for h in finished(snap, self.townhalls) if snap.alive(h.tag)), key=lambda h: h.tag
        )
        new: dict[int, int] = {}

        def near(q: UnitView, h: UnitView) -> float:
            return distance(q.position, h.position)

        halls_by_tag = {h.tag: h for h in halls}
        self.fetching = {
            qt: ht for qt, ht in self.fetching.items() if qt in queens and ht in halls_by_tag
        }
        for h in halls:  # kept: alive and in reach, or on her way to it (fetched)
            q = queens.get(self.inject.get(h.tag, -1))
            if q is not None and (near(q, h) <= self.reach or self.fetching.get(q.tag) == h.tag):
                new[h.tag] = q.tag
        for qtag, htag in list(self.fetching.items()):  # arrived, or not its: not on her way
            if new.get(htag) != qtag or near(queens[qtag], halls_by_tag[htag]) <= self.reach:
                del self.fetching[qtag]
        options = sorted(
            (near(q, h), h.tag, q.tag)
            for h in halls
            if h.tag not in new
            for q in queens.values()
            if q.tag not in new.values() and near(q, h) <= self.reach
        )
        for _, htag, qtag in options:  # a hatchery without one: the nearest free queen
            if htag not in new and qtag not in new.values():
                new[htag] = qtag
        for h in halls:  # moved away, nobody else near: still hers
            old = self.inject.get(h.tag)
            if h.tag not in new and old in queens and old not in new.values():
                new[h.tag] = old
        if self.creep_queens is not None:  # none in reach: the nearest beyond creep_queens
            pool = [t for t in queens if t not in new.values()]
            surplus = len(pool) - self.creep_queens
            held = self.held(snap.loop)
            free = [t for t in pool if t not in held]
            lacking = [h for h in halls if h.tag not in new]
            while surplus > 0 and lacking and free:
                _, htag, qtag = min((near(queens[t], h), h.tag, t) for h in lacking for t in free)
                new[htag] = qtag
                self.fetching[qtag] = htag
                self.fetched += 1
                surplus -= 1
                free.remove(qtag)
                lacking = [h for h in lacking if h.tag != htag]
        self.inject = new
        self.uncovered = [h.tag for h in halls if h.tag not in new]
        taken = set(new.values())
        self.creep = sorted(t for t in queens if t not in taken)
        self.total = own_count(snap, QUEENS)
        self.peak = max(self.peak, self.total)
        return self

    def is_inject(self, tag: int) -> bool:
        return tag in self.inject.values()


class AutoInject(MacroBase):
    """auto_inject: queens inject their hatchery (module docstring)."""

    id = "auto_inject"

    def __init__(
        self, cfg: AutoInjectConfig, race: RaceProfile, roles: QueenRoles | None = None
    ) -> None:
        """`roles` None: any idle queen injects (no creep queens)."""
        super().__init__(cfg, race)
        self.inject_cfg = cfg
        self.roles = roles
        self.unit_types = frozenset({QUEEN})
        self._target: dict[int, int] = {}  # queen tag -> the hatchery it was asked to inject
        self._sent: dict[int, int] = {}  # hatchery tag -> loop an inject was sent to it
        self._order_seen: set[int] = set()  # queens whose inject order the game has shown
        self._walk: dict[int, int] = {}  # queen tag -> the hatchery she is walked to (Z31)
        self.walks_sent = 0  # the summary

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Your queens are not fetched or walked for a while (QueenRoles.held)."""
        if self.roles is not None:
            self.roles.note_human(tag, loop)

    def walks(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(queen, hatchery): a fetched inject queen (QueenRoles.fetching) idle out of reach of
        her hatchery, not yours within the hold (Z31)."""
        if self.roles is None:
            return []
        roles = self.roles.update(snap)
        held = roles.held(snap.loop)
        out = []
        for qtag, htag in sorted(roles.fetching.items()):
            queen, hall = snap.own.get(qtag), snap.own.get(htag)
            if queen is None or hall is None or not queen.is_idle or qtag in held:
                continue
            out.append((queen, hall))
        return out

    @staticmethod
    def arrive_at(queen: UnitView, hall: UnitView) -> tuple[float, float]:
        """WALK_TO from the hatchery, on her side."""
        hx, hy = hall.position
        qx, qy = queen.position
        d = distance(queen.position, hall.position)
        if d <= WALK_TO:
            return hall.position
        share = WALK_TO / d
        return (hx + (qx - hx) * share, hy + (qy - hy) * share)

    def injecting(self, snap: Snapshot) -> set[int]:
        """Hatcheries an inject is on the way to: a queen carries the order, or one was just
        sent (the observation may lag the command by a step)."""
        settle = seconds_to_loops(ORDER_SETTLE_S)
        self._sent = {h: at for h, at in self._sent.items() if snap.loop - at <= settle}
        ordered = {
            o.target_tag
            for u in snap.own.values()
            for o in u.orders
            if o.ability_id == INJECT and o.target_tag is not None
        }
        return ordered | set(self._sent)

    def wanting(self, snap: Snapshot) -> list[UnitView]:
        """Finished hatcheries with no inject running and none on the way."""
        busy = self.injecting(snap)
        return [h for h in self.townhalls(snap) if INJECT_BUFF not in h.buffs and h.tag not in busy]

    def ready(self, snap: Snapshot) -> list[UnitView]:
        """Idle inject queens with the energy (a queen busy with your order is left alone; a
        creep queen is auto_creep's)."""
        need = self.inject_cfg.min_energy
        roles = self.roles.update(snap) if self.roles is not None else None
        return [
            q
            for q in self.workers(snap)
            if q.is_idle and q.energy >= need and (roles is None or roles.is_inject(q.tag))
        ]

    def pairs(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(queen, hatchery), her own hatchery first, then nearest pairs (a hatchery without
        an inject queen of its own), one queen per hatchery, within max_distance."""
        reach = self.inject_cfg.max_distance
        own = self.roles.inject if self.roles is not None else {}
        options = sorted(
            (own.get(h.tag) != q.tag, distance(q.position, h.position), q.tag, h.tag, q, h)
            for q in self.ready(snap)
            for h in self.wanting(snap)
            if distance(q.position, h.position) <= reach and own.get(h.tag) in (None, q.tag)
        )
        queens: set[int] = set()
        halls: set[int] = set()
        out = []
        for _, _, qtag, htag, q, h in options:
            if qtag in queens or htag in halls:
                continue
            queens.add(qtag)
            halls.add(htag)
            out.append((q, h))
        return out

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        out = []
        for queen, hall in self.walks(snap):  # out of reach: walked first (Z31)
            self._walk[queen.tag] = hall.tag
            out.append(self.request(queen.tag, reason=f"walk to hatchery {hall.tag}"))
        for queen, hall in self.pairs(snap):
            self._walk.pop(queen.tag, None)
            self._target[queen.tag] = hall.tag
            self._order_seen.discard(queen.tag)  # a new lease watches its own order (review)
            out.append(self.request(queen.tag, reason=f"inject hatchery {hall.tag}"))
        return out

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        issued = lease.last_issued
        walk = self._walk.get(unit.tag)
        if walk is not None:  # a fetched queen: one move toward her hatchery
            target = snap.own.get(walk)
            if issued is not None or target is None:
                return None
            self.walks_sent += 1
            return Command(MOVE, target_point=self.arrive_at(unit, target))
        if issued is not None:
            if lease.following_group_order():
                return self.reassert(unit, lease, snap)
            return None
        hall = self._target.get(unit.tag)
        if hall is None or hall not in snap.own:
            return None
        self._sent[hall] = snap.loop
        return Command(INJECT, target_tag=hall)

    def reassert(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        """You box-moved the walking queen with others (>= group_order_min_units): the lease is
        kept (Steven: "No, keep helping"), so the inject is sent again; she follows your group
        order once it lands (the lease's restore). As auto_supply does for its builder
        (b6395a4; review 2026-11-23: without this the inject was dropped)."""
        issued = lease.last_issued
        hall = issued.command.target_tag if issued is not None else None
        if issued is None or hall is None or hall not in snap.own:
            return None
        self._order_seen.discard(unit.tag)  # your order replaced it: watch it anew
        self._sent[hall] = snap.loop
        return issued.command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """The hatchery has the inject (or is gone); or the queen's inject order is gone after
        the game showed it (cast, or refused); or it never showed within ORDER_SETTLE_S. While
        she follows your group order and the inject is not sent again yet: only the first.
        A walk (Z31): the step after the move was sent (she keeps walking without a lease)."""
        issued = lease.last_issued
        if unit.tag in self._walk:
            if issued is None:
                return self._walk[unit.tag] not in snap.own
            if snap.step > issued.step:
                del self._walk[unit.tag]
                return True
            return False
        if issued is None:  # the hatchery went before the order could be sent
            return self._target.get(unit.tag) not in snap.own
        hall = snap.own.get(issued.command.target_tag or -1)
        if hall is None or INJECT_BUFF in hall.buffs:
            self._order_seen.discard(unit.tag)
            return True
        if lease.following_group_order():
            return False  # step() sends the inject again
        if any(o.ability_id == INJECT for o in unit.orders):
            self._order_seen.add(unit.tag)
            return False
        if unit.tag in self._order_seen:
            self._order_seen.discard(unit.tag)
            return True
        return snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)
