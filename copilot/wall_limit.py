"""The wall-clock limit of one unattended test (Steven, 2026-11-23: "我们不能容忍超过 3 分钟以上的
测试" and "单个测试的时间不能超过3分钟").

One test is one autotest game, or one `copilot scenario` command with all its games
(`limits.max_wall_s`, 180 s; 0: no limit). `copilot autotest` and `copilot scenario` set the
deadline with `wall_limit(...)`; the bot looks at it every step and, once it has passed, leaves
the game (the game ends as when a scenario leaves; the command then returns and releases the
machine's game lock as usual), and the runner reports the game with `over_text()` as its error.
A game is not started at all once the deadline has passed. Interactive games (`play`, the
sandbox, the drill: a person plays) have no limit.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

_deadline: float | None = None  # time.monotonic() deadline of the innermost test
_limit_s = 0.0
_what = ""


@contextmanager
def wall_limit(seconds: float, what: str) -> Iterator[None]:
    """`seconds` of wall time for the block (`what` names it in the error); nested blocks keep
    the earlier deadline. 0 or less: no limit."""
    global _deadline, _limit_s, _what
    saved = (_deadline, _limit_s, _what)
    if seconds > 0:
        deadline = time.monotonic() + seconds
        if _deadline is None or deadline < _deadline:
            _deadline, _limit_s, _what = deadline, seconds, what
    try:
        yield
    finally:
        _deadline, _limit_s, _what = saved


def over() -> bool:
    return _deadline is not None and time.monotonic() >= _deadline


def remaining_s() -> float | None:
    return None if _deadline is None else _deadline - time.monotonic()


def over_text() -> str:
    """The error of a test that ran out of time."""
    return (
        f"over the {_limit_s:g} s wall-clock limit for one test ({_what}): left the game "
        "(Steven's rule: no test longer than 3 min; limits.max_wall_s)"
    )
