"""Tell you first, then do it (Steven, 2026-11-24; docs/races/zerg.md, Z22): TellFirst
(copilot/races/zerg_tell.py) on its own, and auto_queens with the Zerg coach in the fake game
played as Zerg: the line once, your turn with the money there, then the copilot; a queen order
the game refused for money; the queen's price from the game data.

The fake game has no bot_query: a test links the coach to auto_queens' TellFirst itself.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fakes import Game, config, snapshot, unit
from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from copilot.config import deep_merge, seconds_to_loops
from copilot.races.zerg_queens import TRAIN_QUEEN
from copilot.races.zerg_tell import GAP_LOOPS, TellFirst
from copilot.snapshot import ObservedError, Point, UnitView
from copilot.telemetry.summary import format_summary

DRONE = AbilityId.LARVATRAIN_DRONE.value
GATHER = AbilityId.HARVEST_GATHER_DRONE.value
HALL: Point = (50.0, 50.0)
MINERAL = 900
LINE = ("补女王", False)


def snap_at(loop: int) -> Any:
    return snapshot([], loop=loop)


# ---------------------------------------------------------------- TellFirst


def test_an_occasion_says_the_line_once_then_gives_you_your_turn() -> None:
    tell = TellFirst("queens_short", wait_s=5.0, cooldown_s=30.0)
    wait = seconds_to_loops(5.0)
    tell.update(snap_at(100), 0, True)
    tell.short(snap_at(100), 0)
    assert tell.turn(snap_at(100), money=False)  # asked: nothing ordered in this step
    assert tell.take(snap_at(100)) == "queens_short"
    assert tell.take(snap_at(100)) is None  # once
    for loop in (102, 104, 106):  # no money yet: still yours
        tell.update(snap_at(loop), 0, True)
        tell.short(snap_at(loop), 0)  # an open occasion: no new line
        assert tell.take(snap_at(loop)) is None
        assert tell.turn(snap_at(loop), money=False)
    assert tell.turn(snap_at(108), money=True)  # the money: wait_s from now
    assert tell.turn(snap_at(108 + wait - 2), money=True)
    assert not tell.turn(snap_at(108 + wait), money=True)
    tell.ordered()
    assert not tell.open
    assert tell.report() == {"told": 1, "player": 0, "copilot": 1, "untold": 0}


def test_your_own_one_in_your_turn_ends_the_occasion() -> None:
    tell = TellFirst("queens_short", wait_s=5.0, cooldown_s=30.0)
    tell.update(snap_at(100), 2, True)
    tell.short(snap_at(100), 2)
    tell.take(snap_at(100))
    tell.update(snap_at(110), 2, True)
    assert tell.turn(snap_at(110), money=True)
    tell.update(snap_at(112), 3, True)  # yours: the count went up
    assert not tell.open and not tell.turn(snap_at(112), money=True)
    assert tell.report()["player"] == 1


def test_one_that_died_in_the_occasion_does_not_hide_yours() -> None:
    tell = TellFirst("queens_short", wait_s=5.0, cooldown_s=30.0)
    tell.update(snap_at(100), 2, True)
    tell.short(snap_at(100), 2)
    tell.take(snap_at(100))
    tell.update(snap_at(102), 1, True)  # one died
    tell.update(snap_at(104), 2, True)  # yours
    assert tell.report()["player"] == 1


def test_no_line_no_turn() -> None:
    """The cooldown, or no coach to say it: the behavior acts as before."""
    tell = TellFirst("queens_short", wait_s=5.0, cooldown_s=30.0)
    tell.update(snap_at(100), 0, True)
    tell.short(snap_at(100), 0)  # nobody takes the line in this step
    tell.update(snap_at(102), 0, True)
    assert not tell.turn(snap_at(102), money=True)
    assert tell.untold == 1
    tell.ordered()
    # a line said, then another occasion within cooldown_s: not said, no turn
    tell.short(snap_at(200), 0)
    assert tell.take(snap_at(200)) == "queens_short"
    tell.ordered()
    tell.short(snap_at(300), 1)
    assert tell.take(snap_at(300)) is None
    assert not tell.turn(snap_at(302), money=True)
    assert tell.report() == {"told": 1, "player": 0, "copilot": 1, "untold": 2}


def test_not_wanted_or_not_looked_at_ends_the_occasion() -> None:
    tell = TellFirst("queens_short", wait_s=5.0, cooldown_s=0.0)
    tell.update(snap_at(100), 0, True)
    tell.short(snap_at(100), 0)
    tell.take(snap_at(100))
    tell.update(snap_at(102), 0, False)  # no hatchery free for it
    assert not tell.open
    tell.short(snap_at(104), 0)
    tell.take(snap_at(104))
    tell.update(snap_at(104 + GAP_LOOPS + 2), 1, True)  # the mode left auto meanwhile
    assert not tell.open and tell.report()["player"] == 0


def test_wait_zero_is_off() -> None:
    tell = TellFirst("queens_short", wait_s=0.0, cooldown_s=30.0)
    tell.short(snap_at(100), 0)
    assert not tell.open and tell.take(snap_at(100)) is None
    assert not tell.turn(snap_at(100), money=False)


# ---------------------------------------------------------------- auto_queens with the coach


def hatchery(tag: int = 1, pos: Point = HALL, **kw: Any) -> UnitView:
    kw.setdefault("ideal_harvesters", 16)
    return unit(tag, "HATCHERY", pos, is_structure=True, radius=2.75, **kw)


def pool(tag: int = 2) -> UnitView:
    return unit(tag, "SPAWNINGPOOL", (44.0, 56.0), is_structure=True, radius=1.8)


def queen(tag: int, pos: Point) -> UnitView:
    return unit(tag, "QUEEN", pos, energy=25.0)


def tell_game(
    *units: UnitView, minerals: int = 100, changes: dict[str, Any] | None = None
) -> tuple[Game, Any]:
    """One hatchery and a pool (3 queens wanted), the coach linked to auto_queens' tell."""
    game = Game(config(deep_merge({"game": {"race": "zerg"}}, changes or {})))
    game.mineral_fields = {MINERAL: (44.0, 50.0)}
    game.supply = (20, 30)
    game.add(hatchery(), pool(), *units)
    game.minerals = minerals
    queens = game.copilot.behaviors["auto_queens"]
    game.copilot.coach.tellers = [queens.tell]
    return game, queens


