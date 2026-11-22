"""CommandLedger: invariants 1 and 2 at the ledger, and filtering the bot's own echoes (S3)."""

from __future__ import annotations

from fakes import SMART, FakeSink, echo_of, observed

from copilot.lease.ledger import PRUNE_SLACK_LOOPS, CommandLedger
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command

MOVE = Command.move_to((40.0, 30.0))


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
