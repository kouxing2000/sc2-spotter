"""auto_worker's every-race rules (deviation 188; Zerg's Z37 and Z39 first, Steven 2026-11-26:
"我们很多逻辑不是只在同一个种族上起作用"): a townhall being built counts in the worker target,
and the build's next step keeps its minerals. Terran's command center and Protoss's nexus here
(the shared copilot/macro/auto_worker.py); Zerg's larva in tests/test_race_zerg_macro.py (the
same code: LarvaDrones subclasses it)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, config, order, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import deep_merge
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.base import NextStep
from copilot.snapshot import Point, UnitView

HALL: Point = (50.0, 50.0)
NATURAL: Point = (80.0, 50.0)
MAIN_FIELDS = {900 + i: (56.0, 46.0 + i) for i in range(8)}
NATURAL_FIELDS = {950 + i: (86.0, 46.0 + i) for i in range(8)}
RACES = {
    # race: (townhall, worker, its train ability, the build's step at 16: a 150 building)
    "terran": ("COMMANDCENTER", "SCV", AbilityId.COMMANDCENTERTRAIN_SCV.value, "BARRACKS"),
    "protoss": ("NEXUS", "PROBE", AbilityId.NEXUSTRAIN_PROBE.value, "GATEWAY"),
}
GATHER = {
    "terran": AbilityId.HARVEST_GATHER_SCV.value,
    "protoss": AbilityId.HARVEST_GATHER_PROBE.value,
}


def game_of(race: str, changes: dict[str, Any] | None = None) -> Game:
    game = Game(config(deep_merge({"game": {"race": race}}, changes or {})))
    game.mineral_fields = dict(MAIN_FIELDS)
    game.mineral_left = {t: 1500 for t in MAIN_FIELDS}
    return game


def hall(race: str, tag: int = 1, pos: Point = HALL, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"radius": 2.75, "ideal_harvesters": 16, "is_structure": True, **kw}
    return unit(tag, RACES[race][0], pos=pos, **values)


def workers(race: str, n: int, start: int = 100) -> list[UnitView]:
    mining = (order(GATHER[race], target=900),)
    return [unit(start + i, RACES[race][1], (54.0, 50.0), orders=mining) for i in range(n)]


def trained(race: str, sent: list[tuple[int, Any]]) -> int:
    return sum(1 for _, c in sent if c.ability_id == RACES[race][2])


def behavior(game: Game) -> AutoWorker:
    worker = game.copilot.behaviors["auto_worker"]
    assert isinstance(worker, AutoWorker)
    return worker


def ticks(game: Game, n: int) -> list[tuple[int, Any]]:
    sent: list[tuple[int, Any]] = []
    for _ in range(n):  # a townhall idle 0.5 s (idle_s) before it trains
        sent += game.tick()[1]
    return sent


@pytest.mark.parametrize("race", sorted(RACES))
def test_a_townhall_being_built_counts_in_the_worker_target(race: str) -> None:
    """Z37 for every race: a full main (16 workers) and a natural being built that is done
    within idle_worker.lookahead_s (120 s): 2 workers a field it will have, so the main trains
    while it builds. Its build time is the game data's (`build_time`); unknown: done."""

    def natural_game(progress: float, changes: dict[str, Any] | None = None) -> Game:
        game = game_of(race, changes)
        game.mineral_fields = {**MAIN_FIELDS, **NATURAL_FIELDS}
        game.mineral_left = {t: 1500 for t in (*MAIN_FIELDS, *NATURAL_FIELDS)}
        natural = hall(race, 2, NATURAL, build_progress=progress, ideal_harvesters=0)
        game.add(hall(race, assigned_harvesters=16), natural, *workers(race, 16))
        game.minerals, game.supply = 500, (16, 30)
        return game

    game = natural_game(0.1)
    snap, _ = game.tick()
    assert behavior(game).target(snap) == 16 + 16
    assert trained(race, ticks(game, 8)) == 1  # the main trains: one at a time
    off = natural_game(0.1, {"macro": {"auto_worker": {"count_building": False}}})
    snap, _ = off.tick()
    assert behavior(off).target(snap) == 16  # finished ones only
    assert trained(race, ticks(off, 8)) == 0
    for progress, target in ((0.5, 16), (0.7, 32)):  # a 300 s build: 150 s left, then 90 s
        slow = natural_game(progress)
        behavior(slow).build_time = lambda name: 300.0
        snap, _ = slow.tick()
        assert behavior(slow).target(snap) == target, progress