def trained(sent: list[tuple[int, Any]]) -> list[int]:
    return sorted(t for t, c in sent if c.ability_id == TRAIN_QUEEN)


def ticks_for(game: Game, seconds: float) -> int:
    return seconds_to_loops(seconds) // game.step_loops + 1


def tick_with_errors(game: Game, *errors: ObservedError) -> tuple[Any, list[tuple[int, Any]]]:
    """One step whose observation carries these refusals (the fake game has none) and, as in
    the game, no echo of the refused commands."""
    refused = {e.unit_tag for e in errors}
    game._echoes = [e for e in game._echoes if not set(e.unit_tags) & refused]
    step = game.copilot.step
    game.copilot.step = lambda snap, hotkeys=(): step(replace(snap, errors=errors), hotkeys)  # type: ignore[method-assign]
    try:
        return game.tick()
    finally:
        del game.copilot.step  # type: ignore[method-assign]


def first_trained(game: Game, ticks: int) -> int | None:
    """The tick (from 0) a queen was ordered in, within `ticks`."""
    for i in range(ticks):
        if trained(game.tick()[1]):
            return i
    return None


def test_cannot_pay_tells_you_first_then_trains_after_your_turn() -> None:
    game, queens = tell_game(minerals=100)
    assert trained(game.tick()[1]) == []
    assert game.speaker.lines.count(LINE) == 1
    for _ in range(ticks_for(game, 8.0)):  # no money: yours, however long
        assert trained(game.tick()[1]) == []
    game.minerals = 200  # the money: tell_first_s with it, then the copilot
    turn = ticks_for(game, queens.queens_cfg.tell_first_s)
    at = first_trained(game, turn + 3)
    assert at is not None and turn - 2 <= at <= turn
    assert game.speaker.lines.count(LINE) == 1
    assert queens.tell.report() == {"told": 1, "player": 0, "copilot": 1, "untold": 0}


