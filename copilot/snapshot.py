"""Read-only view of one observation (docs/design.md section 3, step 1).

Everything after this step reads a `Snapshot`, never the BotAI. The views are plain frozen
dataclasses rather than burnysc2 `Unit` objects, so the lease logic and behaviors run in unit
tests without SC2, and a behavior has no object it could issue a command through (rule 4).
`build_snapshot` is the only part that touches burnysc2.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.unit import Unit

Point = tuple[float, float]

# Own units that do not count as army for rule 5 (max_fraction). Names checked in tests.
NON_ARMY_TYPES = frozenset({"SCV", "PROBE", "DRONE", "MULE", "LARVA", "EGG"})


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


@dataclass(frozen=True, slots=True)
class OrderView:
    ability_id: int  # exact ability id (e.g. MOVE_MOVE, not the generic MOVE)
    target_tag: int | None = None
    target_point: Point | None = None


@dataclass(frozen=True, slots=True)
class UnitView:
    tag: int
    type_name: str  # UnitTypeId name, e.g. "MARINE"
    position: Point
    height: float = 0.0
    radius: float = 0.375
    health_percentage: float = 1.0
    is_structure: bool = False
    is_flying: bool = False
    is_burrowed: bool = False
    is_constructing: bool = False  # an SCV building something (S2: it ignored bot moves)
    facing: float = 0.0  # radians
    orders: tuple[OrderView, ...] = ()

    @property
    def is_idle(self) -> bool:
        return not self.orders

    @property
    def order(self) -> OrderView | None:
        return self.orders[0] if self.orders else None


@dataclass(frozen=True, slots=True)
class EffectView:
    effect_id: str  # EffectId name, or burnysc2's fake-effect string (e.g. "KD8CHARGE")
    positions: tuple[Point, ...]
    radius: float
    is_enemy: bool


@dataclass(frozen=True, slots=True)
class ObservedCommand:
    """One `action_raw.unit_command` from the observation (S3: human commands carry unit_tags)."""

    game_loop: int  # the loop the game executed it at
    ability_id: int
    unit_tags: tuple[int, ...]
    target_point: Point | None = None
    target_tag: int | None = None
    queue: bool = False


class Terrain(Protocol):
    def is_pathable(self, p: Point) -> bool: ...


class OpenTerrain:
    """Everything pathable (tests, and the fallback when no grid is available)."""

    def is_pathable(self, p: Point) -> bool:
        return True


@dataclass(frozen=True)
class Snapshot:
    loop: int
    step: int  # on_step iteration
    time: float  # game seconds
    own: Mapping[int, UnitView]  # own units and structures by tag
    enemies: tuple[UnitView, ...] = ()  # visible enemy units (not structures)
    enemy_prev: Mapping[int, Point] = field(default_factory=dict)  # positions one step ago
    positions: Mapping[int, Point] = field(default_factory=dict)  # every visible unit, any owner
    effects: tuple[EffectView, ...] = ()
    commands: tuple[ObservedCommand, ...] = ()
    dead: frozenset[int] = frozenset()
    minerals: int = 0
    vespene: int = 0
    supply_used: float = 0
    supply_cap: float = 0
    army_count: int = 0
    terrain: Terrain = field(default_factory=OpenTerrain)

    def alive(self, tag: int) -> bool:
        return tag in self.own and tag not in self.dead


# ---------------------------------------------------------------- burnysc2 adapter


class GridTerrain:
    """Pathability from the game's pathing grid (spec section 6: `in_pathing_grid`)."""

    def __init__(self, bot: BotAI) -> None:
        self._bot = bot

    def is_pathable(self, p: Point) -> bool:
        from sc2.position import Point2

        if not self._bot.in_map_bounds(p):
            return False
        return bool(self._bot.in_pathing_grid(Point2(p)))


def _order_views(unit: Unit) -> tuple[OrderView, ...]:
    from sc2.position import Point2

    views = []
    for order in unit.orders:
        target = order.target
        if isinstance(target, Point2):
            views.append(OrderView(order.ability.exact_id.value, None, (target.x, target.y)))
        elif isinstance(target, int) and target:
            views.append(OrderView(order.ability.exact_id.value, target, None))
        else:
            views.append(OrderView(order.ability.exact_id.value))
    return tuple(views)


def _unit_view(unit: Unit, own: bool) -> UnitView:
    p = unit.position3d
    return UnitView(
        tag=unit.tag,
        type_name=unit.type_id.name,
        position=(p.x, p.y),
        height=p.z,
        radius=unit.radius,
        health_percentage=unit.health_percentage,
        is_structure=unit.is_structure,
        is_flying=unit.is_flying,
        is_burrowed=unit.is_burrowed,
        is_constructing=own and unit.is_constructing_scv,
        facing=unit.facing,
        orders=_order_views(unit) if own else (),
    )


class SnapshotBuilder:
    """Builds one Snapshot per step and remembers enemy positions for the next one."""

    def __init__(self) -> None:
        self._enemy_last: dict[int, Point] = {}

    def take(self, bot: BotAI, step: int, terrain: Terrain | None = None) -> Snapshot:
        own = {u.tag: _unit_view(u, own=True) for u in bot.all_own_units}
        enemies = tuple(_unit_view(u, own=False) for u in bot.enemy_units)
        prev = self._enemy_last
        self._enemy_last = {e.tag: e.position for e in enemies}
        state = bot.state
        commands = tuple(
            ObservedCommand(
                game_loop=c.game_loop,
                ability_id=c.ability_id,
                unit_tags=tuple(c.unit_tags),
                target_point=(c.target_world_space_pos.x, c.target_world_space_pos.y)
                if c.target_world_space_pos is not None
                else None,
                # burnysc2 reads target_unit_tag even when unset, which gives 0
                target_tag=c.target_unit_tag or None,
                queue=c.queue_command,
            )
            for c in state.actions_unit_commands
        )
        effects = tuple(
            EffectView(
                effect_id=e.id if isinstance(e.id, str) else e.id.name,
                positions=tuple((p.x, p.y) for p in e.positions),
                radius=e.radius,
                is_enemy=e.is_enemy,
            )
            for e in state.effects
        )
        return Snapshot(
            loop=state.game_loop,
            step=step,
            time=bot.time,
            own=own,
            enemies=enemies,
            enemy_prev=prev,
            positions={u.tag: (u.position.x, u.position.y) for u in bot.all_units},
            effects=effects,
            commands=commands,
            dead=frozenset(state.dead_units),
            minerals=bot.minerals,
            vespene=bot.vespene,
            supply_used=bot.supply_used,
            supply_cap=bot.supply_cap,
            army_count=sum(
                1 for u in own.values() if not u.is_structure and u.type_name not in NON_ARMY_TYPES
            ),
            terrain=terrain if terrain is not None else GridTerrain(bot),
        )
