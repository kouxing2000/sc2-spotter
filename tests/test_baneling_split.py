"""baneling_split: trigger, step and done (spec section 6), with fake units."""

from __future__ import annotations

import math
from dataclasses import replace

from fakes import Blocked, config, enemy, snapshot, unit

from copilot.lease.models import MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.baneling_split import BanelingSplit
from copilot.snapshot import distance

CFG = config()
SPLIT = BanelingSplit(CFG.behaviors.baneling_split, CFG.threats)
LEASE = Lease(1, "baneling_split", 90, 0, 27, OrderSnapshot(None), "prior")


def test_defaults_match_the_spec() -> None:
    assert SPLIT.priority == 90 and not SPLIT.emergency
    assert SPLIT.max_duration_s == 1.2 and SPLIT.restore == "prior"
    assert SPLIT.split.trigger_range == 4.0 and SPLIT.split.clear_range == 5.0
    assert SPLIT.label.isascii() and len(SPLIT.color) == 3
    request = SPLIT.request(1)
    assert request.max_loops == 27 and request.min_human_quiet_loops == 9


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
    scv = snapshot([unit(1, "SCV")], [enemy(900, (53.5, 50.0))], enemy_prev={900: (54.0, 50.0)})
    ling = snapshot(
        [marine], [enemy(900, (53.5, 50.0), "ZERGLING")], enemy_prev={900: (54.0, 50.0)}
    )
    for snap in (receding, far, scv, ling):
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
