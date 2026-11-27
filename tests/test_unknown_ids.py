"""Ids newer than burnysc2 7.3.0's enums (SC2 5.0.17) must not stop the copilot (deviation 77).

The Protoss session's protoss_macro died at 48 s: a gateway auto-morphing into a warpgate had an
order with ability 4115, and burnysc2's `Unit.orders` raised KeyError in game_data.abilities.
The snapshot now reads orders and buffs from the raw protos, skips unknown effects, and
copilot.compat makes burnysc2's own per-step UpgradeId / EffectId parsing fall back to NULL.
Each unknown id is reported once (telemetry `unknown_ids`).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fakes import Game, observed, unit
from s2clientprotocol import raw_pb2
from sc2.ids.ability_id import AbilityId

from copilot import compat
from copilot.snapshot import OrderView, _effect_view, _unit_view

WARPGATE_MORPH = 4115  # the id from the Protoss session's log; not in burnysc2's AbilityId


@pytest.fixture(autouse=True)
def fresh_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(compat, "UNKNOWN", {"upgrade": set(), "effect": set()})
    monkeypatch.setattr(compat, "_reported", {"upgrade": set(), "effect": set()})


class RawUnit:
    """A burnysc2 Unit as far as _unit_view reads it, whose `orders` and helpers raise the way
    burnysc2's do for an unknown ability: the snapshot must not touch them."""

    def __init__(self, name: str, proto: Any, structure: bool = False) -> None:
        self._proto = proto
        self.tag = 300
        self.type_id = SimpleNamespace(name=name)
        self.position3d = SimpleNamespace(x=30.0, y=30.0, z=10.0)
        self.radius = 1.8
        self.health_percentage = 1.0
        self.is_structure = structure
        self.is_flying = False
        self.is_burrowed = False
        self.facing = 0.0
        self.can_attack_ground = False
        self.ground_range = 0.0
        self.shield = 500.0
        self.build_progress = 1.0
        self.assigned_harvesters = 0
        self.ideal_harvesters = 0
        self.is_carrying_resource = False
        self.is_mechanical = False
        self.health_max = 500.0
        self.weapon_cooldown = -1.0
        self.movement_speed = 0.0
        self.energy = 0.0
        self.has_add_on = False

    @property
    def orders(self) -> Any:
        raise KeyError(WARPGATE_MORPH)  # what burnysc2's UnitOrder.from_proto does

    @property
    def is_constructing_scv(self) -> bool:
        raise KeyError(WARPGATE_MORPH)

    @property
    def buffs(self) -> Any:
        raise AssertionError("buffs are read from the raw ids")


def order(ability: int, x: float | None = None, y: float | None = None, tag: int = 0) -> Any:
    o = raw_pb2.UnitOrder(ability_id=ability, target_unit_tag=tag)
    if x is not None and y is not None:
        o.target_world_space_pos.x, o.target_world_space_pos.y = x, y
    return o


def test_an_unknown_order_goes_through_the_snapshot() -> None:
    assert WARPGATE_MORPH not in AbilityId._value2member_map_
    gateway = RawUnit("GATEWAY", raw_pb2.Unit(orders=[order(WARPGATE_MORPH)]), structure=True)
    view = _unit_view(gateway, own=True)  # type: ignore[arg-type]
    assert view.orders == (OrderView(WARPGATE_MORPH, None, None),) and not view.is_constructing
    assert compat.drain_unknown() == {"ability": [WARPGATE_MORPH]}
    _unit_view(gateway, own=True)  # type: ignore[arg-type]
    assert compat.drain_unknown() == {}  # reported once


def test_orders_targets_and_constructing_come_from_the_raw_proto() -> None:
    depot = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
    gather = AbilityId.HARVEST_GATHER_SCV.value
    building = RawUnit("SCV", raw_pb2.Unit(orders=[order(depot, 40.0, 41.0)]))
    view = _unit_view(building, own=True)  # type: ignore[arg-type]
    assert view.orders == (OrderView(depot, None, (40.0, 41.0)),) and view.is_constructing
    mining = RawUnit("SCV", raw_pb2.Unit(orders=[order(gather, tag=900)]))
    view = _unit_view(mining, own=True)  # type: ignore[arg-type]
    assert view.orders == (OrderView(gather, 900, None),) and not view.is_constructing
    assert compat.drain_unknown() == {}


def test_unknown_buffs_are_left_out_and_noted() -> None:
    from sc2.ids.buff_id import BuffId

    chrono = BuffId.CHRONOBOOSTENERGYCOST.value
    nexus = RawUnit("NEXUS", raw_pb2.Unit(buff_ids=[chrono, 99999]), structure=True)
    assert _unit_view(nexus, own=True).buffs == {"CHRONOBOOSTENERGYCOST"}  # type: ignore[arg-type]
    assert compat.drain_unknown() == {"buff": [99999]}


