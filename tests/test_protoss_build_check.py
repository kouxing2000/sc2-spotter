"""protoss_build's probe check (2026-11-27): a nexus idle while the build's due step keeps its
minerals (Z39, auto_worker's step_hold) is not late; asking does not change the copilot. No SC2."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from scenarios.protoss_build import ProtossBuildScenario


class Worker:
    def __init__(self, held: tuple[int, int] | None) -> None:
        self.held = held
        self._affordable: dict[Any, int] = {("ORACLE", 34, None): 4100}

    def step_hold(self, snap: Any) -> tuple[int, int] | None:
        self._affordable.setdefault(("FORGE", 36, None), 4200)  # what the real one may note
        return self.held


def bot(held: tuple[int, int] | None, minerals: int) -> Any:
    worker = Worker(held)
    copilot = SimpleNamespace(behaviors={"auto_worker": worker}, last_snapshot=object())
    return SimpleNamespace(copilot=copilot, minerals=minerals), worker


def test_the_builds_step_keeping_its_minerals_is_no_late_probe() -> None:
    b, worker = bot((0, 150), 170)  # the oracle's 150 kept: 20 left, no probe
    assert ProtossBuildScenario.build_keeps(b)
    assert worker._affordable == {("ORACLE", 34, None): 4100}  # put back as it was
    assert not ProtossBuildScenario.build_keeps(bot((0, 150), 220)[0])  # 70 above it: a probe
    assert not ProtossBuildScenario.build_keeps(bot((2, 150), 170)[0])  # workers before it
    assert not ProtossBuildScenario.build_keeps(bot(None, 170)[0])  # nothing kept