def test_your_turn_keeps_the_money_from_the_drones() -> None:
    """A creep queen is not saved for (Z3): before the money the drones go; in your turn with
    the money there, they wait for you."""
    larva = [unit(t, "LARVA", (50.0 + 0.1 * i, 48.0)) for i, t in enumerate((10, 11, 12))]
    mining = (unit(100 + i, "DRONE", (46.0, 50.0)) for i in range(12))
    game, _ = tell_game(queen(30, (53.0, 50.0)), *larva, *mining, minerals=100)
    _, sent = game.tick()  # told; 100 is not a queen's
    assert DRONE in [c.ability_id for _, c in sent]
    game.minerals = 200
    for _ in range(3):
        _, sent = game.tick()
        assert DRONE not in [c.ability_id for _, c in sent] and trained(sent) == []


def test_a_queen_you_start_in_your_turn_ends_it() -> None:
    game, queens = tell_game(minerals=100)
    game.tick()
    game.minerals = 200
    game.tick()
    game.human_command(TRAIN_QUEEN, [1])  # yours: the hatchery carries the order
    for _ in range(ticks_for(game, 10.0)):
        assert trained(game.tick()[1]) == []
    assert queens.tell.report()["player"] == 1 and queens.tell.report()["copilot"] == 0
    assert queens.sent == 0


def test_an_order_refused_for_money_tells_you_first() -> None:
    """zerg_build on try-all 2026-11-24: NotEnoughMinerals for a queen (you spent the money in
    the same step). Not counted as coming; the line; your turn; then the copilot."""
    game, queens = tell_game(minerals=500)
    assert trained(game.tick()[1]) == [1]  # the money is there: no occasion, it trains
    assert game.speaker.lines.count(LINE) == 0
    game.own[1] = hatchery()  # refused: it never trained
    game.minerals = 120
    _, sent = tick_with_errors(game, ObservedError(1, TRAIN_QUEEN, "NotEnoughMinerals"))
    assert trained(sent) == []
    assert queens.refused == {"NotEnoughMinerals": 1}
    assert queens.count(snapshot(game.own.values(), loop=game.loop)) == 0
    assert game.speaker.lines.count(LINE) == 1
    game.minerals = 500
    turn = ticks_for(game, queens.queens_cfg.tell_first_s)
    at = first_trained(game, turn + 3)
    assert at is not None and at >= turn - 2
    report = game.copilot.summary()["reports"]["auto_queens"]
    assert report["refused"] == {"NotEnoughMinerals": 1} and report["trained"] == 1
    assert report["tell_first"]["copilot"] == 1
    assert "1 refused by the game" in format_summary(game.copilot.summary())


def test_another_refusal_is_not_counted_as_a_queen_and_says_nothing() -> None:
    game, queens = tell_game(minerals=500)
    game.tick()
    game.own[1] = hatchery()
    tick_with_errors(game, ObservedError(1, TRAIN_QUEEN, "NotEnoughFood"))
    assert queens.refused == {"NotEnoughFood": 1}
    assert game.speaker.lines.count(LINE) == 0
    # your own hatchery's refusal (not one the copilot just ordered) is not counted
    tick_with_errors(game, ObservedError(1, TRAIN_QUEEN, "NotEnoughMinerals"))
    assert queens.refused == {"NotEnoughFood": 1}


def test_tell_first_off_trains_as_soon_as_it_can_pay() -> None:
    off = {"races": {"zerg": {"auto_queens": {"tell_first_s": 0}}}}
    game, _ = tell_game(minerals=100, changes=off)
    game.tick()
    game.minerals = 200
    assert trained(game.tick()[1]) == [1]
    assert game.speaker.lines.count(LINE) == 0


