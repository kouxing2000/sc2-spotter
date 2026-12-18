"""IntentDetector: which units did the human command since the last step (section 5)?

Signal A (primary, S3 result (a)): every `action_raw.unit_command` in the observation carries the
commanded unit tags. The bot's own commands echo back in the same list, so each observed command
is first split by `CommandLedger.split`; the tags that match no ledger record are the human's.

Signal B (fallback): for each leased unit, its current order against the last command the bot
sent it. A different ability, a different target unit, or a target point moved by more than
`point_tolerance` means the human took over. Two changes happen without any human and are not
take-backs (storm scenario, 2026-11-22: 7 false take-backs in 3 trials, then 2 per 5): going
idle (arrived, or stopped short when bumped), and an attack order while the bot had sent a
move (auto-acquire once idle, or SC2 attack-moving a damaged idle unit toward the source).
Those units are reported in `stalled` (unless idle at the bot's target), so the bot sends its
command again. A third: an attack on another unit after the bot's attack target died or went
out of sight (a drone into its extractor): the game picked the next target (simtest tug of war,
2026-11-24: a reaper's kite lease taken back 8 times in 85 s, no human command; deviation
166). Not a take-back, nothing to re-send (the behavior's next command follows). Orders are
compared by their general ability (`general`): a Battlecruiser's carry its own (a move shows as
MOVE_BATTLECRUISER, the game's attack after its Yamato as ATTACK_BATTLECRUISER), which read as
your take-back (scenario terran_yamato, 2026-12-10; deviation 248). And a
bot command that never echoed (dropped: SC2 answered Success and did not carry it out; kite's
attacks, the same simtest) is not compared at all: the unit still has the order it had, which
is not the human's (`CommandLedger.unanswered`). And a move after the bot's stop: SC2 gives an
idle unit a short move when own units walking past push it aside (march's front line walks
through the units it stopped for it: two marines taken back in the t-micro game, 2026-12-04;
deviation 201). The unit's order is the one it was given (UnitView.order): a carrier's
interceptors being built stand first in its orders, beside the bot's attack (214 false
take-backs in the kept runs; deviation 362). A human stop,
attack or attack-move shows up in signal A (S3). The first
`order_grace_steps` steps after a command are skipped while it takes effect. On units without
a lease, signal B is off by default (`intent.signal_b_unleased`): signal A already sees
their human commands, and natural order changes (auto-acquire, mining) would read as human ones.

Selecting units is not a command (S3: selection produces no action), so it never counts.

Group orders: a human command to at least `group_min_units` living own units (box select,
control group) is a group order. Only an a-move on the ground keeps leases (`keeps`: an
ability of `group_keeps`, lease.group_order_keeps, with a point and no target unit; Steven,
2026-11-22, "No, keep helping", narrowed 2026-12-17, "Right-click gives back"; deviation 355).
Leased units in it are reported in `group_kept` so their lease runs on and restores that
a-move at the end; unleased units in it are not reported at all (no take-back, no rule-4 quiet
time). Any other group order (a right-click, a move, an attack on a unit, stop, hold, patrol, an
ability) takes its units back as an order to one unit does: in `tags`, signal A, and the leased
ones also in `group_taken` (telemetry: `group_order_taken`). His right-clicks to 13 void rays
had kept air_focus's leases for up to 8 s (runs/20261217-083840). A command to fewer units
takes back as before. While a leased unit follows a group a-move the bot has not re-asserted
over yet, signal B leaves it alone. `group_min_units` 0 turns group orders off.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from sc2.ids.ability_id import AbilityId

from copilot.config import IntentConfig
from copilot.lease.ledger import CommandLedger
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, STOP_STOP, Lease, general
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

SIGNAL_A = "A"
SIGNAL_B = "B"
# lease.group_order_keeps' default: an attack (ATTACK_ATTACK, or the general ATTACK), on the ground
AMOVE = frozenset({ATTACK_ATTACK, AbilityId.ATTACK.value})


def group_size(observed: ObservedCommand, snap: Snapshot) -> int:
    """How many of the command's units are own units alive in this snapshot."""
    return sum(1 for tag in observed.unit_tags if snap.alive(tag))


