"""The take-back drills' shared rig (scenarios/takeback.py) and each race's drill, without SC2."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from scenarios.cocontrol import CoControlScenario
from scenarios.protoss_cocontrol import ProtossCoControlScenario
from scenarios.takeback import RELEASE_STEPS, TASKS, TakebackDrill, Trial
from scenarios.zerg_cocontrol import ZergCoControlScenario

DRILLS: list[TakebackDrill] = [
    CoControlScenario(2),
    ProtossCoControlScenario(2),
    ZergCoControlScenario(2, 3.0),
]


def bot(last_human: dict[int, int] | None = None) -> Any:
    cfg = SimpleNamespace(lease=SimpleNamespace(human_cooldown_s=3.0))
    manager = SimpleNamespace(leases={}, last_human_loop=last_human or {})
    return SimpleNamespace(copilot=SimpleNamespace(cfg=cfg, manager=manager))


@pytest.mark.parametrize("drill", DRILLS, ids=lambda d: d.name)
def test_each_drill_plays_the_three_shared_tasks_and_its_own(drill: TakebackDrill) -> None:
    tasks = (*TASKS, drill.fourth)
    assert drill.plan == [*tasks, *tasks]  # two rounds
    assert set(drill.check_s) >= {"single", "group", "select"}
    if drill.fourth == "unleased":
        assert "unleased" in drill.check_s and drill.gather is not None


def test_the_fourth_task_and_the_lease_by_race() -> None:
    got = {d.name: (d.behavior, d.lease, d.fourth, d.restore, d.wait_lease_end) for d in DRILLS}
    assert got == {
        "cocontrol": ("auto_repair", "repair", "unleased", True, True),
        "protoss_cocontrol": ("auto_supply", "pylon", "unleased", False, False),
        "zerg_cocontrol": ("auto_inject", "inject", "larva", True, False),
    }


@pytest.mark.parametrize(
    ("steps", "cooldown_loops", "overrides", "leased_early", "failed"),
    [
        (1, 67, 1, False, []),  # 3.0 s
        (RELEASE_STEPS + 1, 67, 1, False, ["released_at_once"]),
        (1, 80, 1, False, ["human_cooldown_3s"]),  # 3.6 s: beyond the slack
        (1, None, 1, False, ["human_cooldown_3s"]),  # never ended
        (1, 67, 0, True, ["one_override", "not_leased_in_cooldown"]),
    ],
)
def test_single_needs_a_quick_release_one_override_and_the_cooldown(
    steps: int, cooldown_loops: int | None, overrides: int, leased_early: bool, failed: list[str]
) -> None:
    drill = CoControlScenario(1)
    trial = Trial(1, "single", unit=5, values={"release_steps": steps})
    drill._release_loop = 1000
    drill._cooldown_end_loop = None if cooldown_loops is None else 1000 + cooldown_loops
    drill._leased_early = leased_early
    drill._single_checks(bot(), trial, {"human_overrides": overrides})
    assert list(trial.checks) == [
        "released_at_once",
        "one_override",
        "human_cooldown_3s",
        "not_leased_in_cooldown",
    ]
    assert [k for k, ok in trial.checks.items() if not ok] == failed


@pytest.mark.parametrize(
    ("drill", "kept"),
    [(CoControlScenario(1), "lease_kept"), (ProtossCoControlScenario(1), "no_override")],
    ids=["terran", "protoss"],
)
def test_unleased_names_the_race_worker(drill: TakebackDrill, kept: str) -> None:
    trial = Trial(1, "unleased", unit=5, others=[7], order_loop=100)
    drill.unleased_checks(bot({7: 100}), trial, {kept: True})
    word = drill.word
    assert trial.checks == {
        f"ordered_a_free_{word}": True,
        kept: True,
        f"free_{word}_left_alone": True,
        "seen_as_human": True,
    }
    trial = Trial(2, "unleased", unit=5, others=[7], order_loop=100, values={"other_leased": True})
    drill.unleased_checks(bot({7: 90}), trial, {kept: True})  # leased, and seen before the order
    assert not trial.checks[f"free_{word}_left_alone"] and not trial.checks["seen_as_human"]