GAS = {"terran": "REFINERY", "protoss": "ASSIMILATOR"}


def gas_game(race: str, progress: float, kind: str = "", **changes: Any) -> Game:
    """A full main (16 workers there) and a gas building being built (`progress`; SC2 says 0
    for it until it is done), 500 minerals."""
    game = game_of(race, {"macro": changes} if changes else None)
    building = unit(
        300,
        kind or GAS[race],
        pos=(44.0, 50.0),
        is_structure=True,
        build_progress=progress,
        ideal_harvesters=0,
    )
    game.add(hall(race, assigned_harvesters=16), building, *workers(race, 16))
    game.minerals, game.supply = 500, (16, 30)
    return game


@pytest.mark.parametrize("race", sorted(RACES))
def test_a_gas_building_being_built_counts_in_the_worker_target(race: str) -> None:
    """Deviation 212 (Steven's 3rax game, runs/20261206-210858: no SCV from 0:55 to 1:10, the
    refinery's 3 came only once it was done): a gas building being built counts at what
    auto_gas will put on it once done (its plan starts a new one at workers_per_gas), done
    within idle_worker.lookahead_s as a townhall being built; the rich one too."""
    game = gas_game(race, 0.4)
    snap, _ = game.tick()
    assert behavior(game).target(snap) == 16 + 3
    assert trained(race, ticks(game, 8)) == 1  # the main trains for it while it is built
    off = gas_game(race, 0.4, auto_worker={"count_gas_building": False})
    snap, _ = off.tick()
    assert behavior(off).target(snap) == 16  # finished ones only
    assert trained(race, ticks(off, 8)) == 0
    rich = gas_game(race, 0.4, GAS[race] + "RICH")
    snap, _ = rich.tick()
    assert behavior(rich).target(snap) == 16 + 3
    two = gas_game(race, 0.4, auto_gas={"workers_per_gas": 2})  # auto_gas will put 2 on it
    snap, _ = two.tick()
    assert behavior(two).target(snap) == 16 + 2
    alone = gas_game(race, 0.4, auto_gas={"mode": "off", "workers_per_gas": 2})
    snap, _ = alone.tick()
    assert behavior(alone).target(snap) == 16 + 3  # auto_gas not acting: SC2's ideal then
    for progress, target in ((0.5, 16), (0.7, 19)):  # a 300 s build: 150 s left, then 90 s
        slow = gas_game(race, progress)
        behavior(slow).build_time = lambda name: 300.0
        snap, _ = slow.tick()
        assert behavior(slow).target(snap) == target, progress


def step_game(race: str, step: NextStep | None, minerals: int, supply: int = 16) -> Game:
    """A main with 12 of its 16 workers, the build's current step as the pipeline gives it."""
    game = game_of(race)
    game.add(hall(race, assigned_harvesters=12), *workers(race, 12))
    game.minerals, game.supply = minerals, (supply, 30)
    behavior(game).build_step = lambda: step
    return game


def at(
    race: str, supply: int | None, due_for: float = 0.0, time_s: float | None = None
) -> NextStep:
    return NextStep(RACES[race][3], supply, time_s, 150, 0, due_for)


@pytest.mark.parametrize("race", sorted(RACES))
def test_the_builds_next_step_keeps_its_minerals(race: str) -> None:
    """Z39 for every race (the shared auto_worker trained away the 150 the player saved for
    the 16 barracks / gateway): at the step's supply a worker only from the minerals above its
    cost; before it, as before; once it is due 20 s (build_yield_s), as before."""
    assert trained(race, ticks(step_game(race, None, 160), 8)) == 1  # no build: as before
    assert trained(race, ticks(step_game(race, at(race, 16), 160), 8)) == 0  # 160 - 150 < 50
    assert trained(race, ticks(step_game(race, at(race, 16), 200), 8)) == 1  # 200 - 150 = 50
    assert trained(race, ticks(step_game(race, at(race, 18), 160), 8)) == 1  # 2 before it
    late = at(race, 16, due_for=21.0)  # due 21 s: you are not doing it
    assert trained(race, ticks(step_game(race, late, 160), 8)) == 1
    off = Game(config({"game": {"race": race}, "macro": {"auto_worker": {"build_yield_s": 0.0}}}))
    off.mineral_fields, off.mineral_left = dict(MAIN_FIELDS), {t: 1500 for t in MAIN_FIELDS}
    off.add(hall(race, assigned_harvesters=12), *workers(race, 12))
    off.minerals, off.supply = 160, (16, 30)
    behavior(off).build_step = lambda: at(race, 16)
    assert trained(race, ticks(off, 8)) == 1  # 0: never kept