def test_with_the_coach_off_it_trains_as_soon_as_it_can_pay() -> None:
    game, queens = tell_game(minerals=100, changes={"coach": {"enabled": False}})
    game.tick()
    game.minerals = 200
    assert first_trained(game, 3) is not None
    assert game.speaker.lines.count(LINE) == 0 and queens.tell.untold == 1


def test_the_line_keeps_its_cooldown() -> None:
    """Once told, the next shortfall within remind_cooldown_s gets no line and no turn."""
    game, _ = tell_game(minerals=100)
    game.tick()
    game.minerals = 200
    assert first_trained(game, ticks_for(game, 6.0)) is not None
    game.own[1] = hatchery()  # her egg is out of the picture: train the next
    game.add(queen(30, (53.0, 50.0)))
    game.minerals = 100
    game.tick()
    game.minerals = 200
    assert first_trained(game, ticks_for(game, 1.5)) is not None  # the lease cooldown, no turn
    assert game.speaker.lines.count(LINE) == 1


# ---------------------------------------------------------------- the price


def test_the_price_comes_from_the_game_data() -> None:
    _, queens = tell_game()
    assert (queens.cost, queens.cost_from) == (175, "config")
    bot = SimpleNamespace(
        calculate_cost=lambda _t: SimpleNamespace(minerals=200, vespene=0),
        calculate_supply_cost=lambda _t: 3.0,
    )
    asyncio.run(queens.bot_query(bot))
    assert (queens.cost, queens.supply_cost, queens.cost_from) == (200, 3.0, "game data")
    asyncio.run(queens.bot_query(SimpleNamespace()))  # once: not asked again
    assert queens.cost == 200

    def no_data(_t: Any) -> Any:
        raise KeyError("no data")

    _, plain = tell_game()
    asyncio.run(plain.bot_query(SimpleNamespace(calculate_cost=no_data)))
    assert (plain.cost, plain.cost_from) == (175, "config (no game data)")


def test_the_coach_finds_the_behaviors_tell_once() -> None:
    game, queens = tell_game()
    coach = game.copilot.coach
    coach.tellers = []
    bot = SimpleNamespace(
        copilot=game.copilot,
        start_location=Point2((50.0, 50.0)),
        enemy_start_locations=[Point2((150.0, 50.0))],
        expansion_locations_list=[],
        state=SimpleNamespace(game_loop=0),
        enemy_structures=[],
    )
    asyncio.run(coach.bot_query(bot))
    asyncio.run(coach.bot_query(bot))
    assert coach.tellers == [queens.tell]


def test_an_order_the_game_dropped_tells_you_first() -> None:
    """zerg_tell run 2: you spent the money in the same step; SC2 answered Success and dropped
    the order with no error. Not shown on its hatchery within DROPPED_S: dropped, as refused."""
    game, queens = tell_game(minerals=500)
    assert trained(game.tick()[1]) == [1]
    game._echoes = []  # it never echoes
    game.own[1] = hatchery()  # and the hatchery never carries it
    game.minerals = 120
    for _ in range(ticks_for(game, 0.5)):
        assert trained(game.tick()[1]) == []  # not offered again while it may still show
    for _ in range(ticks_for(game, 1.0)):
        game.tick()
    assert queens.refused == {"dropped": 1}
    assert game.speaker.lines.count(LINE) == 1


def test_a_hatchery_you_commanded_meanwhile_is_not_a_drop() -> None:
    game, queens = tell_game(minerals=500)
    game.tick()
    game._echoes = []
    game.own[1] = hatchery()
    game.human_command(AbilityId.RALLY_HATCHERY_UNITS.value, [1], (40.0, 40.0))
    game.own[1] = hatchery()
    for _ in range(ticks_for(game, 1.5)):
        game.tick()
    assert queens.refused == {} and game.speaker.lines.count(LINE) == 0
