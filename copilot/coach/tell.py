"""TellFirst: in auto mode, tell the player first and do it only if they have not (Steven,
2026-11-24, on a queen order the game refused for minerals: "我觉得这种情况可以先告诉用户自己去做,
同时过个几秒再去检查用户有没有做. 如果没有做的话, 自己去做."; docs/races/zerg.md, Z22).

Zerg's auto_queens uses it. Nothing in it is a race's: a behavior owns one as its `tell`
(TellsFirst), and the coach, any race's, says its line: the pipeline gives the coach every
behavior's tell once, when the copilot is built (Coach.collect_tellers), and Coach.step takes
their lines every step, after the behaviors looked (the code audit's second batch, 2026-11-27:
this was copilot/races/zerg_tell.py, and the Zerg coach found the tells in its bot_query).

One occasion:
  begins    the behavior wants one more of its item and cannot pay for it this step, or the
            game refused its order for money (`short`)
  the line  the coach says the behavior's reminder once (`take`, in the same step, at
            TELL_PRIORITY), at most every cooldown_s. Not said (the cooldown, the coach off): no
            turn, the behavior acts as before (counted `untold`)
  the turn  the player's: from the line until wait_s after the money first covered the item
            (`turn`), so they have wait_s with the money in hand. The behavior orders nothing
            then; it may hold the money so its other spending waits (its choice)
  ends      the item's count went up during the turn (the player made it, `player`), the item is
            no longer wanted, the behavior stopped looking (its mode left auto), or the behavior
            ordered it after the turn (`ordered`: `copilot`)
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from copilot.config import seconds_to_loops
from copilot.snapshot import Snapshot

GAP_LOOPS = 24  # no `update` for this long (about 1 s): the behavior stopped looking
TELL_PRIORITY = 50  # a tell-first line: as remind mode's lines (copilot.pipeline._remind)


class TellFirst:
    def __init__(self, key: str, wait_s: float, cooldown_s: float) -> None:
        """`key`: the reminder (messages.reminders); `wait_s` 0: off (never an occasion)."""
        self.key = key
        self.enabled = wait_s > 0
        self.wait_loops = seconds_to_loops(wait_s)
        self.cooldown_loops = seconds_to_loops(cooldown_s)
        self._since: int | None = None  # the loop the occasion began
        self._count = 0  # the item's count then (the lowest since)
        self._asked: int | None = None  # the loop the behavior asked for the line
        self.told_at: int | None = None  # the loop the coach said it (this occasion)
        self.money_at: int | None = None  # the loop the money first covered it (this occasion)
        self._last_said: int | None = None
        self._seen = -1  # the last `update`
        # the summary
        self.told = 0
        self.player = 0  # occasions the player answered in their turn
        self.copilot = 0  # occasions the copilot did after the turn
        self.untold = 0  # occasions without the line (the cooldown, the coach off)

    @property
    def open(self) -> bool:
        return self._since is not None

    def update(self, snap: Snapshot, count: int, wanted: bool) -> None:
        """Every step the behavior looks, first: `count` of the item, anyone's (alive, coming,
        just ordered); `wanted`: the copilot still wants one more (even if it has nowhere to
        make it this step: a busy building, no supply)."""
        gap = self._seen >= 0 and snap.loop - self._seen > GAP_LOOPS
        self._seen = snap.loop
        if self._since is None:
            return
        if self._asked is not None and self._asked < snap.loop:  # the coach did not say it
            self._asked = None
            self.untold += 1
        if count > self._count and not gap:
            if self.told_at is not None:
                self.player += 1
            self._end()
        elif gap or not wanted:
            self._end()
        else:
            self._count = min(self._count, count)  # one died: the next one is still theirs

    def short(self, snap: Snapshot, count: int) -> None:
        """It cannot pay this step, or the game refused its order for money: an occasion begins
        (unless one is open) and asks the coach for the line."""
        if not self.enabled or self._since is not None:
            return
        self._since, self._count, self._asked = snap.loop, count, snap.loop

    def take(self, snap: Snapshot) -> str | None:
        """The coach, after the behaviors looked in this step: the line to say now, or None."""
        if self._asked != snap.loop:
            return None
        self._asked = None
        if self._last_said is not None and snap.loop - self._last_said < self.cooldown_loops:
            self.untold += 1
            return None
        self.told_at = self._last_said = snap.loop
        self.told += 1
        return self.key

    def turn(self, snap: Snapshot, money: bool) -> bool:
        """The player's turn, the behavior orders nothing: the line is asked for in this step,
        or it was said and `money` (it covers the item now) has not held for wait_s since."""
        if self._asked == snap.loop:
            return True
        if self.told_at is None:
            return False
        if money and self.money_at is None:
            self.money_at = snap.loop
        if self.money_at is None:
            return True
        return snap.loop - max(self.told_at, self.money_at) < self.wait_loops

    def ordered(self) -> None:
        """The behavior ordered the item (after the turn, or with no line): the occasion ends."""
        if self._since is not None and self.told_at is not None:
            self.copilot += 1
        self._end()

    def _end(self) -> None:
        self._since = self._asked = self.told_at = self.money_at = None

    def report(self) -> dict[str, int]:
        return {
            "told": self.told,
            "player": self.player,
            "copilot": self.copilot,
            "untold": self.untold,
        }


@runtime_checkable
class TellsFirst(Protocol):
    """A behavior with a tell-first (auto_queens): the coach says its lines."""

    tell: TellFirst


@runtime_checkable
class HelpsBuild(Protocol):
    """A behavior that makes the build's step for you (auto_step): (step index, item, game
    seconds) it ordered; the coach says "帮你造了..." once that step is done (Coach._helped)."""

    helped: list[tuple[int, str, float]]
