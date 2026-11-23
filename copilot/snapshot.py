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
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.unit import Unit

Point = tuple[float, float]

# Units that are never army, for every race (the workers, larva, eggs). Each race adds its own
# (RaceProfile.non_army, copilot/races/): the snapshot carries the set of the race played
# (`non_army`: army_count for rule 5, auto_group, auto_join, low_hp_retreat) and of the
# opponent's (`enemy_non_army`). Names checked in tests.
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
    ground_range: float = 0.0  # weapon range against ground (game data), 0 = cannot attack
    shield: float = 0.0
    build_progress: float = 1.0  # structures: 1.0 when finished
    assigned_harvesters: int = 0  # townhalls and gas buildings
    ideal_harvesters: int = 0
    is_carrying: bool = False  # a worker carrying minerals or gas
    is_mechanical: bool = False
    health_max: float = 0.0
    energy: float = 0.0  # casters (orbital command): the coach's energy_ready
    addon: str | None = None  # own barracks/factory/starport: "TECHLAB", "REACTOR" or None
    # own units: BuffId names (per race: a chrono-boosted nexus has CHRONOBOOSTENERGYCOST, an
    # injected hatchery QUEENSPAWNLARVATIMER); added with the per-race files (deviation 71)
    buffs: frozenset[str] = frozenset()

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


@dataclass(frozen=True, slots=True)
class ObservedToggle:
    """One `action_raw.toggle_autocast` from the observation (ours echo back, like commands)."""

    game_loop: int
    ability_id: int
    unit_tags: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class BaseInfo:
    """The main base, fixed for the game (auto_supply places depots from it)."""

    start: Point
    ramp: Point | None  # top of the main ramp
    minerals: Point | None  # center of the main base's mineral fields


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
    upgrades: frozenset[str] = frozenset()  # UpgradeId names researched by us
    chat: tuple[str, ...] = ()  # our own player's chat messages since the last step (S5)
    toggles: tuple[ObservedToggle, ...] = ()  # autocast toggles since the last step
    mineral_fields: Mapping[int, Point] = field(default_factory=dict)  # tag -> position
    # mineral fields only known as snapshots (out of vision): SC2 gives one a new tag when it
    # is seen, so a gather order should target a visible field when there is one
    snapshot_minerals: frozenset[int] = frozenset()
    base: BaseInfo | None = None
    # The human's UI (only with the feature-layer interface, see auto_group): control group
    # index -> unit count, and the owner (player_relative, 1 = us) of each selected unit.
    ui_groups: Mapping[int, int] = field(default_factory=dict)
    selection: tuple[int, ...] = ()
    # Never army: own (the race played) and the opponent's; see NON_ARMY_TYPES
    non_army: frozenset[str] = NON_ARMY_TYPES
    enemy_non_army: frozenset[str] = NON_ARMY_TYPES

    @property
    def supply_left(self) -> float:
        return self.supply_cap - self.supply_used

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
    """From the raw protos, not burnysc2's `Unit.orders`: that looks each ability up in
    game_data and raises KeyError for one newer than burnysc2 (a gateway morphing into a
    warpgate: 4115; deviation 77). The proto's ability_id is already the exact id."""
    from sc2.ids.ability_id import AbilityId

    from copilot import compat

    known = AbilityId._value2member_map_
    views = []
    for order in unit._proto.orders:
        ability = order.ability_id
        if ability not in known:
            compat.note("ability", ability)
        point = (
            (order.target_world_space_pos.x, order.target_world_space_pos.y)
            if order.HasField("target_world_space_pos")
            else None
        )
        views.append(OrderView(ability, order.target_unit_tag or None, point))
    return tuple(views)


def _effect_view(e: Any) -> EffectView | None:
    """None for an effect burnysc2 does not know (EffectId NULL with copilot.compat, or the
    ValueError without it): no behavior reacts to it anyway; its id is noted."""
    from copilot import compat

    try:
        effect = e.id
    except ValueError:
        effect = None
    name = effect if isinstance(effect, str) else effect.name if effect is not None else "NULL"
    if name == "NULL":
        compat.note("effect", int(e._proto.effect_id))
        return None
    return EffectView(
        effect_id=name,
        positions=tuple((p.x, p.y) for p in e.positions),
        radius=e.radius,
        is_enemy=e.is_enemy,
    )


