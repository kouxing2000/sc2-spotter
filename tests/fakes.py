"""Fake units, snapshots, sinks and a tiny game loop for offline tests (spec section 10)."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from copilot.coach.voice import RecordingSpeaker
from copilot.config import Config, RestoreMode, load_config, with_overrides
from copilot.lease.models import (
    STOP_STOP,
    Command,
    GroupAction,
    IssuedCommand,
    Lease,
    OrderSnapshot,
)
from copilot.pipeline import Copilot
from copilot.snapshot import (
    NON_ARMY_TYPES,
    EffectView,
    ObservedCommand,
    ObservedError,
    ObservedToggle,
    OpenTerrain,
    OrderView,
    Point,
    Snapshot,
    Terrain,
    UnitView,
)
from copilot.telemetry.log import MemoryTelemetry

SMART = 1  # a human right-click (S3)
# Instant abilities that leave the unit's order as it was in the game (a stim: the marine
# goes on with its attack); in Game.tick every other command becomes the unit's order
KEEPS_ORDER = frozenset({380, 253})  # EFFECT_STIM_MARINE, EFFECT_STIM_MARAUDER
HALL: Point = (50.0, 50.0)  # where the Zerg tests' main hatchery stands
LING_SPEED = 2.95 * 1.4  # a zergling's (and a stalker's) speed at "faster", per game second


_SHIPPED: dict[Hashable, Config] = {}  # config()'s, read and checked once a session


def _key(value: Any) -> Hashable:
    """`changes` as a key: equal only for the same plain data (1, 1.0, True and "1" differ)."""
    if isinstance(value, dict):
        return ("dict", tuple(sorted((repr(k), _key(v)) for k, v in value.items())))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_key(v) for v in value))
    return repr(value)


def config(changes: dict[str, Any] | None = None) -> Config:
    """The shipped config (default.yaml and the race files) with `changes`. Each set of changes
    is read and checked once a session (a load was most of pytest's time: 800 of them, about
    37 s, 2026-11-27); every call gets its own deep copy, so a test that changes a list or a
    dict in its config does not change the next test's."""
    key = _key(changes or {})
    cfg = _SHIPPED.get(key)
    if cfg is None:
        cfg = with_overrides(config(), changes) if changes else load_config()
        _SHIPPED[key] = cfg
    return cfg.model_copy(deep=True)


def unit(
    tag: int,
    type_name: str = "MARINE",
    pos: Point = (50.0, 50.0),
    orders: Iterable[OrderView] = (),
    **kw: Any,
) -> UnitView:
    return UnitView(tag=tag, type_name=type_name, position=pos, orders=tuple(orders), **kw)


# ---------------------------------------------------------------- units the tests share
# One definition each (they were copied into 4-6 test files; test audit, 2026-11-25). A test
# that needs another value passes it: marine(1, pos, health_max=55.0).


def marine(tag: int, pos: Point = (50.0, 50.0), hp: float = 1.0, **kw: Any) -> UnitView:
    """A marine: 5 range, the game's radius, health and speed."""
    values: dict[str, Any] = {
        "radius": 0.375,
        "ground_range": 5.0,
        "health_max": 45.0,
        "speed": 3.15,
        "health_percentage": hp,
        **kw,
    }
    return unit(tag, "MARINE", pos=pos, **values)


def ling(tag: int, pos: Point, hp: float = 1.0, **kw: Any) -> UnitView:
    """A zergling: melee (0.1), the game's radius, health and speed."""
    values: dict[str, Any] = {
        "radius": 0.375,
        "ground_range": 0.1,
        "health_max": 35.0,
        "speed": LING_SPEED,
        "health_percentage": hp,
        **kw,
    }
    return unit(tag, "ZERGLING", pos=pos, **values)


def hatchery(tag: int = 1, pos: Point = HALL, **kw: Any) -> UnitView:
    """A finished hatchery with room for 16 drones."""
    values: dict[str, Any] = {"radius": 2.75, "ideal_harvesters": 16, **kw}
    return unit(tag, "HATCHERY", pos=pos, is_structure=True, **values)


def queen(tag: int = 30, pos: Point = (53.0, 50.0), energy: float = 25.0, **kw: Any) -> UnitView:
    """A queen beside the hatchery, with enough energy for one inject."""
    return unit(tag, "QUEEN", pos=pos, energy=energy, **kw)


