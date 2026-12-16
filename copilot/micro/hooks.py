"""The optional hooks a behavior may have, which the pipeline calls during a step or at the end
of the game (code audit, 2026-11-26: written down here instead of looked up by name each step).

A behavior has a hook when it defines the method (or the attribute) of that name. The pipeline
collects them once, when the copilot is built (`Hooks.collect`), in the behaviors' order (their
priority, highest first), and calls each one at the time it is read below, through its error
guard. The hook is called on the behavior as it is then, so a test that replaces a behavior's
`report` still has its own called.

  note_human_command(tag, observed, loop)   each of your orders to an own unit (step 2)
  note_human_toggles(ability_id, tags)      your autocast toggles on own units (step 2)
  note_refused_target(target, result, loop) an order of its refused for its target (kite)
  note_rejected(request, rule, loop)        the lease manager refused one of its requests
  remind(snap)                              a macro behavior on remind: a voice line's key
  notice(snap)                              a switched-on behavior's own line (unseen_fire)
  say_lines(snap)                           a switched-on behavior's own words, made up by it:
                                            [(rule, text)] (scout_run's report, 2026-12-07)
  reporting()                               scout_run: a scout of its is out and says what it
                                            sees (the coach's scout is quiet meanwhile)
  screen                                    the ASCII line shown with its remind or notice
  words                                     the words its remind says instead of the key's
                                            line, read when it speaks (auto_chrono: the
                                            building and what for, deviation 340)
  labels(snap)                              [(tag, text)]: ASCII text the overlay shows on
                                            those units of ours, in its color (auto_chrono:
                                            "AI-chrono: Carrier" on the boosted building)
  money_short                               auto_supply: (occasion, item) for the coach
  placement_summary()                       auto_supply: its spots, for the summary
  report()                                  the summary's line for it (a dict)

The bot looks up two more itself each step, on the behavior there at the time: `bot_query(bot)`
(awaited queries) and auto_supply's placement (`placement_wanted`, `find_spot`:
copilot/macro/placement.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from copilot.lease.models import LeaseRequest
from copilot.snapshot import ObservedCommand, Snapshot

__all__ = [
    "Hooks",
    "NotesHumanCommand",
    "NotesHumanToggles",
    "NotesRefusedTarget",
    "NotesRejected",
    "Notices",
    "Reminds",
    "Reports",
    "SaysLines",
    "SaysMoneyShort",
    "SaysWords",
    "ScoutsOut",
    "SendsScout",
    "ShowsLabels",
    "ShowsScreen",
    "SumsPlacement",
]

SUPPLY = "auto_supply"  # whose money_short and placement_summary are read


@runtime_checkable
class NotesHumanCommand(Protocol):
    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None: ...


@runtime_checkable
class NotesHumanToggles(Protocol):
    def note_human_toggles(self, ability_id: int, tags: Iterable[int]) -> None: ...


@runtime_checkable
class NotesRefusedTarget(Protocol):
    def note_refused_target(self, target: int, result: str, loop: int) -> None: ...


@runtime_checkable
class NotesRejected(Protocol):
    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None: ...


@runtime_checkable
class Reminds(Protocol):
    def remind(self, snap: Snapshot) -> str | None: ...


@runtime_checkable
class Notices(Protocol):
    def notice(self, snap: Snapshot) -> str | None: ...


@runtime_checkable
class SendsScout(Protocol):
    """scout_run: the scout key (or !scout) pressed now: the units selected go, or the ones
    scouting among them come back; the lines to say (the Controls stage says them)."""

    def press(self, snap: Snapshot) -> list[str]: ...


@runtime_checkable
class SaysLines(Protocol):
    def say_lines(self, snap: Snapshot) -> list[tuple[str, str]]: ...


@runtime_checkable
class ScoutsOut(Protocol):
    def reporting(self) -> bool: ...


@runtime_checkable
class ShowsScreen(Protocol):
    screen: str | None  # read when its remind or notice speaks


@runtime_checkable
class SaysWords(Protocol):
    words: str | None  # read when its remind speaks: said instead of the key's line


@runtime_checkable
class ShowsLabels(Protocol):
    def labels(self, snap: Snapshot) -> list[tuple[int, str]]: ...


@runtime_checkable
class SaysMoneyShort(Protocol):
    money_short: tuple[int, str] | None  # read each step


@runtime_checkable
class SumsPlacement(Protocol):
    def placement_summary(self) -> dict[str, Any]: ...


@runtime_checkable
class Reports(Protocol):
    def report(self) -> Mapping[str, Any]: ...


def _having(behaviors: Mapping[str, object], hook: Any) -> tuple[tuple[str, Any], ...]:
    """(id, behavior) of those with the hook (a runtime-checkable Protocol above)."""
    return tuple((i, b) for i, b in behaviors.items() if isinstance(b, hook))


@dataclass(frozen=True)
class Hooks:
    """Each hook's behaviors, by id, in the behaviors' order."""

    human_command: tuple[tuple[str, NotesHumanCommand], ...] = ()
    human_toggles: tuple[tuple[str, NotesHumanToggles], ...] = ()
    refused_target: Mapping[str, NotesRefusedTarget] = field(default_factory=dict)
    rejected: Mapping[str, NotesRejected] = field(default_factory=dict)
    remind: Mapping[str, Reminds] = field(default_factory=dict)
    notice: tuple[tuple[str, Notices], ...] = ()
    lines: tuple[tuple[str, SaysLines], ...] = ()
    scouting: tuple[tuple[str, ScoutsOut], ...] = ()
    screen: Mapping[str, ShowsScreen] = field(default_factory=dict)
    words: Mapping[str, SaysWords] = field(default_factory=dict)
    labels: tuple[tuple[str, ShowsLabels], ...] = ()
    report: tuple[tuple[str, Reports], ...] = ()
    money_short: SaysMoneyShort | None = None
    placement: SumsPlacement | None = None

    @classmethod
    def collect(cls, behaviors: Mapping[str, object]) -> Hooks:
        supply = behaviors.get(SUPPLY)
        return cls(
            human_command=_having(behaviors, NotesHumanCommand),
            human_toggles=_having(behaviors, NotesHumanToggles),
            refused_target=dict(_having(behaviors, NotesRefusedTarget)),
            rejected=dict(_having(behaviors, NotesRejected)),
            remind=dict(_having(behaviors, Reminds)),
            notice=_having(behaviors, Notices),
            lines=_having(behaviors, SaysLines),
            scouting=_having(behaviors, ScoutsOut),
            screen=dict(_having(behaviors, ShowsScreen)),
            words=dict(_having(behaviors, SaysWords)),
            labels=_having(behaviors, ShowsLabels),
            report=_having(behaviors, Reports),
            money_short=supply if isinstance(supply, SaysMoneyShort) else None,
            placement=supply if isinstance(supply, SumsPlacement) else None,
        )

    def words_of(self, behavior_id: str) -> str | None:
        """Its own words for the remind line it gives now, when it has them."""
        says = self.words.get(behavior_id)
        words = says.words if says is not None else None
        return words if isinstance(words, str) and words else None

    def screen_of(self, behavior_id: str) -> str | None:
        """Its ASCII screen line now, when it has one."""
        shows = self.screen.get(behavior_id)
        screen = shows.screen if shows is not None else None
        return screen if isinstance(screen, str) else None
