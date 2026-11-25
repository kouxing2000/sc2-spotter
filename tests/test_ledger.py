"""CommandLedger: invariants 1 and 2 at the ledger, and filtering the bot's own echoes (S3)."""

from __future__ import annotations

from fakes import SMART, FakeSink, echo_of, observed
from sc2.ids.ability_id import AbilityId

from copilot.lease.ledger import PRUNE_SLACK_LOOPS, CommandLedger
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command

MOVE = Command.move_to((40.0, 30.0))
COMMANDCENTERTRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
UPGRADETOORBITAL = AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND.value


def make(leased: set[int] | None = None, match_loops: int = 8) -> tuple[CommandLedger, FakeSink]:
    sink = FakeSink()
    leased_tags = {1, 2, 3} if leased is None else leased
    return CommandLedger(sink, leased_tags.__contains__, match_loops), sink


# ---------------------------------------------------------------- invariant 1


def test_invariant1_refuses_units_without_a_lease() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    sink = FakeSink()
    ledger = CommandLedger(sink, {1}.__contains__, 8, on_event=lambda e, **f: events.append((e, f)))
    assert ledger.issue(9, MOVE, 100, 10) is None
    assert sink.sent == []
    assert ledger.stats.refused == 1
    assert events[0][0] == "command_refused" and events[0][1]["why"] == "no_lease"
    record = ledger.issue(1, MOVE, 100, 10)
    assert record is not None and sink.sent == [(1, MOVE)]


def test_invariant1_a_lease_ending_cuts_the_unit_off() -> None:
    leased = {1}
    ledger, sink = make(leased)
    assert ledger.issue(1, MOVE, 100, 10) is not None
    leased.discard(1)
    assert ledger.issue(1, Command.halt(), 102, 11) is None
    assert sink.sent == [(1, MOVE)]


# ---------------------------------------------------------------- invariant 2


def test_invariant2_blocked_units_get_nothing_until_the_next_frame() -> None:
    ledger, sink = make()
    ledger.begin_frame(100)
    ledger.block({1})
    assert ledger.issue(1, MOVE, 100, 10) is None
    assert ledger.issue(2, MOVE, 100, 10) is not None
    ledger.begin_frame(102)
    assert ledger.issue(1, MOVE, 102, 11) is not None
    assert [t for t, _ in sink.sent] == [2, 1]


def test_send_failure_is_not_recorded() -> None:
    ledger, sink = make()
    sink.fail.add(1)
    assert ledger.issue(1, MOVE, 100, 10) is None
    assert ledger.stats.send_failed == 1
    human, echo = ledger.split(echo_of(1, MOVE, 100))
    assert human == {1} and echo == set()


# ---------------------------------------------------------------- echo filtering (S3)


def test_echo_with_same_tag_ability_target_and_loop_is_the_bots() -> None:
    ledger, _ = make()
    ledger.issue(1, MOVE, 2960, 10)
    human, echo = ledger.split(echo_of(1, MOVE, 2960))
    assert (human, echo) == (set(), {1})
    assert ledger.stats.echo_loop_delta == {0: 1}


def test_each_record_matches_one_echo_only() -> None:
    ledger, _ = make()
    ledger.issue(1, MOVE, 100, 10)
    assert ledger.split(echo_of(1, MOVE, 100)) == (set(), {1})
    # The human pressing M and clicking the same spot in the same loop is the human's.
    assert ledger.split(echo_of(1, MOVE, 100)) == ({1}, set())


def test_human_right_click_is_smart_not_move() -> None:
    ledger, _ = make()
    ledger.issue(1, MOVE, 100, 10)
    smart = observed(100, SMART, [1], MOVE.target_point)
    assert ledger.split(smart) == ({1}, set())


def test_game_loop_window() -> None:
    ledger, _ = make(match_loops=8)
    ledger.issue(1, MOVE, 100, 10)
    assert ledger.split(echo_of(1, MOVE, 99)) == ({1}, set())  # before the bot sent it
    assert ledger.split(echo_of(1, MOVE, 109)) == ({1}, set())  # outside the window
    assert ledger.split(echo_of(1, MOVE, 102)) == (set(), {1})  # realtime: a loop or two late
    assert ledger.stats.echo_loop_delta == {2: 1}