@dataclass
class Detection:
    tags: set[int] = field(default_factory=set)  # units the human commanded (own units only)
    sources: dict[int, str] = field(default_factory=dict)  # tag -> "A" or "B"
    details: dict[int, str] = field(default_factory=dict)  # tag -> which signal-B rule fired
    # Leased units that went idle short of the bot's target or auto-acquired: re-send.
    stalled: set[int] = field(default_factory=set)
    human_commands: list[ObservedCommand] = field(default_factory=list)
    # Leased units in a human group a-move: tag -> the latest such order (lease keeps running).
    group_kept: dict[int, ObservedCommand] = field(default_factory=dict)
    # Leased units taken back by a group order that does not keep (a right-click, a move...):
    # tag -> that order (they are in `tags` too); not those an order to them alone took back
    group_taken: dict[int, ObservedCommand] = field(default_factory=dict)
    # Human commands the game executed before a bot command to the same unit in the same
    # window: the bot's command overwrote the human's. (tag, human loop, bot loop, deliberate):
    # deliberate when it was a group order on a leased unit (the lease re-asserts on purpose),
    # otherwise an accident (a known race, logged only).
    superseded: list[tuple[int, int, int, bool]] = field(default_factory=list)


class IntentDetector:
    def __init__(
        self,
        cfg: IntentConfig,
        ledger: CommandLedger,
        group_min_units: int = 0,
        group_keeps: Iterable[int] = AMOVE,
    ) -> None:
        self.cfg = cfg
        self.ledger = ledger
        self.group_min_units = group_min_units
        self.group_keeps = frozenset(group_keeps)  # AbilityId values (general ones)
        self._last_orders: dict[int, tuple[int, int | None, tuple[float, float] | None] | None] = {}

    def is_group(self, observed: ObservedCommand, snap: Snapshot) -> bool:
        """Counts only own units still alive: a selection keeps the tags of units that just
        died (G1 drill rerun: 3-tag right-clicks with one living marine read as group orders)."""
        return 0 < self.group_min_units <= group_size(observed, snap)

    def keeps(self, observed: ObservedCommand) -> bool:
        """A group order of this kind keeps the leases of the leased units in it: an a-move on
        the ground (group_keeps, on a point, no target unit; deviation 355)."""
        return (
            general(observed.ability_id) in self.group_keeps
            and observed.target_tag is None
            and observed.target_point is not None
        )

    def detect(self, snap: Snapshot, leases: Mapping[int, Lease]) -> Detection:
        result = Detection()
        echo_loops: dict[int, int] = {}
        human_loops: dict[int, int] = {}
        group_tags: set[int] = set()
        alone: set[int] = set()  # units an order to fewer than group_min_units reached
        for observed in snap.commands:
            human, echo = self.ledger.split(observed, snap.positions)
            for tag in echo:
                echo_loops[tag] = max(echo_loops.get(tag, observed.game_loop), observed.game_loop)
            mine = {t for t in human if t in snap.own}
            if not mine:
                continue
            result.human_commands.append(observed)
            group = self.is_group(observed, snap)
            kept = group and self.keeps(observed)
            if kept:
                group_tags |= mine
            for tag in mine:
                human_loops[tag] = max(human_loops.get(tag, observed.game_loop), observed.game_loop)
                if kept:
                    if tag in leases:
                        latest = result.group_kept.get(tag)
                        if latest is None or observed.game_loop >= latest.game_loop:
                            result.group_kept[tag] = observed
                    continue
                result.tags.add(tag)  # his: a take-back, as an order to one unit
                result.sources.setdefault(tag, SIGNAL_A)
                if not group:
                    alone.add(tag)
                elif tag in leases:
                    latest = result.group_taken.get(tag)
                    if latest is None or observed.game_loop >= latest.game_loop:
                        result.group_taken[tag] = observed
        for tag in result.tags:  # an order that takes back in the same step wins over an a-move
            result.group_kept.pop(tag, None)
        for tag in alone:  # taken back by an order to it alone: no group take-back to report
            result.group_taken.pop(tag, None)
        for tag, observed in result.group_taken.items():
            units, kind = group_size(observed, snap), observed.target_kind
            result.details[tag] = f"group of {units}: ability {observed.ability_id} on {kind}"
        for tag, human_loop in human_loops.items():
            bot_loop = echo_loops.get(tag)
            if bot_loop is not None and bot_loop > human_loop:
                result.superseded.append((tag, human_loop, bot_loop, tag in result.group_kept))

        for tag, lease in leases.items():
            if tag in result.tags or tag in result.group_kept or lease.following_group_order():
                continue
            unit = snap.own.get(tag)
            if unit is None:
                continue
            if self._stalled(unit, lease, snap):
                result.stalled.add(tag)
                continue
            why = self._override_reason(unit, lease, snap)
            if why is not None:
                result.tags.add(tag)
                result.sources[tag] = SIGNAL_B
                result.details[tag] = why

        if self.cfg.signal_b_unleased:
            self._unleased_changes(snap, leases, result, skip=set(echo_loops) | group_tags)
        return result

    def _stalled(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """Idle short of the bot's move target, or attacking after a bot move: not the human."""
        issued = lease.last_issued
        if issued is None or snap.step - issued.step <= self.cfg.order_grace_steps:
            return False
        sent, order = issued.command, unit.order
        if order is None:
            return not (
                sent.target_point is not None
                and distance(unit.position, sent.target_point) <= self.cfg.arrive_tolerance
            )
        return (
            general(order.ability_id) == ATTACK_ATTACK and general(sent.ability_id) != ATTACK_ATTACK
        )

    def _override_reason(self, unit: UnitView, lease: Lease, snap: Snapshot) -> str | None:
        """Which signal-B rule says the human took this leased unit over, or None."""
        issued = lease.last_issued
        if issued is None or snap.step - issued.step <= self.cfg.order_grace_steps:
            return None
        if self.ledger.unanswered(issued):
            return None  # the game did not carry out the bot's command: its order is older
        sent = issued.command
        order = unit.order
        if order is None:
            return None  # idle: see _stalled
        ability, sent_ability = general(order.ability_id), general(sent.ability_id)
        if ability == ATTACK_ATTACK and sent_ability != ATTACK_ATTACK:
            return None  # the game's own attack: see _stalled
        if sent_ability == STOP_STOP and ability == MOVE_MOVE:
            return None  # stopped, then pushed aside by own units: the game's move
        if ability != sent_ability:
            kind = "point" if order.target_point else "unit" if order.target_tag else "none"
            return f"ability {order.ability_id} target {kind} (sent {sent.ability_id})"
        if sent.target_tag is not None and order.target_tag != sent.target_tag:
            gone = sent.target_tag in snap.dead or sent.target_tag not in snap.positions
            if gone and ability == ATTACK_ATTACK:
                return None  # its target died or went out of sight: the game picked the next
            return "target_unit"
        if (
            sent.target_point is not None
            and order.target_point is not None
            and distance(order.target_point, sent.target_point) > self.cfg.point_tolerance
        ):
            moved = distance(order.target_point, sent.target_point)
            return f"target_point moved {moved:.2f}"
        return None

    def _unleased_changes(
        self, snap: Snapshot, leases: Mapping[int, Lease], result: Detection, skip: set[int]
    ) -> None:
        """Signal B on units without a lease: any change of the first order counts, except on
        units whose own bot command (e.g. a restore) echoed this step and units in a human group
        order (not a take-back)."""
        current: dict[int, tuple[int, int | None, tuple[float, float] | None] | None] = {}
        for tag, unit in snap.own.items():
            if unit.is_structure:
                continue
            order = unit.order
            current[tag] = (
                (order.ability_id, order.target_tag, order.target_point) if order else None
            )
            if tag in leases or tag in result.tags or tag in skip or tag not in self._last_orders:
                continue
            if current[tag] != self._last_orders[tag]:
                result.tags.add(tag)
                result.sources[tag] = SIGNAL_B
        self._last_orders = current
