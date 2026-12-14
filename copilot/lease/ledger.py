"""CommandLedger: the only way a command reaches the game (rule 4).

- `issue` refuses every command for a unit without an active lease, and for a unit the human
  commanded this frame (invariants 1 and 2 in docs/design.md section 4).
- Every command sent is recorded, because the bot's own raw commands come back in the next
  observation's actions (S3). `split` separates those echoes from human commands: an echo has
  the same unit tag, the exact ability the bot sent (burnysc2's `move` sends MOVE_MOVE, a human
  right-click is SMART), the same target, and an action `game_loop` within `match_loops` of the
  loop the bot sent at (S3 measured 0). Each record matches at most one echo.
- `BurnySink` is the one place that builds a burnysc2 `UnitCommand`. A test greps `copilot/`
  to make sure no other module does.
- `send_ui`: auto_group's control-group actions (not unit commands, no lease); the sink sends
  them as one RequestAction, so they happen in the same game loop.

Commands that never echo, and are not counted as missing (Steven's game 2026-11-23: 182 of
634 never echoed, with no way to tell whose; deviation 84):
- SAME_ORDER: the sink did not send it because burnysc2 would drop it anyway (its
  `prevent_double_actions`: the unit already has that order on that target). Recorded for the
  lease (`last_issued`), never waited for.
- refused by the game: `note_errors` takes the observation's action errors (not enough
  energy, cooldown, cannot place...) and drops the matching record (`game_errors`). But not
  when the unit or the order's target died (or left the map) by then: in real time a command
  lands a game loop after the observation it was made from, and a unit or a target that died
  in that loop makes the game refuse it (Steven's 3rax game, 2026-12-06, runs/20261206-210858,
  read again in its replay: all 10 refusals; deviation 237): a MOVE for a unit that died is
  NotSupported (baneling_split 4, low_hp_retreat 2, support_safety 1), an ATTACK on a dead
  target Error (kite 3). Nothing could have known, nothing is wrong with the order: counted
  as dropped (`unit_gone`, `target_gone`), not as the game's refusal, and the unit is not
  backed off. Unattended scenarios step the game, so there it does not happen.
- dropped by the game (simtest 2026-11-24, deviation 166): SC2 took the order (Success, no
  error) but did not carry it out, so no echo comes. Known when the window ends:
    spent        a spending order (train, build, research, morph) and one of the human's in
                 the same game loops: the human's took the money first (auto_worker's SCV
                 against your orbital upgrade, the probe against your assimilator)
    target_gone  an order on a unit that died, or is out of sight, by then (kite's attack on a
                 drone that just died)
    your_order   one of the human's on the same unit in the same game loops (it runs first:
                 the human morphed the zergling auto_join had just sent; round 2, 2026-11-25)
    target_unseen  an order on an enemy unit standing where we had no vision when it was sent
                 (Snapshot.enemy_unseen: a roach shooting down from high ground is in the
                 observation, but SC2 turns an attack on it into an attack on a point, with no
                 echo; simtest 2026-11-24, deviation 104). Kite no longer sends these.
  Counted in `dropped` by reason and behavior, with a `command_dropped` event; the behaviors
  see the order is not there and try again (auto_worker, auto_supply's ORDER_SETTLE_S).
What is left after the match window is `echoes_missing`, with a `echo_missing` event naming
the behavior and ability, so a game's events say whose commands went missing.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

from sc2.ids.ability_id import AbilityId

from copilot.compat import raw_request
from copilot.lease.models import Command, GroupAction, IssuedCommand
from copilot.snapshot import (
    ORDER_ALIASES,
    ObservedCommand,
    ObservedError,
    ObservedToggle,
    Point,
    distance,
)

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.unit import Unit
    from sc2.unit_command import UnitCommand

# Echo target points come back as float32; anything closer than this is the same point.
ECHO_POINT_TOLERANCE = 0.05
# A unit's order point is float32 too: closer than this is the order it already has
FLOAT32_SLACK = 1e-3
# An echo naming its target by another tag, standing where the recorded target stood: the same
# target seen anew (a mineral field that was a snapshot, out of vision, gets a new tag when
# seen; Protoss session 2026-11-23: three balancing gathers read as human commands).
RETAGGED_TARGET_RADIUS = 0.5
# Unmatched records are dropped this many loops past the match window (memory and stats only;
# matching itself is bounded by the game_loop window).
PRUNE_SLACK_LOOPS = 16

EventSink = Callable[..., None]

# The last commands sent, for a `!bug` mark's state (telemetry.mark_commands)
RECENT_COMMANDS = 20
# Records that went missing or were dropped, kept for `unanswered` (signal B)
LOST_KEPT = 64

# What a sink's send returns besides True (sent) and False (failed): not sent, because the unit
# already has this order (burnysc2 would drop it: no echo comes).
SAME_ORDER: Literal["same_order"] = "same_order"
SendResult = bool | Literal["same_order"]

# Orders that cost money (rule 3: burnysc2's names): build, train (warp-ins, larva, queens and
# the mothership too: TRAINQUEEN_QUEEN has no "TRAIN_", round 2), research, upgrade-to and morph.
# auto_supply's money hold and the ledger's "spent" drops.
SPENDING = frozenset(
    a.value
    for a in AbilityId
    if any(k in a.name for k in ("BUILD_", "TRAIN", "RESEARCH_", "UPGRADETO", "MORPH"))
)
DROP_SPENT = "spent"
DROP_TARGET_GONE = "target_gone"
DROP_YOUR_ORDER = "your_order"
DROP_TARGET_UNSEEN = "target_unseen"
DROP_UNIT_GONE = "unit_gone"  # refused: the unit died (or left the map) as the order landed


class CommandSink(Protocol):
    def send(self, tag: int, command: Command) -> SendResult: ...

    def send_ui(self, actions: list[GroupAction]) -> bool: ...


@dataclass
class LedgerStats:
    issued: int = 0
    refused: int = 0
    send_failed: int = 0
    echoes: int = 0
    echoes_missing: int = 0  # sent, neither echoed nor refused by the game within the window
    retagged: int = 0  # echoes whose target had a new tag at the same spot (fog minerals)
    ui_requests: int = 0  # auto_group's control-group requests
    same_order: int = 0  # not sent: the unit already had that order (no echo expected)
    echo_loop_delta: Counter[int] = field(default_factory=Counter)
    game_errors: Counter[str] = field(default_factory=Counter)  # refused by the game, by result
    errors_by_behavior: Counter[str] = field(default_factory=Counter)
    missing_by_behavior: Counter[str] = field(default_factory=Counter)
    errors_unmatched: int = 0  # game errors for no pending record (the human's, repeats)
    # the game's refusals by "behavior/Result" (copilot/telemetry/refusals.py: the expected ones)
    refused_by_game: Counter[str] = field(default_factory=Counter)
    dropped: Counter[str] = field(default_factory=Counter)  # taken, not carried out: by reason
    dropped_by_behavior: Counter[str] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "issued": self.issued,
            "refused": self.refused,
            "send_failed": self.send_failed,
            "echoes": self.echoes,
            "echoes_missing": self.echoes_missing,
            "missing_by_behavior": dict(sorted(self.missing_by_behavior.items())),
            "same_order": self.same_order,
            "game_errors": dict(sorted(self.game_errors.items())),
            "errors_by_behavior": dict(sorted(self.errors_by_behavior.items())),
            "errors_unmatched": self.errors_unmatched,
            "refused_by_game": dict(sorted(self.refused_by_game.items())),
            "dropped": dict(sorted(self.dropped.items())),
            "dropped_by_behavior": dict(sorted(self.dropped_by_behavior.items())),
            "retagged_targets": self.retagged,
            "echo_loop_delta": {str(k): v for k, v in sorted(self.echo_loop_delta.items())},
        }


def _no_event(kind: str, /, **fields: Any) -> None:
    pass


class CommandLedger:
    def __init__(
        self,
        sink: CommandSink,
        is_leased: Callable[[int], bool],
        match_loops: int,
        on_event: EventSink = _no_event,
        keep_recent: int = RECENT_COMMANDS,
    ) -> None:
        self._sink = sink
        self._is_leased = is_leased
        self.match_loops = match_loops
        self._on_event = on_event
        self._pending: list[IssuedCommand] = []
        self._blocked: set[int] = set()
        self._spent: deque[int] = deque()  # game loops of the human's spending orders
        self._gone: dict[int, int] = {}  # unit tag -> loop it was seen dead
        self._human_on: dict[int, list[int]] = {}  # unit tag -> game loops of the human's orders
        self._unseen: frozenset[int] = frozenset()  # enemy units out of our vision this frame
        self._positions: Mapping[int, Point] | None = None  # every unit seen this frame
        self._lost: deque[IssuedCommand] = deque(maxlen=LOST_KEPT)  # never carried out
        self.stats = LedgerStats()
        self.recent: deque[IssuedCommand] = deque(maxlen=keep_recent)  # sent, newest last
        # the last note_errors: (target, behavior, result) of orders refused for their target
        # (CantTarget*: an invulnerable enemy...); the pipeline tells the behaviors
        self.refused_targets: list[tuple[int, str, str]] = []

    def begin_frame(
        self,
        loop: int,
        positions: Mapping[int, Point] | None = None,
        dead: Iterable[int] = (),
        unseen: Iterable[int] = (),
    ) -> None:
        """`positions` and `dead` (the snapshot's): what a dropped order's target became.
        `unseen` (Snapshot.enemy_unseen): targets an order sent this frame cannot reach.
        """
        self._blocked.clear()
        self._unseen = frozenset(unseen)
        self._positions = positions
        window = self.match_loops + PRUNE_SLACK_LOOPS
        self._gone.update((tag, loop) for tag in dead)
        self._gone = {t: at for t, at in self._gone.items() if loop - at <= 2 * window}
        while self._spent and loop - self._spent[0] > 2 * window:
            self._spent.popleft()
        self._human_on = {
            t: kept
            for t, at in self._human_on.items()
            if (kept := [a for a in at if loop - a <= 2 * window])
        }
        keep = []
        for record in self._pending:
            if loop - record.loop <= window:
                keep.append(record)
                continue
            self._lost.append(record)
            why = self._dropped(record, positions)
            if why is not None:
                self.stats.dropped[why] += 1
                self.stats.dropped_by_behavior[record.behavior or "?"] += 1
                self._on_event(
                    "command_dropped",
                    loop=loop,
                    sent_loop=record.loop,
                    tag=record.tag,
                    behavior=record.behavior,
                    ability=record.command.ability_id,
                    target_tag=record.command.target_tag,
                    target=record.target_info or None,
                    reason=why,
                )
            else:
                self.stats.echoes_missing += 1
                self.stats.missing_by_behavior[record.behavior or "?"] += 1
                self._on_event(
                    "echo_missing",
                    loop=loop,
                    sent_loop=record.loop,
                    tag=record.tag,
                    behavior=record.behavior,
                    ability=record.command.ability_id,
                    target_tag=record.command.target_tag,
                    target_point=record.command.target_point,
                    target=record.target_info or None,
                    queue=record.command.queue,
                )
        self._pending = keep

    def unanswered(self, issued: IssuedCommand) -> bool:
        """This command of the bot's has not echoed: still waited for, or gone missing or
        dropped. The game has not carried it out (as far as the ledger knows), so the unit's
        order is not measured against it (signal B; deviation 166).
        """
        return any(r is issued for r in self._pending) or any(r is issued for r in self._lost)

    def _dropped(self, record: IssuedCommand, positions: Mapping[int, Point] | None) -> str | None:
        """Why the game took this order without carrying it out, when that is known."""
        cmd = record.command
        if cmd.ability_id in SPENDING and any(
            0 <= at - record.loop <= self.match_loops for at in self._spent
        ):
            return DROP_SPENT
        target = cmd.target_tag
        if target is not None and (
            target in self._gone or (positions is not None and target not in positions)
        ):
            return DROP_TARGET_GONE
        if record.target_unseen:
            return DROP_TARGET_UNSEEN
        if any(
            -2 <= at - record.loop <= self.match_loops for at in self._human_on.get(record.tag, ())
        ):
            return DROP_YOUR_ORDER
        return None

    def _gone_by_now(self, record: IssuedCommand) -> str | None:
        """The order's unit died or left the map (into a transport), or its target died, by
        this frame (begin_frame's): why the game refused it, when it did (note_errors)."""
        positions = self._positions
        if record.tag in self._gone or (positions is not None and record.tag not in positions):
            return DROP_UNIT_GONE
        if record.command.target_tag in self._gone:
            return DROP_TARGET_GONE
        return None

    def note_errors(self, errors: Iterable[ObservedError], loop: int) -> list[tuple[int, str, str]]:
        """The game refused these commands: drop the matching records (oldest first), so they
        are not waited for or counted missing. An error matching no record (the human's, or
        burnysc2 repeating a skipped observation's) is ignored. Returns (tag, behavior, result)
        of each matched one (the lease manager backs off a unit that cannot take orders). One
        whose unit or target is gone by now (`_gone_by_now`; begin_frame first) is a drop, not
        a refusal: it is not returned (deviation 237)."""
        matched: list[tuple[int, str, str]] = []
        self.refused_targets = []
        for error in errors:
            record = next(
                (
                    r
                    for r in self._pending
                    if r.tag == error.unit_tag and r.command.ability_id == error.ability_id
                ),
                None,
            )
            if record is None:
                self.stats.errors_unmatched += 1
                self._on_event(
                    "action_error_unmatched",
                    loop=loop,
                    tag=error.unit_tag,
                    ability=error.ability_id,
                    result=error.result,
                )
                continue
            self._pending.remove(record)
            gone = self._gone_by_now(record)
            if gone is not None:  # died as the order landed (real time): nothing to fix
                self.stats.dropped[gone] += 1
                self.stats.dropped_by_behavior[record.behavior or "?"] += 1
                self._on_event(
                    "command_dropped",
                    loop=loop,
                    sent_loop=record.loop,
                    tag=record.tag,
                    behavior=record.behavior,
                    ability=error.ability_id,
                    target_tag=record.command.target_tag,
                    target=record.target_info or None,
                    reason=gone,
                    result=error.result,  # the game's answer, kept
                )
                continue
            self.stats.game_errors[error.result] += 1
            self.stats.errors_by_behavior[record.behavior or "?"] += 1
            self.stats.refused_by_game[f"{record.behavior or '?'}/{error.result}"] += 1
            self._on_event(
                "command_error",
                loop=loop,
                sent_loop=record.loop,
                tag=record.tag,
                behavior=record.behavior,
                ability=error.ability_id,
                result=error.result,
                target=record.command.target_tag,  # what the order was on (a unit), if any
            )
            matched.append((record.tag, record.behavior, error.result))
            target = record.command.target_tag
            if target is not None and error.result.startswith("CantTarget"):
                self.refused_targets.append((target, record.behavior, error.result))
        return matched

    def block(self, tags: Iterable[int]) -> None:
        """No command for these units until the next frame (the human just commanded them)."""
        self._blocked.update(tags)

    def issue(
        self,
        tag: int,
        command: Command,
        loop: int,
        step: int,
        target_pos: Point | None = None,
        behavior: str = "",
        target_info: str = "",
    ) -> IssuedCommand | None:
        """`target_pos`: where the command's target unit stands now (for _match). `behavior`:
        whose command, for telemetry. A SAME_ORDER send returns a record (the lease's
        last_issued) that is not waited for."""
        if tag in self._blocked or not self._is_leased(tag):
            self.stats.refused += 1
            self._on_event(
                "command_refused",
                loop=loop,
                tag=tag,
                ability=command.ability_id,
                behavior=behavior,
                why="human_this_frame" if tag in self._blocked else "no_lease",
            )
            return None
        sent = self._sink.send(tag, command)
        if sent is False:
            self.stats.send_failed += 1
            self._on_event(
                "command_send_failed",
                loop=loop,
                tag=tag,
                ability=command.ability_id,
                behavior=behavior,
            )
            return None
        unseen = command.target_tag is not None and command.target_tag in self._unseen
        record = IssuedCommand(
            tag, command, loop, step, target_pos, behavior, target_info, target_unseen=unseen
        )
        if sent == SAME_ORDER:
            self.stats.same_order += 1
            return record
        self._pending.append(record)
        self.recent.append(record)
        self.stats.issued += 1
        return record

    def send_ui(self, actions: list[GroupAction]) -> bool:
        """Control-group UI actions, sent together (auto_group)."""
        self.stats.ui_requests += 1
        return self._sink.send_ui(actions)

    def split(
        self, observed: ObservedCommand, positions: Mapping[int, Point] | None = None
    ) -> tuple[set[int], set[int]]:
        """(human tags, echo tags) of one observed unit command; consumes matched records.
        `positions` (the snapshot's): lets an echo whose target has a new tag still match.
        """
        human: set[int] = set()
        echo: set[int] = set()
        for tag in observed.unit_tags:
            record = self._match(tag, observed, positions)
            if record is None:
                human.add(tag)
            else:
                self._pending.remove(record)
                echo.add(tag)
                self.stats.echoes += 1
                self.stats.echo_loop_delta[observed.game_loop - record.loop] += 1
        if human and observed.ability_id in SPENDING:
            self._spent.append(observed.game_loop)  # the human spent then (DROP_SPENT)
        for tag in human:
            self._human_on.setdefault(tag, []).append(observed.game_loop)  # DROP_YOUR_ORDER
        return human, echo

    def split_toggle(self, observed: ObservedToggle) -> tuple[set[int], set[int]]:
        """(human tags, echo tags) of an observed autocast toggle; consumes matched records."""
        human: set[int] = set()
        echo: set[int] = set()
        for tag in observed.unit_tags:
            record = next(
                (
                    r
                    for r in self._pending
                    if r.tag == tag
                    and r.command.toggle
                    and r.command.ability_id == observed.ability_id
                    and 0 <= observed.game_loop - r.loop <= self.match_loops
                ),
                None,
            )
            if record is None:
                human.add(tag)
            else:
                self._pending.remove(record)
                echo.add(tag)
                self.stats.echoes += 1
        return human, echo

    def _match(
        self,
        tag: int,
        observed: ObservedCommand,
        positions: Mapping[int, Point] | None = None,
    ) -> IssuedCommand | None:
        for record in self._pending:
            cmd = record.command
            if (
                not cmd.toggle
                and record.tag == tag
                and cmd.ability_id == observed.ability_id
                and 0 <= observed.game_loop - record.loop <= self.match_loops
                and _same_point(cmd.target_point, observed.target_point)
            ):
                if cmd.target_tag == observed.target_tag:
                    return record
                if _retagged(record, observed, positions):
                    self.stats.retagged += 1
                    return record
        return None


def _retagged(
    record: IssuedCommand, observed: ObservedCommand, positions: Mapping[int, Point] | None
) -> bool:
    """The echo's target is another tag standing where the recorded target stood."""
    if record.command.target_tag is None or observed.target_tag is None:
        return False
    if record.target_pos is None or positions is None:
        return False
    seen = positions.get(observed.target_tag)
    return seen is not None and distance(seen, record.target_pos) <= RETAGGED_TARGET_RADIUS


def _same_point(a: tuple[float, float] | None, b: tuple[float, float] | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return distance(a, b) <= ECHO_POINT_TOLERANCE


@dataclass(frozen=True)
class Restore:
    """How a wrapped request gives the human's selection back (SelectionWrap), from what the
    step's snapshot showed selected:
      saved  his own units: Set the temp group first, Recall it last (exact, whatever he
             selected since the snapshot; a mixed selection too, which one raw command
             cannot select: S9 round 3)
      clear  nothing: a select toggle on NO_UNIT (Set would keep the group's old units)
      units  someone else's unit (an enemy, a mineral, an ally's): a select toggle on it
    """

    kind: Literal["saved", "clear", "units"] = "saved"
    tags: tuple[int, ...] = ()


def restore_for(owners: tuple[int, ...], others: tuple[int, ...]) -> Restore:
    """The Restore for a snapshot's selection: `owners` the player_relative of each selected
    unit (the UI panel), `others` the tags of the selected units that are not ours (raw
    `is_selected`). A selection of someone else's unit whose tag is not seen: clear."""
    if not owners:
        return Restore("clear")
    if all(owner == PLAYER_SELF for owner in owners):
        return Restore("saved")
    return Restore("units", others) if others else Restore("clear")


ALLY = 2  # Unit.alliance of an ally (s2clientprotocol Alliance.Ally; copilot.teams.ALLY)


class BurnySink:
    """Turns a `Command` into a burnysc2 `UnitCommand` for the bot's own unit.

    SelectionWrap (`wrap_group` set: the game started with raw_affects_selection on, for
    auto_group's buildings; spike S9): every raw command then selects the units it commands,
    so each step's raw commands, autocast toggles and selecting UI actions go out in ONE
    request (one game loop, in order: S9), between a save and a give-back of the human's
    selection (`Restore`, set each step by begin_frame). auto_group's army update goes first,
    as it gives the selection back itself. Without it nothing changes."""

    def __init__(self, bot: BotAI, wrap_group: int | None = None, ally: bool = False) -> None:
        """`ally`: the 2v2 teammate's sink (copilot/teammate/): it sends to player 2's units,
        which the teammate map lets player 1 command (spike S10b), and to no unit of ours."""
        self._bot = bot
        self.ally = ally
        self._units: dict[int, Unit] | None = None
        self._toggles: list[tuple[int, Unit]] = []  # (ability, unit), sent by flush()
        self._ui: list[GroupAction] = []  # sent by flush(), as one request
        self.ui_errors = 0  # UI requests the game refused (e.g. no feature layer)
        self.wrap_group = wrap_group  # the temp group of SelectionWrap; None: no wrap
        self.restore = Restore()
        self.wrapped: Counter[str] = Counter()  # wrapped requests, by Restore kind

    @property
    def wraps(self) -> bool:
        return self.wrap_group is not None

    def begin_frame(self, restore: Restore | None = None) -> None:
        self._units = None  # built on the first send of a frame
        if restore is not None:
            self.restore = restore

    def send(self, tag: int, command: Command) -> SendResult:
        from sc2.ids.ability_id import AbilityId
        from sc2.position import Point2
        from sc2.unit_command import UnitCommand

        if self._units is None:
            self._units = {u.tag: u for u in self._bot.all_units}
        unit = self._units.get(tag)
        if unit is None or (unit.alliance != ALLY if self.ally else not unit.is_mine):
            return False
        if command.toggle:
            self._toggles.append((command.ability_id, unit))
            return True
        target: Point2 | Unit | None = None
        if command.target_point is not None:
            target = Point2(command.target_point)
        elif command.target_tag is not None:
            target = self._units.get(command.target_tag)
            if target is None:
                return False
        if self._same_order(unit, command):
            return SAME_ORDER
        ability = AbilityId(command.ability_id)
        return bool(self._bot.do(UnitCommand(ability, unit, target=target, queue=command.queue)))

    def _same_order(self, unit: Unit, command: Command) -> bool:
        """burnysc2's `prevent_double_actions` (BotAI._do_actions) would drop this command: not
        queued, and the unit's first order has that ability (exact or generic id) and that
        target unit or exactly that point. Read from the raw proto (burnysc2's `Unit.orders`
        raises on ability ids newer than it, deviation 77)."""
        if command.queue or not unit._proto.orders:
            return False
        current = unit._proto.orders[0]
        if command.ability_id != ORDER_ALIASES.get(current.ability_id, current.ability_id):
            data = self._bot.game_data.abilities.get(current.ability_id)
            generic = data._proto.remaps_to_ability_id if data is not None else 0
            if command.ability_id != generic:
                return False
        if command.target_tag is not None:
            return bool(current.target_unit_tag == command.target_tag)
        if command.target_point is not None and current.HasField("target_world_space_pos"):
            # the game keeps the point as float32: an exact test never matched a point we had
            # computed, so a re-asserted move the unit already had was sent again, and the game
            # dropped it without an echo (round 2, 2026-11-25: low_hp_retreat, effect_dodge)
            p = current.target_world_space_pos
            return distance((p.x, p.y), command.target_point) <= FLOAT32_SLACK
        return False

    def send_ui(self, actions: list[GroupAction]) -> bool:
        self._ui.extend(actions)
        return True

    async def flush(self) -> None:
        """Send the autocast toggles and UI actions queued this step (awaited requests; only
        when there are any). burnysc2 sends toggles with their own RequestAction, not `do`.
        SelectionWrap: when raw commands are queued, the bot's _do_actions sends everything
        in one request after on_step (send_wrapped); else they go now, wrapped."""
        if self.wraps:
            if not self._bot.actions and (self._ui or self._toggles):
                await self.send_wrapped([])
            return
        if self._ui:
            actions, self._ui = self._ui, []
            await self._send_ui(actions)
        if not self._toggles:
            return
        from sc2.ids.ability_id import AbilityId

        by_ability: dict[int, list[Unit]] = {}
        for ability, unit in self._toggles:
            by_ability.setdefault(ability, []).append(unit)
        self._toggles = []
        for ability, units in by_ability.items():
            await self._bot.client.toggle_autocast(units, AbilityId(ability))

    async def _send_ui(self, actions: list[GroupAction]) -> None:
        from s2clientprotocol import sc2api_pb2 as sc_pb

        out = [ui_action(a) for a in actions]
        response = await raw_request(self._bot.client, action=sc_pb.RequestAction(actions=out))
        self._ui_results(list(response.action.result), [a.kind for a in actions])

    def _ui_results(self, results: list[int], kinds: list[str]) -> None:
        if any(r != SUCCESS for r in results):
            self.ui_errors += 1
            emit = getattr(self._bot, "telemetry", None)
            if emit is not None:
                emit.emit("ui_error", results=results, actions=kinds)

    async def send_wrapped(self, commands: list[UnitCommand]) -> tuple[list[Any], list[int]]:
        """SelectionWrap: this step's raw commands (burnysc2's, combined as it does), the
        queued autocast toggles and UI actions, in one request; returns the combined raw
        actions and SC2's result for each (empty: not sent, e.g. the game is over).

          [auto_group's army update]  [save]  raw commands, toggles, select+append  [restore]

        save/restore only when something in the middle changes the selection."""
        from s2clientprotocol import sc2api_pb2 as sc_pb
        from sc2.action import combine_actions
        from sc2.protocol import ProtocolError

        raws = list(combine_actions(commands)) if commands else []
        toggles, self._toggles = self._toggles, []
        ui, self._ui = self._ui, []
        by_ability: dict[int, list[int]] = {}
        for ability, unit in toggles:
            by_ability.setdefault(ability, []).append(unit.tag)
        inside = [a for a in ui if a.inside_wrap]
        # (action, its GroupAction kind or "" for a raw one: the UI ones count for ui_error)
        out: list[tuple[Any, str]] = [(ui_action(a), a.kind) for a in ui if not a.inside_wrap]
        raw_at = len(out)
        if raws or by_ability or inside:
            restore = self.restore
            temp = self.wrap_group or 0
            if restore.kind == "saved":
                out.append((ui_action(GroupAction("set", temp)), "save"))
            raw_at = len(out)
            out += [(sc_pb.Action(action_raw=r), "") for r in raws]
            out += [(toggle_action(a, tags), "") for a, tags in by_ability.items()]
            out += [(ui_action(a), "" if a.kind == "select" else a.kind) for a in inside]
            if restore.kind == "saved":
                out.append((ui_action(GroupAction("recall", temp)), "restore"))
            else:
                tags = restore.tags if restore.kind == "units" else (NO_UNIT,)
                out.append((toggle_action(SELECT_TOGGLE, list(tags)), ""))
            self.wrapped[restore.kind] += 1
        if not out:
            return raws, []
        request = sc_pb.RequestAction(actions=[action for action, _ in out])
        try:
            response = await raw_request(self._bot.client, action=request)
        except ProtocolError:  # as burnysc2's actions(): "Not in a game" at the end
            return raws, []
        results = list(response.action.result)
        ui_kinds = [(r, kind) for r, (_, kind) in zip(results, out, strict=False) if kind]
        if ui_kinds:
            self._ui_results([r for r, _ in ui_kinds], [kind for _, kind in ui_kinds])
        return raws, results[raw_at : raw_at + len(raws)]


SUCCESS = 1  # error_pb2.ActionResult.Success
# No unit autocasts SMART: a raw autocast toggle of it changes nothing but, with
# raw_affects_selection on, selects its units (Success; S9: STOP, HOLD on a building are
# refused, RALLY to its own point sets a rally on one that had none)
SELECT_TOGGLE = AbilityId.SMART.value
NO_UNIT = 0  # never a unit's tag: a select toggle on it leaves nothing selected (S9)
PLAYER_SELF = 1  # UnitInfo.player_relative


def ui_action(a: GroupAction) -> Any:
    """One GroupAction as an Action proto ("select": a raw toggle, see SELECT_TOGGLE)."""
    from s2clientprotocol import sc2api_pb2 as sc_pb
    from s2clientprotocol import ui_pb2

    if a.kind == "select":
        return toggle_action(SELECT_TOGGLE, list(a.tags))
    if a.kind == "select_army":
        ui = ui_pb2.ActionUI(select_army=ui_pb2.ActionSelectArmy(selection_add=False))
    else:
        group = ui_pb2.ActionControlGroup
        kinds = {
            "set": group.Set,
            "recall": group.Recall,
            "steal": group.SetAndSteal,
            "append": group.Append,
        }
        ui = ui_pb2.ActionUI(control_group=group(action=kinds[a.kind], control_group_index=a.group))
    return sc_pb.Action(action_ui=ui)


def toggle_action(ability: int, tags: list[int]) -> Any:
    from s2clientprotocol import raw_pb2 as raw_pb
    from s2clientprotocol import sc2api_pb2 as sc_pb

    toggle = raw_pb.ActionRawToggleAutocast(ability_id=ability, unit_tags=tags)
    return sc_pb.Action(action_raw=raw_pb.ActionRaw(toggle_autocast=toggle))