def lease(
    behavior: str = "baneling_split",
    tag: int = 1,
    *,
    priority: int = 50,
    max_loops: int = 45,
    restore: RestoreMode = "idle",
    start_loop: int = 100,
    issued: Command | None = None,
    step: int = 5,
) -> Lease:
    """A lease with no prior order; `issued`: its last command, sent at `step`."""
    item = Lease(tag, behavior, priority, start_loop, max_loops, OrderSnapshot(None), restore)
    if issued is not None:
        item.last_issued = IssuedCommand(tag, issued, start_loop, step)
    return item


def write_yaml(folder: Path, data: str | dict[str, Any], name: str = "override.yaml") -> Path:
    """A YAML file in `folder` (text as given, or a dict dumped), UTF-8: a config override or a
    build file."""
    path = folder / name
    text = data if isinstance(data, str) else yaml.safe_dump(data, allow_unicode=True)
    path.write_text(text, encoding="utf-8")
    return path


def order(ability: int, point: Point | None = None, target: int | None = None) -> OrderView:
    return OrderView(ability, target, point)


def enemy(tag: int, pos: Point, type_name: str = "BANELING", facing: float = 0.0) -> UnitView:
    return UnitView(tag=tag, type_name=type_name, position=pos, facing=facing)


def effect(name: str, *positions: Point, radius: float = 1.5, enemy: bool = True) -> EffectView:
    return EffectView(name, tuple(positions), radius, enemy)


def observed(
    game_loop: int,
    ability: int,
    tags: Iterable[int],
    point: Point | None = None,
    target: int | None = None,
) -> ObservedCommand:
    return ObservedCommand(game_loop, ability, tuple(tags), point, target)


def echo_of(tag: int, command: Command, game_loop: int) -> ObservedCommand:
    return ObservedCommand(
        game_loop, command.ability_id, (tag,), command.target_point, command.target_tag
    )


def snapshot(
    own: Iterable[UnitView] = (),
    enemies: Iterable[UnitView] = (),
    *,
    allies: Iterable[UnitView] = (),
    loop: int = 100,
    step: int = 10,
    commands: Iterable[ObservedCommand] = (),
    enemy_prev: dict[int, Point] | None = None,
    positions: dict[int, Point] | None = None,
    dead: Iterable[int] = (),
    terrain: Terrain | None = None,
    army_count: int | None = None,
    effects: Iterable[EffectView] = (),
    chat: Iterable[str] = (),
    minerals: int = 0,
    vespene: int = 0,
    supply: tuple[float, float] = (0, 0),
    mineral_fields: dict[int, Point] | None = None,
    mineral_left: dict[int, int] | None = None,
    toggles: Iterable[ObservedToggle] = (),
    selection: Iterable[int] = (),
    selected: Iterable[int] = (),
    ui_groups: dict[int, int] | None = None,
    ui_group_leaders: dict[int, str] | None = None,
    time: float | None = None,
    non_army: frozenset[str] = NON_ARMY_TYPES,
    enemy_non_army: frozenset[str] = NON_ARMY_TYPES,
    enemy_defense: Iterable[UnitView] = (),
    enemy_unseen: Iterable[int] = (),
    supply_workers: float = 0,
    income_vespene: float = 0,  # gas a minute (the score's collection rate)
    errors: Iterable[ObservedError] = (),  # our commands the game refused
    upgrades: Iterable[str] = (),  # UpgradeId names researched
) -> Snapshot:
    own_map = {u.tag: u for u in own}
    enemy_list = tuple(enemies)
    if positions is None:
        positions = {u.tag: u.position for u in (*own_map.values(), *enemy_list)}
        positions.update(mineral_fields or {})  # minerals are visible units in the game
    if army_count is None:
        army_count = sum(
            1 for u in own_map.values() if not u.is_structure and u.type_name not in non_army
        )
    return Snapshot(
        loop=loop,
        step=step,
        time=loop / 22.4 if time is None else time,
        own=own_map,
        enemies=enemy_list,
        allies=tuple(allies),
        enemy_prev=enemy_prev or {},
        positions=positions,
        commands=tuple(commands),
        effects=tuple(effects),
        chat=tuple(chat),
        minerals=minerals,
        vespene=vespene,
        supply_used=supply[0],
        supply_cap=supply[1],
        mineral_fields=mineral_fields or {},
        mineral_left=mineral_left or {},
        toggles=tuple(toggles),
        dead=frozenset(dead),
        army_count=army_count,
        terrain=terrain or OpenTerrain(),
        selection=tuple(selection),
        selected=frozenset(selected),
        ui_groups=ui_groups or {},
        ui_group_leaders=ui_group_leaders or {},
        non_army=non_army,
        enemy_non_army=enemy_non_army,
        enemy_defense=tuple(enemy_defense),
        enemy_unseen=frozenset(enemy_unseen),
        supply_workers=supply_workers,
        income_vespene=income_vespene,
        errors=tuple(errors),
        upgrades=frozenset(upgrades),
    )


