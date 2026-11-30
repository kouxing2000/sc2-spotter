"""Stand-ins for burnysc2's BotAI and client, for tests that hand copilot code a bot (fakes.py has
the units, snapshots and the fake game). One definition each: they were in the test files that
first needed them, and other test files imported them from there (test audit 11, 2026-11-27)."""

from __future__ import annotations

import math
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np
from s2clientprotocol import error_pb2, raw_pb2, ui_pb2
from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.game_state import ActionRawUnitCommand
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.unit import Unit
from sc2.unit_command import UnitCommand

from copilot.snapshot import Point, distance
from copilot.telemetry.log import MemoryTelemetry

# ---------------------------------------------------------------- a BotAI for SnapshotBuilder
# (test_snapshot.py, test_team_bases.py, test_unknown_ids.py)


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


def game_data() -> Any:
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


def real_unit(bot: Any, **fields: Any) -> Any:
    from sc2.unit import Unit

    proto = raw_pb2.Unit(**fields)
    return Unit(proto, bot)


# ---------------------------------------------------------------- a client that records the draws
# (test_overlay.py, test_mark.py, test_switches_in_game.py)


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((name, args, kwargs))

        return record

    def of(self, name: str) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
        return [(a, k) for n, a, k in self.calls if n == name]


# ---------------------------------------------------------------- what pylon placement reads
# (test_race_protoss_placement.py, test_race_protoss_assists.py)


class Pt(SimpleNamespace):
    x: float
    y: float


def pt(x: float, y: float) -> Pt:
    return Pt(x=x, y=y)


def thing(name: str, x: float, y: float, half: float | None = 1.0, **kw: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "tag": hash((name, x, y)) % 10_000,
        "type_id": SimpleNamespace(name=name),
        "position": pt(x, y),
        "is_flying": False,
        "is_mineral_field": False,
        "is_vespene_geyser": False,
        "footprint_radius": half,
        "radius": 1.0,
        "build_progress": 1.0,
        "is_powered": True,
    }
    defaults.update(kw)
    unit = SimpleNamespace(**defaults)
    unit.distance_to = lambda other: math.dist((x, y), (other.position.x, other.position.y))
    return unit


class Ready(list[Any]):
    """bot.structures: a list with burnysc2's `.ready`."""

    @property
    def ready(self) -> Ready:
        return Ready(u for u in self if u.build_progress >= 1.0)


class Order(SimpleNamespace):
    def HasField(self, name: str) -> bool:
        return name == "target_world_space_pos" and self.target_world_space_pos is not None


