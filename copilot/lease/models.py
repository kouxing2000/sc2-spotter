"""Lease data model (docs/design.md section 4)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum

from sc2.ids.ability_id import AbilityId

from copilot.config import RestoreMode
from copilot.snapshot import Point, UnitView

# Exact ability ids the lease layer itself sends (checked against burnysc2 in tests).
MOVE_MOVE = AbilityId.MOVE_MOVE.value
STOP_STOP = AbilityId.STOP_STOP.value
HOLDPOSITION_HOLD = AbilityId.HOLDPOSITION_HOLD.value
ATTACK_ATTACK = AbilityId.ATTACK_ATTACK.value
# A Battlecruiser's orders carry its own abilities (scenario terran_yamato, 2026-12-10: your
# move, hold and stop show on it as MOVE_BATTLECRUISER 3776, HOLDPOSITION_BATTLECRUISER 3778 and
# STOP_BATTLECRUISER 3783; the attack the game gives it after a Yamato is ATTACK_BATTLECRUISER
# 3771). The intent detector compares orders by the general ability (`general`), so these are
# not read as your take-back (deviation 248).
SAME_ORDER: Mapping[int, int] = {
    AbilityId.ATTACK_BATTLECRUISER.value: ATTACK_ATTACK,
    AbilityId.MOVE_BATTLECRUISER.value: MOVE_MOVE,
    AbilityId.HOLDPOSITION_BATTLECRUISER.value: HOLDPOSITION_HOLD,
    AbilityId.STOP_BATTLECRUISER.value: STOP_STOP,
}


def general(ability_id: int) -> int:
    """The general ability of a unit's own one (SAME_ORDER), else itself."""
    return SAME_ORDER.get(ability_id, ability_id)


# Channelled casts: another order before the cast is out stops it (a Yamato is not spent, but
# its time is lost and the target may get away). While a unit carries one (its first order), no
# other behavior leases it (lease.keep_channels; Steven 2026-12-10, deviation 247). Yamato: the
# hit 1.3 s after the order, the order on 2.3 s (scenario terran_yamato). Tactical Jump, left
# alone the same way: the BC at its landing spot 1.5 s after the order, the order on 5.5 s; the
# game refuses a repair on it from 1.2 s until the order goes (scenario terran_repair, 251).
CHANNELS = frozenset({AbilityId.YAMATO_YAMATOGUN.value, AbilityId.EFFECT_TACTICALJUMP.value})


@dataclass(frozen=True, slots=True)
class Command:
    """One unit command, by exact ability id. Only `CommandLedger` turns it into a game action."""

    ability_id: int
    target_point: Point | None = None
    target_tag: int | None = None
    toggle: bool = False  # toggle the ability's autocast instead of using it (auto_repair)
    # after the unit's current orders (shift): a group order restored behind an SCV that must
    # finish its building (auto_supply, 2026-11-23)
    queue: bool = False

    @classmethod
    def toggle_autocast(cls, ability_id: int) -> Command:
        return cls(ability_id, toggle=True)

    @classmethod
    def move_to(cls, p: Point) -> Command:
        return cls(MOVE_MOVE, target_point=(float(p[0]), float(p[1])))

    @classmethod
    def attack_move_to(cls, p: Point) -> Command:
        return cls(ATTACK_ATTACK, target_point=(float(p[0]), float(p[1])))

    @classmethod
    def halt(cls) -> Command:
        return cls(STOP_STOP)

    @classmethod
    def hold(cls) -> Command:
        return cls(HOLDPOSITION_HOLD)