def test_target_must_match() -> None:
    ledger, _ = make()
    ledger.issue(1, MOVE, 100, 10)
    other = observed(100, MOVE_MOVE, [1], (40.0, 33.0))
    assert ledger.split(other) == ({1}, set())
    float32 = observed(100, MOVE_MOVE, [1], (40.00001, 29.99998))
    assert ledger.split(float32) == (set(), {1})


def test_target_unit_and_no_target_commands() -> None:
    ledger, _ = make()
    attack = Command(ATTACK_ATTACK, target_tag=777)
    ledger.issue(1, attack, 100, 10)
    ledger.issue(2, Command.halt(), 100, 10)
    assert ledger.split(observed(100, ATTACK_ATTACK, [1], target=778)) == ({1}, set())
    assert ledger.split(observed(100, ATTACK_ATTACK, [1], target=777)) == (set(), {1})
    assert ledger.split(echo_of(2, Command.halt(), 100)) == (set(), {2})


def test_combined_action_splits_per_tag() -> None:
    """burnysc2 combines same-target commands into one action with several tags."""
    ledger, _ = make()
    ledger.issue(1, MOVE, 100, 10)
    ledger.issue(2, MOVE, 100, 10)
    assert ledger.split(observed(100, MOVE_MOVE, [1, 2, 3], MOVE.target_point)) == ({3}, {1, 2})


def test_never_echoed_records_are_pruned_and_counted() -> None:
    ledger, _ = make(match_loops=8)
    ledger.issue(1, MOVE, 100, 10)
    ledger.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS)
    assert ledger.stats.echoes_missing == 0
    ledger.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1)
    assert ledger.stats.echoes_missing == 1
    assert ledger.split(echo_of(1, MOVE, 100)) == ({1}, set())


def test_an_order_the_game_dropped_is_not_missing() -> None:
    """simtest 2026-11-24 (deviation 166): SC2 takes an order (Success, no error) and does not
    carry it out, so no echo comes: auto_worker's SCV in the same game loop as your orbital
    upgrade (your order took the money), kite's attack on a drone that just died. Counted
    as dropped, by reason and behavior; a move nobody explains is still missing."""
    events: list[tuple[str, dict[str, object]]] = []
    sink = FakeSink()
    ledger = CommandLedger(sink, {1, 2, 3}.__contains__, 8, lambda k, **f: events.append((k, f)))
    scv = Command(COMMANDCENTERTRAIN_SCV)
    ledger.issue(1, scv, 6324, 10, behavior="auto_worker")
    ledger.issue(2, Command(ATTACK_ATTACK, target_tag=700), 6324, 10, behavior="kite")
    ledger.issue(3, MOVE, 6324, 10, behavior="kite")
    orbital = observed(6324, UPGRADETOORBITAL, [9])  # yours, on the other command center
    assert ledger.split(orbital) == ({9}, set())
    ledger.begin_frame(6326, positions={1: (30.0, 30.0)}, dead=[700])
    ledger.begin_frame(6324 + 8 + PRUNE_SLACK_LOOPS + 1, positions={1: (30.0, 30.0)})
    stats = ledger.stats
    assert stats.dropped == {"spent": 1, "target_gone": 1}
    assert stats.dropped_by_behavior == {"auto_worker": 1, "kite": 1}
    assert stats.echoes_missing == 1 and stats.missing_by_behavior == {"kite": 1}  # the move
    reasons = [f["reason"] for k, f in events if k == "command_dropped"]
    assert reasons == ["spent", "target_gone"]
    d = stats.as_dict()
    assert d["dropped"] == {"spent": 1, "target_gone": 1} and d["echoes_missing"] == 1


def test_a_spending_order_with_nothing_of_yours_then_is_still_missing() -> None:
    ledger, _ = make()
    ledger.issue(1, Command(COMMANDCENTERTRAIN_SCV), 100, 10, behavior="auto_worker")
    ledger.split(observed(100, MOVE_MOVE, [9], (5.0, 5.0)))  # yours, but spends nothing
    ledger.split(observed(140, UPGRADETOORBITAL, [9]))  # spends, but long after
    ledger.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1, positions={1: (30.0, 30.0)})
    assert ledger.stats.dropped == {} and ledger.stats.echoes_missing == 1


