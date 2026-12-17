"""Zerg's auto-macro behaviors (copilot/races/zerg_macro.py) in the fake game, played as Zerg:
drones and overlords from larva, the larva share kept for the player, the pause after a human
larva morph, saving for an overlord (the shared Budget), auto_inject, idle drones.

In the fake game a command becomes the unit's order on the next step and the unit keeps its
type: a larva told to morph stays a LARVA carrying the morph order (the real game shows an EGG
with it; both count as "on the way").
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import Game, config, hatchery, order, queen, snapshot, unit
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.facts import GameFacts
from copilot.config import deep_merge
from copilot.macro.base import NextStep
from copilot.races.zerg_macro import INJECT_BUFF, Larva, _Morphs
from copilot.snapshot import Point, UnitView

GATHER = AbilityId.HARVEST_GATHER_DRONE.value
DRONE = AbilityId.LARVATRAIN_DRONE.value
OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value
LINGS = AbilityId.LARVATRAIN_ZERGLING.value
INJECT = AbilityId.EFFECT_INJECTLARVA.value
MOVE = AbilityId.MOVE_MOVE.value
AMOVE = AbilityId.ATTACK_ATTACK.value
HALL: Point = (50.0, 50.0)
MINERAL = 900


def zerg(changes: dict[str, Any] | None = None) -> Game:
    game = Game(config(deep_merge({"game": {"race": "zerg"}}, changes or {})))
    game.mineral_fields = {MINERAL: (56.0, 50.0)}
    return game


def pool(tag: int = 2) -> UnitView:
    return unit(tag, "SPAWNINGPOOL", (44.0, 44.0), is_structure=True)


def larva(*tags: int, near: Point = HALL) -> list[UnitView]:
    return [unit(t, "LARVA", (near[0] + 0.1 * i, near[1] - 2.0)) for i, t in enumerate(tags)]


def drones(n: int, start: int = 100) -> list[UnitView]:
    mining = (order(GATHER, target=MINERAL),)
    return [unit(start + i, "DRONE", (54.0, 50.0), orders=mining) for i in range(n)]


def egg(tag: int, ability: int) -> UnitView:
    return unit(tag, "EGG", (HALL[0], HALL[1] - 2.0), orders=(order(ability),))


def morphs(sent: list[tuple[int, Any]], ability: int) -> list[int]:
    return sorted(tag for tag, c in sent if c.ability_id == ability)


# ---------------------------------------------------------------- auto_worker: drones


def test_larva_morphs_drones_up_to_the_target() -> None:
    game = zerg()
    game.add(hatchery(), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (12, 30)
    _, sent = game.tick()
    assert morphs(sent, DRONE) == [10, 11, 12]  # no pool yet: every larva (opening_share 1)
    _, sent = game.tick()  # they carry the order now: 15 of 16, and no larva left
    assert morphs(sent, DRONE) == []
    leases = game.copilot.stats.acquires["auto_worker"]
    assert leases == 3 and game.copilot.stats.releases["auto_worker"]["done"] == 3


def test_no_drones_at_the_target() -> None:
    game = zerg()
    game.add(hatchery(), *drones(16), *larva(10, 11))
    game.minerals, game.supply = 500, (16, 30)
    _, sent = game.tick()
    assert morphs(sent, DRONE) == []


def test_drones_inside_an_extractor_still_count() -> None:
    """Z28 (deviation 135): a drone inside an extractor is not in the observation (scenario
    drone_count); SC2's worker supply counts it (not the eggs). The old count, the drones seen,
    trained past the target, as the shared auto_worker did (43 probes for 41, ec2ffe8).

    Z36: the value report's worker production idle reads `worker_count` against `target`
    (scenarios/simtest.py `_workers_enough`). Without it, it counted the drones seen and the
    eggs: at the target with 2 inside the extractor, 17 of 19, short for the whole time."""

    def extractor_game(supply_workers: float) -> Game:
        gas = unit(3, "EXTRACTOR", (45.0, 55.0), is_structure=True, ideal_harvesters=3)
        game = zerg()
        game.add(hatchery(), gas, *drones(16), egg(40, DRONE), *larva(10, 11, 12))
        game.minerals, game.supply = 500, (19, 30)
        game.supply_workers = supply_workers
        return game

    def sent_with(supply_workers: float) -> list[int]:
        return morphs(extractor_game(supply_workers).tick()[1], DRONE)

    assert sent_with(17) == [10]  # one inside: one more
    assert sent_with(16) == [10, 11]  # none inside: as before
    # no number from SC2 (the tests): the drones seen; 16 + 3 = 19: 16 alive, 1 in an egg, 2 more
    assert sent_with(0) == [10, 11]
    game = extractor_game(18)  # 16 seen + 2 inside + 1 egg = 19: the target
    worker = game.copilot.behaviors["auto_worker"]
    snap, sent = game.tick()
    assert morphs(sent, DRONE) == []
    assert worker.worker_count(snap) == worker.target(snap) == 19  # 18 + the egg
    game.supply_workers = 17  # one inside: one short, and this step's morph is on the way
    snap, sent = game.tick()
    assert morphs(sent, DRONE) == [10]
    assert worker.worker_count(snap) == 19


def test_an_extractor_planned_at_1_counts_1_not_3() -> None:
    """Steven, 2026-11-24: "如果发现气满了用不了了, 就少拖" (Z25, deviation 163): an extractor
    the shared auto_gas plans at 1 counts 1 drone in the target, not SC2's 3: no drones
    trained for the gas places it leaves empty on purpose."""

    def planned(at: int | None, changes: dict[str, Any] | None = None) -> Game:
        gas = unit(3, "EXTRACTOR", (45.0, 55.0), is_structure=True, ideal_harvesters=3)
        game = zerg(changes)
        game.add(hatchery(), gas, *drones(16), egg(40, DRONE), *larva(10, 11, 12))
        game.supply = (17, 30)
        game.tick()  # no minerals: auto_gas plans, no drone yet
        if at is not None:
            game.copilot.behaviors["auto_gas"].target[3] = at
        game.minerals = 500
        return game

    game = planned(1)
    drones_ = game.copilot.behaviors["auto_worker"]
    assert drones_.gas_slots is not None  # build_behaviors gave it auto_gas's count
    snap, sent = game.tick()
    assert drones_.gas_count(snap.own[3], snap) == 1
    assert drones_.target(snap) == 16 + 1
    assert morphs(sent, DRONE) == []  # 16 alive and 1 in an egg
    game = planned(None)  # the plan's 3 (nothing waits on gas, nothing piled up yet)
    _, sent = game.tick()
    assert morphs(sent, DRONE) == [10, 11]
    off = {"macro": {"auto_gas": {"mode": "off"}}}
    game = planned(1, off)  # auto_gas not acting: SC2's 3
    _, sent = game.tick()
    assert morphs(sent, DRONE) == [10, 11]


def test_no_drone_without_supply_or_minerals() -> None:
    game = zerg()
    game.add(hatchery(), *drones(12), *larva(10, 11))
    game.minerals, game.supply = 40, (12, 30)
    assert morphs(game.tick()[1], DRONE) == []
    game.minerals, game.supply = 500, (22, 22)  # blocked (and no overlord: no minerals rule)
    game.copilot.switches.set_mode("auto_supply", "off")
    assert morphs(game.tick()[1], DRONE) == []


def test_after_the_pool_half_the_larva_stays_yours() -> None:
    game = zerg()
    game.add(hatchery(), pool(), *drones(10), *larva(10, 11, 12, 13))
    game.minerals, game.supply = 1000, (10, 30)
    _, sent = game.tick()
    assert morphs(sent, DRONE) == [10, 11]  # 2 drone eggs of 4 larva: the share, 0.5
    for _ in range(3):
        assert morphs(game.tick()[1], DRONE) == []  # 2 of 4 are drones already


def test_the_share_counts_your_eggs_too() -> None:
    game = zerg()
    game.add(hatchery(), pool(), *drones(10), egg(40, LINGS), egg(41, LINGS), *larva(10, 11))
    game.minerals, game.supply = 1000, (12, 30)
    assert morphs(game.tick()[1], DRONE) == [10, 11]  # 2 of 4 (2 larva + your 2 eggs)

    game = zerg()
    game.add(hatchery(), pool(), *drones(10), egg(40, DRONE), egg(41, DRONE), *larva(10, 11))
    game.minerals, game.supply = 1000, (12, 30)
    assert morphs(game.tick()[1], DRONE) == []  # 2 drone eggs of 4 already


def test_the_share_is_configurable() -> None:
    game = zerg({"races": {"zerg": {"larva": {"share": 1.0}}}})
    game.add(hatchery(), pool(), *drones(10), *larva(10, 11, 12, 13))
    game.minerals, game.supply = 1000, (10, 30)
    assert morphs(game.tick()[1], DRONE) == [10, 11, 12, 13]
    game = zerg({"races": {"zerg": {"larva": {"share": 0.0, "opening_share": 0.0}}}})
    game.add(hatchery(), *drones(10), *larva(10, 11, 12, 13))
    game.minerals, game.supply = 1000, (10, 30)
    assert morphs(game.tick()[1], DRONE) == []


RELEASE_LOOPS = round(8.0 * 22.4)  # larva.share_release_s


def share_game(changes: dict[str, Any] | None = None) -> Game:
    """Four larva, a pool, drones short: the share (0.5) leaves you two."""
    game = zerg(changes)
    game.add(hatchery(), pool(), *drones(10), *larva(10, 11, 12, 13))
    game.minerals, game.supply = 1000, (10, 30)
    return game


def test_your_share_is_used_when_you_leave_the_larva_alone() -> None:
    """Z36 (the value report, 2026-11-25: worker production idle 166 s / 10 min with the copilot
    on, 48 off; 70% of it the share): you have morphed no larva for share_release_s (8 s) and
    drones are short: your share is used too."""
    early = share_game()
    assert morphs(early.tick()[1], DRONE) == [10, 11]  # 2 of 4: the other 2 are yours
    late = share_game()
    late.loop = 100 + RELEASE_LOOPS  # no larva of yours morphed since the start
    assert morphs(late.tick()[1], DRONE) == [10, 11, 12, 13]  # yours too
    worker = late.copilot.behaviors["auto_worker"]
    late.tick()  # the morphs are sent in the leases' step
    report = worker.report()
    assert report["morphed"] == 4 and report["morphed_released"] == 2
    assert "2 of them with your share" in report["line"]


def test_your_share_is_kept_while_the_build_wants_a_larva_unit() -> None:
    """Z36: not while the build's current step is a larva unit: you may be waiting for the
    money or a larva for it (value seed 1, 2026-11-26: the build's two zerglings waited 2:26 to
    3:29 with the copilot on, 2:13 off)."""
    for item, sent in (("ZERGLING", [10, 11]), ("SPAWNINGPOOL", [10, 11, 12, 13])):
        game = share_game()
        game.loop = 100 + RELEASE_LOOPS  # no larva of yours morphed since the start
        game.copilot.behaviors["auto_worker"].build_step = lambda item=item: at(30, 50, item=item)
        assert morphs(game.tick()[1], DRONE) == sent, item


def test_your_larva_morph_keeps_your_share() -> None:
    """You morphed a larva within share_release_s: your share stays yours (Z2), after the
    human_pause_s pause (Z4)."""
    game = share_game()
    game.loop = 100 + RELEASE_LOOPS
    game.human_command(LINGS, [13])  # you take one: zerglings
    start = game.loop
    sent: list[tuple[int, Any]] = []
    while game.loop - start < round(4.0 * 22.4):  # past the 3 s pause, within the 8 s
        sent += game.tick()[1]
    assert morphs(sent, DRONE) == [10, 11]  # 2 of 4 (3 larva and yours), as Z2; released: 3
    off = share_game({"races": {"zerg": {"larva": {"share_release_s": 0.0}}}})
    off.loop = 100 + RELEASE_LOOPS
    assert morphs(off.tick()[1], DRONE) == [10, 11]  # 0: never released (Z2 as before)


def at(supply: int | None, minerals: int, due_for: float = 0.0, **kw: Any) -> NextStep:
    """A build step (a spawning pool unless `item`) as the pipeline gives it."""
    item, time_s, gas = kw.get("item", "SPAWNINGPOOL"), kw.get("time_s"), kw.get("gas", 0)
    return NextStep(item, supply, time_s, minerals, gas, due_for)


def step_game(
    step: NextStep | None,
    minerals: int = 250,
    changes: dict[str, Any] | None = None,
    vespene: int = 0,
) -> list[int]:
    """10 drones of 16 at supply 10, 3 larva, no pool; the build's current step as the
    pipeline gives it: the drones it morphs."""
    game = zerg(changes)
    game.add(hatchery(), *drones(10), *larva(10, 11, 12))
    game.minerals, game.supply, game.vespene = minerals, (10, 30), vespene
    game.copilot.behaviors["auto_worker"].build_step = lambda: step
    return morphs(game.tick()[1], DRONE)


def test_the_builds_next_step_keeps_its_minerals() -> None:
    """Z39 (value seed 1, 2026-11-26: drones at 1:20 and 1:28 took the 200 saved for the 17
    pool, 1:33 vs 1:13 with the copilot off): drones up to the step's supply, then only from
    the minerals above its cost, for build_yield_s (20 s) after it is due."""
    assert step_game(None) == [10, 11, 12]  # no build: as before
    assert step_game(at(12, 200)) == [10, 11]  # 2 before 12; 250 - 100 < 200
    assert step_game(at(12, 200), minerals=400) == [10, 11, 12]  # 400 - 100 - 200
    assert step_game(at(10, 200)) == [10]  # due: only the 50 above its 200
    assert step_game(at(10, 275, item="HATCHERY")) == []  # a hatchery's 275: none
    assert step_game(at(10, 275, 21.0)) == [10, 11, 12]  # due 21 s: you are not doing it
    assert step_game(at(None, 275, time_s=600.0)) == [10, 11, 12]  # by time, not due yet
    off = {"macro": {"auto_worker": {"build_yield_s": 0.0}}}  # every race's (deviation 188)
    assert step_game(at(10, 275), changes=off) == [10, 11, 12]


def test_once_the_money_is_there_you_have_build_react_s() -> None:
    """Z39: a step's minerals are kept while they come in; once they are there you have
    build_react_s (6 s) to start it, then the drones go on (the step not taken, the money is
    not kept again)."""
    game = zerg()
    worker = game.copilot.behaviors["auto_worker"]
    worker.build_step = lambda: at(10, 200)
    rich = [hatchery(), *drones(10), *larva(10, 11, 12)]
    snap = snapshot(rich, loop=1000, minerals=250, supply=(10, 30))
    assert worker.step_hold(snap) == (0, 200)
    react = round(6.0 * 22.4)
    later = snapshot(rich, loop=1000 + react, minerals=250, supply=(10, 30))
    assert worker.step_hold(later) == (0, 200)
    late = snapshot(rich, loop=1000 + react + 2, minerals=250, supply=(10, 30))
    assert worker.step_hold(late) is None
    poor = snapshot(rich, loop=1000 + react + 4, minerals=120, supply=(10, 30))
    assert worker.step_hold(poor) == (0, 200)  # spent: kept again until it is there
    again = snapshot(rich, loop=1000 + react + 6, minerals=210, supply=(10, 30))
    assert worker.step_hold(again) is None  # the same step: its 6 s are used


def test_a_queen_step_is_auto_queens_job() -> None:
    """Z39: a queen step keeps nothing while auto_queens is on auto (it holds its own 175 in
    the Budget); while it is not, the queen is yours and keeps its minerals."""
    queen_step = at(10, 175, item="QUEEN")
    assert step_game(queen_step, minerals=250) == [10, 11, 12]  # auto_queens on auto here
    remind = {"races": {"zerg": {"auto_queens": {"mode": "remind"}}}}
    assert step_game(queen_step, minerals=250, changes=remind) == [10]  # 250 - 175: one


def test_a_step_waiting_for_gas_keeps_no_minerals() -> None:
    """Z39: before its gas is there you cannot start it (zergling speed, 100/100), so the
    drones do not wait for it; once the gas is there they do."""
    speed = at(10, 200, item="ZERGLINGMOVEMENTSPEED", gas=100)
    assert step_game(speed, vespene=60) == [10, 11, 12]
    assert step_game(speed, vespene=100) == [10]


def test_a_step_by_time_keeps_its_minerals_once_due() -> None:
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11, 12))
    game.minerals, game.supply = 250, (10, 30)
    worker = game.copilot.behaviors["auto_worker"]
    worker.build_step = lambda: at(None, 200, time_s=60.0)
    game.loop = round(61 * 22.4)
    assert morphs(game.tick()[1], DRONE) == [10]  # 250 - 200: one
    assert worker.report()["yielded_s"] == 0.0  # one step: no time yet


def test_the_pipeline_gives_auto_worker_the_builds_step() -> None:
    """copilot.pipeline wires the coach's current step in (none without a build)."""
    game = zerg()
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.build_step is not None and worker.build_step() is None