@dataclass(frozen=True, slots=True)
class GroupAction:
    """One UI action on the human's control groups (auto_group); sent by the ledger's sink."""

    # "set" (group := selection) | "recall" (selection := group) | "select_army" |
    # "steal" (SetAndSteal: group := selection, and those units leave every other group) |
    # "append" (group += selection) | "select" (selection := `tags`, one unit type: a raw
    # autocast toggle of SMART, which selects only with raw_affects_selection on; spike S9)
    kind: str
    group: int = 0
    tags: tuple[int, ...] = ()

    @property
    def inside_wrap(self) -> bool:
        """Sent inside the step's selection wrap (ledger SelectionWrap) with the raw commands;
        the others (auto_group's army update) go first, each sequence giving the selection
        back itself."""
        return self.kind in ("select", "append")


@dataclass(frozen=True, slots=True)
class IssuedCommand:
    tag: int
    command: Command
    loop: int  # snapshot loop the command was sent at
    step: int
    # where the command's target unit stood when it was sent: its echo may name it by another
    # tag (a mineral field out of the fog gets a new one; CommandLedger._match)
    target_pos: Point | None = None
    behavior: str = ""  # whose command (the lease's behavior), for the ledger's telemetry
    target_info: str = ""  # the target unit as seen then (type, flying...), for telemetry
    # the target unit stood where we have no vision (Snapshot.enemy_unseen): SC2 does not
    # carry out an attack on it and nothing echoes (the ledger's "target_unseen" drop)
    target_unseen: bool = False


@dataclass
class OrderSnapshot:
    """The unit's order before the lease, to put back when it ends (restore "prior"): the one it
    was given (UnitView.order), never one it carries for itself (a carrier's interceptors being
    built: the game refused that as a restore; deviation 362)."""

    ability_id: int | None  # None = idle
    target_tag: int | None = None
    target_point: Point | None = None
    # Where the target unit was last seen: restore attack-moves here if the target is gone.
    target_last_point: Point | None = None

    @classmethod
    def of(cls, unit: UnitView, positions: Mapping[int, Point] | None = None) -> OrderSnapshot:
        order = unit.order
        if order is None:
            return cls(None)
        last = (positions or {}).get(order.target_tag) if order.target_tag is not None else None
        return cls(order.ability_id, order.target_tag, order.target_point, last)


class EndReason(Enum):
    DONE = "done"
    TIMEOUT = "timeout"
    HUMAN_OVERRIDE = "human_override"
    UNIT_DIED = "unit_died"
    DISABLED = "disabled"
    PREEMPTED = "preempted"
    # the unit cannot take orders (a buff in NO_ORDERS) or the game just refused one that way
    # (UNORDERABLE_RESULTS): it ends without a restore, which would be refused too
    CANNOT_ORDER = "cannot_take_orders"


# Buffs under which SC2 refuses a unit's commands, YouCantIssueCommandsToThatUnit (simtest
# 2026-11-25: unseen_fire's moves to a sentry, 10 times, vs an Air AI's oracles): a Stasis Ward,
# an enemy's Neural Parasite, a phoenix's Graviton Beam, stasis. Rule 3: BuffId names in
# burnysc2 7.3.0 and in data/stableid-98745.json (OracleStasisTrapTarget, NeuralParasite,
# GravitonBeam, Stasis). Deviation 108.
NO_ORDERS = frozenset({"ORACLESTASISTRAPTARGET", "NEURALPARASITE", "GRAVITONBEAM", "STASIS"})
# Buffs that root a unit: it takes orders but does not move (FungalGrowth in stableid)
ROOTED = frozenset({"FUNGALGROWTH"})
# The game's answers that mean "this unit cannot do that now": after one, the unit is left
# alone for lease.refused_backoff_s, by every behavior (no re-sending the same move)
UNORDERABLE_RESULTS = frozenset({"YouCantIssueCommandsToThatUnit", "NotSupported", "UnitCantMove"})


def takes_orders(unit: UnitView) -> bool:
    """SC2 would carry out a command to this own unit (its buffs: own units only)."""
    return not (unit.buffs & NO_ORDERS)


