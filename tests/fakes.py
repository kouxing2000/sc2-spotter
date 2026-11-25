"""Fake units, snapshots, sinks and a tiny game loop for offline tests (spec section 10)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from copilot.coach.voice import RecordingSpeaker
from copilot.config import Config, load_config, with_overrides
from copilot.lease.models import STOP_STOP, Command, GroupAction
from copilot.pipeline import Copilot
from copilot.snapshot import (
    NON_ARMY_TYPES,
    EffectView,
    ObservedCommand,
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


def config(changes: dict[str, Any] | None = None) -> Config:
    cfg = load_config()
    return with_overrides(cfg, changes) if changes else cfg


def unit(
    tag: int,
    type_name: str = "MARINE",
    pos: Point = (50.0, 50.0),
    orders: Iterable[OrderView] = (),
    **kw: Any,
) -> UnitView:
    return UnitView(tag=tag, type_name=type_name, position=pos, orders=tuple(orders), **kw)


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
    time: float | None = None,
    non_army: frozenset[str] = NON_ARMY_TYPES,
    enemy_non_army: frozenset[str] = NON_ARMY_TYPES,
    enemy_defense: Iterable[UnitView] = (),
    enemy_unseen: Iterable[int] = (),
    supply_workers: float = 0,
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
        non_army=non_army,
        enemy_non_army=enemy_non_army,
        enemy_defense=tuple(enemy_defense),
        enemy_unseen=frozenset(enemy_unseen),
        supply_workers=supply_workers,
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
        self._enemy_prev: dict[int, Point] = {}
        self._echoes: list[ObservedCommand] = []
        self.human: list[ObservedCommand] = []
        self.dead: set[int] = set()
        self.effects: list[EffectView] = []
        self.chat: list[str] = []
        self.minerals = 0
        self.vespene = 0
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
        )
        before = len(self.sink.sent)
        self.copilot.step(snap, self.hotkeys)
        self.chat, self.hotkeys, self.toggles = [], [], []
        sent = self.sink.sent[before:]
        # Unit commands echo as unit commands; autocast toggles echo as toggle actions (S3, and
        # the macro scenario: 20 sent, 20 echoed).
        self._echoes = [echo_of(tag, cmd, self.loop) for tag, cmd in sent if not cmd.toggle]
        self._toggle_echoes = [
            ObservedToggle(self.loop, cmd.ability_id, (tag,)) for tag, cmd in sent if cmd.toggle
        ]
        for tag, cmd in sent:
            if tag not in self.own or cmd.toggle:
                continue  # an autocast toggle does not change the unit's order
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