# ---------------------------------------------------------------- Z46: the 12 pool

POOL12 = NextStep("SPAWNINGPOOL", 12, None, 200, 0, 0.0, at_start=True)
NO_OPENING_HOLD = {"macro": {"auto_worker": {"opening_hold_s": 0.0}}}


def opening(
    step: NextStep | None,
    minerals: int,
    supply: tuple[int, int] = (12, 14),
    seconds: float = 1.0,
    changes: dict[str, Any] | None = None,
) -> tuple[Game, list[tuple[int, Any]]]:
    """The game's start: 12 drones of 16, 3 larva, no pool, at `seconds`; the build's current
    step as the pipeline gives it. The game and what one step sent."""
    game = zerg(changes)
    game.add(hatchery(), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply = minerals, supply
    game.loop = round(seconds * 22.4)
    game.copilot.behaviors["auto_worker"].build_step = lambda: step
    return game, game.tick()[1]


def test_a_12_pool_keeps_its_minerals_from_the_first_frame() -> None:
    """Z46 (simtest pool12, 2026-12-04: a drone at 0:00, Z39's 20 s from 0:00 over at 0:20
    with 150 minerals, more drones, the pool at 0:42): a structure due at the supply the
    game starts with keeps its minerals with no build_yield_s, within opening_hold_s (40 s)
    of game time; build_react_s still applies; other steps and later, Z39 as before."""
    assert morphs(opening(POOL12, 50)[1], DRONE) == []
    late = replace(POOL12, due_for_s=25.0)  # past build_yield_s (20 s), 150 of its 200
    assert morphs(opening(late, 150, seconds=25.0)[1], DRONE) == []
    assert morphs(opening(late, 250, seconds=25.0)[1], DRONE) == [10]  # the 50 above it
    hatch17 = replace(late, at_start=False)  # Z39 alone: due 25 s, you are not doing it
    assert morphs(opening(hatch17, 150, seconds=25.0)[1], DRONE) == [10, 11]  # 2 supply left
    gone = replace(POOL12, due_for_s=41.0)  # past opening_hold_s: Z39 (due > 20 s)
    assert morphs(opening(gone, 150, seconds=41.0)[1], DRONE) == [10, 11]
    off = opening(late, 150, seconds=25.0, changes=NO_OPENING_HOLD)[1]
    assert morphs(off, DRONE) == [10, 11]  # 0: Z39 as before
    game, _ = opening(POOL12, 250, seconds=5.0)  # once the 200 are there: build_react_s
    worker = game.copilot.behaviors["auto_worker"]
    rich = list(game.own.values())
    there = snapshot(rich, loop=200, time=5.0, minerals=250, supply=(12, 14))
    assert worker.step_hold(there) == (0, 200)
    react = round(6.0 * 22.4)
    later = snapshot(rich, loop=202 + react, time=12.0, minerals=250, supply=(12, 14))
    assert worker.step_hold(later) is None  # you did not place it: the drones go on
    assert not worker.opening_step(replace(POOL12, item="QUEEN"), there)  # not a structure


def test_no_overlord_from_the_12_pools_minerals() -> None:
    """Z46: at 13/14 before the 12 pool (you made a drone first), the 13 overlord waits for
    the money above the pool's 200 and holds nothing meanwhile (the player would keep a held
    overlord's 100 too: 300 for the pool). The standard 13 overlord before a 17 hatch, and
    the overlord once the pool is placed, as before (Z3)."""
    game, sent = opening(POOL12, 150, (13, 14))
    assert morphs(sent, OVERLORD) == [] and morphs(sent, DRONE) == []
    assert game.copilot.holds == []  # nothing saved for the overlord
    _, sent = opening(POOL12, 300, (13, 14))
    assert morphs(sent, OVERLORD) == [10] and morphs(sent, DRONE) == []  # 300 - 100: the pool's
    hatch = NextStep("HATCHERY", 17, None, 300, 0, 0.0)
    _, sent = opening(hatch, 100, (13, 14))
    assert morphs(sent, OVERLORD) == [10]  # the standard 13 overlord
    game, sent = opening(POOL12, 60, (13, 14), changes=NO_OPENING_HOLD)
    assert [h.who for h in game.copilot.holds] == ["auto_supply"]  # Z3 saves for it, as before
    _, sent = opening(None, 100, (12, 14))  # the pool placed (12 -> 11 -> 12 drones)
    assert morphs(sent, OVERLORD) == [] and morphs(sent, DRONE) == [10, 11]


def first_frame(build: str) -> tuple[Game, list[tuple[int, Any]]]:
    """A Zerg game with a build at its first step (12/14, 50 minerals), the game data's costs."""
    game = zerg({"coach": {"build": build}})
    costs = {"SPAWNINGPOOL": (200, 0), "HATCHERY": (300, 0), "OVERLORD": (100, 0)}
    game.copilot.set_facts(GameFacts(costs=costs))
    game.add(hatchery(), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply, game.loop = 50, (12, 14), 0
    return game, game.tick()[1]


def test_the_first_frame_sees_the_builds_step() -> None:
    """Z46: the coach updates after the behaviors in a step, so on the first frame auto_worker
    saw no build step and made a drone on the 12 pool's money. The pipeline now works out the
    tracker's current step for it (BuildTracker.peek); a standard build's first drone stays."""
    game, sent = first_frame("pool12")
    assert morphs(sent, DRONE) == []
    step = game.copilot.behaviors["auto_worker"].next_step()
    assert step is not None and (step.item, step.minerals, step.at_start) == (
        "SPAWNINGPOOL",
        200,
        True,
    )
    game, sent = first_frame("hgp")  # 13 overlord (auto_supply's), 16 hatch
    assert morphs(sent, DRONE) == [10]
    step = game.copilot.behaviors["auto_worker"].next_step()
    assert step is not None and (step.item, step.at_start) == ("HATCHERY", False)


def test_a_human_larva_morph_pauses_auto_worker() -> None:
    """Z4: you morphed zerglings; the copilot leaves the larva to you for human_pause_s."""
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11, 12))
    game.minerals, game.supply = 1000, (10, 30)
    game.human_command(LINGS, [10])
    _, sent = game.tick()
    assert morphs(sent, DRONE) == []
    pause_loops = round(3.0 * 22.4)
    start = game.loop
    while game.loop - start < pause_loops - 4:
        assert morphs(game.tick()[1], DRONE) == [], game.loop - start
    for _ in range(4):
        sent = game.tick()[1]
        if morphs(sent, DRONE):
            break
    assert morphs(sent, DRONE) == [11, 12]  # 10 carries your zergling order


