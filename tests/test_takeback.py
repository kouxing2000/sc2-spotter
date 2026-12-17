"""The take-back drills' shared rig (scenarios/takeback.py) and each race's drill, without SC2."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from scenarios.cocontrol import CoControlScenario
from scenarios.protoss_cocontrol import ProtossCoControlScenario
from scenarios.takeback import (
    COOLDOWN_SLACK_S,
    NO_BACKOFF,
    RELEASE_STEPS,
    TAKEN,
    TASKS,
    TakebackDrill,
    Trial,
)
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
def test_each_drill_plays_the_four_shared_tasks_and_its_own(drill: TakebackDrill) -> None:
    tasks = (*TASKS, drill.fourth)
    assert TASKS == ("single", "group", "amove", "select")  # group: a take-back since 355
    assert drill.plan == [*tasks, *tasks]  # two rounds
    assert set(drill.check_s) >= set(TASKS)
    cooldown = 3.0 + COOLDOWN_SLACK_S  # single and group see the 3 s cooldown end
    assert drill.check_s["single"] > cooldown and drill.check_s["group"] > cooldown
    if drill.fourth == "unleased":
        assert "unleased" in drill.check_s and drill.gather is not None


def test_each_drill_turns_the_takeback_backoff_off() -> None:
    """single and group take the same unit back within takeback_window_s: with the backoff
    the second cooldown would be 6 s, not the 3 s the checks want."""
    assert NO_BACKOFF == {"lease": {"takeback_backoff": False}}
    assert TAKEN == ("single", "group")


class FakeOrder:
    """An order of a burnysc2 unit's proto, on a point."""

    def __init__(self, ability_id: int, point: Point2) -> None:
        self.ability_id = ability_id
        self.target_world_space_pos = SimpleNamespace(x=point.x, y=point.y)

    def HasField(self, name: str) -> bool:
        return name == "target_world_space_pos"


class FakeUnit:
    def __init__(self, position: Point2, orders: list[FakeOrder]) -> None:
        self.position = position
        self._proto = SimpleNamespace(orders=orders)

    def distance_to(self, p: Point2) -> float:
        return float(self.position.distance_to(p))


def test_heading_counts_a_move_or_an_amove_to_the_point() -> None:
    """amove's restore gives the unit the a-move back: an attack order on the point."""
    drill = CoControlScenario(1)
    drill.point = Point2((40.0, 40.0))
    move, amove, gather = (
        AbilityId.MOVE_MOVE.value,
        AbilityId.ATTACK_ATTACK.value,
        AbilityId.HARVEST_GATHER_SCV.value,
    )
    for ability, heads in ((move, True), (amove, True), (gather, False)):
        unit = FakeUnit(Point2((20.0, 20.0)), [FakeOrder(ability, Point2((40.5, 40.0)))])
        found: Any = SimpleNamespace(units=SimpleNamespace(find_by_tag=lambda tag, u=unit: u))
        assert drill.heading(found, 5) is heads, ability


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


def test_the_larva_trial_makes_room_for_drones_with_the_human_morph() -> None:
    """2026-12-17 (deviation 355, the amove trial before it): room made before the human acted
    was filled at once by 16 larvae, and auto_worker had nothing to resume. The room comes in
    the step of his morph now, so it is work the copilot must hold for the pause."""
    import asyncio

    drill = ZergCoControlScenario(1, 3.0)
    calls: list[str] = []

    async def room(_bot: Any) -> None:
        calls.append("room")

    async def order(tags: list[int], ability: AbilityId, *_: Any) -> int:
        calls.append(ability.name)
        return len(tags)

    drill._room_for_drones = room  # type: ignore[method-assign,assignment]
    drill.human = SimpleNamespace(order=order)  # type: ignore[assignment]
    game: Any = SimpleNamespace(
        state=SimpleNamespace(game_loop=100),
        larva=[SimpleNamespace(tag=9)],
        time=10.0,
        cfg=SimpleNamespace(game=SimpleNamespace(game_step=2)),
    )
    trial = Trial(5, "larva")
    assert asyncio.run(drill.start_trial(game, trial)) == "act"
    assert calls == []  # no room before he acts
    asyncio.run(drill.act_other(game, trial))
    assert calls == ["LARVATRAIN_ZERGLING", "room"]
