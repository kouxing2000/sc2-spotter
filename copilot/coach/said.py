"""What the coach said, by kind and key: how many times, and when last (game seconds).

One record for the rules' "said enough" and "say again after" (the code audit's first batch),
where each rule kept its own dict or set:
  behind   build_behind's lines per step (at most max_repeats)
  prereq   build_prereq's per step (a count and the last time: repeat_after_s)
  money    money_taken's per occasion (the same)
  afford   build_afford's once per step
  ready    build_next's "好了" once per step
  low      expand_soon's once per base (also when you were expanding already)
  line     each rule's words when last said (idle_production's same_line_s, deviation 344)
A new build forgets its steps' kinds (Coach.set_build).
"""

from __future__ import annotations

from collections.abc import Hashable


class SaidLog:
    def __init__(self) -> None:
        self._said: dict[tuple[str, Hashable], tuple[int, float]] = {}

    def said(self, kind: str, key: Hashable, now: float) -> None:
        """One more time, now."""
        self._said[(kind, key)] = (self.times(kind, key) + 1, now)

    def times(self, kind: str, key: Hashable) -> int:
        return self._said.get((kind, key), (0, 0.0))[0]

    def last(self, kind: str, key: Hashable) -> float:
        """When it was said last; -inf when never."""
        return self._said.get((kind, key), (0, float("-inf")))[1]

    def has(self, kind: str, key: Hashable) -> bool:
        return (kind, key) in self._said

    def forget_key(self, kind: str, key: Hashable) -> None:
        """One key (a line that may be said again from the start)."""
        self._said.pop((kind, key), None)

    def forget(self, *kinds: str) -> None:
        """Every key of these kinds (a new build: its steps)."""
        drop = set(kinds)
        self._said = {k: v for k, v in self._said.items() if k[0] not in drop}