def test_a_human_move_does_not_pause_it() -> None:
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11))
    game.minerals, game.supply = 1000, (10, 30)
    game.human_command(MOVE, [100], (40.0, 40.0))  # a drone, not a larva morph
    assert morphs(game.tick()[1], DRONE) == [10, 11]


def test_your_group_morph_is_not_replayed_on_a_larva_lease() -> None:
    """Review: your morph of 3 selected larva reached a larva the copilot had just morphed (a
    one-step lease): the lease ends without sending your morph to it again. Since deviation 355
    a group morph (no a-move) takes the larva back, as a morph of it alone does."""
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11, 12))
    game.minerals, game.supply = 50, (10, 30)
    assert morphs(game.tick()[1], DRONE) == [10]
    game.human_command(LINGS, [10, 11, 12])
    _, sent = game.tick()
    assert sent == []  # no zergling morph from the copilot, no new drone (paused: Z4)
    stats = game.copilot.stats
    assert stats.group_orders_kept == 0 and stats.group_order_takebacks == 1
    assert stats.releases["auto_worker"]["human_override"] == 1


def test_a_group_order_on_a_larva_lease_is_not_replayed() -> None:
    """morph_done: an a-move kept through the larva's one-step lease (the lease keeps it) is
    not sent to it at the end: it is an egg now."""
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11, 12))
    game.minerals, game.supply = 50, (10, 30)
    assert morphs(game.tick()[1], DRONE) == [10]
    game.human_command(AbilityId.ATTACK_ATTACK.value, [10, 11, 12], (45.0, 45.0))
    _, sent = game.tick()
    assert [t for t, _ in sent if t == 10] == []
    stats = game.copilot.stats
    assert stats.group_orders_kept == 1 and stats.releases["auto_worker"]["done"] == 1


