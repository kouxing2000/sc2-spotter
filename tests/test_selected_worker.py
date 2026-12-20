"""A worker the player has selected is the player's (lease.leave_selected_workers).

In a 2v4 game the probe that had just placed the player's building went idle, still selected, and
idle_worker sent it back to mining: a command to a unit the player has selected resets its command
card, so the build menu the player had open (B or V) closed before a building was chosen. The rule
lives in the lease manager (LeaseManager.leaves); the macro behaviors pick another worker; army
units are not touched by it; the scout key still takes the player's selection."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from fakes import (
    ONLY_GAS,
    Game,
    base_game,
    cc,
    config,
    enemy,
    gas_orders,
    observed,
    order,
    scv,
    snapshot,
    unit,
)
from sc2.ids.ability_id import AbilityId

from copilot.config import Config, seconds_to_loops
from copilot.lease.models import Command
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.base import MacroBase
from copilot.snapshot import OrderView
from copilot.telemetry.recorder import game_summary
from copilot.telemetry.summary import format_summary

GATHER = AbilityId.HARVEST_GATHER_SCV.value
DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
MOVE = AbilityId.MOVE_MOVE.value
AMOVE = AbilityId.ATTACK_ATTACK.value
GROUP_POINT = (45.0, 40.0)
MINERALS = {900: (25.0, 30.0), 901: (25.0, 32.0)}
OFF = {"mode": "off"}
MACRO_OFF = {k: OFF for k in ("idle_worker", "auto_repair", "auto_supply", "auto_worker")}


def cfg(macro: dict[str, Any] | None = None, leave: bool = True) -> Config:
    """The macro behaviors off but `macro`; lease.leave_selected_workers `leave`."""
    return config(
        {"macro": {**MACRO_OFF, **(macro or {})}, "lease": {"leave_selected_workers": leave}}
    )


def idle_game(leave: bool = True) -> Game:
    """idle_worker alone: a CC and two idle SCVs, SCV 1 selected (the player's: the player just
    placed a building with it and is choosing the next)."""
    game = Game(cfg({"idle_worker": {"mode": "auto"}}, leave=leave))
    game.mineral_fields = MINERALS
    game.add(cc(), scv(1), scv(2, (33.0, 32.0)))
    game.selected = {1}
    return game


def run(game: Game, seconds: float) -> list[tuple[int, Command]]:
    sent: list[tuple[int, Command]] = []
    end = game.loop + seconds_to_loops(seconds)
    while game.loop < end:
        sent += game.tick()[1]
    return sent


def tags(sent: list[tuple[int, Command]]) -> set[int]:
    return {tag for tag, _ in sent}


# ---------------------------------------------------------------- idle_worker


def test_a_selected_idle_scv_is_left_until_the_player_selects_something_else() -> None:
    game = idle_game()
    idle_s = game.cfg.macro.idle_worker.idle_s
    sent = run(game, idle_s + 1.0)
    assert 2 in tags(sent) and 1 not in tags(sent)  # the other one goes to mine
    assert 1 not in game.copilot.manager.leases
    (left,) = game.telemetry.of("selected_worker_left")
    assert (left["tag"], left["behavior"], left["unit_type"]) == (1, "idle_worker", "SCV")
    game.selected = set()  # the player clicks something else
    _, sent = game.tick()
    assert [(t, c.ability_id) for t, c in sent] == [(1, GATHER)]  # at once: idle long enough
    (free,) = game.telemetry.of("selected_worker_free")
    assert free["tag"] == 1 and free["behaviors"] == ["idle_worker"] and free["seconds"] > 0.5


def test_switched_off_the_selected_scv_is_sent_as_before() -> None:
    game = idle_game(leave=False)
    sent = run(game, game.cfg.macro.idle_worker.idle_s + 1.0)
    assert {1, 2} <= tags(sent)
    assert game.telemetry.of("selected_worker_left") == []
    assert not game.copilot.manager.left_alone


def test_a_selected_unit_that_is_not_a_worker_is_not_the_players_by_this_rule() -> None:
    manager = idle_game().copilot.manager
    snap = snapshot([cc(), scv(1), unit(5, "MARINE"), unit(6, "MULE")], selected={1, 5, 6})
    assert manager.selected_worker(1, snap)
    assert not manager.selected_worker(5, snap) and not manager.selected_worker(6, snap)
    assert not manager.selected_worker(1, snapshot([cc(), scv(1)], selected=()))


# ---------------------------------------------------------------- the pickers: another worker


def test_auto_supply_takes_the_next_nearest_miner() -> None:
    game = Game(cfg({"auto_supply": {"mode": "auto"}}))
    game.add(cc(), *(scv(t, (32.0 + t, 32.0), gathering=True) for t in (1, 2, 3)))
    game.minerals, game.supply, game.mineral_fields = 150, (12, 15), MINERALS
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    supply.placement = (34.0, 34.0)  # SCV 2 is nearest
    game.selected = {2}
    _, sent = game.tick()
    (builder,) = [t for t, c in sent if c.ability_id == DEPOT]
    assert builder in (1, 3)
    left = game.telemetry.of("selected_worker_left")
    assert [(e["tag"], e["behavior"], e["what"]) for e in left] == [(2, "auto_supply", "pick")]


def builder_game() -> tuple[Game, int]:
    """auto_supply alone, three mining SCVs; the depot order sent and shown on its builder."""
    game = Game(cfg({"auto_supply": {"mode": "auto"}}))
    game.add(cc(), *(scv(t, (32.0 + t, 32.0), gathering=True) for t in (1, 2, 3)))
    game.minerals, game.supply, game.mineral_fields = 150, (12, 15), MINERALS
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    supply.placement = (34.0, 34.0)
    _, sent = game.tick()
    (builder,) = [t for t, c in sent if c.ability_id == DEPOT]
    game.tick()  # the order shows on the builder
    return game, builder


def group_order_on_the_three(game: Game, ability: int) -> None:
    """The player box-selects the three and gives them `ability` on GROUP_POINT."""
    for tag in (1, 2, 3):
        game.own[tag] = replace(game.own[tag], orders=(OrderView(ability, None, GROUP_POINT),))
    game.human = [observed(game.loop, ability, [1, 2, 3], GROUP_POINT)]
    game.selected = {1, 2, 3}


def test_a_group_amove_on_the_selected_builder_is_answered_once_the_player_lets_go() -> None:
    """The group-order rule (the build order sent again; tests/test_macro.py; for a group a-move on
    the ground only) waits while the player has the builder selected: sent once the player selects
    something else, while the lease lasts (auto_supply: 8 s)."""
    game, builder = builder_game()
    group_order_on_the_three(game, AMOVE)
    for _ in range(4):
        assert game.tick()[1] == []
    assert game.copilot.manager.leases[builder].behavior == "auto_supply"  # kept, waiting
    game.selected = set()
    _, sent = game.tick()
    assert sent == [(builder, Command(DEPOT, target_point=(34.0, 34.0)))]


def test_the_players_group_move_takes_the_selected_builder_back() -> None:
    """A group move is the player's at once (a right-click gives the units back): the builder's
    lease ends, and nothing is sent to the three while the player holds them."""
    game, builder = builder_game()
    group_order_on_the_three(game, MOVE)
    for _ in range(4):
        assert all(tag not in (1, 2, 3) for tag, _ in game.tick()[1])
    assert builder not in game.copilot.manager.leases
    taken = game.telemetry.of("group_order_taken")
    assert [(e["tag"], e["behavior"]) for e in taken] == [(builder, "auto_supply")]


def test_auto_gas_takes_three_others() -> None:
    game = base_game()
    game.selected = {6}  # the main's miner nearest the refinery
    for _ in range(6):
        game.tick()
    sent = gas_orders(game)
    assert len(sent) == 3 and 6 not in sent and set(sent) <= set(range(1, 6))
    assert game.copilot.manager.left_times["auto_gas"] == 1


def test_auto_gas_switched_off_takes_the_nearest_as_before() -> None:
    game = base_game(config({**ONLY_GAS, "lease": {"leave_selected_workers": False}}))
    game.selected = {6}
    for _ in range(6):
        game.tick()
    assert 6 in gas_orders(game)


# ---------------------------------------------------------------- leases, micro and the scout key


def split_game(*types: str, leave: bool = True) -> Game:
    """baneling_split (the macro behaviors off): units in a column at x=50 with a mining order,
    a baneling charging from +x."""
    game = Game(cfg(leave=leave))
    mining = (order(GATHER, target=900),)
    game.add(
        *[unit(i, t, pos=(50.0, 48.0 + i * 0.8), orders=mining) for i, t in enumerate(types, 1)]
    )
    game.add_enemy(enemy(900, (53.0, 50.0), facing=math.pi))
    return game


def test_a_selected_marine_is_still_split_a_selected_scv_is_not() -> None:
    """Army units are not touched by the rule: micro acts on them selected or not. A worker the
    player has selected is left to the player even here (no behavior leases it)."""
    game = split_game("MARINE", "SCV", "SCV")
    game.selected = {1, 2}
    _, sent = game.tick()
    leased = game.copilot.manager.leases
    assert {1, 3} <= set(leased) and 2 not in leased
    assert {1, 3} <= tags(sent) and 2 not in tags(sent)


# where the baneling goes after the first step: SCV 2 is sent a new move on the third
BANELING_PATH = ((52.8, 49.0), (52.5, 51.0), (52.3, 48.5), (52.0, 50.5))


def split_then_select(leave: bool) -> tuple[Game, list[tuple[int, Command]]]:
    """Three SCVs leased by baneling_split; then the player selects SCV 2 and the baneling weaves
    in; then it is gone. The commands sent after the selection."""
    game = split_game("SCV", "SCV", "SCV", leave=leave)
    game.tick()
    assert set(game.copilot.manager.leases) == {1, 2, 3}
    game.selected = {2}
    later: list[tuple[int, Command]] = []
    for spot in BANELING_PATH:
        game.move_enemy(900, spot)
        later += game.tick()[1]
    game.move_enemy(900, (80.0, 50.0))  # gone: the leases end, prior orders restored
    later += game.tick()[1]
    assert not game.copilot.manager.leases
    return game, later


def test_a_leased_scv_the_player_selects_gets_nothing_more_and_no_restore() -> None:
    """The lease is not ended (it runs out as before), but its behavior's step is not asked while
    the player holds the SCV, and its end sends no restore."""
    game, later = split_then_select(leave=True)
    assert 2 not in tags(later)
    assert {t for t, c in later if c.ability_id == GATHER} == {1, 3}  # restored, not 2
    whats = game.copilot.manager.left_alone
    assert whats[("baneling_split", "wait")] == len(BANELING_PATH)
    assert whats[("baneling_split", "restore")] == 1
    _, old = split_then_select(leave=False)  # the old way: a new move and a restore
    move = Command.move_to((0, 0)).ability_id
    assert [c.ability_id for t, c in old if t == 2] == [move, move, GATHER]


def test_the_scout_key_still_takes_the_players_selected_worker() -> None:
    """scout_run asks for the worker the player selected (the key is the player's order):
    selected_ok."""
    from copilot.micro.behaviors.scout_run import ScoutRun

    run_ = ScoutRun.__new__(ScoutRun)
    assert run_.takes_selected
    assert not MacroBase.takes_selected


# ---------------------------------------------------------------- wiring and the summary


def test_every_macro_behavior_asks_the_lease_manager() -> None:
    for race in ("terran", "zerg", "protoss"):
        game = Game(config({"game": {"race": race}}))
        macro = [b for b in game.copilot.behaviors.values() if isinstance(b, MacroBase)]
        assert macro, race
        for behavior in macro:
            assert behavior.leaves == game.copilot.manager.leaves, (race, behavior.id)


def test_the_summary_counts_them_per_behavior() -> None:
    game = idle_game()
    run(game, game.cfg.macro.idle_worker.idle_s + 1.0)
    summary = game_summary(game.copilot)
    row = summary["selected_workers_left"]["idle_worker"]
    assert row["times"] == 1 and row["pick"] > 0
    text = format_summary(summary)
    assert "workers you had selected, left alone: idle_worker 1 times (pick" in text
