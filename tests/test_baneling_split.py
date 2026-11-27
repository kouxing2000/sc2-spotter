"""baneling_split: trigger, step and done (spec section 6), with fake units; and for each race
played, its own units (Steven 2026-11-26: every race where it applies)."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from fakes import Blocked, Game, config, enemy, snapshot, unit

from copilot.lease.models import MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.baneling_split import BanelingSplit
from copilot.snapshot import distance

CFG = config()
SPLIT = BanelingSplit(CFG.behaviors.baneling_split, CFG.threats, "terran")
LEASE = Lease(1, "baneling_split", 90, 0, 27, OrderSnapshot(None), "prior")


def test_its_request_from_the_config() -> None:
    """The shipped numbers: tests/test_config.py; here what the lease request makes of them."""
    request = SPLIT.request(1)
    assert request.max_loops == 27 and request.min_human_quiet_loops == 9  # 1.2 s, 400 ms
    assert not request.emergency


def test_triggers_on_an_approaching_baneling_within_range() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    bane = enemy(900, (53.5, 50.0))
    snap = snapshot([marine], [bane], enemy_prev={900: (54.0, 50.0)})
    (request,) = SPLIT.find_triggers(snap)
    assert request.tag == 1 and request.behavior == "baneling_split"
    assert "900" in request.reason


def test_no_trigger_when_receding_out_of_range_or_wrong_unit() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    receding = snapshot([marine], [enemy(900, (53.5, 50.0))], enemy_prev={900: (53.0, 50.0)})
    far = snapshot([marine], [enemy(900, (54.5, 50.0))], enemy_prev={900: (55.0, 50.0)})
    tank = snapshot(
        [unit(1, "SIEGETANK")], [enemy(900, (53.5, 50.0))], enemy_prev={900: (54.0, 50.0)}
    )
    ling = snapshot(
        [marine], [enemy(900, (53.5, 50.0), "ZERGLING")], enemy_prev={900: (54.0, 50.0)}
    )
    for snap in (receding, far, tank, ling):
        assert SPLIT.find_triggers(snap) == []


def test_burrowed_baneling_is_ignored() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    burrowed = replace(enemy(900, (52.0, 50.0)), is_burrowed=True)
    assert SPLIT.find_triggers(snapshot([marine], [burrowed], enemy_prev={900: (53.0, 50.0)})) == []


def test_first_sighting_uses_facing() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    toward = enemy(900, (53.0, 50.0), facing=math.pi)  # faces -x, toward the marine
    away = enemy(900, (53.0, 50.0), facing=0.0)
    assert len(SPLIT.find_triggers(snapshot([marine], [toward]))) == 1
    assert SPLIT.find_triggers(snapshot([marine], [away])) == []


def test_requests_closest_first() -> None:
    marines = [unit(1, pos=(50.0, 50.0)), unit(2, pos=(51.0, 50.0)), unit(3, pos=(52.0, 50.0))]
    bane = enemy(900, (54.0, 50.0))
    snap = snapshot(marines, [bane], enemy_prev={900: (54.5, 50.0)})
    assert [r.tag for r in SPLIT.find_triggers(snap)] == [3, 2, 1]


def test_step_moves_away_from_the_baneling() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    bane = enemy(900, (53.0, 50.0))
    command = SPLIT.step(marine, LEASE, snapshot([marine], [bane]))
    assert command is not None and command.ability_id == MOVE_MOVE
    assert command.target_point is not None
    assert distance(command.target_point, bane.position) > distance(marine.position, bane.position)
    assert distance(command.target_point, marine.position) == SPLIT.split.flee_distance


def test_step_spreads_from_neighbours() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    neighbour = unit(2, pos=(50.0, 51.0))  # directly "above"
    bane = enemy(900, (53.0, 50.0))
    command = SPLIT.step(marine, LEASE, snapshot([marine, neighbour], [bane]))
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 50.0  # still away from the baneling
    assert command.target_point[1] < 50.0  # and away from the neighbour


def test_no_request_and_no_step_when_nothing_is_pathable() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    bane = enemy(900, (53.0, 50.0))
    boxed = Blocked(lambda p: distance(p, (50.0, 50.0)) > 0.5)
    snap = snapshot([marine], [bane], enemy_prev={900: (53.5, 50.0)}, terrain=boxed)
    assert SPLIT.find_triggers(snap) == []
    assert SPLIT.step(marine, LEASE, snap) is None


def test_done_when_no_baneling_within_clear_range() -> None:
    marine = unit(1, pos=(50.0, 50.0))
    assert not SPLIT.done(marine, LEASE, snapshot([marine], [enemy(900, (54.9, 50.0))]))
    assert SPLIT.done(marine, LEASE, snapshot([marine], [enemy(900, (55.1, 50.0))]))
    assert SPLIT.done(marine, LEASE, snapshot([marine], []))
    assert SPLIT.step(marine, LEASE, snapshot([marine], [])) is None


# ---------------------------------------------------------------- every race


def split_leases(race: str, *types: str) -> set[str]:
    """Playing `race`: one unit of each type in a column at x=50, a baneling charging from +x.
    The types that baneling_split leases after one step."""
    game = Game(config({"game": {"race": race}}))
    game.add(*[unit(i, t, pos=(50.0, 48.0 + i * 0.8)) for i, t in enumerate(types, 1)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=math.pi))
    game.tick()
    leases = game.copilot.manager.leases
    return {game.own[tag].type_name for tag, lease in leases.items() if lease.behavior == SPLIT.id}


def test_terran_marines_and_scvs_step_away_a_tank_does_not() -> None:
    """One army unit in the share (rule 5: 2 army x 0.4): the marine. The SCVs are not army,
    so their leases are outside the share: both step away."""
    leased = split_leases("terran", "MARINE", "SIEGETANK", "SCV", "SCV")
    assert leased == {"MARINE", "SCV"}


def test_zerg_zerglings_and_drones_step_away_a_roach_does_not() -> None:
    """ZvZ: the zergling (35 life, light: one baneling's 16 + 19 kills it) and the drones."""
    leased = split_leases("zerg", "ZERGLING", "ROACH", "DRONE", "DRONE")
    assert leased == {"ZERGLING", "DRONE"}


def test_protoss_light_units_and_probes_step_away_a_stalker_does_not() -> None:
    """Zealot, adept, high templar (light in the game data) and probes; not the stalker
    (armored) nor the sentry (Mechanical, Psionic: a baneling's bonus misses it)."""
    for light in ("ZEALOT", "ADEPT", "HIGHTEMPLAR"):
        leased = split_leases("protoss", light, "STALKER", "SENTRY", "PROBE", "PROBE")
        assert leased == {light, "PROBE"}, light


def test_each_race_has_its_list_and_a_plain_list_is_every_race() -> None:
    split = CFG.behaviors.baneling_split
    assert split.units_for("terran") >= {"MARINE", "MARAUDER", "SCV"}
    assert "MARINE" not in split.units_for("zerg") | split.units_for("protoss")
    assert split.units_for("random") >= split.units_for("zerg") | split.units_for("protoss")
    plain = config({"behaviors": {"baneling_split": {"units": ["MARINE"]}}})
    assert all(
        plain.behaviors.baneling_split.units_for(race) == {"MARINE"}
        for race in ("terran", "zerg", "protoss")
    )
    with pytest.raises(ValueError, match="not a race"):
        config({"behaviors": {"baneling_split": {"units": {"orc": ["MARINE"]}}}})