def test_a_larva_you_just_commanded_is_not_offered() -> None:
    """Review: rule 4 would refuse it every step; another larva is taken instead."""
    game = zerg()
    game.add(hatchery(), *drones(10), *larva(10, 11))
    game.minerals, game.supply = 50, (10, 30)
    game.human_command(AbilityId.SMART.value, [10], (45.0, 45.0))  # e.g. a rally, not a morph
    assert morphs(game.tick()[1], DRONE) == [11]
    assert not [r for r in game.copilot.manager.rejections if r[0] == "auto_worker"]


def test_drones_come_from_a_base_with_room() -> None:
    """A drone hatches at its larva and mines there: a saturated main's larva come last for
    drones (base balancing); an overlord still takes the fullest hatchery's."""
    full = hatchery(assigned_harvesters=16)
    natural = hatchery(5, (80.0, 50.0), assigned_harvesters=2)
    game = zerg()
    game.add(full, natural, *drones(18), *larva(10, 11, 12), *larva(20, near=(80.0, 50.0)))
    game.minerals, game.supply = 50, (18, 40)
    assert morphs(game.tick()[1], DRONE) == [20]
    game = zerg()
    game.add(full, natural, *drones(18), *larva(10, 11, 12), *larva(20, near=(80.0, 50.0)))
    game.minerals, game.supply = 100, (38, 40)  # 2 left: an overlord, no drone money
    assert morphs(game.tick()[1], OVERLORD) == [10]


