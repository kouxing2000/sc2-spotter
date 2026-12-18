"""LeaseManager: the only module that decides whether the bot may touch a unit (section 4).

Pure Python. Each tag is in exactly one state: FREE, LEASED, COOLDOWN or HUMAN_COOLDOWN.

try_acquire checks, in order (the first that fails rejects; numbers match the spec):
  0. (added) the unit is ours, alive, and not an SCV that is constructing (S2: such an SCV
     ignored bot move commands); not carrying a channelled cast (a Yamato: CHANNELS), unless
     the request is an emergency or the cast is the requester's own lease (lease.keep_channels,
     deviation 247; effect_dodge, the only emergency, does not ask for such a unit: 296); not a
     worker the human has selected (below; deviation 348)
  1. the master switch and the behavior's switch are on
  2. not in HUMAN_COOLDOWN
  3. not in COOLDOWN, unless the request is an emergency or a cast (a one-step order that keeps
     the unit's order leaves no cooldown, and waits for none: march's leases end as the fight
     starts, and auto_deploy's siege then waited out their cooldown; deviation 202)
  4. the human's last command to the unit is older than the behavior's min_human_quiet_ms
  5. active leases < max_concurrent and < army units x max_fraction (new leases only: a
     preemption does not change the count). A cast and an uncapped request (LeaseRequest.capped:
     effect_dodge's, `behaviors.effect_dodge.capped`; deviation 298) are in neither cap and
     counted in neither: every unit in a storm dodges at once, and no other behavior waits on it
  6. a unit leased by another behavior is taken over only by a higher priority; the old lease
     ends PREEMPTED, sends nothing, and hands its `prior` to the new one
A request the human asked for just now (LeaseRequest.asked: the scout key, 2026-12-07) skips 2,
3 and 4: the key is his newest order to the unit.

A worker he has selected (Steven, 2026-12-16; lease.leave_selected_workers, deviation 348): a
worker that builds (BUILDING_WORKERS: SCV, Probe, Drone) in Snapshot.selected is his, as a
command to a unit he has selected closes his open build menu. `leaves` is the one rule: rule 0
refuses a request for it, a lease on it already sends it nothing more (the pipeline asks
`withholds` before the behavior's step) and no restore at its end, and the macro behaviors ask
it when they pick a worker, so they take another. Not for a request or lease that may
(selected_ok: scout_run, whose key sends his selection). Each time is counted per behavior
(`left_alone`, `left_times`: the summary), with an event the first time a behavior leaves it
while he holds it (`selected_worker_left`) and one when he no longer does
(`selected_worker_free`).

Releasing: DONE / TIMEOUT / DISABLED send the restore command through the ledger while the lease
is still active (it is the lease's last command), then the unit cools down. HUMAN_OVERRIDE sends
nothing (the human's command is the newest intent) and starts HUMAN_COOLDOWN. UNIT_DIED sends
nothing. Restore "prior" gives back the order the unit was given (UnitView.order), never one it
carries for itself beside it (a carrier's interceptors being built; deviation 362).

Group orders (Steven, 2026-11-22; narrowed 2026-12-17, deviation 355): a leased unit in a human
a-move on the ground to many units keeps its lease (`keep_through_group_order`): no
HUMAN_COOLDOWN, and the a-move replaces `prior`, so the restore at the end puts the unit on the
human's newest order instead of its pre-lease one. Any other group order (a right-click, a move,
an attack on a unit, stop...) is a take-back like an order to one unit (`human_override`, with
a `group_order_taken` event for each lease it ended).

Timeouts look one step ahead: a lease is ended on the last tick before its deadline would pass,
so with ticks every `step_loops` no lease lasts longer than `max_loops` (invariant 3).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol

from copilot.config import BUILDING_WORKERS, LOOPS_PER_SECOND, LeaseConfig, seconds_to_loops
from copilot.lease.models import (
    ATTACK_ATTACK,
    CHANNELS,
    MOVE_MOVE,
    RESTORING_REASONS,
    ROOTED,
    UNORDERABLE_RESULTS,
    Command,
    EndReason,
    IssuedCommand,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    TagState,
    takes_orders,
)
from copilot.snapshot import SELF_ORDERS, ObservedCommand, Point, Snapshot, UnitView

EventSink = Callable[..., None]


# Own units that cannot move (the game refused effect_dodge's move on larva, NotSupported;
# test audit, 2026-11-25): no micro lease; macro behaviors morph larva (overlords, drones)
IMMOBILE = frozenset(
    {
        "LARVA",
        "EGG",
        "BANELINGCOCOON",
        "RAVAGERCOCOON",
        "OVERLORDCOCOON",
        "TRANSPORTOVERLORDCOCOON",
        "BROODLORDCOCOON",
        "LURKERMPEGG",
        # in a mode that does not move (deviation 108: kite's or low_hp_retreat's step back to
        # a sieged tank would be refused, as unseen_fire's moves were to a widow mine)
        "SIEGETANKSIEGED",
        "WIDOWMINEBURROWED",
        "LIBERATORAG",
        "LURKERMPBURROWED",
    }
)
# Burrowed units do not move either, but a roach can (with Tunneling Claws)
BURROWED_MOVERS = frozenset({"ROACHBURROWED"})


def channelling(unit: UnitView) -> bool:
    """Its current order is a channelled cast (CHANNELS: a Yamato, a Tactical Jump)."""
    order = unit.order
    return order is not None and order.ability_id in CHANNELS


class Ledger(Protocol):
    def issue(
        self,
        tag: int,
        command: Command,
        loop: int,
        step: int,
        target_pos: Point | None = None,
        behavior: str = "",
    ) -> IssuedCommand | None: ...


class Switches(Protocol):
    @property
    def master(self) -> bool: ...

    def enabled(self, behavior_id: str) -> bool: ...


class DoneCheck(Protocol):
    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool: ...


@dataclass(frozen=True)
class Decision:
    accepted: bool
    rule: int  # 0 when accepted, else the rule that rejected it
    why: str


ACCEPTED = Decision(True, 0, "accepted")


@dataclass(frozen=True)
class Ended:
    lease: Lease
    reason: EndReason
    loop: int
    restore: Command | None  # the command sent at the end, if any


def restore_command(
    lease: Lease, snap: Snapshot, armed: frozenset[str] = frozenset()
) -> Command | None:
    """The command that puts the unit back (section 4, restore strategies); queued behind
    the unit's orders when the lease says so (`restore_queued`). `armed`: unit types that
    attack with no weapon in the game data (LeaseManager's `armed`)."""
    command = _restore(lease, snap, armed)
    if command is not None and lease.restore_queued:
        return replace(command, queue=True)
    return command


def _restore(lease: Lease, snap: Snapshot, armed: frozenset[str]) -> Command | None:
    """The restore, and an attack for a unit with no weapon given as a move to the same target:
    SC2 refuses ATTACK to one alone (NotSupported; a widow mine, simtest 2026-11-25), while your
    group's attack-move just moves it (deviation 108). Not for a type in `armed` (a carrier, a
    void ray: no weapon in the data, but they attack; their a-move came back as a MOVE, and
    they flew on past the enemy: scenario armed_first, deviation 312)."""
    command = _restore_order(lease, snap)
    unit = snap.own.get(lease.tag)
    no_weapon = (
        unit is not None
        and unit.weapon_cooldown < 0  # own units: -1 (the snapshot)
        and unit.type_name not in armed
    )
    if command is not None and command.ability_id == ATTACK_ATTACK and no_weapon:
        return replace(command, ability_id=MOVE_MOVE)
    return command


def _restore_order(lease: Lease, snap: Snapshot) -> Command | None:
    if lease.restore == "keep" and lease.group_order_step is None:
        return None  # macro behaviors: the unit carries on
    # keep, after a human group order ran through the lease: give the unit that order (prior).
    if lease.restore == "idle":
        return Command.halt()
    if lease.restore == "hold":
        return Command.hold()
    prior = lease.prior
    if prior.ability_id is None or prior.ability_id in SELF_ORDERS:
        return None  # it was idle, or only building its own (OrderSnapshot.of skips those)
    if prior.target_tag is not None:
        if prior.target_tag in snap.positions:
            return Command(prior.ability_id, target_tag=prior.target_tag)
        if prior.target_last_point is not None:
            return Command.attack_move_to(prior.target_last_point)
        return None
    if prior.target_point is not None:
        return Command(prior.ability_id, target_point=prior.target_point)
    return Command(prior.ability_id)


def _no_event(kind: str, /, **fields: Any) -> None:
    pass


class LeaseManager:
    def __init__(
        self,
        cfg: LeaseConfig,
        step_loops: int = 1,
        on_event: EventSink = _no_event,
        armed: Iterable[str] = (),
    ) -> None:
        self.cfg = cfg
        # unit types that attack with no weapon in the game data (threats.weapon_ranges: a
        # carrier, a void ray): a restored attack stays an attack (_restore; deviation 312)
        self.armed = frozenset(armed)
        self.step_loops = max(1, step_loops)
        self._on_event = on_event
        self.leases: dict[int, Lease] = {}
        self._cooldown_until: dict[int, int] = {}
        self._human_cooldown_until: dict[int, int] = {}
        self.last_human_loop: dict[int, int] = {}
        self.cooldown_loops = seconds_to_loops(cfg.cooldown_s)
        self.human_cooldown_loops = seconds_to_loops(cfg.human_cooldown_s)
        self.rejections: Counter[tuple[str, int]] = Counter()
        # take-backs of one unit in a row (deviation 171): tag -> (how many, loop of the last)
        self._takebacks: dict[int, tuple[int, int]] = {}
        # the game refused an order as one this unit cannot take: tag -> loop it is free again
        self._refused_until: dict[int, int] = {}
        self.refused_loops = seconds_to_loops(cfg.refused_backoff_s)
        # a cast lease's tag -> the lease it took over, given back when the cast ends (180)
        self._under: dict[int, Lease] = {}
        # the workers left alone while he has them selected (deviation 348); none when off
        self.hands_off_types = (
            frozenset(BUILDING_WORKERS) if cfg.leave_selected_workers else frozenset()
        )
        # (behavior, what) -> steps it left one alone; what: "pick" (passed over for another),
        # "lease" (a request refused), "wait" (its lease sent nothing), "restore" (none sent)
        self.left_alone: Counter[tuple[str, str]] = Counter()
        self.left_times: Counter[str] = Counter()  # behavior -> workers left alone (a selection)
        # a worker left alone now -> (the loop it was first, the behaviors that left it)
        self._left: dict[int, tuple[int, set[str]]] = {}

    def game_refused(
        self, tag: int, result: str, behavior: str, snap: Snapshot, ledger: Ledger
    ) -> Ended | None:
        """The game refused a command of `behavior`'s to this unit. A refusal that says the
        unit cannot take it (UNORDERABLE_RESULTS) leaves the unit alone, by every behavior, for
        refused_backoff_s, and ends its lease without a restore (refused as well). Other
        refusals (no money, a bad spot) are the behavior's own to handle."""
        if result not in UNORDERABLE_RESULTS:
            return None
        self._refused_until[tag] = snap.loop + self.refused_loops
        self._on_event(
            "refused_backoff", loop=snap.loop, tag=tag, behavior=behavior, result=result,
            seconds=self.cfg.refused_backoff_s,
        )  # fmt: skip
        if tag not in self.leases:
            return None  # the lease's restore was refused: it has ended already
        return self.release(tag, EndReason.CANNOT_ORDER, snap, ledger)

    def human_cooldown(self, tag: int, loop: int) -> int:
        """Loops a unit you took back stays yours: human_cooldown_s (Steven's 3 s), doubled for
        each further take-back of it within takeback_window_s of the last (3, 6, 12 s), at most
        takeback_max_s; takeback_window_s with none starts over (the coordinator's call,
        round 2, 2026-11-25: a unit taken back 3 times in 30 s, the copilot back after 3 s
        each time)."""
        c = self.cfg
        if not c.takeback_backoff:
            return self.human_cooldown_loops
        n, last = self._takebacks.get(tag, (0, -(10**9)))
        if loop - last > seconds_to_loops(c.takeback_window_s):
            n = 0
        n += 1
        self._takebacks[tag] = (n, loop)
        longest = max(self.human_cooldown_loops, seconds_to_loops(c.takeback_max_s))
        return min(self.human_cooldown_loops * 2 ** (n - 1), longest)

    # ------------------------------------------------------------ queries

    def is_leased(self, tag: int) -> bool:
        return tag in self.leases

    def state(self, tag: int, loop: int) -> TagState:
        if tag in self.leases:
            return TagState.LEASED
        if self._human_cooldown_until.get(tag, -1) > loop:
            return TagState.HUMAN_COOLDOWN
        if self._cooldown_until.get(tag, -1) > loop:
            return TagState.COOLDOWN
        return TagState.FREE

    def active(self) -> list[Lease]:
        return sorted(self.leases.values(), key=lambda lease: (-lease.priority, lease.tag))

    # ------------------------------------------------------------ a worker he has selected

    def selected_worker(self, tag: int, snap: Snapshot) -> bool:
        """An own worker that builds (BUILDING_WORKERS) the human has selected now, with
        lease.leave_selected_workers on (deviation 348)."""
        if not self.hands_off_types or tag not in snap.selected:
            return False
        unit = snap.own.get(tag)
        return unit is not None and unit.type_name in self.hands_off_types

    def leaves(
        self, behavior: str, tag: int, snap: Snapshot, what: str = "pick", reason: str = ""
    ) -> bool:
        """True: `behavior` leaves this unit alone now, a worker he has selected (the module
        docstring). Counted (`left_alone`, by `what`); the first time this behavior leaves it
        while he holds it, a `selected_worker_left` event and one in `left_times`."""
        if not self.selected_worker(tag, snap):
            return False
        self.left_alone[(behavior, what)] += 1
        _, who = self._left.setdefault(tag, (snap.loop, set()))
        if behavior not in who:
            who.add(behavior)
            self.left_times[behavior] += 1
            self._on_event(
                "selected_worker_left", loop=snap.loop, tag=tag,
                unit_type=snap.own[tag].type_name, behavior=behavior, what=what, reason=reason,
            )  # fmt: skip
        return True

    def withholds(self, lease: Lease, snap: Snapshot) -> bool:
        """A lease on a worker he has selected since sends it nothing: its behavior's step is
        not asked (it would count a command as sent) until he selects something else. Not a
        lease that may (selected_ok: scout_run)."""
        return not lease.selected_ok and self.leaves(
            lease.behavior, lease.tag, snap, "wait", lease.reason
        )

    def _forget_left(self, snap: Snapshot) -> None:
        """The workers left alone that he no longer has selected (or that died): a
        `selected_worker_free` event with how long and by whom."""
        for tag in [t for t in self._left if not self.selected_worker(t, snap)]:
            since, who = self._left.pop(tag)
            self._on_event(
                "selected_worker_free", loop=snap.loop, tag=tag, behaviors=sorted(who),
                seconds=round((snap.loop - since) / LOOPS_PER_SECOND, 1),
                alive=tag in snap.own and tag not in snap.dead,
            )  # fmt: skip

    # ------------------------------------------------------------ human

    def note_human_command(self, tag: int, loop: int) -> None:
        """Rule 4 input: the human commanded this unit at `loop` (leased or not)."""
        self.last_human_loop[tag] = max(loop, self.last_human_loop.get(tag, loop))

    def human_override(
        self,
        tags: Iterable[int],
        snap: Snapshot,
        sources: Mapping[int, str] | None = None,
        details: Mapping[int, str] | None = None,
        groups: Mapping[int, ObservedCommand] | None = None,
    ) -> list[Ended]:
        """The human commanded these units: end their leases at once, without restoring.
        `groups`: the units a group order took back (not an a-move: deviation 355), tag -> that
        order; a `group_order_taken` event for each lease it ended."""
        ended = []
        for tag in tags:
            self.note_human_command(tag, snap.loop)
            if tag not in self.leases:
                continue
            lease = self.leases.pop(tag)
            self._human_cooldown_until[tag] = snap.loop + self.human_cooldown(tag, snap.loop)
            self._cooldown_until.pop(tag, None)
            item = Ended(lease, EndReason.HUMAN_OVERRIDE, snap.loop, None)
            self._emit_release(
                item, signal=(sources or {}).get(tag, ""), detail=(details or {}).get(tag, "")
            )
            group = (groups or {}).get(tag)
            if group is not None:
                self._on_event(
                    "group_order_taken", loop=snap.loop, game_loop=group.game_loop, tag=tag,
                    behavior=lease.behavior, ability=group.ability_id, target=group.target_kind,
                    units=sum(1 for t in group.unit_tags if snap.alive(t)),
                    tags_in_command=len(group.unit_tags), queue=group.queue,
                )  # fmt: skip
            ended.append(item)
            under = self._under.pop(tag, None)  # the lease a cast rode on is taken back too
            if under is not None:
                ended.append(self._end_under(under, EndReason.HUMAN_OVERRIDE, snap.loop))
        return ended

    def keep_through_group_order(self, tag: int, observed: ObservedCommand, snap: Snapshot) -> bool:
        """A human group a-move on the ground reached a leased unit: the lease runs on and will
        restore that order. Returns False if the unit is not leased."""
        lease = self.leases.get(tag)
        if lease is None:
            return False
        last = snap.positions.get(observed.target_tag) if observed.target_tag else None
        for held in (lease, self._under.get(tag)):  # a cast's lease below it restores it later
            if held is None:
                continue
            held.prior = OrderSnapshot(
                observed.ability_id, observed.target_tag, observed.target_point, last
            )
            held.group_order_step = snap.step
            held.group_orders += 1
        self._on_event(
            "group_order_kept",
            loop=snap.loop,
            game_loop=observed.game_loop,
            tag=tag,
            behavior=lease.behavior,
            ability=observed.ability_id,
            units=sum(1 for t in observed.unit_tags if snap.alive(t)),
            tags_in_command=len(observed.unit_tags),
            queue=observed.queue,
        )
        return True

    # ------------------------------------------------------------ tick

    def tick(
        self,
        snap: Snapshot,
        behaviors: Mapping[str, DoneCheck],
        switches: Switches,
        ledger: Ledger,
    ) -> list[Ended]:
        """End leases whose unit died, whose behavior was switched off, that are done, or whose
        time is up (looking one step ahead)."""
        self._forget_left(snap)
        ended = []
        todo = list(self.leases.values())
        for lease in todo:  # a lease given back by a cast that ended joins the list (G2)
            if self.leases.get(lease.tag) is not lease:
                continue
            prior = lease.prior
            if prior.target_tag is not None and prior.target_tag in snap.positions:
                prior.target_last_point = snap.positions[prior.target_tag]
            unit = snap.own.get(lease.tag)
            behavior = behaviors.get(lease.behavior)
            if unit is None or lease.tag in snap.dead:
                reason = EndReason.UNIT_DIED
            elif not takes_orders(unit):  # a stasis ward caught it mid-lease: no restore either
                reason = EndReason.CANNOT_ORDER
            elif behavior is None or not (switches.master and switches.enabled(lease.behavior)):
                reason = EndReason.DISABLED
            elif behavior.done(unit, lease, snap):
                reason = EndReason.DONE
            elif snap.loop + self.step_loops > lease.deadline:
                reason = EndReason.TIMEOUT
            else:
                continue
            ended.append(self.release(lease.tag, reason, snap, ledger))
            back = self.leases.get(lease.tag)
            if back is not None and back is not lease:
                todo.append(back)
        return ended

    def release(self, tag: int, reason: EndReason, snap: Snapshot, ledger: Ledger) -> Ended:
        lease = self.leases[tag]
        sent: Command | None = None
        under = self._under.pop(tag, None)
        gives_back = under is not None and reason in RESTORING_REASONS
        if reason in RESTORING_REASONS and not gives_back:  # the lease below restores, later
            command = restore_command(lease, snap, self.armed)
            held = command is not None and not lease.selected_ok
            if held and self.leaves(lease.behavior, tag, snap, "restore", lease.reason):
                command = None  # a worker he has selected now: his (deviation 348)
            target = (
                snap.positions.get(command.target_tag) if command and command.target_tag else None
            )
            issued = (
                ledger.issue(tag, command, snap.loop, snap.step, target, behavior=lease.behavior)
                if command is not None
                else None
            )
            if issued is not None:
                sent = command
        del self.leases[tag]  # after the restore: it is the lease's last command
        if reason is EndReason.UNIT_DIED:
            self._cooldown_until.pop(tag, None)
            self._human_cooldown_until.pop(tag, None)
            self.last_human_loop.pop(tag, None)
            self._takebacks.pop(tag, None)
        elif reason is EndReason.HUMAN_OVERRIDE:
            self._human_cooldown_until[tag] = snap.loop + self.human_cooldown(tag, snap.loop)
        elif not lease.cast:  # a cast leaves no cooldown: the unit's own lease goes on
            self._cooldown_until[tag] = snap.loop + self.cooldown_loops
        item = Ended(lease, reason, snap.loop, sent)
        self._emit_release(item)
        if under is not None and gives_back:
            self.leases[tag] = under
            self._on_event(
                "lease", loop=snap.loop, tag=tag, unit_type=under.unit_type,
                behavior=under.behavior, event="given_back", cast=lease.behavior,
            )  # fmt: skip
        elif under is not None:
            self._end_under(under, reason, snap.loop)
        return item

    def _end_under(self, under: Lease, reason: EndReason, loop: int) -> Ended:
        """The lease a cast rode on ends with it (the unit died, you took it, it cannot take
        orders, or a higher one took it over): no restore."""
        item = Ended(under, reason, loop, None)
        self._emit_release(item)
        return item

    # ------------------------------------------------------------ acquire

    def try_acquire(self, req: LeaseRequest, snap: Snapshot, switches: Switches) -> Decision:
        decision = self._review(req, snap, switches)
        if not decision.accepted:
            self.rejections[(req.behavior, decision.rule)] += 1
            return decision
        unit = snap.own[req.tag]
        old = self.leases.get(req.tag)
        rides_on = None
        if old is not None:
            # Rule 6: the old lease ends without a command and hands over what to restore.
            del self.leases[req.tag]
            if req.cast:  # a cast rides on it: put aside, given back when the cast ends
                self._under[req.tag] = old
                rides_on = old.behavior
            else:
                self._emit_release(Ended(old, EndReason.PREEMPTED, snap.loop, None))
                under = self._under.pop(req.tag, None)  # old was a cast: its lease below too
                if under is not None:
                    self._end_under(under, EndReason.PREEMPTED, snap.loop)
            prior = old.prior
        else:
            prior = OrderSnapshot.of(unit, snap.positions)
        self.leases[req.tag] = Lease(
            tag=req.tag,
            behavior=req.behavior,
            priority=req.priority,
            start_loop=snap.loop,
            max_loops=req.max_loops,
            prior=prior,
            restore=req.restore,
            unit_type=unit.type_name,
            macro=req.macro,
            share=req.share,
            capped=req.capped,
            reason=req.reason,
            cast=req.cast,
            selected_ok=req.selected_ok,
        )
        if rides_on is not None:
            self._on_event("lease_cast_over", loop=snap.loop, tag=req.tag, under=rides_on)
        self._on_event(
            "lease",
            loop=snap.loop,
            tag=req.tag,
            unit_type=unit.type_name,
            behavior=req.behavior,
            event="acquire",
            reason=req.reason,
            preempted=old.behavior if old is not None else None,
            prior_ability=prior.ability_id,
        )
        return ACCEPTED

    def _review(self, req: LeaseRequest, snap: Snapshot, switches: Switches) -> Decision:
        tag, loop = req.tag, snap.loop
        unit = snap.own.get(tag)
        if unit is None or tag in snap.dead or (unit.is_structure and not req.structure):
            return Decision(False, 0, "not an own living unit")
        if unit.is_constructing:
            return Decision(False, 0, "SCV is constructing")
        if unit.warping:  # warping in: the game refuses its orders (NotSupported)
            return Decision(False, 0, "not ready (warping in)")
        if not req.macro and unit.type_name in IMMOBILE:  # larva, eggs, sieged: no move
            return Decision(False, 0, "cannot move")
        if not req.macro and unit.is_burrowed and unit.type_name not in BURROWED_MOVERS:
            return Decision(False, 0, "cannot move (burrowed)")
        if not takes_orders(unit):  # stasis, neural parasite, graviton beam (deviation 108)
            return Decision(False, 0, "cannot take orders")
        if not req.macro and unit.buffs & ROOTED:  # fungal growth: it would not move
            return Decision(False, 0, "rooted")
        if self.cfg.keep_channels and not req.emergency and channelling(unit):
            held = self.leases.get(tag)  # yours, or another behavior's cast (deviation 247)
            if held is None or held.behavior != req.behavior:
                return Decision(False, 0, "channelling a cast")
        if self._refused_until.get(tag, -1) > loop:
            return Decision(False, 0, "the game refused its last order: backing off")
        if not req.selected_ok and self.leaves(req.behavior, tag, snap, "lease", req.reason):
            return Decision(False, 0, "a worker he has selected")  # deviation 348
        if not (switches.master and switches.enabled(req.behavior)):
            return Decision(False, 1, "switched off")
        if self._human_cooldown_until.get(tag, -1) > loop and not req.asked:
            return Decision(False, 2, "human cooldown")
        skips_cooldown = req.emergency or req.cast or req.asked
        if self._cooldown_until.get(tag, -1) > loop and not skips_cooldown:
            return Decision(False, 3, "cooldown")
        last_human = self.last_human_loop.get(tag)
        quiet = last_human is not None and loop - last_human <= req.min_human_quiet_loops
        if quiet and not req.asked:
            return Decision(False, 4, "human commanded it too recently")
        old = self.leases.get(tag)
        if old is None and req.cast:
            pass  # a one-step cast is in no cap: a whole group stims in one step (180)
        elif old is None and not req.capped:
            pass  # a dodge neither: every unit in the storm steps out at once (298)
        elif old is None and req.macro:
            if (
                sum(1 for lease in self.leases.values() if lease.macro and not lease.cast)
                >= self.cfg.macro_max_concurrent
            ):
                return Decision(False, 5, "macro_max_concurrent reached")
        elif old is None:
            micro = [  # an uncapped lease (a dodge) counts in neither cap (298)
                lease
                for lease in self.leases.values()
                if not lease.macro and not lease.cast and lease.capped
            ]
            if len(micro) >= self.cfg.max_concurrent:
                return Decision(False, 5, "max_concurrent reached")
            shared = sum(1 for lease in micro if lease.share)
            if req.share and shared >= snap.army_count * self.cfg.max_fraction:
                return Decision(False, 5, "max_fraction of the army reached")
        elif old.behavior == req.behavior:
            return Decision(False, 6, "already leased by this behavior")
        elif old.cast and req.cast:
            return Decision(False, 6, f"a cast of {old.behavior} is on")
        elif req.priority <= old.priority:
            return Decision(False, 6, f"leased by {old.behavior} at equal or higher priority")
        return ACCEPTED

    # ------------------------------------------------------------ telemetry

    def _emit_release(self, item: Ended, signal: str = "", detail: str = "") -> None:
        lease = item.lease
        fields: dict[str, Any] = {
            "loop": item.loop,
            "tag": lease.tag,
            "unit_type": lease.unit_type,
            "behavior": lease.behavior,
            "event": "release",
            "reason": item.reason.value,
            "duration_loops": item.loop - lease.start_loop,
            "max_loops": lease.max_loops,
            "restore": item.restore.ability_id if item.restore is not None else None,
        }
        if signal:
            fields["signal"] = signal
        if detail:
            fields["signal_detail"] = detail
        self._on_event("lease", **fields)