@dataclass
class FakeSink:
    sent: list[tuple[int, Command]] = field(default_factory=list)
    fail: set[int] = field(default_factory=set)
    ui: list[list[GroupAction]] = field(default_factory=list)

    def send(self, tag: int, command: Command) -> bool:
        if tag in self.fail:
            return False
        self.sent.append((tag, command))
        return True

    def to(self, tag: int) -> list[Command]:
        return [c for t, c in self.sent if t == tag]

    def send_ui(self, actions: list[GroupAction]) -> bool:
        self.ui.append(list(actions))
        return True


class FakeSwitches:
    def __init__(self, master: bool = True, off: Iterable[str] = ()) -> None:
        self.master = master
        self.off = set(off)

    def enabled(self, behavior_id: str) -> bool:
        return behavior_id not in self.off


class Blocked:
    """Terrain where `blocked(p)` points are unpathable."""

    def __init__(self, blocked: Callable[[Point], bool]) -> None:
        self.blocked = blocked

    def is_pathable(self, p: Point) -> bool:
        return not self.blocked(p)


class Game:
    """A tiny stand-in for SC2 around a `Copilot`: every step, the bot's commands from the
    previous step echo back in the observation (S3: same tag, ability, target and loop), and a
    command becomes the unit's order (STOP makes it idle). Units do not move by themselves."""

    def __init__(
        self,
        cfg: Config | None = None,
        step_loops: int | None = None,
        micro_only: bool = False,
        isolate_errors: bool = False,
    ) -> None:
        """`cfg.game.race` picks the race (Terran by default); `micro_only` and
        `isolate_errors` as in Copilot (off: a behavior's error raises, as in tests)."""
        self.cfg = cfg or config()
        self.sink = FakeSink()
        self.telemetry = MemoryTelemetry()
        self.speaker = RecordingSpeaker()
        self.copilot = Copilot(
            self.cfg,
            self.sink,
            self.telemetry,
            speaker=self.speaker,
            micro_only=micro_only,
            isolate_errors=isolate_errors,
        )
        self.step_loops = step_loops or self.cfg.game.game_step
        self.loop = 100
        self.step_index = 0
        self.own: dict[int, UnitView] = {}
        self.enemies: dict[int, UnitView] = {}
        self.enemy_defense: list[UnitView] = []  # enemy buildings that shoot ground, bunkers
        self._enemy_prev: dict[int, Point] = {}
        self._echoes: list[ObservedCommand] = []
        self.human: list[ObservedCommand] = []
        self.dead: set[int] = set()
        self.effects: list[EffectView] = []
        self.chat: list[str] = []
        self.minerals = 0
        self.vespene = 0
        self.income_vespene = 0.0  # gas a minute (0: the tests' no number)
        self.errors: list[ObservedError] = []  # refused by the game: the next step's only
        self.supply: tuple[float, float] = (0, 0)
        self.supply_workers: float = 0  # SC2's worker supply (0: the tests' no number)
        self.enemy_unseen: set[int] = set()  # enemies on a spot out of our vision
        self.terrain: Terrain | None = None
        self.mineral_fields: dict[int, Point] = {}
        self.mineral_left: dict[int, int] = {}  # contents of the fields in sight
        self.toggles: list[ObservedToggle] = []
        self._toggle_echoes: list[ObservedToggle] = []
        self.hotkeys: list[str] = []
        self.selection: tuple[int, ...] = (1,)  # the human has one of his units selected
        self.upgrades: set[str] = set()  # UpgradeId names researched

    def add(self, *units: UnitView) -> None:
        for u in units:
            self.own[u.tag] = u

    def add_enemy(self, *units: UnitView) -> None:
        for u in units:
            self.enemies[u.tag] = u

    def move_enemy(self, tag: int, pos: Point) -> None:
        self.enemies[tag] = replace(self.enemies[tag], position=pos)

    def human_command(self, ability: int, tags: Iterable[int], point: Point | None = None) -> None:
        """The human commands units; it shows up in the next step's observation."""
        tags = tuple(tags)
        self.human.append(observed(self.loop - 1, ability, tags, point))
        for tag in tags:
            if tag in self.own:
                self.own[tag] = replace(self.own[tag], orders=(order(ability, point),))

    def kill(self, tag: int) -> None:
        self.dead.add(tag)
        self.own.pop(tag, None)

    def tick(self) -> tuple[Snapshot, list[tuple[int, Command]]]:
        """Run one pipeline step; returns the snapshot and the commands sent during it."""
        snap = snapshot(
            self.own.values(),
            self.enemies.values(),
            loop=self.loop,
            step=self.step_index,
            commands=[*self._echoes, *self.human],
            enemy_prev=self._enemy_prev,
            dead=self.dead,
            effects=self.effects,
            chat=self.chat,
            minerals=self.minerals,
            vespene=self.vespene,
            income_vespene=self.income_vespene,
            errors=self.errors,
            supply=self.supply,
            supply_workers=self.supply_workers,
            mineral_fields=self.mineral_fields,
            mineral_left=self.mineral_left,
            toggles=[*self._toggle_echoes, *self.toggles],
            selection=self.selection,
            non_army=self.copilot.non_army,  # the race's, as the bot sets them
            enemy_non_army=self.copilot.enemy_non_army,
            enemy_unseen=self.enemy_unseen,
            terrain=self.terrain,
            upgrades=self.upgrades,
            enemy_defense=self.enemy_defense,
        )
        before = len(self.sink.sent)
        self.copilot.step(snap, self.hotkeys)
        self.chat, self.hotkeys, self.toggles, self.errors = [], [], [], []
        sent = self.sink.sent[before:]
        # Unit commands echo as unit commands; autocast toggles echo as toggle actions (S3, and
        # the macro scenario: 20 sent, 20 echoed).
        self._echoes = [echo_of(tag, cmd, self.loop) for tag, cmd in sent if not cmd.toggle]
        self._toggle_echoes = [
            ObservedToggle(self.loop, cmd.ability_id, (tag,)) for tag, cmd in sent if cmd.toggle
        ]
        for tag, cmd in sent:
            if tag not in self.own or cmd.toggle or cmd.ability_id in KEEPS_ORDER:
                continue  # an autocast toggle or a stim does not change the unit's order
            if cmd.ability_id == STOP_STOP:
                orders: tuple[OrderView, ...] = ()
            else:
                orders = (order(cmd.ability_id, cmd.target_point, cmd.target_tag),)
            self.own[tag] = replace(self.own[tag], orders=orders)
        self.human = []
        self.dead = set()
        self._enemy_prev = {t: e.position for t, e in self.enemies.items()}
        self.loop += self.step_loops
        self.step_index += 1
        return snap, sent


# ---------------------------------------------------------------- a fight


def fight(
    n: int = 10,
    prior: Command | None = None,
    cfg: Config | None = None,
    isolate_errors: bool = False,
    started: bool = False,
) -> Game:
    """n marines in a column at x=50 and a baneling charging from +x, facing them:
    baneling_split leases the ones in its way. `prior`: the marines' order before. `started`:
    one step has run and the leases are taken."""
    game = Game(cfg, isolate_errors=isolate_errors)
    orders = [order(prior.ability_id, prior.target_point)] if prior else []
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4), orders=orders) for i in range(1, n + 1)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    if started:
        game.tick()
        assert game.copilot.manager.leases
    return game


def releases(game: Game, reason: str | None = None) -> list[dict[str, Any]]:
    """The game's `lease` release events, or those of one reason."""
    return [
        e
        for e in game.telemetry.of("lease")
        if e["event"] == "release" and (reason is None or e["reason"] == reason)
    ]
