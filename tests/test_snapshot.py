"""SnapshotBuilder: observed commands and enemy history, from a stand-in BotAI."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from sc2.game_state import ActionRawUnitCommand
from sc2.position import Point2

from copilot.snapshot import OpenTerrain, SnapshotBuilder


def fake_bot(commands: list[ActionRawUnitCommand], enemies: list[Any] = ()) -> Any:  # type: ignore[assignment]
    state = SimpleNamespace(
        game_loop=880,
        actions_unit_commands=commands,
        effects=set(),
        dead_units={7},
        upgrades=set(),
        chat=[],
        actions_toggle_autocast=[],
    )
    return SimpleNamespace(
        all_own_units=[],
        enemy_units=list(enemies),
        all_units=[],
        mineral_field=[],
        state=state,
        time=880 / 22.4,
        player_id=1,
        minerals=50,
        vespene=0,
        supply_used=12,
        supply_cap=15,
    )


def test_observed_commands_keep_tags_ability_loop_and_target() -> None:
    point = ActionRawUnitCommand(1, 877, [4316987393], False, Point2((59.5, 33.4)))
    # burnysc2 fills target_unit_tag from the proto even when unset: 0 means "no target unit"
    stop = ActionRawUnitCommand(4, 877, [1, 2, 3], False, None, 0)
    attack = ActionRawUnitCommand(23, 878, [5], True, None, 99)
    snap = SnapshotBuilder().take(fake_bot([point, stop, attack]), 3, OpenTerrain())
    a, b, c = snap.commands
    assert (a.game_loop, a.ability_id, a.unit_tags, a.target_point, a.target_tag) == (
        877,
        1,
        (4316987393,),
        (59.5, 33.4),
        None,
    )
    assert b.target_tag is None and b.target_point is None and b.unit_tags == (1, 2, 3)
    assert c.target_tag == 99 and c.queue
    assert snap.loop == 880 and snap.step == 3 and snap.dead == frozenset({7})


def test_enemy_previous_positions_come_from_the_last_snapshot() -> None:
    class Bane:
        tag = 900
        type_id = SimpleNamespace(name="BANELING")
        radius = 0.375
        health_percentage = 1.0
        is_structure = False
        is_flying = False
        is_burrowed = False
        facing = 0.0
        can_attack_ground = True
        ground_range = 0.25
        shield = 0.0
        build_progress = 1.0
        is_mechanical = False
        health_max = 30.0

        def __init__(self, x: float) -> None:
            self.position3d = SimpleNamespace(x=x, y=50.0, z=10.0)

    builder = SnapshotBuilder()
    first = builder.take(fake_bot([], [Bane(55.0)]), 1, OpenTerrain())
    second = builder.take(fake_bot([], [Bane(54.6)]), 2, OpenTerrain())
    assert first.enemy_prev == {}
    assert second.enemy_prev == {900: (55.0, 50.0)}
    assert second.enemies[0].position == (54.6, 50.0) and second.enemies[0].orders == ()
