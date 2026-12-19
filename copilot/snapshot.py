"""Read-only view of one observation (docs/design.md section 3, step 1).

Everything after this step reads a `Snapshot`, never the BotAI. The views are plain frozen
dataclasses rather than burnysc2 `Unit` objects, so the lease logic and behaviors run in unit
tests without SC2, and a behavior has no object it could issue a command through (rule 4).
`SnapshotBuilder` (and the view helpers it uses) is the only part that touches burnysc2.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from dataclasses import fields as dataclass_fields
from typing import TYPE_CHECKING, Any, Protocol

from copilot.compat import unknown_unit
from copilot.team_maps import bank_marker
from copilot.teams import TOWNHALLS, enemy_start_points

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.unit import Unit

Point = tuple[float, float]

# Units that are never army, for every race (the workers, larva, eggs). Each race adds its own
# (RaceProfile.non_army, copilot/races/): the snapshot carries the set of the race played
# (`non_army`: army_count for rule 5, auto_group, auto_join, low_hp_retreat) and of the
# opponent's (`enemy_non_army`). Names checked in tests.
NON_ARMY_TYPES = frozenset({"SCV", "PROBE", "DRONE", "MULE", "LARVA", "EGG"})
# Every race's workers, the MULE too (code audit 2026-11-26: defined once)
WORKERS = frozenset({"SCV", "MULE", "PROBE", "DRONE"})
# Enemy structures that defend but have no weapon of their own in the game data: a bunker
# shoots with the marines inside (kite keeps out of its range, `behaviors.kite.bunker_range`)
DEFENSE_WITHOUT_WEAPON = frozenset({"BUNKER"})
# s2clientprotocol raw CloakState: Cloaked (1) is cloaked and not detected by the observer
CLOAKED_HIDDEN = 1
# Buffs whose start costs the unit its own life (a stim: 10 for a marine, 20 for a marauder).
# The life lost in the step one appears is not a hit: unseen_fire pulled freshly stimmed
# marines out of the fight as unseen fire (scenario terran_stim, 2026-11-26; deviation 184)
SELF_DAMAGE_BUFFS = frozenset({"STIMPACK", "STIMPACKMARAUDER"})


def hidden(u: UnitView) -> bool:
    """An enemy we cannot attack without detection: cloaked, or burrowed (a burrowed widow
    mine reads CloakState NotCloaked, 3, not Cloaked: scenario terran_scan, 2026-11-26)."""
    return u.cloaked or u.is_burrowed


def self_inflicted(before: frozenset[str] | None, now: frozenset[str]) -> bool:
    """A self-damage buff started since the last step (`before`: its buffs then)."""
    return bool((now & SELF_DAMAGE_BUFFS) - (before or frozenset()))


# Buffs that make a unit invulnerable: an attack ordered on it is refused
# (CantTargetInvulnerableUnits; kite, Zerg 2v2 value run 2026-11-25). BuffId names checked in
# burnysc2 7.3.0 and data/stableid-98745.json (rule 3); which a melee game uses is 待核实:
# the stasis ward's for sure, NexusPhaseShift / NexusInvulnerability (the Nexus's recall)
# likely, the rest are kept from the data (campaign and old ones).
INVULNERABLE_BUFFS = (
    "ORACLESTASISTRAPTARGET",
    "STASIS",
    "MOTHERSHIPSTASIS",
    "BUILDINGSTASIS",
    "ARBITERMPSTASISFIELD",
    "BIOSTASIS",
    "NEXUSPHASESHIFT",
    "NEXUSINVULNERABILITY",
    "SS_INVULNERABLE",
    "INVULNERABILITYSHIELD",
)
ALLIANCE_ALLY = 2  # Unit.alliance: s2clientprotocol raw Alliance.Ally (1 Self, 3 Neutral, 4 Enemy)


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


# A battlecruiser has its own move, attack, patrol, hold and stop (it fires on the move): a MOVE
# sent as MOVE_MOVE reads MOVE_BATTLECRUISER in its orders, and signal B took that for the
# human's (scenario air_micro, 2026-12-10: its low_hp_retreat leases ended after 6 loops, "ability
# 3776 target point (sent 16)"; deviation 243). The same generic ability in the game data
# (burnysc2's GENERIC_REDIRECT_ABILITIES): its orders read as the usual ids (tests/test_air_micro.py
# checks them against burnysc2, rule 3).
ORDER_ALIASES: dict[int, int] = {
    3771: 23,  # ATTACK_BATTLECRUISER: ATTACK_ATTACK
    3776: 16,  # MOVE_BATTLECRUISER: MOVE_MOVE
    3777: 17,  # PATROL_BATTLECRUISER: PATROL_PATROL
    3778: 18,  # HOLDPOSITION_BATTLECRUISER: HOLDPOSITION_HOLD
    3783: 4,  # STOP_BATTLECRUISER: STOP_STOP
}
# Orders a unit carries for itself, alongside the one it was given: production on a unit that
# moves and fights meanwhile. One in the game: a carrier's interceptors (BUILD_INTERCEPTORS 1042,
# on autocast; burnysc2's TRAIN_INFO has no other train or build on a unit that runs beside its
# orders). It stands first in the carrier's orders, the order it was given (your a-move, the
# copilot's attack) after it, and a command does not replace it. Read as the carrier's order, it
# was the lease's prior, given back at the end: the game refused it (NotSupported, a full
# hangar) or it was not sent (still building), and your a-move was lost either way; and signal B
# took it for your take-back while the copilot's attack or move ran under it (214 times in 30
# kept runs, 90 in four of Steven's games: air_focus, kite, armed_first, low_hp_retreat;
# deviation 362). An autocast heal or repair is not one: it is done instead of the order.
SELF_ORDERS = frozenset({1042})


@dataclass(frozen=True, slots=True)
class OrderView:
    ability_id: int  # exact ability id (e.g. MOVE_MOVE, not the generic MOVE; ORDER_ALIASES)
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
    # a unit still warping in (Protoss) or being made: it takes no orders (the game answers
    # NotSupported: auto_join's attack, low_hp_retreat's move on warping zealots and stalkers;
    # test audit, 2026-11-25)
    warping: bool = False
    assigned_harvesters: int = 0  # townhalls and gas buildings
    ideal_harvesters: int = 0
    is_carrying: bool = False  # a worker carrying minerals or gas
    is_mechanical: bool = False
    # own units: game loops until the weapon can fire again (0: ready; -1: it has no weapon);
    # 0 for enemies (the observation gives it for own units). kite (deviation 93).
    weapon_cooldown: float = 0.0
    # movement speed from the game data, in map units per game second at "faster" (the data's
    # "normal" speed x 1.4); no upgrades, buffs or creep (kite measures the enemy's as it moves)
    speed: float = 0.0
    health_max: float = 0.0
    # Protoss: the full shield (with `shield`, auto_join weighs a fight by health and shields)
    shield_max: float = 0.0
    energy: float = 0.0  # casters (orbital command): the coach's energy_ready
    # weapon range against air (game data), 0 = cannot shoot air: support_safety (2026-11-26)
    air_range: float = 0.0
    cargo: int = 0  # own transports: cargo space taken (support_safety leaves a drop alone)
    addon: str | None = None  # own barracks/factory/starport: "TECHLAB", "REACTOR" or None
    # own units: BuffId names (per race: a chrono-boosted nexus has CHRONOBOOSTENERGYCOST, an
    # injected hatchery QUEENSPAWNLARVATIMER); added with the per-race files (deviation 71)
    buffs: frozenset[str] = frozenset()
    # Any owner's unit with a buff in INVULNERABLE_BUFFS (stasis, the Nexus's): an attack
    # ordered on it is refused (CantTargetInvulnerableUnits: kite, value run 2026-11-25)
    invulnerable: bool = False
    # An enemy cloaked or burrowed that we do not detect (the proto's CloakState Cloaked): only
    # a scan or a detector shows it (Terran's auto_scan, 2026-11-26)
    cloaked: bool = False
    # the player who owns it (the raw `owner`; 0: not known, a test's stand-in): which enemy of a
    # team game a unit or building is (reinforce's split, deviation 368)
    owner: int = 0

    @property
    def life(self) -> float:
        """Its life now (no shields)."""
        return self.health_percentage * self.health_max

    @property
    def hit_points(self) -> float:
        """Life plus shields now: what a hit takes from."""
        return self.health_percentage * self.health_max + self.shield

    @property
    def is_idle(self) -> bool:
        """No order at all (a carrier only building interceptors is not idle)."""
        return not self.orders

    @property
    def order(self) -> OrderView | None:
        """The order it was given: its first, past those it carries for itself (SELF_ORDERS, a
        carrier's interceptors being built). `orders` has them all."""
        for o in self.orders:
            if o.ability_id not in SELF_ORDERS:
                return o
        return None


def _view_maker() -> Callable[..., UnitView]:
    """UnitView(...) with every field given by keyword, in half the time (deviation 282): the
    frozen dataclass's __init__ sets each of its 31 fields with object.__setattr__ by name, 8 us
    a view, 1.5 ms a step for the 180 views of a late game; this one sets them through the
    slots' own descriptors. The same object either way (tests/test_snapshot.py)."""
    names = [f.name for f in dataclass_fields(UnitView)]
    scope: dict[str, Any] = {"_new": object.__new__, "_cls": UnitView}
    lines = [f"def make_view(*, {', '.join(names)}):", "    view = _new(_cls)"]
    for i, name in enumerate(names):
        scope[f"_set{i}"] = getattr(UnitView, name).__set__
        lines.append(f"    _set{i}(view, {name})")
    lines.append("    return view")
    exec("\n".join(lines), scope)  # as dataclasses makes __init__
    maker: Callable[..., UnitView] = scope["make_view"]
    return maker


make_view = _view_maker()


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

    @property
    def target_kind(self) -> str:
        """Where it was given: "unit", "point" or "none" (stop, hold)."""
        if self.target_tag is not None:
            return "unit"
        return "point" if self.target_point is not None else "none"


@dataclass(frozen=True, slots=True)
class ObservedToggle:
    """One `action_raw.toggle_autocast` from the observation (ours echo back, like commands)."""

    game_loop: int
    ability_id: int
    unit_tags: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ObservedError:
    """One `action_errors` entry: a command the game refused (no echo comes for it)."""

    unit_tag: int
    ability_id: int
    result: str  # ActionResult name, e.g. "NotEnoughEnergy"


@dataclass(frozen=True, slots=True)
class BaseInfo:
    """The main base, fixed for the game (auto_supply places depots from it)."""

    start: Point
    ramp: Point | None  # top of the main ramp
    minerals: Point | None  # center of the main base's mineral fields


class Terrain(Protocol):
    def is_pathable(self, p: Point) -> bool: ...


class Sight(Protocol):
    def visible(self, p: Point) -> bool: ...


class NoSight:
    """Nothing in sight (tests, and when no grid is available)."""

    def visible(self, p: Point) -> bool:
        return False


class GridSight:
    """Our vision this step: SC2's visibility grid (2 = visible), read per point as
    burnysc2's is_visible reads it (the coach's scout: was their natural in sight?)."""

    def __init__(self, grid: Any) -> None:
        self.grid = grid

    def visible(self, p: Point) -> bool:
        h, w = self.grid.shape
        x, y = math.floor(p[0]), math.floor(p[1])
        return bool(0 <= x < w and 0 <= y < h and self.grid[y, x] == VISIBLE)


class OpenTerrain:
    """Everything pathable (tests, and the fallback when no grid is available)."""

    def is_pathable(self, p: Point) -> bool:
        return True

    def height(self, p: Point) -> float:
        """Terrain height (all flat). Not in the Terrain protocol: callers use getattr."""
        return 0.0

    def in_playable(self, p: Point, margin: float = 0.0) -> bool:
        """No border (tests). Not in the Terrain protocol: callers use getattr."""
        return True


class Ground(Protocol):
    """Creep on the ground (Snapshot.ground)."""

    def creep(self, p: Point) -> bool: ...


class NoGround:
    """No creep grid (tests, and a bot without one): no creep anywhere."""

    def creep(self, p: Point) -> bool:
        return False


class GridCreep:
    """The game's creep and placement grids as the bot saw them at its last step (burnysc2's
    PixelMap `data_numpy`: arrays indexed [y, x], nonzero = set). Cell (x, y) is [x, x+1).
    `visibility`: the game's (2 = in vision now); None: everything counts as seen. Read by
    bot_query: Zerg's auto_creep, and auto_deploy for a crawler's root (every race); every
    Snapshot's `ground` is one with the creep only (no placement: nowhere placeable), the
    step's own (auto_join's queens, deviation 231)."""

    def __init__(self, creep: Any, placement: Any = None, visibility: Any = None) -> None:
        self._creep = creep
        self._placement = placement
        self._visibility = visibility

    @staticmethod
    def _at(grid: Any, p: Point) -> bool:
        x, y = math.floor(p[0]), math.floor(p[1])
        height, width = grid.shape
        return 0 <= x < width and 0 <= y < height and bool(grid[y, x])

    def creep(self, p: Point) -> bool:
        return self._at(self._creep, p)

    def placeable(self, p: Point) -> bool:
        return self._placement is not None and self._at(self._placement, p)

    def visible(self, p: Point) -> bool:
        """In vision now (a tumor's spread must be: CantSeeBuildLocation otherwise, Z34)."""
        grid = self._visibility
        if grid is None:
            return True
        x, y = math.floor(p[0]), math.floor(p[1])
        height, width = grid.shape
        return 0 <= x < width and 0 <= y < height and int(grid[y, x]) == VISIBLE

    def creep_cells(self) -> int:
        return int(self._creep.sum())

    def placeable_cells(self) -> int:
        return int(self._placement.sum()) if self._placement is not None else 0


@dataclass(frozen=True)
class Snapshot:
    loop: int
    step: int  # on_step iteration
    time: float  # game seconds
    own: Mapping[int, UnitView]  # own units and structures by tag
    enemies: tuple[UnitView, ...] = ()  # visible enemy units (not structures)
    # visible enemy structures that shoot ground (a cannon, a spine, a planetary) and bunkers
    enemy_defense: tuple[UnitView, ...] = ()
    # every enemy structure in sight (no snapshots: those are memories) and our vision, for
    # the coach's scout (copilot/coach/scout.py; deviation 186)
    enemy_structures: tuple[UnitView, ...] = ()
    sight: Sight = field(default_factory=NoSight)
    # the creep this step (SC2's creep grid; anyone's creep: ours and the enemy's): auto_join's
    # queens join a fight at home only on creep (deviation 231). A lookup per point
    ground: Ground = field(default_factory=NoGround)
    # every vespene geyser known (tag -> position; snapshots too): the coach's gas_more looks
    # for a free one at a base of ours (deviation 187)
    geysers: Mapping[int, Point] = field(default_factory=dict)
    # Enemy units in `enemies` whose spot we have no vision of (the visibility grid, as
    # burnysc2's is_visible reads it): a roach shooting down from high ground is in the
    # observation (display Visible) but SC2 does not carry out an attack ordered on it; it
    # turns it into an attack on a point, with no echo (simtest 2026-11-24: all of kite's
    # missing attacks; deviation 104). Behaviors must not target these by tag.
    enemy_unseen: frozenset[int] = frozenset()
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
    errors: tuple[ObservedError, ...] = ()  # our commands the game refused since the last step
    mineral_fields: Mapping[int, Point] = field(default_factory=dict)  # tag -> position
    # mineral fields only known as snapshots (out of vision): SC2 gives one a new tag when it
    # is seen, so a gather order should target a visible field when there is one
    snapshot_minerals: frozenset[int] = frozenset()
    # minerals left in each mineral field in sight (tag -> contents; SC2 gives no contents for
    # a snapshot): what each base has left (copilot/macro/bases.py, Steven 2026-11-24)
    mineral_left: Mapping[int, int] = field(default_factory=dict)
    base: BaseInfo | None = None
    # The human's UI (only with the feature-layer interface, see auto_group): control group
    # index -> unit count, and the owner (player_relative, 1 = us) of each selected unit.
    ui_groups: Mapping[int, int] = field(default_factory=dict)
    selection: tuple[int, ...] = ()
    # 2v2: the allies' units (copilot/teams.py; shared vision shows them all). Never own,
    # never enemies: nothing leases them, no behavior targets or flees them.
    allies: tuple[UnitView, ...] = ()
    # control group index -> its leader's UnitTypeId name (the UI shows no tags of a group)
    ui_group_leaders: Mapping[int, str] = field(default_factory=dict)
    # own units the human has selected (raw `is_selected`; S3: the observation shows no
    # selection actions, only this)
    selected: frozenset[int] = frozenset()
    # the selected units that are not ours (an enemy's, an ally's, a mineral): their tags
    selected_other: tuple[int, ...] = ()
    # Never army: own (the race played) and the opponent's; see NON_ARMY_TYPES
    non_army: frozenset[str] = NON_ARMY_TYPES
    enemy_non_army: frozenset[str] = NON_ARMY_TYPES
    # for the log (telemetry `state`, a `!bug` mark): SC2's supply split and its income per
    # minute (the score's collection rate, as the game's income tab shows it)
    supply_army: float = 0
    supply_workers: float = 0
    income_minerals: float = 0
    income_vespene: float = 0
    # the score's army value (minerals + gas) we have killed of theirs and lost of ours, this
    # game: reinforce's won fight (copilot/reinforce.py, deviation 264)
    killed_army: float = 0
    lost_army: float = 0
    # The bases, for every race (2026-11-26; Zerg's coach read them itself first, Z33): the
    # map's bases (burnysc2's expansion_locations_list, read once), the enemy townhalls in the
    # observation (seen ones stay as snapshots), and the start locations an enemy may hold (not
    # ours, not an ally's: copilot/teams.py). copilot.teams.free_bases_in reads them
    expansions: tuple[Point, ...] = ()
    enemy_halls: tuple[Point, ...] = ()
    enemy_starts: tuple[Point, ...] = ()
    # every enemy building known: in sight and remembered (SC2's snapshots), each with its owner:
    # which enemy of a team game still has something (reinforce, deviation 368)
    enemy_buildings: tuple[UnitView, ...] = ()

    @property
    def supply_left(self) -> float:
        return self.supply_cap - self.supply_used

    def alive(self, tag: int) -> bool:
        return tag in self.own and tag not in self.dead


# ---------------------------------------------------------------- burnysc2 adapter


def _army_value(score: Any, which: str) -> float:
    """The score's killed_ or lost_ minerals + vespene of army units (0 without a score)."""
    if score is None:
        return 0.0
    return float(
        getattr(score, f"{which}_minerals_army", 0) + getattr(score, f"{which}_vespene_army", 0)
    )


class GridTerrain:
    """Pathability from the game's pathing grid (spec section 6: `in_pathing_grid`)."""

    def __init__(self, bot: BotAI) -> None:
        self._bot = bot

    def is_pathable(self, p: Point) -> bool:
        from sc2.position import Point2

        if not self._bot.in_map_bounds(p):
            return False
        return bool(self._bot.in_pathing_grid(Point2(p)))

    def height(self, p: Point) -> float:
        """Terrain height (z) at p, -inf off the map (unseen_fire's high ground; deviation 106)."""
        from sc2.position import Point2

        if not self._bot.in_map_bounds(p):
            return float("-inf")
        return float(self._bot.get_terrain_z_height(Point2(p)))

    def in_playable(self, p: Point, margin: float = 0.0) -> bool:
        """Inside the game's playable area, `margin` from its border: where a flyer can go
        (copilot/micro/air.py; deviation 240). Not in the Terrain protocol: callers use
        getattr, as height."""
        area = self._bot.game_info.playable_area
        return (
            area.x + margin <= p[0] <= area.x + area.width - margin
            and area.y + margin <= p[1] <= area.y + area.height - margin
        )


class _Ids:
    """burnysc2's enum sets as raw ints, looked up once (not per unit and step: rebuilding one
    in `_scv_building` was 12% of the snapshot in Steven's 17-minute game, 2026-11-23)."""

    def __init__(self) -> None:
        from sc2.constants import IS_CARRYING_RESOURCES, IS_CONSTRUCTING_SCV
        from sc2.ids.ability_id import AbilityId
        from sc2.ids.buff_id import BuffId

        from copilot import compat

        self.note = compat.note
        self.abilities = AbilityId._value2member_map_
        self.buffs = BuffId._value2member_map_
        self.constructing = frozenset(a.value for a in IS_CONSTRUCTING_SCV)
        self.carrying = frozenset(b.value for b in IS_CARRYING_RESOURCES)
        self.graviton = BuffId.GRAVITONBEAM.value
        self.invulnerable = frozenset(BuffId[name].value for name in INVULNERABLE_BUFFS)


_IDS: _Ids | None = None


def _ids() -> _Ids:
    global _IDS
    if _IDS is None:
        _IDS = _Ids()
    return _IDS


def _order_views(unit: Unit) -> tuple[OrderView, ...]:
    """From the raw protos, not burnysc2's `Unit.orders`: that looks each ability up in
    game_data and raises KeyError for one newer than burnysc2 (a gateway morphing into a
    warpgate: 4115; deviation 77). The proto's ability_id is already the exact id."""
    return _raw_orders(unit._proto.orders)


def _raw_orders(orders: Any) -> tuple[OrderView, ...]:
    if not orders:
        return ()
    ids = _ids()
    views = []
    for order in orders:
        ability = order.ability_id
        if ability not in ids.abilities:
            ids.note("ability", ability)
        ability = ORDER_ALIASES.get(ability, ability)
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


def _error_view(e: Any) -> ObservedError:
    """An action error with its ActionResult name (the number when burnysc2 has no name)."""
    from sc2.data import ActionResult

    try:
        result = ActionResult(e.result).name
    except ValueError:
        result = str(e.result)
    return ObservedError(int(e.unit_tag), int(e.ability_id), result)


VISIBLE = 2  # the visibility grid's value for "in vision" (0 hidden, 1 fogged)


def _unseen(state: Any, enemies: Sequence[UnitView]) -> frozenset[int]:
    """Enemy units whose spot (floored to the grid cell, as burnysc2's is_visible) is not in
    our vision. (getattr: the tests' stand-in bots have no visibility grid.)"""
    grid = getattr(getattr(state, "visibility", None), "data_numpy", None)
    if grid is None or not enemies:
        return frozenset()
    h, w = grid.shape
    out = set()
    for e in enemies:
        x, y = math.floor(e.position[0]), math.floor(e.position[1])
        if not (0 <= x < w and 0 <= y < h) or grid[y, x] != VISIBLE:
            out.add(e.tag)
    return frozenset(out)


def _scv_building(orders: tuple[OrderView, ...]) -> bool:
    """burnysc2's is_constructing_scv (first order a TERRANBUILD_*), from the raw ids."""
    return bool(orders) and orders[0].ability_id in _ids().constructing


def _invulnerable(buff_ids: Any) -> bool:
    """A buff in INVULNERABLE_BUFFS (any owner's unit)."""
    return bool(buff_ids) and not _ids().invulnerable.isdisjoint(buff_ids)


def _buff_names(unit: Unit) -> frozenset[str]:
    """Known BuffId names from the raw ids (burnysc2 turns unknown ones into NULL)."""
    return _raw_buffs(unit._proto.buff_ids)


def _raw_buffs(buff_ids: Any) -> frozenset[str]:
    if not buff_ids:
        return frozenset()
    ids = _ids()
    names = set()
    for buff in buff_ids:
        member = ids.buffs.get(buff)
        if member is None:
            ids.note("buff", buff)
        else:
            names.add(member.name)
    return frozenset(names)


def _type_name(type_id: int) -> str:
    from sc2.ids.unit_typeid import UnitTypeId

    try:
        return UnitTypeId(type_id).name
    except ValueError:
        return str(type_id)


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


# unit type id -> (type name, is_structure, is_mechanical, ground range or 0): game data, the
# same for every unit of the type (burnysc2 works them out again for each Unit object)
TypeFacts = dict[int, tuple[str, bool, bool, float, bool, float, float]]  # + air range
FASTER = 1.4  # burnysc2 Unit.movement_speed is at game speed "normal": x 1.4 for "faster"


def _fast_view(unit: Unit, own: bool, facts: TypeFacts) -> UnitView:
    """`_unit_view` for a burnysc2 Unit, the same values read from its raw proto, with the
    type's facts from `facts` (filled from burnysc2's properties the first time a type is
    seen). About 10 times faster: Steven's 17-minute game spent 12 ms of each step in
    `_unit_view` for 140 units (deviation 85)."""
    p = unit._proto
    fact = facts.get(p.unit_type)
    if fact is None:
        ground = float(unit.ground_range) if unit.can_attack_ground else 0.0
        speed = float(unit.movement_speed) * FASTER
        fact = (
            unit.type_id.name,
            unit.is_structure,
            unit.is_mechanical,
            ground,
            bool(unit.can_attack),
            speed,
            float(unit.air_range) if unit.can_attack_air else 0.0,
        )
        facts[p.unit_type] = fact
    name, structure, mechanical, ground_range, can_attack, speed, air_range = fact
    ids = _ids()
    buff_ids = p.buff_ids
    buffed = len(buff_ids) > 0  # most units have none: membership in a proto list is slow
    orders = _raw_orders(p.orders) if own else ()
    pos = p.pos
    health_max = p.health_max
    return make_view(
        tag=p.tag,
        type_name=name,
        position=(pos.x, pos.y),
        height=pos.z,
        radius=p.radius,
        health_percentage=p.health / health_max if health_max else 0,
        is_structure=structure,
        is_flying=p.is_flying or (buffed and ids.graviton in buff_ids),
        is_burrowed=p.is_burrowed,
        is_constructing=own and bool(orders) and orders[0].ability_id in ids.constructing,
        facing=p.facing,
        orders=orders,
        ground_range=ground_range,
        air_range=air_range,
        cargo=p.cargo_space_taken if own else 0,
        shield=p.shield,
        build_progress=p.build_progress if structure else 1.0,
        warping=not structure and p.build_progress < 1.0,
        assigned_harvesters=p.assigned_harvesters if own and structure else 0,
        ideal_harvesters=p.ideal_harvesters if own and structure else 0,
        is_carrying=own and buffed and not ids.carrying.isdisjoint(buff_ids),
        is_mechanical=mechanical,
        weapon_cooldown=(p.weapon_cooldown if can_attack else -1.0) if own else 0.0,
        speed=speed,
        health_max=health_max,
        shield_max=p.shield_max,
        energy=p.energy,  # enemy casters' too: auto_feedback (2026-11-26)
        addon=_addon(unit) if own and structure and p.add_on_tag else None,
        buffs=_raw_buffs(buff_ids) if own and buffed else frozenset(),
        invulnerable=buffed and _invulnerable(buff_ids),
        cloaked=not own and p.cloak == CLOAKED_HIDDEN,
        owner=p.owner,
    )


def _air_range(unit: Unit) -> float:
    """The game data's range against air, 0 when it cannot shoot air (tests' stand-in units
    may not say)."""
    can = getattr(unit, "can_attack_air", False)
    return float(getattr(unit, "air_range", 0.0)) if can else 0.0


def _unit_view(unit: Unit, own: bool) -> UnitView:
    """The reference: every value from burnysc2's properties (tests' stand-in units have no
    proto; `_fast_view` must give the same view, tests/test_snapshot.py)."""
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
        air_range=_air_range(unit),
        cargo=int(getattr(unit, "cargo_used", 0) or 0) if own else 0,
        shield=unit.shield,
        build_progress=unit.build_progress if unit.is_structure else 1.0,
        warping=not unit.is_structure and unit.build_progress < 1.0,
        assigned_harvesters=unit.assigned_harvesters if own and unit.is_structure else 0,
        ideal_harvesters=unit.ideal_harvesters if own and unit.is_structure else 0,
        is_carrying=own and unit.is_carrying_resource,
        is_mechanical=unit.is_mechanical,
        weapon_cooldown=float(unit.weapon_cooldown) if own else 0.0,
        speed=float(unit.movement_speed) * FASTER,
        health_max=unit.health_max,
        shield_max=getattr(unit, "shield_max", 0.0),  # tests' stand-ins may have none
        energy=unit.energy if own else float(getattr(unit, "energy", 0.0)),
        addon=_addon(unit) if own else None,
        buffs=_buff_names(unit) if own else frozenset(),
        # tests' stand-ins may have no proto
        invulnerable=_invulnerable(getattr(getattr(unit, "_proto", None), "buff_ids", ())),
        cloaked=not own and getattr(getattr(unit, "_proto", None), "cloak", 0) == CLOAKED_HIDDEN,
        owner=_owner(unit),
    )