def test_an_attack_on_a_unit_out_of_our_vision_is_dropped_not_missing() -> None:
    """simtest 2026-11-24 (deviation 104): a roach shooting down from high ground is in the
    observation, but its spot is not in our vision; SC2 turns an attack on it into an attack on
    a point and nothing echoes. Counted as dropped ("target_unseen"), not missing; the same
    attack on a roach we can see that does not echo is still missing."""
    events: list[tuple[str, dict[str, object]]] = []
    ledger = CommandLedger(FakeSink(), {1, 2}.__contains__, 8, lambda k, **f: events.append((k, f)))
    roaches = {700: (42.0, 30.0), 701: (40.0, 30.0)}
    ledger.begin_frame(100, positions=roaches, unseen=[700])
    up = ledger.issue(1, Command(ATTACK_ATTACK, target_tag=700), 100, 10, behavior="kite")
    seen = ledger.issue(2, Command(ATTACK_ATTACK, target_tag=701), 100, 10, behavior="kite")
    assert up is not None and up.target_unseen and seen is not None and not seen.target_unseen
    ledger.begin_frame(102, positions=roaches)  # it stays in the observation
    ledger.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1, positions=roaches)
    assert ledger.stats.dropped == {"target_unseen": 1}
    assert ledger.stats.echoes_missing == 1 and ledger.stats.missing_by_behavior == {"kite": 1}
    assert [f["reason"] for k, f in events if k == "command_dropped"] == ["target_unseen"]
    assert ledger.unanswered(up)  # signal B does not compare the unit's order against it


def test_a_missing_echo_says_what_the_target_was() -> None:
    """Round 1 (2026-11-24): kite's attacks that never echoed. The event carries the target as
    the snapshot saw it (type, flying, hurt) and what the unit was doing then."""
    from fakes import snapshot, unit

    from copilot.pipeline import target_info
    from copilot.snapshot import OrderView

    marine = unit(1, "MARINE", orders=(OrderView(ATTACK_ATTACK, target_point=(50.0, 50.0)),))
    roach = unit(700, "ROACH", pos=(42.0, 30.0), health_percentage=0.5)
    snap = snapshot([marine], enemies=[roach])
    assert target_info(snap, 700, marine) == f"ROACH enemy hp 0.50; had {ATTACK_ATTACK} on point"
    assert target_info(snap, 999) == "unseen" and target_info(snap, None) == ""
    up = snapshot([marine], enemies=[roach], enemy_unseen=[700])  # on high ground, no vision
    assert target_info(up, 700) == "ROACH enemy out_of_vision hp 0.50"
    events: list[tuple[str, dict[str, object]]] = []
    ledger = CommandLedger(FakeSink(), {1}.__contains__, 8, lambda k, **f: events.append((k, f)))
    ledger.issue(1, Command(ATTACK_ATTACK, target_tag=700), 100, 10, target_info="ROACH enemy")
    ledger.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1, positions={700: (42.0, 30.0)})
    assert [f["target"] for k, f in events if k == "echo_missing"] == ["ROACH enemy"]


def test_drops_for_your_order_on_the_unit_and_a_queen_you_paid_for() -> None:
    """Round 2 (2026-11-25): auto_join's attack on a zergling you morphed in the same game loop
    (your order ran first), and a drone against your queen (TRAINQUEEN_QUEEN, which has no
    "TRAIN_" in its name, was not a spending order)."""
    from copilot.lease.ledger import SPENDING

    assert AbilityId.TRAINQUEEN_QUEEN.value in SPENDING
    ledger, _ = make(leased={1, 2})
    ledger.issue(1, Command.attack_move_to((55.8, 52.2)), 9246, 10, behavior="auto_join")
    ledger.issue(2, Command(AbilityId.LARVATRAIN_DRONE.value), 5214, 10, behavior="auto_worker")
    ledger.split(observed(9246, 4124, [1]))  # you morph that zergling (MorphToBaneling)
    ledger.split(observed(5214, AbilityId.TRAINQUEEN_QUEEN.value, [100]))  # your queen
    ledger.begin_frame(5214 + 8 + PRUNE_SLACK_LOOPS + 1, positions={})
    ledger.begin_frame(9246 + 8 + PRUNE_SLACK_LOOPS + 1, positions={})
    assert ledger.stats.dropped == {"spent": 1, "your_order": 1}
    assert ledger.stats.echoes_missing == 0
