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
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from copilot.lease.models import Command, IssuedCommand
from copilot.snapshot import ObservedCommand, ObservedToggle, distance

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.unit import Unit

# Echo target points come back as float32; anything closer than this is the same point.
ECHO_POINT_TOLERANCE = 0.05
# Unmatched records are dropped this many loops past the match window (memory and stats only;
# matching itself is bounded by the game_loop window).
PRUNE_SLACK_LOOPS = 16

EventSink = Callable[..., None]


class CommandSink(Protocol):
    def send(self, tag: int, command: Command) -> bool: ...


@dataclass
class LedgerStats:
    issued: int = 0
    refused: int = 0
    send_failed: int = 0
    echoes: int = 0
    echoes_missing: int = 0  # sent, never seen in the actions (dropped by burnysc2 or rejected)
    echo_loop_delta: Counter[int] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "issued": self.issued,
            "refused": self.refused,
            "send_failed": self.send_failed,
            "echoes": self.echoes,
            "echoes_missing": self.echoes_missing,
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
    ) -> None:
        self._sink = sink
        self._is_leased = is_leased
        self.match_loops = match_loops
        self._on_event = on_event
        self._pending: list[IssuedCommand] = []
        self._blocked: set[int] = set()
        self.stats = LedgerStats()

    def begin_frame(self, loop: int) -> None:
        self._blocked.clear()
        keep = []
        for record in self._pending:
            if loop - record.loop > self.match_loops + PRUNE_SLACK_LOOPS:
                self.stats.echoes_missing += 1
            else:
                keep.append(record)
        self._pending = keep

    def block(self, tags: Iterable[int]) -> None:
        """No command for these units until the next frame (the human just commanded them)."""
        self._blocked.update(tags)

    def issue(self, tag: int, command: Command, loop: int, step: int) -> IssuedCommand | None:
        if tag in self._blocked or not self._is_leased(tag):
            self.stats.refused += 1
            self._on_event(
                "command_refused",
                loop=loop,
                tag=tag,
                ability=command.ability_id,
                why="human_this_frame" if tag in self._blocked else "no_lease",
            )
            return None
        if not self._sink.send(tag, command):
            self.stats.send_failed += 1
            self._on_event("command_send_failed", loop=loop, tag=tag, ability=command.ability_id)
            return None
        record = IssuedCommand(tag, command, loop, step)
        self._pending.append(record)
        self.stats.issued += 1
        return record

    def split(self, observed: ObservedCommand) -> tuple[set[int], set[int]]:
        """(human tags, echo tags) of one observed unit command; consumes matched records."""
        human: set[int] = set()
        echo: set[int] = set()
        for tag in observed.unit_tags:
            record = self._match(tag, observed)
            if record is None:
                human.add(tag)
            else:
                self._pending.remove(record)
                echo.add(tag)
                self.stats.echoes += 1
                self.stats.echo_loop_delta[observed.game_loop - record.loop] += 1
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

    def _match(self, tag: int, observed: ObservedCommand) -> IssuedCommand | None:
        for record in self._pending:
            cmd = record.command
            if (
                not cmd.toggle
                and record.tag == tag
                and cmd.ability_id == observed.ability_id
                and 0 <= observed.game_loop - record.loop <= self.match_loops
                and cmd.target_tag == observed.target_tag
                and _same_point(cmd.target_point, observed.target_point)
            ):
                return record
        return None


def _same_point(a: tuple[float, float] | None, b: tuple[float, float] | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return distance(a, b) <= ECHO_POINT_TOLERANCE


class BurnySink:
    """Turns a `Command` into a burnysc2 `UnitCommand` for the bot's own unit."""

    def __init__(self, bot: BotAI) -> None:
        self._bot = bot
        self._units: dict[int, Unit] | None = None
        self._toggles: list[tuple[int, Unit]] = []  # (ability, unit), sent by flush()

    def begin_frame(self) -> None:
        self._units = None  # built on the first send of a frame

    def send(self, tag: int, command: Command) -> bool:
        from sc2.ids.ability_id import AbilityId
        from sc2.position import Point2
        from sc2.unit_command import UnitCommand

        if self._units is None:
            self._units = {u.tag: u for u in self._bot.all_units}
        unit = self._units.get(tag)
        if unit is None or not unit.is_mine:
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
        return bool(self._bot.do(UnitCommand(AbilityId(command.ability_id), unit, target=target)))

    async def flush(self) -> None:
        """Send the autocast toggles queued this step (an awaited request; only when there are
        any). burnysc2 sends toggles with their own RequestAction, not through `do`."""
        if not self._toggles:
            return
        from sc2.ids.ability_id import AbilityId

        by_ability: dict[int, list[Unit]] = {}
        for ability, unit in self._toggles:
            by_ability.setdefault(ability, []).append(unit)
        self._toggles = []
        for ability, units in by_ability.items():
            await self._bot.client.toggle_autocast(units, AbilityId(ability))
