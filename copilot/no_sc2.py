"""No SC2 from a test run, in any process it starts (2026-11-25: a GUI test's window.start()
spawned a real `copilot play --mode 2v2`, a realtime game nobody played, holding both game
slots; tests/conftest.py's in-process guard cannot reach a child process. Steven: "这种没有意义
的测试就早点清掉啊" / "我们 Harness 里面有没有关于这些的啊？").

tests/conftest.py sets SC2_COPILOT_NO_SC2=1 for the whole pytest session; child processes
inherit it. Every place that starts SC2 calls `refuse_if_set` before it would: `main.py`'s game
lock (play, autotest, simtest, scenario: before the machine's real game slots are taken), the
runner, the spike harness, and `copilot suite` (whose items are such children anyway). It
prints why and exits with EXIT_NO_SC2, before any run folder, game slot or SC2 process.

Inside the pytest process itself conftest's fixtures already guard (a private lock file, and
burnysc2's run_game failing the test), and many tests drive `main()` with a faked runner; so
conftest sets `in_process_guard` there, and only processes a test starts act on the variable.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import os
import sys

ENV = "SC2_COPILOT_NO_SC2"
EXIT_NO_SC2 = 3  # like the preflight's NOT READY: the environment says no, nothing launched


def is_set() -> bool:
    return os.environ.get(ENV, "") not in ("", "0")


in_process_guard = False  # True inside pytest itself (tests/conftest.py guards it there)


def refuse_if_set(what: str) -> None:
    """SystemExit(EXIT_NO_SC2) when the environment forbids SC2 (a process a test started)."""
    if in_process_guard or not is_set():
        return
    print(
        f"[copilot] {what}: not started: {ENV} is set (tests/conftest.py sets it for every "
        "pytest run, child processes included); run games with copilot autotest / scenario "
        "outside pytest",
        file=sys.stderr,
        flush=True,
    )
    raise SystemExit(EXIT_NO_SC2)