def can_move(unit: UnitView) -> bool:
    """It takes orders and is not rooted. (A type that never moves, a sieged tank: speed 0 in
    the game data; behaviors that move units check that themselves.)"""
    return takes_orders(unit) and not (unit.buffs & ROOTED)


# Reasons that end with the restore command (the lease's last command). A human override keeps
# the human's new command, a dead unit takes no command, a preempted lease hands over its prior.
RESTORING_REASONS = frozenset({EndReason.DONE, EndReason.TIMEOUT, EndReason.DISABLED})


class TagState(Enum):
    FREE = "free"
    LEASED = "leased"
    COOLDOWN = "cooldown"
    HUMAN_COOLDOWN = "human_cooldown"


@dataclass(frozen=True, slots=True)
class LeaseRequest:
    tag: int
    behavior: str
    priority: int
    max_loops: int
    restore: RestoreMode
    emergency: bool = False
    min_human_quiet_loops: int = 0
    reason: str = ""  # what triggered it, for telemetry
    macro: bool = False  # counted against lease.macro_max_concurrent, not rule 5's army share
    structure: bool = False  # may lease a building (auto_worker's townhalls)
    share: bool = True  # counted in rule 5's army share (lease.max_fraction); kite: no
    # In rule 5's two caps (lease.max_concurrent, max_fraction) and counted in them. effect_dodge:
    # no (Steven 2026-12-15, "两个都修"; deviation 298): every unit in a storm dodges at once
    capped: bool = True
    # A one-step cast that keeps the unit's order (Terran's stim, siege; deviation 182): in no
    # lease cap, no cooldown after it, and a lease it takes over is put aside and given back
    # when it ends (kite's lease runs on after the stim)
    cast: bool = False
    # The human asked for it just now (the scout key with the unit selected; 2026-12-07): his
    # own take-back cooldown, the cooldown and his last command do not hold it back (rules 2,
    # 3 and 4). Every other rule holds.
    asked: bool = False
    # It may take a worker the human has selected (lease.leave_selected_workers): the scout key
    # sends the units he has selected, on purpose (scout_run; deviation 348)
    selected_ok: bool = False


@dataclass
class Lease:
    tag: int
    behavior: str
    priority: int
    start_loop: int
    max_loops: int
    prior: OrderSnapshot
    restore: RestoreMode
    unit_type: str = ""
    last_issued: IssuedCommand | None = None
    # Step of the latest human group order this lease ran through (it replaced `prior`; only a
    # group a-move on the ground keeps a lease, deviation 355); until the bot re-sends its own
    # command the unit follows that order (signal B must not fire).
    group_order_step: int | None = None
    group_orders: int = 0
    resend: bool = False  # send the behavior's next command even if it repeats the last one
    # restore the group order queued behind the unit's current orders, not at once: an SCV
    # that must stay with its building (auto_supply sets it; restore_command reads it)
    restore_queued: bool = False
    macro: bool = False
    share: bool = True  # counted in rule 5's army share
    capped: bool = True  # LeaseRequest.capped: in rule 5's caps and counted in them
    reason: str = ""  # what triggered it (LeaseRequest.reason), for a `!bug` mark's state
    cast: bool = False  # LeaseRequest.cast
    selected_ok: bool = False  # LeaseRequest.selected_ok: commands a worker he has selected too

    def following_group_order(self) -> bool:
        """The unit runs the human's group order and the bot has not re-asserted since.

        The group order is kept in pipeline step 2 and the bot re-asserts in step 6 of the same
        step, so a command sent in the group order's own step counts as the re-assert (`<`, not
        `<=`). With `<=` the lease still looked like following on the next step and sent the
        same command again; burnysc2 drops a command the unit already has, so the duplicate was
        never echoed (Protoss session, 2026-11-23: one echo missing per group order)."""
        if self.group_order_step is None:
            return False
        return self.last_issued is None or self.last_issued.step < self.group_order_step

    @property
    def deadline(self) -> int:
        return self.start_loop + self.max_loops
