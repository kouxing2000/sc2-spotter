"""SnapshotBuilder: observed commands and enemy history, from a stand-in BotAI."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from s2clientprotocol import common_pb2, raw_pb2, ui_pb2
from sc2.game_state import ActionRawUnitCommand
from sc2.position import Point2

from copilot.snapshot import OpenTerrain, SnapshotBuilder


def fake_bot(
    commands: list[ActionRawUnitCommand],
    enemies: list[Any] = (),  # type: ignore[assignment]
    ui: ui_pb2.ObservationUI | None = None,
) -> Any:
    state = SimpleNamespace(
        observation=SimpleNamespace(ui_data=ui if ui is not None else ui_pb2.ObservationUI()),
        game_loop=880,
        actions_unit_commands=commands,
        effects=set(),
        dead_units={7},
        upgrades=set(),
        chat=[],
        actions_toggle_autocast=[],
        action_errors=[],
    )
    return SimpleNamespace(
        all_own_units=[],
        enemy_units=list(enemies),
        enemy_structures=[],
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
        weapon_cooldown = 0.0
        movement_speed = 2.95

        def __init__(self, x: float) -> None:
            self.position3d = SimpleNamespace(x=x, y=50.0, z=10.0)

    builder = SnapshotBuilder()
    first = builder.take(fake_bot([], [Bane(55.0)]), 1, OpenTerrain())
    second = builder.take(fake_bot([], [Bane(54.6)]), 2, OpenTerrain())
    assert first.enemy_prev == {}
    assert second.enemy_prev == {900: (55.0, 50.0)}
    assert second.enemies[0].position == (54.6, 50.0) and second.enemies[0].orders == ()


def test_control_groups_and_the_selection_owner_come_from_ui_data() -> None:
    """auto_group reads these (feature-layer interface; spike 2026-11-22)."""
    ui = ui_pb2.ObservationUI()
    group = ui.groups.add()
    group.control_group_index, group.leader_unit_type, group.count = 1, 48, 6
    ui.multi.units.add(unit_type=48, player_relative=1)
    ui.multi.units.add(unit_type=105, player_relative=4)
    snap = SnapshotBuilder().take(fake_bot([], ui=ui), step=3, terrain=OpenTerrain())
    assert snap.ui_groups == {1: 6} and snap.selection == (1, 4)
    single = ui_pb2.ObservationUI()
    single.production.unit.player_relative = 1
    assert SnapshotBuilder().take(fake_bot([], ui=single), 3, OpenTerrain()).selection == (1,)
    none = SnapshotBuilder().take(fake_bot([]), 3, OpenTerrain())
    assert none.selection == () and none.ui_groups == {}


def test_own_buffs_by_name() -> None:
    """Per-race behaviors read these (chrono on a nexus, an injected hatchery): own units only."""
    from sc2.ids.buff_id import BuffId

    from copilot.snapshot import _unit_view

    class Nexus:
        tag = 300
        type_id = SimpleNamespace(name="NEXUS")
        position3d = SimpleNamespace(x=30.0, y=30.0, z=10.0)
        radius = 2.75
        health_percentage = 1.0
        is_structure = True
        is_flying = False
        is_burrowed = False
        is_constructing_scv = False
        facing = 0.0
        orders = ()
        can_attack_ground = False
        ground_range = 0.0
        shield = 1000.0
        build_progress = 1.0
        assigned_harvesters = 12
        ideal_harvesters = 16
        is_carrying_resource = False
        is_mechanical = False
        health_max = 1000.0
        weapon_cooldown = -1.0
        movement_speed = 0.0
        energy = 50.0
        has_add_on = False
        # the snapshot reads orders and buffs from the raw proto (deviation 77)
        _proto = raw_pb2.Unit(buff_ids=[BuffId.CHRONOBOOSTENERGYCOST.value])

    assert _unit_view(Nexus(), own=True).buffs == {"CHRONOBOOSTENERGYCOST"}  # type: ignore[arg-type]
    assert _unit_view(Nexus(), own=False).buffs == frozenset()  # type: ignore[arg-type]


def test_the_builder_counts_army_with_the_races_non_army_types() -> None:
    """The bot sets SnapshotBuilder.non_army from the race (RaceProfile.non_army): rule 5's
    army_count leaves those out, and every Snapshot carries both sets."""
    from copilot.snapshot import NON_ARMY_TYPES

    def own(tag: int, name: str) -> Any:
        return SimpleNamespace(
            tag=tag,
            type_id=SimpleNamespace(name=name),
            position3d=SimpleNamespace(x=30.0 + tag, y=30.0, z=10.0),
            radius=0.5,
            health_percentage=1.0,
            is_structure=False,
            is_flying=name == "OVERLORD",
            is_burrowed=False,
            is_constructing_scv=False,
            facing=0.0,
            orders=(),
            can_attack_ground=name != "OVERLORD",
            ground_range=5.0,
            shield=0.0,
            build_progress=1.0,
            is_carrying_resource=False,
            is_mechanical=False,
            health_max=100.0,
            weapon_cooldown=0.0,
            movement_speed=2.25,
            energy=0.0,
            has_add_on=False,
            _proto=raw_pb2.Unit(),
        )

    bot = fake_bot([])
    bot.all_own_units = [own(1, "OVERLORD"), own(2, "ZERGLING"), own(3, "DRONE")]
    builder = SnapshotBuilder()
    assert builder.take(bot, 3, OpenTerrain()).army_count == 2  # shared set: the drone only
    builder.non_army = NON_ARMY_TYPES | {"OVERLORD"}
    builder.enemy_non_army = frozenset({"QUEEN"})
    snap = builder.take(bot, 4, OpenTerrain())
    assert snap.army_count == 1 and "OVERLORD" in snap.non_army
    assert snap.enemy_non_army == {"QUEEN"}


# ---------------------------------------------------------------- the fast view (deviation 85)


def _game_data() -> Any:
    """Just enough burnysc2 game data for real `Unit` objects: a marine (light, biological, a
    5-range ground weapon), a refinery (structure, mechanical), a probe."""
    from s2clientprotocol import data_pb2
    from sc2.game_data import UnitTypeData

    def kind(unit_id: int, name: str, attributes: list[int], weapon_range: float = 0.0) -> Any:
        proto = data_pb2.UnitTypeData(unit_id=unit_id, name=name, attributes=attributes)
        if weapon_range:
            proto.weapons.add(type=data_pb2.Weapon.Ground, range=weapon_range)
        return proto

    data = SimpleNamespace(units={})
    for proto in (
        kind(48, "Marine", [data_pb2.Light, data_pb2.Biological], 5.0),
        kind(20, "Refinery", [data_pb2.Armored, data_pb2.Mechanical, data_pb2.Structure]),
        kind(84, "Probe", [data_pb2.Light, data_pb2.Mechanical], 0.1),
    ):
        data.units[proto.unit_id] = UnitTypeData(data, proto)  # type: ignore[arg-type]
    return data


def _real_unit(bot: Any, **fields: Any) -> Any:
    from sc2.unit import Unit

    proto = raw_pb2.Unit(**fields)
    return Unit(proto, bot)


def test_the_fast_view_is_the_reference_view() -> None:
    """SnapshotBuilder reads burnysc2 Units through `_fast_view` (raw protos, per-type facts
    cached); it must give exactly what `_unit_view` gives from burnysc2's properties."""
    from sc2.ids.ability_id import AbilityId
    from sc2.ids.buff_id import BuffId

    from copilot.snapshot import _fast_view, _unit_view

    bot = SimpleNamespace(
        game_data=_game_data(),
        state=SimpleNamespace(game_loop=880),
        techlab_tags=set(),
        reactor_tags=set(),
    )
    marine = _real_unit(
        bot,
        tag=1,
        unit_type=48,
        alliance=1,
        pos=common_pb2.Point(x=30.5, y=40.25, z=10.0),
        radius=0.375,
        health=20.0,
        health_max=45.0,
        facing=1.5,
        orders=[
            raw_pb2.UnitOrder(
                ability_id=AbilityId.MOVE_MOVE.value,
                target_world_space_pos=common_pb2.Point(x=31.0, y=41.0),
            )
        ],
        buff_ids=[BuffId.STIMPACK.value],
    )
    refinery = _real_unit(
        bot,
        tag=2,
        unit_type=20,
        alliance=1,
        pos=common_pb2.Point(x=37.5, y=30.5, z=10.0),
        radius=1.8,
        health=500.0,
        health_max=500.0,
        build_progress=0.5,
        assigned_harvesters=2,
        ideal_harvesters=3,
    )
    probe = _real_unit(
        bot,
        tag=3,
        unit_type=84,
        alliance=1,
        pos=common_pb2.Point(x=33.0, y=30.0, z=10.0),
        health=20.0,
        health_max=20.0,
        shield=20.0,
        orders=[
            raw_pb2.UnitOrder(ability_id=AbilityId.HARVEST_RETURN_PROBE.value, target_unit_tag=2)
        ],
        buff_ids=[BuffId.CARRYMINERALFIELDMINERALS.value],
    )
    trapped = _real_unit(  # an enemy marine in a stasis ward: invulnerable (kite, 2026-11-25)
        bot,
        tag=4,
        unit_type=48,
        alliance=4,
        pos=common_pb2.Point(x=40.0, y=40.0, z=10.0),
        health=45.0,
        health_max=45.0,
        buff_ids=[BuffId.ORACLESTASISTRAPTARGET.value],
    )
    facts: dict[int, tuple[str, bool, bool, float]] = {}
    for real in (marine, refinery, probe, trapped):
        for own in (True, False):
            assert _fast_view(real, own, facts) == _unit_view(real, own), (real.tag, own)
    assert facts[48] == ("MARINE", False, False, 5.0, True, 0.0, 0.0) and facts[20][1:3] == (
        True,
        True,
    )
    view = _fast_view(probe, True, facts)
    assert view.is_carrying and view.orders[0].target_tag == 2 and view.shield == 20.0
    assert _fast_view(marine, True, facts).buffs == {"STIMPACK"}
    enemy = _fast_view(trapped, False, facts)
    assert enemy.invulnerable and enemy.buffs == frozenset()  # enemies' buffs: only the flag
    assert not _fast_view(marine, False, facts).invulnerable  # a stimpack is no such buff


def test_enemies_out_of_our_vision_are_marked() -> None:
    """Deviation 104: a roach shooting down from high ground is in the observation but its
    spot is not in our vision (the grid cell, floored as burnysc2's is_visible reads it);
    SC2 does not carry out an attack ordered on it. Off the grid counts as out of vision; a
    stand-in bot without a visibility grid marks nothing."""
    import numpy as np
    from fakes import unit

    from copilot.snapshot import _unseen

    grid = np.zeros((10, 12), dtype=np.uint8)  # [y, x]: 0 hidden, 1 fogged, 2 visible
    grid[4, 3] = 2
    grid[5, 6] = 1
    state = SimpleNamespace(visibility=SimpleNamespace(data_numpy=grid))
    seen = unit(1, "ROACH", pos=(3.9, 4.2))  # cell (3, 4): visible
    fogged = unit(2, "ROACH", pos=(6.5, 5.5))
    off = unit(3, "ROACH", pos=(40.0, 4.0))
    assert _unseen(state, [seen, fogged, off]) == {2, 3}
    assert _unseen(SimpleNamespace(), [fogged]) == frozenset()