def test_larva_from_the_fullest_hatchery_first() -> None:
    game = zerg()
    second = hatchery(5, (80.0, 50.0))
    game.add(hatchery(), second, *drones(10), *larva(10), *larva(20, 21, 22, near=(80.0, 50.0)))
    game.minerals, game.supply = 100, (10, 40)
    assert morphs(game.tick()[1], DRONE) == [20, 21]  # 100 minerals: two drones, both there


# ---------------------------------------------------------------- auto_worker: a base running dry

NATURAL: Point = (80.0, 50.0)
MAIN_FIELDS = {900 + i: (56.0, 46.0 + i) for i in range(8)}
NATURAL_FIELDS = {950 + i: (86.0, 46.0 + i) for i in range(8)}


def dry_game(main_each: int, natural: bool = False, changes: dict[str, Any] | None = None) -> Game:
    """A main whose 8 fields have `main_each` left (SC2 still says 16 there), 12 drones mining
    and 3 larva; with `natural`, a full natural (8 x 1500)."""
    game = zerg(changes)
    game.mineral_fields = {**MAIN_FIELDS, **(NATURAL_FIELDS if natural else {})}
    game.mineral_left = {t: main_each for t in MAIN_FIELDS}
    if natural:
        game.mineral_left.update({t: 1500 for t in NATURAL_FIELDS})
        game.add(hatchery(5, NATURAL))
    game.add(hatchery(), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (12, 30)
    return game


# The look-ahead (idle_worker.lookahead_s 120, field_rate_s 1.79): a field loses 215 by then.
MINED_AHEAD = 1.79 * 120


def test_no_drones_for_a_main_running_dry() -> None:
    """Steven, 2026-11-24: "主矿矿快干了, 就把农民拖到副矿, 不用补过多的农民" (Z23): the main
    counts one drone per 250 minerals left in 120 s, not SC2's 16."""
    game = dry_game(300)  # 2400 left now (10 drones' worth), 8 x 85 in 120 s: 3; 12 there
    snap, _ = game.tick()
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.bases.need(snap, snap.own[1]) == 10  # what idle_worker moves by
    assert worker.target(snap) == 3
    assert morphs(game.tick()[1], DRONE) == []
    full = dry_game(1500)
    _, sent = full.tick()
    assert morphs(sent, DRONE) == [10, 11, 12]  # 12 of 16: as before


def test_no_drones_for_fields_that_die_within_the_look_ahead() -> None:
    """Steven, 2026-11-24: "主矿的农民可以少一点, 毕竟快要挖光了" (Z24, deviation 162): four
    fields that two drones each empty within 120 s count no drones, though the main can use
    16 now; the need now would still make 3."""

    def half_dying(changes: dict[str, Any] | None = None) -> Game:
        game = dry_game(1500, changes=changes)
        for tag in list(MAIN_FIELDS)[:4]:
            game.mineral_left[tag] = 200  # < MINED_AHEAD: gone in 120 s
        return game

    game = half_dying()
    snap, sent = game.tick()
    worker = game.copilot.behaviors["auto_worker"]
    hall = snap.own[1]
    assert 200 < MINED_AHEAD < 1500
    assert worker.bases.need(snap, hall) == 16  # 6800 left now
    assert worker.bases.need_ahead(snap, hall) == 8  # 4 fields left then (1285 each)
    assert worker.target(snap) == 8
    assert morphs(sent, DRONE) == []  # 12 there
    now = half_dying({"macro": {"idle_worker": {"lookahead_s": 0.0}}})
    _, sent = now.tick()
    assert morphs(sent, DRONE) == [10, 11, 12]  # the need now (Z23): 12 of 16


def test_the_cap_is_on_what_is_left_in_120_s() -> None:
    """8 x 500 is 16 drones' worth now, 8 x 285 = 2282 in 120 s: 10."""
    game = dry_game(500)
    snap, sent = game.tick()
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.bases.need(snap, snap.own[1]) == 16
    assert worker.target(snap) == 10
    assert morphs(sent, DRONE) == []


def test_drones_for_the_natural_not_for_the_dry_main() -> None:
    game = dry_game(300, natural=True)
    snap, sent = game.tick()
    assert game.copilot.behaviors["auto_worker"].target(snap) == 3 + 16
    assert morphs(sent, DRONE) == [10, 11, 12]  # 12 of 19


def test_a_main_mined_down_wants_no_drones() -> None:
    """Need 0 while SC2 still says 16: not the no-data case (per_base), no drones at all."""
    game = dry_game(0)
    snap, sent = game.tick()
    assert game.copilot.behaviors["auto_worker"].target(snap) == 0
    assert morphs(sent, DRONE) == []


def test_no_fallback_to_16_once_the_fields_are_gone() -> None:
    """SC2 says 0 for a base whose fields are gone (scenario mineout): with any mineral field
    known that is the game's number, not the tests' no-data case (as the shared auto_worker,
    775ebac). Only with no field known at all, per_base."""
    game = zerg()
    game.mineral_fields = dict(NATURAL_FIELDS)  # far from the main: none of them its
    game.mineral_left = {t: 1500 for t in NATURAL_FIELDS}
    game.add(hatchery(ideal_harvesters=0), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (12, 30)
    snap, sent = game.tick()
    assert game.copilot.behaviors["auto_worker"].target(snap) == 0
    assert morphs(sent, DRONE) == []
    blind = zerg()
    blind.mineral_fields = {}
    blind.add(hatchery(ideal_harvesters=0), *drones(12), *larva(10, 11, 12))
    blind.minerals, blind.supply = 500, (12, 30)
    snap, sent = blind.tick()
    assert blind.copilot.behaviors["auto_worker"].target(snap) == 16  # per_base
    assert morphs(sent, DRONE) == [10, 11, 12]


def natural_building(progress: float, changes: dict[str, Any] | None = None) -> Game:
    """A full main (16 drones there) and a natural being built (`progress`; SC2 says 0 for it)
    with its 8 fields full; 3 larva, no pool."""
    game = zerg(changes)
    game.mineral_fields = {**MAIN_FIELDS, **NATURAL_FIELDS}
    game.mineral_left = {t: 1500 for t in (*MAIN_FIELDS, *NATURAL_FIELDS)}
    natural = hatchery(5, NATURAL, build_progress=progress, ideal_harvesters=0)
    game.add(hatchery(), natural, *drones(16), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (16, 30)
    return game


def test_a_hatchery_being_built_counts_in_the_drone_target() -> None:
    """Z37 (value 2026-11-26: the drones stayed at 19 from 1:50 to 2:15, 155 to 525 minerals
    banked, while the natural was being built): a hatchery done within idle_worker.lookahead_s
    (120 s) counts 2 drones a field it will have; they mine at home until it is done."""
    game = natural_building(0.1)  # no game data in the tests: it counts as done
    snap, sent = game.tick()
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.target(snap) == 16 + 16
    assert morphs(sent, DRONE) == [10, 11, 12]
    off = natural_building(0.1, {"macro": {"auto_worker": {"count_building": False}}})
    snap, sent = off.tick()
    assert off.copilot.behaviors["auto_worker"].target(snap) == 16  # finished ones only
    assert morphs(sent, DRONE) == []


def test_a_hatchery_done_after_the_look_ahead_does_not_count_yet() -> None:
    """The build time is the game data's (the shared auto_worker's `build_time`, the coach's
    GameFacts); here 300 s, so at half done 150 s are left (> 120 s): not yet; at 0.7 done,
    90 s: it counts."""
    for progress, target in ((0.5, 16), (0.7, 32)):
        game = natural_building(progress)
        worker = game.copilot.behaviors["auto_worker"]
        worker.build_time = lambda name: 300.0 if name == "HATCHERY" else None
        snap, _ = game.tick()
        assert worker.target(snap) == target, progress


def extractor_building(changes: dict[str, Any] | None = None) -> Game:
    """A main whose 16th drone became an extractor (15 drones; SC2's worker supply counts 15
    too: the drone is gone from both), the extractor being built (SC2 says 0 for it); 3 larva,
    no pool."""
    game = zerg(changes)
    game.mineral_fields = dict(MAIN_FIELDS)
    game.mineral_left = {t: 1500 for t in MAIN_FIELDS}
    extractor = unit(
        7, "EXTRACTOR", (44.0, 50.0), is_structure=True, build_progress=0.2, ideal_harvesters=0
    )
    game.add(hatchery(), extractor, *drones(15), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (15, 30)
    game.supply_workers = 15
    return game


def test_an_extractor_being_built_counts_in_the_drone_target() -> None:
    """Deviation 212 for Zerg: the drone that became the extractor is not counted (it is gone)
    and the extractor is the unit being built, at what auto_gas will put on it: 16 + 3, so the
    larva make the drone it took and the three for its gas while it is built. Before (and with
    count_gas_building off): only the drone it took, the three once it was done."""
    game = extractor_building()
    snap, sent = game.tick()
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.target(snap) == 16 + 3
    assert morphs(sent, DRONE) == [10, 11, 12]
    assert worker.worker_count(snap) == 15 + 3  # the 15 there and the 3 just sent
    off = extractor_building({"macro": {"auto_worker": {"count_gas_building": False}}})
    snap, sent = off.tick()
    assert off.copilot.behaviors["auto_worker"].target(snap) == 16
    assert len(morphs(sent, DRONE)) == 1


def test_the_hatchery_build_time_comes_from_the_game_data() -> None:
    """Rule 3: a hatchery's build time (game loops) from the game data, once; none: 0, so a
    hatchery being built counts as done."""
    data = {UnitTypeId.HATCHERY.value: SimpleNamespace(cost=SimpleNamespace(time=1600))}
    bot = SimpleNamespace(game_data=SimpleNamespace(units=data))
    larva_ = Larva()
    larva_.read_game_data(bot)
    assert larva_.hatch_build_s == pytest.approx(1600 / 22.4)
    building = unit(5, "HATCHERY", NATURAL, is_structure=True, build_progress=0.5)
    assert larva_.remaining_s(building) == pytest.approx(800 / 22.4)
    larva_.read_game_data(SimpleNamespace())  # read once: not again
    assert larva_.hatch_build_s == pytest.approx(1600 / 22.4)
    blind = Larva()
    blind.read_game_data(SimpleNamespace())  # no game data
    assert blind.hatch_build_s == 0.0 and blind.remaining_s(building) == 0.0


# ---------------------------------------------------------------- auto_supply: overlords


def test_an_overlord_from_larva_at_13() -> None:
    """Z3: 13/14 is the standard 13 overlord (early_supply_left 1)."""
    game = zerg()
    game.add(hatchery(), *drones(12), *larva(10, 11, 12))
    game.minerals, game.supply = 100, (12, 14)
    assert morphs(game.tick()[1], OVERLORD) == []  # 2 left: a drone first
    game = zerg()
    game.add(hatchery(), *drones(13), *larva(10, 11, 12))
    game.minerals, game.supply = 100, (13, 14)
    _, sent = game.tick()
    assert morphs(sent, OVERLORD) == [10] and morphs(sent, DRONE) == []
    command = next(c for t, c in sent if t == 10)
    assert command.target_point is None and command.target_tag is None
    for _ in range(3):  # one at a time in the opening: it is on the way
        assert morphs(game.tick()[1], OVERLORD) == []


def test_an_overlord_egg_is_on_the_way() -> None:
    game = zerg()
    game.add(hatchery(), *drones(13), egg(40, OVERLORD), *larva(10, 11))
    game.minerals, game.supply = 300, (13, 14)
    _, sent = game.tick()
    assert morphs(sent, OVERLORD) == [] and morphs(sent, DRONE) == [10]


def test_it_saves_for_the_overlord() -> None:
    """The overlord's minerals are held as they come in: no drone spends them first."""
    game = zerg()
    game.add(hatchery(), *drones(13), *larva(10, 11, 12))
    game.supply = (13, 14)
    game.minerals = 80
    _, sent = game.tick()
    assert sent == []  # no overlord yet (80) and no drone (the 80 are held)
    game.minerals = 160
    _, sent = game.tick()
    assert morphs(sent, OVERLORD) == [10] and morphs(sent, DRONE) == [11]  # 100 + 50 of 160


def test_one_larva_goes_to_the_overlord() -> None:
    game = zerg()
    game.add(hatchery(), *drones(13), *larva(10))
    game.minerals, game.supply = 500, (13, 14)
    _, sent = game.tick()
    assert morphs(sent, OVERLORD) == [10] and morphs(sent, DRONE) == []
    rejected = game.copilot.manager.rejections
    assert not any(b == "auto_worker" for b, _ in rejected)  # it was never offered


def test_after_the_opening_it_keeps_ahead() -> None:
    game = zerg()
    game.add(hatchery(), *drones(16), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (40, 44)  # cap >= 31: 4 left <= 6
    assert morphs(game.tick()[1], OVERLORD) == [10]
    assert morphs(game.tick()[1], OVERLORD) == []  # 4 + 8 on the way > 6


def overlord_at(
    supply: tuple[int, int], tags: tuple[int, ...] = (10, 11, 12), **kw: Any
) -> list[int]:
    game = zerg(kw.get("changes"))
    game.add(hatchery(), *kw.get("more", ()), *drones(16), *larva(*tags))
    game.minerals, game.supply = 500, supply
    return morphs(game.tick()[1], OVERLORD)


def test_before_the_pool_an_overlord_waits_until_the_larva_could_fill_it() -> None:
    """Z38 (value seed 1, 2026-11-26: the 2nd overlord at 16/22, 0:35, and the natural 8 s
    later than with the copilot off): before a pool, larva can only be drones (1 supply) or
    overlords, so in lead_s (25 s) the supply can rise by the idle larva but the overlord's,
    plus a hatchery's next 3 (one every 11 s): 2 + 3 = 5 with 3 idle. The 19 overlord stays."""
    assert overlord_at((16, 22)) == []  # 6 left > 5
    assert overlord_at((17, 22)) == [10]  # 5 <= 5
    assert overlord_at((19, 22), (10,)) == [10]  # one larva: 0 + 3 >= 3
    assert overlord_at((13, 14), (10,)) == [10]  # the 13 overlord as before (Z3)
    off = {"races": {"zerg": {"larva": {"overlord_bound": False}}}}
    assert overlord_at((16, 22), changes=off) == [10]  # Z3's rule alone
    # a pool (queens and units can take the supply): Z3's rule alone. Only the first overlord
    # waits for 1 supply left; at cap 22 the rate rule applies (late_supply_left 6), not the
    # opening's one-at-a-time at 1 left
    assert overlord_at((16, 22), more=(pool(),)) == [10]


def test_a_hatchery_being_built_adds_its_larva_from_when_it_is_done() -> None:
    """Z38: a hatchery being built adds natural larva only for the part of lead_s after it is
    done (the game data's build time): 7 s left, 18 s of 25: 2 more."""
    game = zerg()
    natural = hatchery(5, NATURAL, build_progress=0.9, ideal_harvesters=0)
    game.add(hatchery(), natural, *drones(16), *larva(10, 11, 12))
    game.minerals, game.supply = 500, (16, 22)
    supply = game.copilot.behaviors["auto_supply"]
    supply.larva.hatch_build_s = 70.0
    snap, _ = game.tick()
    assert supply.larva_room(snap) == 2 + 3 + 2
    supply.larva.hatch_build_s = 300.0  # 30 s left: none within lead_s
    assert supply.larva_room(snap) == 2 + 3


def test_no_larva_no_overlord() -> None:
    game = zerg()
    game.add(hatchery(), *drones(13))
    game.minerals, game.supply = 500, (13, 14)
    assert game.tick()[1] == []


def test_morphs_just_sent_count_until_seen() -> None:
    tracker = _Morphs(DRONE)
    tracker.sent(10, 100)
    bare = snapshot(larva(10), loop=102)
    assert tracker.coming(bare) == 1  # sent, the observation does not show it yet
    shown = snapshot([egg(10, DRONE)], loop=104)
    assert tracker.coming(shown) == 1  # the egg, not twice
    tracker.sent(11, 100)
    assert tracker.coming(snapshot(larva(11), loop=100 + 46)) == 0  # 2 s: given up


def test_larva_claims_last_one_step() -> None:
    pool_ = Larva()
    snap = snapshot([hatchery(), *larva(10, 11)], loop=100)
    pool_.claim(snap, 10)
    assert [u.tag for u in pool_.free(snap, frozenset({"HATCHERY"}))] == [11]
    later = snapshot([hatchery(), *larva(10, 11)], loop=102)
    assert [u.tag for u in pool_.free(later, frozenset({"HATCHERY"}))] == [10, 11]


# ---------------------------------------------------------------- auto_inject


def inject_game(*units: UnitView) -> Game:
    game = zerg()
    game.add(*units)
    game.minerals, game.supply = 0, (20, 30)  # nothing else to do
    return game


def injects(sent: list[tuple[int, Any]]) -> list[tuple[int, int | None]]:
    return sorted((t, c.target_tag) for t, c in sent if c.ability_id == INJECT)


def test_an_idle_queen_injects_her_hatchery() -> None:
    game = inject_game(hatchery(), queen())
    _, sent = game.tick()
    assert injects(sent) == [(30, 1)]
    assert game.copilot.manager.leases[30].behavior == "auto_inject"
    assert injects(game.tick()[1]) == []  # sent once
    game.own[1] = hatchery(buffs=frozenset({INJECT_BUFF}))  # it landed
    game.tick()
    assert 30 not in game.copilot.manager.leases
    assert game.copilot.stats.releases["auto_inject"]["done"] == 1


def test_the_lease_ends_when_the_cast_is_done() -> None:
    game = inject_game(hatchery(), queen())
    game.tick()
    game.tick()  # the queen shows the inject order
    assert game.own[30].orders[0].ability_id == INJECT
    game.own[30] = queen(energy=25.0)  # cast: no order (the buff shows a little later)
    snap, _ = game.tick()
    assert 30 not in game.copilot.manager.leases
    inject = game.copilot.behaviors["auto_inject"]
    assert 1 in inject.injecting(snap)  # type: ignore[attr-defined]
    assert inject.find_triggers(snap) == []  # just sent: no second inject before the buff


def test_your_group_amove_keeps_the_inject() -> None:
    """Steven's "No, keep helping" (since deviation 355 for an a-move on the ground): an
    a-move of the walking queen with two zerglings keeps the lease, the inject is sent again,
    and she follows your a-move once it lands."""
    lings = [unit(40, "ZERGLING", (54.0, 50.0)), unit(41, "ZERGLING", (54.0, 51.0))]
    game = inject_game(hatchery(), queen(), *lings)
    game.tick()
    game.tick()
    game.human_command(AMOVE, [30, 40, 41], (40.0, 40.0))
    _, sent = game.tick()
    assert injects(sent) == [(30, 1)]  # sent again
    stats = game.copilot.stats
    assert stats.group_orders_kept == 1 and stats.group_order_reasserts == 1
    assert game.copilot.manager.leases[30].behavior == "auto_inject"
    game.own[1] = hatchery(buffs=frozenset({INJECT_BUFF}))  # it landed
    _, sent = game.tick()
    assert 30 not in game.copilot.manager.leases
    assert [(c.ability_id, c.target_point) for t, c in sent if t == 30] == [(AMOVE, (40.0, 40.0))]
    assert stats.releases["auto_inject"].get("human_override", 0) == 0


def test_your_group_move_takes_the_inject_queen_back() -> None:
    """Deviation 355 (Steven, 2026-12-17, "Right-click gives back"): a box-move of the walking
    queen with two zerglings is his, as a move of her alone: no inject sent again, nothing
    restored, hers for human_cooldown_s."""
    lings = [unit(40, "ZERGLING", (54.0, 50.0)), unit(41, "ZERGLING", (54.0, 51.0))]
    game = inject_game(hatchery(), queen(), *lings)
    game.tick()
    game.tick()
    game.human_command(MOVE, [30, 40, 41], (40.0, 40.0))
    _, sent = game.tick()
    assert injects(sent) == [] and 30 not in game.copilot.manager.leases
    stats = game.copilot.stats
    assert stats.releases["auto_inject"]["human_override"] == 1
    assert stats.group_order_takebacks == 1 and stats.group_orders_kept == 0
    for _ in range(4):
        _, sent = game.tick()
        assert injects(sent) == [] and 30 not in game.copilot.manager.leases


def test_a_new_inject_lease_does_not_trust_an_old_order() -> None:
    """Review: a queen taken back keeps her "order seen"; her next lease must not end at once
    when the observation is a step late."""
    game = inject_game(hatchery(), queen())
    game.tick()
    game.tick()  # her inject order shows
    game.human_command(MOVE, [30], (40.0, 40.0))
    game.tick()  # taken back
    game.own[30] = queen()  # idle again
    for _ in range(40):  # human cooldown and quiet time, then a new lease
        _, sent = game.tick()
        if injects(sent):
            break
    assert injects(sent) == [(30, 1)]
    game.own[30] = queen()  # the observation does not show the new order yet
    game.tick()
    assert game.copilot.manager.leases[30].behavior == "auto_inject"


def test_no_inject_without_a_reason() -> None:
    cases = [
        (hatchery(buffs=frozenset({INJECT_BUFF})), queen()),  # injected already
        (hatchery(), queen(energy=24.0)),  # not enough energy
        (hatchery(), queen(orders=(order(MOVE, (40.0, 40.0)),))),  # busy with your order
        (hatchery(), queen(pos=(65.0, 50.0))),  # 15 away: not her hatchery
        (hatchery(build_progress=0.5), queen()),  # not finished
    ]
    for hall, q in cases:
        game = inject_game(hall, q)
        assert injects(game.tick()[1]) == [], (hall, q)


def test_one_queen_per_hatchery_nearest_first() -> None:
    game = inject_game(hatchery(), queen(30, (53.0, 50.0)), queen(31, (52.0, 50.0)))
    assert injects(game.tick()[1]) == [(31, 1)]
    second = hatchery(5, (60.0, 50.0))
    game = inject_game(hatchery(), second, queen(30, (58.0, 50.0)), queen(31, (52.0, 50.0)))
    assert injects(game.tick()[1]) == [(30, 5), (31, 1)]


def test_a_queen_already_on_her_way_is_enough() -> None:
    walking = queen(31, orders=(order(INJECT, target=1),))
    game = inject_game(hatchery(), walking, queen(30))
    assert injects(game.tick()[1]) == []


def test_you_take_the_queen_back() -> None:
    game = inject_game(hatchery(), queen())
    game.tick()
    game.tick()
    game.human_command(MOVE, [30], (40.0, 40.0))
    game.tick()
    assert 30 not in game.copilot.manager.leases
    assert game.copilot.stats.releases["auto_inject"]["human_override"] == 1
    game.own[30] = queen(pos=(53.0, 50.0))  # idle again, at once
    for _ in range(10):  # 3 s cooldown and quiet time: not taken again
        assert injects(game.tick()[1]) == []


def test_inject_modes() -> None:
    for mode in ("off", "remind"):
        game = inject_game(hatchery(), queen())
        game.chat = [f"!inject {mode}"]
        _, sent = game.tick()
        assert injects(sent) == []
        for _ in range(5):
            assert injects(game.tick()[1]) == []
        assert len(game.speaker.lines) == 1  # only the mode change: the coach says "注卵"


# ---------------------------------------------------------------- idle_worker: the shared one


def test_an_idle_drone_goes_to_mine() -> None:
    game = zerg()
    game.add(hatchery(assigned_harvesters=12))
    game.minerals, game.supply = 0, (12, 30)
    game.tick()
    game.add(unit(200, "DRONE", (52.0, 50.0)))  # a new drone out of its egg, idle
    _, sent = game.tick()
    assert [(t, c.ability_id, c.target_tag) for t, c in sent] == [(200, GATHER, MINERAL)]
