"""The synthetic human (scenarios/synthetic_human.py, test-only; rule 4's one exception): it
sends one raw command for all the tags, units and structures alike, outside the ledger. The
guards and "copilot/ never imports it" are in tests/test_rules_static.py."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from scenarios.synthetic_human import SyntheticHuman


def fake_bot(*own: Any) -> tuple[Any, list[Any]]:
    sent: list[Any] = []

    async def execute(**kw: Any) -> None:
        sent.append(kw["action"])

    bot = SimpleNamespace(
        scenario=object(),
        interactive=False,
        all_own_units=list(own),
        state=SimpleNamespace(game_loop=500),
        client=SimpleNamespace(_execute=execute),
    )
    return bot, sent


def raw(request: Any) -> Any:
    (action,) = request.actions
    return action.action_raw.unit_command


def test_it_orders_a_structure_too() -> None:
    """Protoss: train at a gateway, warp in; Zerg: a queen at a hatchery. bot.units has no
    structures, so it used to send nothing (Protoss session, 2026-11-23)."""
    cc = SimpleNamespace(tag=100, is_structure=True)
    bot, sent = fake_bot(cc, SimpleNamespace(tag=1, is_structure=False))
    human = SyntheticHuman(bot)
    assert asyncio.run(human.order([100], AbilityId.COMMANDCENTERTRAIN_SCV, queue=True)) == 1
    cmd = raw(sent[-1])
    assert list(cmd.unit_tags) == [100] and cmd.queue_command
    assert cmd.ability_id == AbilityId.COMMANDCENTERTRAIN_SCV.value
    assert human.sent[-1] == {
        "loop": 500,
        "ability": "COMMANDCENTERTRAIN_SCV",
        "tags": [100],
        "target": None,
        "queue": True,
    }


def test_one_action_for_all_tags_and_none_for_units_that_are_not_ours() -> None:
    bot, sent = fake_bot(*(SimpleNamespace(tag=t, is_structure=False) for t in (1, 2, 3)))
    human = SyntheticHuman(bot)
    assert asyncio.run(human.move([3, 1, 2, 99], Point2((40.0, 41.0)))) == 3
    cmd = raw(sent[-1])
    assert list(cmd.unit_tags) == [1, 2, 3]  # one box-selected group order
    assert (cmd.target_world_space_pos.x, cmd.target_world_space_pos.y) == (40.0, 41.0)
    assert asyncio.run(human.right_click([1], 900)) == 1
    assert raw(sent[-1]).target_unit_tag == 900
    assert asyncio.run(human.move([99], Point2((1.0, 1.0)))) == 0  # not ours: nothing sent
    assert len(sent) == 2