def _owner(unit: Unit) -> int:
    """Its player (the raw `owner`); 0 for a test's stand-in that has none."""
    owner = getattr(getattr(unit, "_proto", None), "owner", None)
    if owner is None:
        owner = getattr(unit, "owner_id", 0)
    return owner if isinstance(owner, int) else 0


class SnapshotBuilder:
    """Builds one Snapshot per step and remembers enemy positions for the next one."""

    def __init__(self, base: BaseInfo | None = None) -> None:
        self._enemy_last: dict[int, Point] = {}
        self.base = base
        # the race's non-army types (the bot sets them from the Copilot's race)
        self.non_army = NON_ARMY_TYPES
        self.enemy_non_army = NON_ARMY_TYPES
        self.facts: TypeFacts = {}  # per game: the game data's facts by unit type
        self._expansions: tuple[Point, ...] | None = None  # the map's bases, read once
        # ms per section of take() this game (the summary's step_parts_ms, "snapshot:own"...)
        self.laps: dict[str, float] = {}
        # the 2v2 teammate's units (player 2, commanded by the copilot: copilot/teammate/):
        # commands and refusals naming them are the teammate's own, never the human's, so the
        # copilot's intent detection and ledger do not see them (the bot sets it each step)
        self.foreign_tags: frozenset[int] = frozenset()
        from sc2.unit import Unit

        self._unit_class = Unit

    def view(self, unit: Unit, own: bool) -> UnitView:
        if isinstance(unit, self._unit_class):
            return _fast_view(unit, own, self.facts)
        return _unit_view(unit, own)  # a test's stand-in

    def take(
        self,
        bot: BotAI,
        step: int,
        terrain: Terrain | None = None,
        refused: Sequence[ObservedError] = (),
    ) -> Snapshot:
        """`refused`: what SC2 refused of the last step's actions when they arrived (the bot
        keeps them, CopilotBot._do_actions); they join the observation's action errors."""
        laps = self.laps
        t0 = time.perf_counter()

        def lap(name: str) -> None:  # the section since the last lap: its time this game
            nonlocal t0
            now = time.perf_counter()
            laps[name] = laps.get(name, 0.0) + (now - t0) * 1000
            t0 = now

        view = self.view
        # A unit type burnysc2 does not know (UNKNOWN_2009, the Xel'Naga tower's range
        # indicator; copilot/compat.py) is left out: no behavior counts, leases or targets it
        # (deviation 107). Its position stays in `positions` (the ledger's echo matching).
        own = {
            u.tag: v for u in bot.all_own_units if not unknown_unit((v := view(u, True)).type_name)
        }
        lap("own")
        enemies = tuple(
            v for u in bot.enemy_units if not unknown_unit((v := view(u, False)).type_name)
        )
        lap("enemies")
        # burnysc2 keeps alliance-Ally units only in all_units (not units, not enemy_units)
        allies = tuple(
            v
            for u in bot.all_units
            if getattr(u, "alliance", None) == ALLIANCE_ALLY
            and bank_marker(getattr(u, "health_max", 0.0)) is None  # the teammate's (S10m)
            and not unknown_unit((v := view(u, False)).type_name)
        )
        lap("allies")
        # each once, the snapshots (memories) marked: the views in sight are the same ones
        # (deviation 282: they were made twice)
        seen = [
            (v, getattr(u, "is_snapshot", False))
            for u in bot.enemy_structures
            if not unknown_unit((v := view(u, False)).type_name)
        ]
        structures = [v for v, _ in seen]
        lap("structures")
        defense = tuple(
            v for v in structures if v.ground_range > 0 or v.type_name in DEFENSE_WITHOUT_WEAPON
        )
        enemy_halls = tuple(v.position for v in structures if v.type_name in TOWNHALLS)
        ally_halls = [a.position for a in allies if a.is_structure and a.type_name in TOWNHALLS]
        starts = [(float(p.x), float(p.y)) for p in getattr(bot, "enemy_start_locations", ())]
        if self._expansions is None:
            try:
                spots: list[Any] = list(bot.expansion_locations_list)
                self._expansions = tuple((float(p.x), float(p.y)) for p in spots)
            except Exception:  # burnysc2 finds no bases on some maps; tests' stand-in bots
                self._expansions = ()
        # in sight now (the Protoss session's scouting): remembered buildings left out
        visible_structures = tuple(v for v, memory in seen if not memory)
        lap("halls_visible")
        grid = getattr(getattr(bot.state, "visibility", None), "data_numpy", None)
        # burnysc2 unpacks the creep grid for every observation (GameState): a reference here
        creep = getattr(getattr(bot.state, "creep", None), "data_numpy", None)
        lap("grid")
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
            if not (self.foreign_tags and any(t in self.foreign_tags for t in c.unit_tags))
        )
        lap("commands")
        effects = tuple(ev for e in state.effects if (ev := _effect_view(e)) is not None)
        lap("effects")
        fields: dict[int, Point] = {}
        snapshots: set[int] = set()
        left: dict[int, int] = {}
        unit_class = self._unit_class
        for m in bot.mineral_field:
            if isinstance(m, unit_class):  # its raw proto (burnysc2's properties: 282)
                raw = m._proto
                pos, tag = raw.pos, raw.tag
                fields[tag] = (pos.x, pos.y)
                if m.is_snapshot:
                    snapshots.add(tag)
                else:
                    left[tag] = raw.mineral_contents
                continue
            p = m.position
            fields[m.tag] = (p.x, p.y)
            if m.is_snapshot:
                snapshots.add(m.tag)
            else:
                left[m.tag] = m.mineral_contents
        lap("minerals")
        geysers = {g.tag: (g.position.x, g.position.y) for g in getattr(bot, "vespene_geyser", ())}
        lap("geysers")
        unseen = _unseen(state, enemies)
        lap("unseen")
        positions = {}
        for u in bot.all_units:
            if isinstance(u, unit_class):  # its raw proto: burnysc2 makes a Point2 (282)
                raw = u._proto
                pos = raw.pos
                positions[raw.tag] = (pos.x, pos.y)
            else:
                positions[u.tag] = (u.position.x, u.position.y)
        lap("positions")
        terrain = terrain if terrain is not None else GridTerrain(bot)
        selected = frozenset(u.tag for u in bot.all_own_units if getattr(u, "is_selected", False))
        selection = _selection(state.observation.ui_data)
        # an enemy's, an ally's or a mineral selected: its tag (raw is_selected shows them too,
        # S9), for SelectionWrap to select it again (ledger Restore "units")
        others = (
            tuple(
                u.tag for u in bot.all_units if getattr(u, "is_selected", False) and not u.is_mine
            )
            if any(owner != 1 for owner in selection)
            else ()
        )
        lap("selected")
        score = getattr(state, "score", None)
        snap = Snapshot(
            loop=state.game_loop,
            step=step,
            time=bot.time,
            own=own,
            enemies=enemies,
            allies=allies,
            enemy_defense=defense,
            enemy_structures=visible_structures,
            geysers=geysers,
            sight=GridSight(grid) if grid is not None else NoSight(),
            ground=GridCreep(creep) if creep is not None else NoGround(),
            enemy_unseen=unseen,
            enemy_prev=prev,
            positions=positions,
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
            terrain=terrain,
            upgrades=frozenset(u.name for u in state.upgrades),
            chat=tuple(m.message for m in state.chat if m.player_id == bot.player_id),
            toggles=tuple(
                ObservedToggle(a.game_loop, a.ability_id, tuple(a.unit_tags))
                for a in state.actions_toggle_autocast
            ),
            errors=(
                *refused,
                *(
                    _error_view(e)
                    for e in state.action_errors
                    if int(e.unit_tag) not in self.foreign_tags
                ),
            ),
            mineral_fields=fields,
            snapshot_minerals=frozenset(snapshots),
            mineral_left=left,
            base=self.base,
            ui_groups={g.control_group_index: g.count for g in state.observation.ui_data.groups},
            selection=selection,
            selected_other=others,
            ui_group_leaders={
                g.control_group_index: _type_name(g.leader_unit_type)
                for g in state.observation.ui_data.groups
            },
            selected=selected,
            non_army=self.non_army,
            enemy_non_army=self.enemy_non_army,
            # (getattr: the tests' stand-in bots have no score)
            supply_army=getattr(bot, "supply_army", 0),
            supply_workers=getattr(bot, "supply_workers", 0),
            income_minerals=getattr(score, "collection_rate_minerals", 0),
            income_vespene=getattr(score, "collection_rate_vespene", 0),
            killed_army=_army_value(score, "killed"),
            lost_army=_army_value(score, "lost"),
            expansions=self._expansions,
            enemy_halls=enemy_halls,
            enemy_starts=tuple(enemy_start_points(starts, ally_halls)),
            enemy_buildings=tuple(structures),
        )
        lap("rest")
        return snap
