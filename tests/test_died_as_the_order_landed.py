"""The 10 commands the game refused in Steven's 3rax game (2026-12-06, runs/20261206-210858;
deviation 237). Read again in its replay, loop by loop: every one was for a unit, or an attack
target, that died in the game loop between the observation the command was made from and the
loop it landed in (real time: one loop later). A MOVE to a dead unit is NotSupported
(baneling_split 4, low_hp_retreat 2, support_safety 1: marines, a marauder, a medivac), an
ATTACK on a dead target Error (kite 3: a reaper on a drone and a broodling, a marine on a
roach). Nothing was wrong with the orders: the ledger counts them as dropped (`unit_gone`,
`target_gone`), not as the game's refusals, and backs no unit off for them."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import FakeSink, FakeSwitches, config, enemy, fight, releases, snapshot, unit

from copilot.lease.ledger import DROP_TARGET_GONE, DROP_UNIT_GONE, CommandLedger
from copilot.lease.manager import LeaseManager
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command, LeaseRequest
from copilot.snapshot import ObservedError
from copilot.telemetry.refusals import unexpected

ON = FakeSwitches()
DRONE = 50

# (behavior, the unit, the order, the game's answer, the target died rather than the unit), as
# in the game: e.g. low_hp_retreat's move of a marauder at 9 hp, sent at loop 9905; it died at
# 9906; the refusal came with the observation of 9907
CASES = [
    ("baneling_split", "MARINE", MOVE_MOVE, "NotSupported", False),
    ("low_hp_retreat", "MARAUDER", MOVE_MOVE, "NotSupported", False),
    ("support_safety", "MEDIVAC", MOVE_MOVE, "NotSupported", False),
    ("kite", "REAPER", ATTACK_ATTACK, "Error", True),
]


def make() -> tuple[LeaseManager, CommandLedger, list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    manager = LeaseManager(config().lease, step_loops=2)

    def record(kind: str, /, **fields: Any) -> None:
        events.append((kind, fields))

    return manager, CommandLedger(FakeSink(), manager.is_leased, 8, on_event=record), events


def army(*units: Any) -> list[Any]:
    return [unit(9, "MARINE"), unit(10, "MARINE"), *units]  # enough army for rule 5


@pytest.mark.parametrize(("behavior", "kind", "ability", "result", "target_died"), CASES)
def test_a_refusal_for_a_unit_or_target_that_died_as_it_landed_is_a_drop(
    behavior: str, kind: str, ability: int, result: str, target_died: bool
) -> None:
    manager, ledger, events = make()
    me, drone = unit(1, kind), enemy(DRONE, (58.0, 50.0), "DRONE")
    snap = snapshot(army(me), [drone], loop=100)
    assert manager.try_acquire(LeaseRequest(1, behavior, 48, 67, "keep"), snap, ON).accepted
    ledger.begin_frame(100, snap.positions, snap.dead)
    order = Command(ability, target_tag=DRONE) if target_died else Command.move_to((40.0, 40.0))
    assert ledger.issue(1, order, 100, 10, behavior=behavior) is not None
    # one loop later it (or the drone) died; the next observation brings the refusal
    if target_died:
        later = snapshot(army(me), [], loop=102, dead=[DRONE])
    else:
        later = snapshot(army(), [drone], loop=102, dead=[1])
    ledger.begin_frame(102, later.positions, later.dead)
    assert ledger.note_errors([ObservedError(1, ability, result)], 102) == []  # no back-off
    stats = ledger.stats.as_dict()
    assert stats["refused_by_game"] == {} and stats["game_errors"] == {}
    reason = DROP_TARGET_GONE if target_died else DROP_UNIT_GONE
    assert stats["dropped"] == {reason: 1} and stats["dropped_by_behavior"] == {behavior: 1}
    assert unexpected(stats) == {}  # the refusal checks (simtest, scenarios) see nothing
    [dropped] = [e for k, e in events if k == "command_dropped"]
    assert dropped["reason"] == reason and dropped["result"] == result
    assert dropped["behavior"] == behavior and dropped["sent_loop"] == 100


def test_the_same_refusal_for_a_unit_that_lives_is_still_the_games() -> None:
    """A unit in stasis, or a move SC2 does not take: refused, and backed off (deviation 108)."""
    manager, ledger, _ = make()
    snap = snapshot(army(unit(1, "MARINE")), loop=100)
    assert manager.try_acquire(LeaseRequest(1, "low_hp_retreat", 48, 67, "keep"), snap, ON).accepted
    ledger.begin_frame(100, snap.positions, snap.dead)
    ledger.issue(1, Command.move_to((40.0, 40.0)), 100, 10, behavior="low_hp_retreat")
    later = snapshot(army(unit(1, "MARINE")), loop=102)
    ledger.begin_frame(102, later.positions, later.dead)
    refused = ledger.note_errors([ObservedError(1, MOVE_MOVE, "NotSupported")], 102)
    assert refused == [(1, "low_hp_retreat", "NotSupported")]
    assert ledger.stats.as_dict()["refused_by_game"] == {"low_hp_retreat/NotSupported": 1}
    # and an attack refused while its target lives (the game's, the behavior's business)
    manager, ledger, _ = make()
    drone = enemy(DRONE, (58.0, 50.0), "DRONE")
    snap = snapshot(army(unit(1, "REAPER")), [drone], loop=100)
    manager.try_acquire(LeaseRequest(1, "kite", 48, 67, "keep"), snap, ON)
    ledger.begin_frame(100, snap.positions, snap.dead)
    ledger.issue(1, Command(ATTACK_ATTACK, target_tag=DRONE), 100, 10, behavior="kite")
    ledger.begin_frame(102, snap.positions, snap.dead)
    assert ledger.note_errors([ObservedError(1, ATTACK_ATTACK, "Error")], 102)
    assert ledger.refused_targets == []  # only CantTarget* goes to the behavior


def test_in_the_pipeline_a_marine_killed_as_its_split_landed_ends_as_died() -> None:
    """baneling_split's marines (tests/fakes.py `fight`): one dies as its move lands. The lease
    ends because it died, not "cannot take orders", and no unit is backed off."""
    game = fight(started=True)
    leased = sorted(game.copilot.manager.leases)
    tag = leased[0]
    assert game.copilot.manager.leases[tag].behavior == "baneling_split"
    game.kill(tag)
    game.errors = [ObservedError(tag, MOVE_MOVE, "NotSupported")]
    # a refused command does not echo (the stand-in echoes every command sent)
    game._echoes = [e for e in game._echoes if tag not in e.unit_tags]
    game.tick()
    stats = game.copilot.ledger.stats.as_dict()
    assert stats["refused_by_game"] == {} and stats["dropped"].get(DROP_UNIT_GONE) == 1
    assert game.telemetry.of("refused_backoff") == []
    [ended] = [e for e in releases(game) if e["tag"] == tag]
    assert ended["reason"] == "unit_died"