def test_unknown_effects_are_skipped() -> None:
    def effect(effect_id: Any, raw: int) -> Any:
        holder = SimpleNamespace(
            _proto=SimpleNamespace(effect_id=raw),
            positions=[SimpleNamespace(x=1.0, y=2.0)],
            radius=1.5,
            is_enemy=True,
        )
        if isinstance(effect_id, Exception):

            def raising() -> Any:
                raise effect_id

            return type("E", (), {"id": property(lambda self: raising()), **holder.__dict__})()
        holder.id = effect_id
        return holder

    from sc2.ids.effect_id import EffectId

    storm = _effect_view(effect(EffectId.PSISTORMPERSISTENT, 1))
    assert storm is not None and storm.effect_id == "PSISTORMPERSISTENT"
    assert _effect_view(effect("KD8CHARGE", 0)) is not None  # burnysc2's fake effects
    assert _effect_view(effect(EffectId.NULL, 777)) is None  # with copilot.compat
    assert _effect_view(effect(ValueError("not a valid EffectId"), 778)) is None  # without
    assert compat.drain_unknown() == {"effect": [777, 778]}


def test_compat_makes_burnysc2s_own_parsing_fall_back_to_null() -> None:
    from sc2.ids.effect_id import EffectId
    from sc2.ids.upgrade_id import UpgradeId

    compat.install()
    compat.install()  # idempotent
    assert UpgradeId(99999) is UpgradeId.NULL  # GameState: {UpgradeId(id) for ...} every step
    assert EffectId(99998) is EffectId.NULL
    assert compat.drain_unknown() == {"upgrade": [99999], "effect": [99998]}
    with pytest.raises(ValueError):
        UpgradeId("PSISTORM")  # only unknown numbers fall back


def test_intent_detection_and_the_pipeline_take_an_unknown_ability() -> None:
    """A human command or an order with an id burnysc2 does not know is just a number."""
    game = Game()
    game.add(unit(1, "GATEWAY", is_structure=True, orders=(OrderView(WARPGATE_MORPH),)))
    game.add(unit(2, "MARINE"))
    game.human = [observed(game.loop, WARPGATE_MORPH, [2])]
    game.tick()
    game.human = []
    game.tick()
    commands = game.telemetry.of("human_command")
    assert [c["ability"] for c in commands] == [WARPGATE_MORPH]


XELNAGA_INDICATOR = 2009  # XELNAGATOWERRANGEINDICATORDUMMY in SC2 5.0.17; not in burnysc2 7.3.0


def test_a_unit_type_burnysc2_does_not_know_goes_through_the_snapshot() -> None:
    """Spike S8 on a Battle.net map, 2026-11-25 (deviation 107): "2009 is not a valid
    UnitTypeId" from burnysc2's Unit.type_id. burnysc2 reads type_id for every own unit every
    step, and the game data may lack the type too (it keeps only available ones). With
    copilot.compat the type is UNKNOWN_2009 (its number kept), its data an inert stand-in, and
    the snapshot leaves the unit out whoever owns it: no behavior counts, leases or targets it."""
    from fakes_bot import fake_bot
    from fakes_bot import game_data as _game_data
    from fakes_bot import real_unit as _real_unit
    from s2clientprotocol import common_pb2
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.units import Units

    from copilot.snapshot import OpenTerrain, SnapshotBuilder

    compat.install()
    kind = UnitTypeId(XELNAGA_INDICATOR)
    assert kind.name == "UNKNOWN_2009" and kind.value == XELNAGA_INDICATOR
    assert UnitTypeId(XELNAGA_INDICATOR) is kind and kind != UnitTypeId.MARINE
    assert "UNKNOWN_2009" not in UnitTypeId.__members__  # config names must still be real
    with pytest.raises(ValueError):
        UnitTypeId("MARINE")
    holder = SimpleNamespace(
        game_data=_game_data(),  # no type 2009 in it
        state=SimpleNamespace(game_loop=880),
        techlab_tags=set(),
        reactor_tags=set(),
    )

    def real(tag: int, unit_type: int, alliance: int, owner: int, x: float) -> Any:
        spot = common_pb2.Point(x=x, y=40.0, z=10.0)
        return _real_unit(
            holder,
            tag=tag,
            unit_type=unit_type,
            alliance=alliance,
            owner=owner,
            pos=spot,
            health=45.0,
            health_max=45.0,
        )

    ours, theirs, neutral = (
        real(1, XELNAGA_INDICATOR, 1, 1, 40.0),
        real(2, XELNAGA_INDICATOR, 4, 2, 41.0),
        real(3, XELNAGA_INDICATOR, 3, 16, 42.0),
    )
    marine = real(4, 48, 1, 1, 43.0)
    for u in (ours, theirs, neutral):
        assert u.type_id is kind and not u.is_structure and u.ground_range == 0
        assert u.movement_speed == 0 and not u.can_attack
    assert Units([ours, marine], holder).of_type(UnitTypeId.MARINE).amount == 1  # burnysc2's
    bot = fake_bot([], enemies=[theirs])
    bot.all_own_units = [ours, marine]
    bot.all_units = [ours, theirs, neutral, marine]
    snap = SnapshotBuilder().take(bot, 3, OpenTerrain())
    assert set(snap.own) == {4} and snap.enemies == () and snap.army_count == 1
    assert {1, 2, 3, 4} <= set(snap.positions)
    assert compat.drain_unknown()["unit"] == [XELNAGA_INDICATOR]