class FakePlacementBot:
    """What read_site and find_pylon_spot read from burnysc2's BotAI."""

    def __init__(
        self, refuse: int = 0, sources: list[Any] | None = None, refuse_queries: int = 99
    ) -> None:
        grid = np.ones((64, 64), dtype=np.uint8)
        grid[:, :5] = 0  # a cliff on the left
        heights = np.full((64, 64), 100, dtype=np.uint8)
        heights[:, 48:] = 84  # the low ground, one level down, right of x = 48
        self.game_info = SimpleNamespace(
            placement_grid=SimpleNamespace(data_numpy=grid),
            pathing_grid=SimpleNamespace(data_numpy=grid),
            terrain_height=SimpleNamespace(data_numpy=heights),
        )
        self.start_location = pt(20.5, 20.5)
        self.nexus = thing("NEXUS", 20.5, 20.5, 2.5)
        self.structures = Ready([self.nexus, thing("PYLON", 30.0, 20.0, tag=7)])
        self.townhalls = [self.nexus]
        self.enemy_structures: list[Any] = []
        self.mineral_field = [thing("MINERALFIELD", 20.0, 28.5, None, is_mineral_field=True)]
        self.vespene_geyser = [thing("VESPENEGEYSER", 27.5, 27.5, None, is_vespene_geyser=True)]
        self.destructables: list[Any] = []
        planned = Order(ability_id=881, target_world_space_pos=pt(40.0, 40.0))  # a pylon
        gateway = Order(ability_id=883, target_world_space_pos=pt(10.5, 40.5))
        self.workers = [SimpleNamespace(_proto=SimpleNamespace(orders=[planned, gateway]))]
        footprints = {881: 1.0, 883: 1.5}
        self.game_data = SimpleNamespace(
            units={
                60: SimpleNamespace(  # PYLON
                    creation_ability=SimpleNamespace(id=SimpleNamespace(value=881)),
                    footprint_radius=1.0,
                ),
                62: SimpleNamespace(footprint_radius=1.5),  # GATEWAY
            },
            abilities={
                a: SimpleNamespace(_proto=SimpleNamespace(footprint_radius=r))
                for a, r in footprints.items()
            },
        )
        self.state = SimpleNamespace(
            psionic_matrix=SimpleNamespace(sources=sources or []), game_loop=100
        )
        self.main_base_ramp = SimpleNamespace(top_center=pt(20.0, 10.0), bottom_center=pt(20, 5))
        self.refuse = refuse  # the first `refuse` spots of a query are refused,
        self.refuse_queries = refuse_queries  # in this many queries
        self.asked: list[list[Any]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.telemetry = SimpleNamespace(emit=lambda kind, **f: self.events.append((kind, f)))
        self.default_asked = 0

    async def can_place(self, building: Any, positions: list[Any]) -> list[bool]:
        self.asked.append(positions)
        refuse = self.refuse if len(self.asked) <= self.refuse_queries else 0
        return [i >= refuse for i in range(len(positions))]

    async def default_supply_spot(self, supply: Any, near: Point) -> Point | None:
        self.default_asked += 1
        return (11.0, 11.0)


# ---------------------------------------------------------------- creep for auto_creep
# (test_race_zerg_queens.py, test_race_zerg_team.py)


class FakeCreep:
    """Creep in disks (center, radius); placeable everywhere unless `blocked`."""

    def __init__(
        self, disks: list[tuple[Point, float]], blocked: Callable[[Point], bool] | None = None
    ) -> None:
        self.disks = disks
        self.blocked = blocked or (lambda p: False)

    def creep(self, p: Point) -> bool:
        return any(distance(p, c) <= r for c, r in self.disks)

    def placeable(self, p: Point) -> bool:
        return not self.blocked(p)


# ---------------------------------------------------------------- a BotAI for BurnySink
# (test_burny_sink.py, test_auto_group_buildings.py)

Results = tuple[error_pb2.ActionResult.ValueType, ...]


class SinkClient:
    """What the sink awaits: toggle_autocast and _execute (one RequestAction)."""

    def __init__(self, results: Results | None = None) -> None:
        self.results = results  # None: every action succeeds
        self.toggles: list[tuple[list[int], AbilityId]] = []
        self.requests: list[sc_pb.RequestAction] = []

    async def toggle_autocast(self, units: list[Unit], ability: AbilityId) -> None:
        self.toggles.append(([u.tag for u in units], ability))

    async def _execute(self, **request: Any) -> sc_pb.Response:
        action = request["action"]
        self.requests.append(action)
        results = self.results or (error_pb2.Success,) * len(action.actions)
        return sc_pb.Response(action=sc_pb.ResponseAction(result=results))


class SinkBot:
    """The part of BotAI the sink touches."""

    def __init__(self, accept: bool = True, results: Results | None = None) -> None:
        self.state = SimpleNamespace(game_loop=100)  # burnysc2's Unit reads it
        self.all_units: list[Unit] = []
        self.game_data = SimpleNamespace(abilities={})
        self.client = SinkClient(results)
        self.telemetry = MemoryTelemetry()
        self.accept = accept  # what BotAI.do answers
        self.done: list[UnitCommand] = []

    def do(self, action: UnitCommand) -> bool:
        self.done.append(action)
        return self.accept

    def add(
        self,
        tag: int,
        unit_type: int = UnitTypeId.MARINE.value,
        mine: bool = True,
        orders: tuple[Any, ...] = (),
    ) -> Unit:
        alliance = raw_pb2.Self if mine else raw_pb2.Enemy  # what burnysc2's is_mine reads
        proto = raw_pb2.Unit(tag=tag, unit_type=unit_type, alliance=alliance, orders=orders)
        unit = Unit(proto, self)  # type: ignore[arg-type]
        self.all_units.append(unit)
        return unit