@pytest.mark.parametrize("race", sorted(RACES))
def test_you_have_build_react_s_once_the_money_is_there(race: str) -> None:
    """Z39: the step's money is kept while it comes in; once it is there, build_react_s (6 s)
    to start it; then the workers go on, and the summary counts the wait."""
    game = step_game(race, at(race, 16), 150)
    assert trained(race, ticks(game, 8)) == 0  # 150 there, yours: 6 s from now
    sent = ticks(game, round(6.5 * 22.4 / 2))
    assert trained(race, sent) == 1  # you did not start it: one worker
    worker = behavior(game)
    assert worker.yielded_s > 5.0 and worker.report()["yielded_s"] == round(worker.yielded_s, 1)


@pytest.mark.parametrize("race", sorted(RACES))
def test_a_structure_at_the_start_supply_keeps_its_minerals_past_build_yield_s(race: str) -> None:
    """Z46 for every race (deviation 203): a 12 barracks / 12 gateway (due from the game's
    first step: `at_start`) keeps its 150 with no build_yield_s while the game time is within
    opening_hold_s (40 s); later, or a step due later on, Z39 as before."""
    opening = NextStep(RACES[race][3], 12, None, 150, 0, 25.0, at_start=True)

    def at_time(step: NextStep, seconds: float, changes: dict[str, Any] | None = None) -> int:
        game = game_of(race, changes)
        game.add(hall(race, assigned_harvesters=12), *workers(race, 12))
        game.minerals, game.supply = 140, (12, 30)
        game.loop = round(seconds * 22.4)
        behavior(game).build_step = lambda: step
        return trained(race, ticks(game, 8))

    assert at_time(opening, 25.0) == 0  # due 25 s, 140 of its 150: still kept
    assert at_time(replace(opening, at_start=False), 25.0) == 1  # Z39: past build_yield_s
    assert at_time(replace(opening, due_for_s=41.0), 41.0) == 1  # past opening_hold_s
    off = {"macro": {"auto_worker": {"opening_hold_s": 0.0}}}
    assert at_time(opening, 25.0, off) == 1  # 0: off


@pytest.mark.parametrize("race", sorted(RACES))
def test_the_supply_building_waits_for_the_opening_structure(race: str) -> None:
    """Z46: the shared auto_supply leaves the opening structure's minerals alone: at 13/15
    (2 left: the opening's depot or pylon is wanted, P10 saves every mineral for it) with 140
    it holds nothing, so the player can place the 12 barracks / gateway at 150; with 250 the
    100 above it are the supply building's. Without an opening step it holds as before."""
    opening = NextStep(RACES[race][3], 12, None, 150, 0, 3.0, at_start=True)

    def held(step: NextStep | None, minerals: int) -> list[str]:
        game = game_of(race)
        game.add(hall(race, assigned_harvesters=12), *workers(race, 13))
        game.minerals, game.supply = minerals, (13, 15)
        game.loop = round(3.0 * 22.4)
        behavior(game).build_step = lambda: step
        game.tick()
        return [h.who for h in game.copilot.holds]

    assert held(None, 90) == ["auto_supply"]  # P10: saving for it, as before
    assert held(opening, 140) == []  # the 150 are the barracks' / gateway's
    assert "auto_supply" in held(opening, 250)  # 250 - 150: the supply building's 100
    supply = game_of(race).copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply) and supply.build_keep is not None  # wired


def test_the_pipeline_wires_every_races_auto_worker() -> None:
    """copilot.pipeline gives every race's auto_worker the build's step, the modes and the
    game data's build times (Zerg's LarvaDrones is one: it subclasses the shared one)."""
    for race in ("terran", "protoss", "zerg"):
        worker = behavior(Game(config({"game": {"race": race}})))
        assert worker.build_step is not None and worker.assist_mode is not None, race
        assert worker.build_time is not None, race
        assert worker.next_step() is None  # no build in the tests' config
