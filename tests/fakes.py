"""Fake units, snapshots, sinks and a tiny game loop for offline tests (spec section 10)."""

from __future__ import annotations

import argparse
import struct
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml
from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from copilot.coach.build_tracker import BuildOrder, BuildStep, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.plan import need_met
from copilot.coach.rules import Coach, GasSoon, Reminder, all_unit_names
from copilot.coach.scout import Scout, parse_scouts
from copilot.coach.voice import RecordingSpeaker, full_text
from copilot.config import Config, RestoreMode, deep_merge, load_config, with_overrides
from copilot.lease.models import (
    STOP_STOP,
    Command,
    GroupAction,
    IssuedCommand,
    Lease,
    OrderSnapshot,
)
from copilot.macro.auto_cancel import CANCEL_BUILDING, AutoCancel
from copilot.macro.auto_supply import AutoSupply
from copilot.micro.behaviors.support_safety import SupportSafety
from copilot.micro.strength import Strength
from copilot.pipeline import Copilot
from copilot.races import get_race
from copilot.races.zerg_creep import TUMOR_BY_QUEEN
from copilot.reinforce import Reinforce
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
from copilot.teammate import plan as teammate_plan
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


def marine_line(n: int, at: Point = (30.0, 30.0), first: int = 1) -> list[UnitView]:
    """n marines in rows of ten at `at`, tags from `first` (the reinforce tests' army: 50 each
    by REINFORCE_VALUES)."""
    return [marine(first + i, (at[0] + 0.5 * (i % 10), at[1] + 0.5 * (i // 10))) for i in range(n)]


# the reinforce tests' unit values (test_reinforce, test_reinforce_team): minerals + gas
REINFORCE_VALUES = {
    "MARINE": 50.0,
    "MARAUDER": 125.0,
    "ROACH": 100.0,
    "ZERGLING": 25.0,
    "HYDRALISK": 150.0,
    "RAVAGER": 200.0,
    "QUEEN": 150.0,
}


def reinforcer(changes: dict[str, Any] | None = None, race: str = "zerg") -> Reinforce:
    """A Reinforce (copilot/reinforce.py) allowed, with `changes` to `reinforce:`, the values
    above, zh unit names and the default's race `race` (test_reinforce, test_reinforce_team)."""
    from copilot.reinforce import all_unit_names

    cfg = config({"reinforce": changes or {}})
    strength = Strength.of_config(cfg.behaviors.auto_join)
    strength.value_of = REINFORCE_VALUES.get
    messages = load_messages(race="terran", language="zh")
    r = Reinforce(cfg.reinforce, strength, messages, all_unit_names("zh"), enemy_race=race)
    r.allowed = True
    return r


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


def stalker(tag: int, pos: Point, hp: float = 1.0, shield: float = 80.0, **kw: Any) -> UnitView:
    """A stalker: range 6, 80 life and 80 shields, the game's radius and speed."""
    values: dict[str, Any] = {
        "radius": 0.625,
        "ground_range": 6.0,
        "health_max": 80.0,
        "shield": shield,
        "shield_max": 80.0,
        "speed": LING_SPEED,
        "health_percentage": hp,
        **kw,
    }
    return unit(tag, "STALKER", pos=pos, **values)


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
        self.selected: set[int] = set()  # the raw is_selected units (the scout key's)
        self.upgrades: set[str] = set()  # UpgradeId names researched
        # other Snapshot fields as they are (expansions, enemy_starts, base, sight...)
        self.extra: dict[str, Any] = {}

    def add(self, *units: UnitView) -> None:
        for u in units:
            self.own[u.tag] = u

    def add_enemy(self, *units: UnitView) -> None:
        for u in units:
            self.enemies[u.tag] = u

    def move_enemy(self, tag: int, pos: Point) -> None:
        self.enemies[tag] = replace(self.enemies[tag], position=pos)

    def human_command(
        self,
        ability: int,
        tags: Iterable[int],
        point: Point | None = None,
        target: int | None = None,
    ) -> None:
        """The human commands units (on a point, on a unit `target`, or neither); it shows
        up in the next step's observation."""
        tags = tuple(tags)
        self.human.append(observed(self.loop - 1, ability, tags, point, target))
        for tag in tags:
            if tag in self.own:
                orders = () if ability == STOP_STOP else (order(ability, point, target),)
                self.own[tag] = replace(self.own[tag], orders=orders)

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
            selected=self.selected,
        )
        if self.extra:
            snap = replace(snap, **self.extra)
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


# ---------------------------------------------------------------- the coach and its build lines
# (test_coach_steps, test_build_afford, test_coach_hints, test_coach_makers, test_game_facts,
# test_supply_ahead, test_unit_forms)


BUILD_LINES = ("build_next", "build_behind", "build_prereq")


def coach_snap(
    own: Iterable[UnitView],
    t: float,
    supply: float = 12,
    upgrades: Iterable[str] = (),
) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        supply_used=supply,
        supply_cap=200,
        upgrades=frozenset(upgrades),
    )


def building(tag: int, name: str, progress: float = 1.0) -> UnitView:
    return unit(tag, name, is_structure=True, build_progress=progress)


def worker(tag: int, name: str) -> UnitView:
    return UnitView(tag=tag, type_name=name, position=(50.0, 50.0))


def write_build(tmp_path: Path, race: str, steps: str) -> BuildOrder:
    path = tmp_path / "test_build.yaml"
    path.write_text(f"name: test\nrace: {race}\nsteps:\n{steps}", encoding="utf-8")
    return load_build(path)


def coach_for(
    race: str,
    build: BuildOrder,
    changes: dict[str, Any] | None = None,
    facts: GameFacts | None = None,
    cls: type[Coach] = Coach,
) -> Coach:
    """`cls`: the race's own coach (ProtossCoach) where a test needs it; the shared one else."""
    cfg = config({"game": {"race": race}, **({"coach": changes} if changes else {})})
    played = cfg.for_race()
    messages = load_messages(race=race)
    return cls(played.coach, messages, get_race(race), played.race, facts or GameFacts(), build)


def build_lines(coach: Coach, s: Snapshot) -> list[Reminder]:
    return [r for r in coach.step(s, "auto", "auto") if r.rule in BUILD_LINES]


def run_for(
    coach: Coach, own: list[UnitView], seconds: float, start: float = 0.0, **kw: Any
) -> list[Reminder]:
    out = []
    t = start
    while t < start + seconds:
        out += build_lines(coach, coach_snap(own, t, **kw))
        t += 0.5
    return out


AFFORD_RULES = ("build_next", "build_afford", "build_behind")


def money(s: Snapshot, minerals: int, vespene: int = 0) -> Snapshot:
    return replace(s, minerals=minerals, vespene=vespene)


def afford_said(coach, s: Snapshot) -> list[Reminder]:  # type: ignore[no-untyped-def]
    return [r for r in coach.step(s, "auto", "auto") if r.rule in AFFORD_RULES]


def afford_lines(coach, own: list, t: float, minerals: int, **kw) -> list[str]:  # type: ignore[no-untyped-def, type-arg]
    s = replace(money(coach_snap(own, t), minerals), **kw)
    return [r.rule for r in coach.step(s, "auto", "auto") if r.rule == "build_afford"]


TOSS = [building(1, "NEXUS"), worker(90, "PROBE")]


FORGE = "  - { supply: 12, item: FORGE, say: 锻炉, label: Forge }\n"


FORGE_FACTS = GameFacts(costs={"FORGE": (150, 0)}, supply={"FORGE": 0.0})


# ---------------------------------------------------------------- the scout
# (test_scout, test_unit_forms)


SCOUT = config().coach.scout


SCOUT_POINTS = {
    "our_main": (20.0, 20.0),
    "our_natural": (30.0, 30.0),
    "enemy_main": (100.0, 100.0),
    "enemy_start_1": (100.0, 100.0),
    "enemy_natural": (90.0, 90.0),
}


UNIT_NAMES = all_unit_names()


SCOUT_RAW = [
    {"who": "worker", "when": {"supply": 16}, "look": ["gas", "natural"], "source": "ours"},
    {"who": "hallucination", "when": {"time": "4:00"}, "look": "tech", "source": "MaxPax"},
]


class Sight:
    def __init__(self, *points: tuple[float, float]) -> None:
        self.points = points

    def visible(self, p: tuple[float, float]) -> bool:
        return p in self.points


def scout_snap(
    t: float,
    own: list[UnitView] | None = None,
    theirs: list[UnitView] | None = None,
    sight: Sight | None = None,
    **kw: Any,
) -> Snapshot:
    s = snapshot(own or [], **kw)
    return replace(s, time=t, enemy_structures=tuple(theirs or ()), sight=sight or Sight())


def scout(race: str = "protoss", raw: list[dict[str, Any]] | None = None, **cfg: Any) -> Scout:
    rows = SCOUT_RAW if raw is None else raw
    steps = parse_scouts(rows, "test.yaml") if rows else ()
    s = Scout(
        steps,
        SCOUT.model_copy(update=cfg),
        load_messages(race=race),
        race,
        lambda item: item.title(),
        need_met,
        lambda t: UNIT_NAMES.get(t, t),
    )
    s.points = SCOUT_POINTS
    return s


# ---------------------------------------------------------------- a Terran base and its workers
# (test_macro, test_bases_minerals, test_money_hold, test_retagged_targets, test_supply_ahead,
# test_team_bases, test_urgent_hold)


GATHER_SCV = AbilityId.HARVEST_GATHER_SCV.value


TERRAN = get_race("terran")


MAIN, NATURAL = 100, 200


MAIN_FIELDS = {900 + i: (25.0, 26.0 + i) for i in range(8)}


NATURAL_FIELDS = {950 + i: (65.0, 56.0 + i) for i in range(8)}


FIELDS = {**MAIN_FIELDS, **NATURAL_FIELDS}


def macro_lease(behavior: str, tag: int = 1) -> Lease:
    """A macro behavior's: priority 20, about a second, keep."""
    return lease(behavior, tag, priority=20, max_loops=22, restore="keep")


def cc(tag: int = 100, pos: tuple[float, float] = (30.0, 30.0), assigned: int = 12) -> UnitView:
    return unit(
        tag,
        "COMMANDCENTER",
        pos=pos,
        is_structure=True,
        assigned_harvesters=assigned,
        ideal_harvesters=16,
        radius=2.75,
    )


def plain_cc() -> UnitView:
    return unit(100, "COMMANDCENTER", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16)


def hall(
    tag: int,
    pos: tuple[float, float],
    assigned: int = 0,
    progress: float = 1.0,
    name: str = "COMMANDCENTER",
) -> UnitView:
    return unit(
        tag,
        name,
        pos=pos,
        is_structure=True,
        assigned_harvesters=assigned if progress >= 1.0 else 0,
        ideal_harvesters=16 if progress >= 1.0 else 0,  # SC2 says 0 until it is finished
        build_progress=progress,
        radius=2.75,
    )


def scv(
    tag: int, pos: tuple[float, float] = (32.0, 32.0), gathering: bool = False, **kw: object
) -> UnitView:
    orders = (OrderView(GATHER_SCV, target_tag=900),) if gathering else ()
    return unit(tag, "SCV", pos=pos, orders=orders, **kw)  # type: ignore[arg-type]


def miners_at(base: dict[int, tuple[float, float]], first: int, n: int, x: float) -> list[UnitView]:
    fields = sorted(base)
    return [
        unit(
            first + i,
            "SCV",
            pos=(x, 30.0 + i * 0.1),
            orders=(OrderView(GATHER_SCV, target_tag=fields[i % len(fields)]),),
        )
        for i in range(n)
    ]


def miners(n: int, kind: str = "SCV", gather: int = GATHER_SCV) -> list[UnitView]:
    return [
        unit(1 + i, kind, pos=(28.0, 30.0 + 0.1 * i), orders=(OrderView(gather, target_tag=900),))
        for i in range(n)
    ]


def supply_snap(
    left: float,
    cap: float = 15,
    minerals: int = 120,
    own: list[UnitView] | None = None,
    loop: int = 100,
):  # type: ignore[no-untyped-def]
    units = (
        own
        if own is not None
        else [cc(), scv(1, gathering=True), scv(2, (40.0, 40.0), gathering=True)]
    )
    return snapshot(units, minerals=minerals, supply=(cap - left, cap), loop=loop)


def left(main_each: int, natural_each: int = 1500) -> dict[int, int]:
    return {
        **{t: main_each for t in MAIN_FIELDS},
        **{t: natural_each for t in NATURAL_FIELDS},
    }


def expand(base: str, keys: str, race: str = "terran") -> str:
    """expand_soon as said: this base (expand_main / expand_other) and the townhall's keys."""
    words = load_messages(race=race)
    line = words.reminder("expand_soon").format(base=words.reminder(base))
    return full_text(line, keys)


def bases_coach(race: str = "terran", **changes: object) -> Coach:
    played = config({"game": {"race": race}, "coach": {"expand_soon": changes}}).for_race()
    profile = get_race(race)
    make = profile.coach or Coach  # the race's own (Zerg's, Protoss's)
    coach: Coach = make(played.coach, load_messages(race=race), profile, played.race)
    return coach


def terran_supply() -> AutoSupply:
    supply = AutoSupply(config().macro.auto_supply, TERRAN)
    supply.budget.describe(supply.id, "SUPPLYDEPOT", 100)
    return supply


def look(supply: AutoSupply, s: Any) -> None:
    """One pipeline step: the behavior looks, then the Budget's step ends."""
    supply.find_triggers(s)
    supply.budget.end_step(s)


# ---------------------------------------------------------------- auto_gas and the gas plan
# (test_auto_gas, test_gas_plan, test_every_race)


# auto_gas alone (the other macro behaviors would take workers and lease slots too)
ONLY_GAS = {
    "macro": {
        "idle_worker": {"mode": "off"},
        "auto_repair": {"mode": "off"},
        "auto_supply": {"mode": "off"},
        "auto_worker": {"mode": "off"},
        # most tests start with the gas building long finished (test_..._waits_for_its_builder)
        "auto_gas": {"finished_grace_s": 0.0},
    }
}


GAS_CFG = config(ONLY_GAS)


GAS_MAIN_FIELDS = {900: (25.0, 30.0), 901: (25.0, 32.0)}


GAS_FAR_FIELDS = {950: (75.0, 70.0)}


REFINERY = 300


def townhall(tag: int, pos: tuple[float, float], kind: str = "COMMANDCENTER") -> UnitView:
    return unit(tag, kind, pos=pos, is_structure=True, ideal_harvesters=16, assigned_harvesters=8)


def gas(
    tag: int = REFINERY,
    pos: tuple[float, float] = (37.0, 30.0),
    kind: str = "REFINERY",
    progress: float = 1.0,
    ideal: int = 3,
    assigned: int = 0,
) -> UnitView:
    return unit(
        tag,
        kind,
        pos=pos,
        is_structure=True,
        build_progress=progress,
        ideal_harvesters=ideal,
        assigned_harvesters=assigned,
    )


def miner(
    tag: int, field: int = 900, pos: tuple[float, float] = (28.0, 30.0), kind: str = "SCV"
) -> UnitView:
    ability = getattr(AbilityId, f"HARVEST_GATHER_{'SCV' if kind == 'SCV' else kind}").value
    return unit(tag, kind, pos=pos, orders=(OrderView(ability, target_tag=field),))


def base_game(cfg: object = GAS_CFG, **gas_kw: object) -> Game:
    """A Terran main (CC 100) with six miners, a far base (CC 200) with two, one refinery."""
    game = Game(cfg)  # type: ignore[arg-type]
    game.mineral_fields = {**GAS_MAIN_FIELDS, **GAS_FAR_FIELDS}
    game.add(townhall(100, (30.0, 30.0)), townhall(200, (72.0, 72.0)))
    game.add(*(miner(t, 900 + t % 2, (27.0 + t * 0.1, 30.0)) for t in range(1, 7)))
    game.add(miner(11, 950, (74.0, 70.0)), miner(12, 950, (74.0, 71.0)))
    game.add(gas(**gas_kw))  # type: ignore[arg-type]
    return game


def gas_orders(game: Game, target: int = REFINERY) -> list[int]:
    return [t for t, c in game.sink.sent if c.ability_id == GATHER_SCV and c.target_tag == target]


def watching(what: str | None) -> Any:
    """Something to watch; `what` waits on gas (None: nothing waits)."""
    return lambda snap: (True, what)


def wanting(n: int, when: float = 30.0) -> Any:
    """The build hint: n gas wanted `when` seconds from now."""
    items = ((when, n, "Thing"),) if n else ()
    return lambda snap, window_s, supply_rate: GasSoon(items, 0.0, window_s)


def gas_coach(race: str, build: BuildOrder | None, facts: GameFacts) -> Coach:
    played = config({"game": {"race": race}}).for_race()
    profile = get_race(race)
    make = profile.coach or Coach
    out: Coach = make(played.coach, load_messages(race=race), profile, played.race, facts, build)
    return out


def build_step(
    i: int, item: str, supply: int | None = None, time_s: float | None = None
) -> BuildStep:
    kind = "upgrade" if "SPEED" in item else "unit"
    return BuildStep(i, item, kind, item, item.title(), supply=supply, time_s=time_s)  # type: ignore[arg-type]


# ---------------------------------------------------------------- auto_cancel
# (test_auto_cancel, test_every_race)


def canceller(game: Game) -> AutoCancel:
    behavior = game.copilot.behaviors["auto_cancel"]
    assert isinstance(behavior, AutoCancel)
    return behavior


def cancels(sent: list[tuple[int, Any]]) -> list[tuple[int, int]]:
    return [(t, c.ability_id) for t, c in sent if c.target_tag is None and c.target_point is None
            and c.ability_id in (CANCEL_BUILDING, 3659, 2331)]  # fmt: skip


# ---------------------------------------------------------------- support_safety
# (test_march_safety, test_unit_forms)


def fighter(tag: int, name: str, pos: Point, speed: float, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"ground_range": 5.0, "speed": speed, "health_max": 45.0, **kw}
    return unit(tag, name, pos=pos, **values)


def safety() -> SupportSafety:
    return SupportSafety(config().behaviors.support_safety)


def marine_enemy(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MARINE", pos=pos, ground_range=5.0, air_range=5.0, radius=0.375)


GROUND = [fighter(i, "MARINE", (44.0, 50.0 + i), 3.15) for i in range(3)]


# ---------------------------------------------------------------- a Protoss plan
# (test_plan, test_switches_in_game)


PLAN_POINTS = {
    "our_main": (20.0, 20.0),
    "our_natural": (30.0, 30.0),
    "enemy_natural": (90.0, 90.0),
    "enemy_mineral_line": (100.0, 98.0),
    "enemy_main": (100.0, 100.0),
}


def nexus(tag: int = 1, pos: tuple[float, float] = (20.0, 20.0)) -> UnitView:
    return unit(tag, "NEXUS", pos=pos, is_structure=True)


# ---------------------------------------------------------------- Zerg: the coach, the queens
# (test_race_zerg_coach, test_race_zerg_larva, test_race_zerg_queens, test_race_zerg_team)


SHIPPED = config()  # the shipped config (the Zerg coach tests')


ZERG = get_race("zerg")


ZERG_SETTINGS = SHIPPED.races["zerg"]


ZERG_MSG = load_messages(race="zerg")


ZERG_BUILDS = Path(__file__).resolve().parents[1] / "builds" / "zerg"


MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value


MORPH_OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value


MORPH_LINGS = AbilityId.LARVATRAIN_ZERGLING.value


ZERG_FACTS = GameFacts(
    creation={
        "OVERLORD": MORPH_OVERLORD,
        "DRONE": MORPH_DRONE,
        "ZERGLING": MORPH_LINGS,
        "HATCHERY": AbilityId.ZERGBUILD_HATCHERY.value,
        "SPAWNINGPOOL": AbilityId.ZERGBUILD_SPAWNINGPOOL.value,
        "EXTRACTOR": AbilityId.ZERGBUILD_EXTRACTOR.value,
    },
    costs={"ZERGLING": (50, 0), "DRONE": (50, 0), "ROACH": (75, 25), "OVERLORD": (100, 0)},
)


def zerg_snap(
    own: Iterable[UnitView],
    t: float,
    minerals: int = 0,
    vespene: int = 0,
    supply: tuple[float, float] = (12, 30),
    supply_workers: float = 0,
) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=minerals,
        vespene=vespene,
        supply_used=supply[0],
        supply_cap=supply[1],
        supply_workers=supply_workers,
    )


ZERG_POOL = unit(2, "SPAWNINGPOOL", (44.0, 44.0), is_structure=True)


def larva(n: int, start: int = 10) -> list[UnitView]:
    return [unit(start + i, "LARVA", (50.0 + 0.2 * i, 48.0)) for i in range(n)]


def rules(out: list[Reminder]) -> dict[str, Reminder]:
    return {r.rule: r for r in out}


ZERG_NATURAL: Point = (75.0, 50.0)


MINERAL = 900


def zerg_game(changes: dict[str, Any] | None = None) -> Game:
    game = Game(config(deep_merge({"game": {"race": "zerg"}}, changes or {})))
    game.mineral_fields = {MINERAL: (44.0, 50.0)}  # behind the main, away from the natural
    game.supply = (20, 30)
    return game


def pool(tag: int = 2) -> UnitView:
    return unit(tag, "SPAWNINGPOOL", (44.0, 56.0), is_structure=True, radius=1.8)


def sent_with(sent: list[tuple[int, Any]], ability: int) -> list[tuple[int, Any]]:
    return [(t, c) for t, c in sent if c.ability_id == ability]


def behavior(game: Game, bid: str) -> Any:
    return game.copilot.behaviors[bid]


def tumors_sent(
    sent: list[tuple[int, Any]], ability: int = TUMOR_BY_QUEEN
) -> list[tuple[int, Point]]:
    return [(t, c.target_point) for t, c in sent_with(sent, ability)]


# ---------------------------------------------------------------- a map's MapInfo
# (test_team_maps, test_teams, test_map_preview)


def player_table(*users: int, before: bytes = b"IpaM'\x00\x00\x00" + bytes(40)) -> bytes:
    """MapInfo with a player table as SC2 maps have it: Neutral (player 0), `users` (control
    user), Hostile (player 15); each row 23 bytes. `before`: what comes ahead of the table."""

    def row(player: int, control: int) -> bytes:
        return bytes([player, control]) + b"\x00\x00\x00\xff\xff\xff\xff" + bytes(14)

    rows = [row(0, 3), *(row(p, 1) for p in users), row(15, 4)]
    return before + len(rows).to_bytes(4, "little") + b"".join(rows) + bytes(30)


# the teammate's tests (test_teammate.py, test_team_vs_more.py)
# a melee map's MapScript.galaxy, cut down to what team_maps edits
MELEE_SCRIPT = "\r\n".join(
    [
        'include "TriggerLibs/NativeLib"',
        "void InitLibs () {",
        "    libNtve_InitLib();",
        "}",
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {",
        "    MeleeInitResources();",
        "    MeleeInitUnits();",
        "    MeleeInitAI();",
        "    MeleeInitOptions();",
        "    return true;",
        "}",
        "bool gt_Other_Func (bool testConds, bool runActions) {",
        "    return true;",
        "}",
    ]
)


def economy(**kw: Any) -> teammate_plan.Economy:
    base: dict[str, Any] = dict(
        t=60.0,
        supply_used=16,
        supply_cap=23,
        minerals=0,
        gas=0,
        workers=16,
        bases_ready=1,
        bases=1,
        pylons_coming=0,
        gateways=1,
        cores=0,
        cores_ready=0,
        assimilators=0,
        assimilators_ready=0,
        free_geysers=2,
        producers=2,
        mineral_workers=16,
        mineral_room=16,
    )
    return teammate_plan.Economy(**{**base, **kw})


def namespace(**kw: Any) -> argparse.Namespace:
    base = dict(
        command="simtest",
        race="terran",
        vs=None,
        mode=None,
        ally=None,
        teammate=False,
        difficulty=None,
        ai_build=None,
        map=None,
        config=None,
        build=None,
        assist=None,
    )
    return argparse.Namespace(**{**base, **kw})


def fake_play_games(monkeypatch: Any, run_game: Callable[..., Any]) -> None:
    """copilot/runner.py's play_games (SC2 hosted, deviation 347) faked as burnysc2's run_game
    was: `run_game(map_settings, players, realtime=, game_time_limit=, random_seed=)` once, for
    the session's first game; players[0].ai is its CopilotBot. No SC2."""
    from sc2 import maps

    from copilot import runner

    def play_games(session: runner.Session) -> None:
        request = session.request
        run_game(
            maps.get(session.cfg.game.map),
            session.players(),
            realtime=request.realtime,
            game_time_limit=request.game_time_limit,
            random_seed=request.random_seed,
        )

    monkeypatch.setattr(runner, "play_games", play_games)


# ---------------------------------------------------------------- Slowdive (2v3, 2v4, 3v3)

# Maps/Ladder2026-4v4/Slowdive.SC2Map's start locations, in its Objects' order
SLOWDIVE = [
    (46.5, 173.5),
    (84.5, 210.5),
    (163.5, 37.5),
    (201.5, 74.5),
    (63.5, 210.5),
    (184.5, 37.5),
    (45.5, 195.5),
    (202.5, 52.5),
]

# Slowdive's start locations' object ids (Maps/Ladder2026-4v4/Slowdive.SC2Map), in SLOWDIVE's
# order (its Objects' and MapInfo's)
SLOWDIVE_IDS = [
    414617346,
    1361603107,
    1719166011,
    823518724,
    1407610606,
    1892268691,
    1861873176,
    956521652,
]
TAIL = b"after the start block"


def eight_files(groups: bool = False) -> dict[str, bytes]:
    """A source map shaped like Slowdive: its eight start locations in Objects (one line each,
    as the editor writes them) and in MapInfo after the player table (players 1-8): the ids,
    the pair bits, four zero counts (`groups`: one start group), then the rest."""
    lines = "".join(
        f'    <ObjectPoint Id="{i}" Position="{x},{y},0" Scale="1,1,1" Type="StartLoc" '
        f'Name="Start Location {k:03d}" Color="0,0,0,0"/>\r\n'
        for k, (i, (x, y)) in enumerate(zip(SLOWDIVE_IDS, SLOWDIVE, strict=True))
    )
    unit = '    <ObjectUnit Id="7" Position="40,40,0" UnitType="MineralField"/>\r\n'
    objects = f'<PlacedObjects Version="27">\r\n{unit}{lines}</PlacedObjects>\r\n'
    table = player_table(*range(1, 9))[:-30]
    starts = struct.pack("<9I", 8, *SLOWDIVE_IDS) + struct.pack("<II", 8, 36)
    starts += (0b101100010011011000011100001).to_bytes(5, "little")
    counts = struct.pack("<4I", 1 if groups else 0, 0, 0, 0)
    return {
        "MapScript.galaxy": MELEE_SCRIPT.encode(),
        "Objects": objects.encode(),
        "MapInfo": table + starts + counts + TAIL,
    }


class StartBot:
    def __init__(self, ours: tuple[float, float], starts: list[tuple[float, float]]) -> None:
        self.start_location = Point2(ours)

        self.game_info = SimpleNamespace(start_locations=[Point2(p) for p in starts])