def _scv_building(orders: tuple[OrderView, ...]) -> bool:
    """burnysc2's is_constructing_scv (first order a TERRANBUILD_*), from the raw ids."""
    from sc2.constants import IS_CONSTRUCTING_SCV

    builds = {a.value for a in IS_CONSTRUCTING_SCV}
    return bool(orders) and orders[0].ability_id in builds


def _buff_names(unit: Unit) -> frozenset[str]:
    """Known BuffId names from the raw ids (burnysc2 turns unknown ones into NULL)."""
    from sc2.ids.buff_id import BuffId

    from copilot import compat

    known = BuffId._value2member_map_
    names = set()
    for buff in unit._proto.buff_ids:
        member = known.get(buff)
        if member is None:
            compat.note("buff", buff)
        else:
            names.add(member.name)
    return frozenset(names)


def _selection(ui: object) -> tuple[int, ...]:
    """player_relative of each selected unit, from ObservationUI's panel (empty: none)."""
    panel = ui.WhichOneof("panel")  # type: ignore[attr-defined]
    if panel is None:
        return ()
    if panel == "multi":
        return tuple(u.player_relative for u in ui.multi.units)  # type: ignore[attr-defined]
    return (getattr(ui, panel).unit.player_relative,)


def _addon(unit: Unit) -> str | None:
    if not unit.is_structure or not unit.has_add_on:
        return None
    return "TECHLAB" if unit.has_techlab else "REACTOR" if unit.has_reactor else None


def _unit_view(unit: Unit, own: bool) -> UnitView:
    p = unit.position3d
    orders = _order_views(unit) if own else ()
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
        is_constructing=own and _scv_building(orders),
        facing=unit.facing,
        orders=orders,
        ground_range=unit.ground_range if unit.can_attack_ground else 0.0,
        shield=unit.shield,
        build_progress=unit.build_progress if unit.is_structure else 1.0,
        assigned_harvesters=unit.assigned_harvesters if own and unit.is_structure else 0,
        ideal_harvesters=unit.ideal_harvesters if own and unit.is_structure else 0,
        is_carrying=own and unit.is_carrying_resource,
        is_mechanical=unit.is_mechanical,
        health_max=unit.health_max,
        energy=unit.energy if own else 0.0,
        addon=_addon(unit) if own else None,
        buffs=_buff_names(unit) if own else frozenset(),
    )


class SnapshotBuilder:
    """Builds one Snapshot per step and remembers enemy positions for the next one."""

    def __init__(self, base: BaseInfo | None = None) -> None:
        self._enemy_last: dict[int, Point] = {}
        self.base = base
        # the race's non-army types (the bot sets them from the Copilot's race)
        self.non_army = NON_ARMY_TYPES
        self.enemy_non_army = NON_ARMY_TYPES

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
        effects = tuple(view for e in state.effects if (view := _effect_view(e)) is not None)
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
                1 for u in own.values() if not u.is_structure and u.type_name not in self.non_army
            ),
            terrain=terrain if terrain is not None else GridTerrain(bot),
            upgrades=frozenset(u.name for u in state.upgrades),
            chat=tuple(m.message for m in state.chat if m.player_id == bot.player_id),
            toggles=tuple(
                ObservedToggle(a.game_loop, a.ability_id, tuple(a.unit_tags))
                for a in state.actions_toggle_autocast
            ),
            mineral_fields={m.tag: (m.position.x, m.position.y) for m in bot.mineral_field},
            snapshot_minerals=frozenset(m.tag for m in bot.mineral_field if m.is_snapshot),
            base=self.base,
            ui_groups={g.control_group_index: g.count for g in state.observation.ui_data.groups},
            selection=_selection(state.observation.ui_data),
            non_army=self.non_army,
            enemy_non_army=self.enemy_non_army,
        )
