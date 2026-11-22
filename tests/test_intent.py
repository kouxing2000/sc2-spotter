"""IntentDetector: signal A (observed actions minus the bot's echoes), signal B (order diffing)."""

from __future__ import annotations

from fakes import SMART, FakeSink, config, echo_of, observed, order, snapshot, unit

from copilot.intent.detector import SIGNAL_A, SIGNAL_B, IntentDetector
from copilot.lease.ledger import CommandLedger
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    STOP_STOP,
    Command,
    IssuedCommand,
    Lease,
    OrderSnapshot,
)

CFG = config()
MOVE = Command.move_to((40.0, 30.0))


def make(signal_b_unleased: bool = False) -> tuple[IntentDetector, CommandLedger]:
    cfg = config({"intent": {"signal_b_unleased": signal_b_unleased}})
    ledger = CommandLedger(FakeSink(), lambda tag: True, cfg.lease.ledger_match_loops)
    return IntentDetector(cfg.intent, ledger), ledger


def lease(tag: int, issued: Command | None = MOVE, step: int = 5) -> Lease:
    item = Lease(tag, "baneling_split", 90, 100, 27, OrderSnapshot(None), "prior")
    if issued is not None:
        item.last_issued = IssuedCommand(tag, issued, 100, step)
    return item


# ---------------------------------------------------------------- signal A


def test_signal_a_human_command_on_own_units() -> None:
    detector, _ = make()
    snap = snapshot([unit(1), unit(2)], commands=[observed(877, SMART, [1, 2], (59.5, 33.4))])
    result = detector.detect(snap, {})
    assert result.tags == {1, 2}
    assert result.sources == {1: SIGNAL_A, 2: SIGNAL_A}
    assert len(result.human_commands) == 1


def test_signal_a_ignores_the_bots_echoes_and_other_players_units() -> None:
    detector, ledger = make()
    ledger.issue(1, MOVE, 2960, 10)
    snap = snapshot(
        [unit(1)],
        commands=[echo_of(1, MOVE, 2960), observed(2960, ATTACK_ATTACK, [555], (1.0, 1.0))],
    )
    result = detector.detect(snap, {})
    assert result.tags == set() and result.human_commands == []


def test_selection_alone_is_not_a_command() -> None:
    """S3: selecting or recalling a control group produces no action at all."""
    detector, _ = make()
    assert detector.detect(snapshot([unit(1)]), {}).tags == set()


def test_superseded_human_command_is_reported() -> None:
    """The game ran the human's command, then the bot's (sent before it saw the human's)."""
    detector, ledger = make()
    ledger.issue(1, MOVE, 101, 10)
    snap = snapshot(
        [unit(1)], loop=103, commands=[observed(100, SMART, [1], (5.0, 5.0)), echo_of(1, MOVE, 101)]
    )
    result = detector.detect(snap, {})
    assert result.tags == {1}
    assert result.superseded == [(1, 100, 101, False)]  # an accident, not a group order


# ---------------------------------------------------------------- signal B (leased units)


def test_signal_b_grace_steps_after_a_command() -> None:
    detector, _ = make()
    marine = unit(1, orders=[order(STOP_STOP)])
    for step in (5, 6, 7):  # issued at step 5, grace 2 steps
        assert detector.detect(snapshot([marine], step=step), {1: lease(1)}).tags == set()
    assert detector.detect(snapshot([marine], step=8), {1: lease(1)}).tags == {1}


def test_signal_b_different_ability_or_target() -> None:
    detector, _ = make()
    cases = {
        "same": (unit(1, orders=[order(MOVE_MOVE, (40.5, 30.2))]), set()),
        "other ability": (unit(1, orders=[order(HOLDPOSITION_HOLD)]), {1}),
        "target moved": (unit(1, orders=[order(MOVE_MOVE, (41.0, 30.0))]), {1}),
    }
    for name, (marine, expected) in cases.items():
        result = detector.detect(snapshot([marine], step=20), {1: lease(1)})
        assert result.tags == expected, name
        assert all(s == SIGNAL_B for s in result.sources.values())


def test_signal_b_target_unit_changed() -> None:
    detector, _ = make()
    attack = Command(ATTACK_ATTACK, target_tag=700)
    same = unit(1, orders=[order(ATTACK_ATTACK, target=700)])
    other = unit(1, orders=[order(ATTACK_ATTACK, target=701)])
    assert detector.detect(snapshot([same], step=20), {1: lease(1, attack)}).tags == set()
    assert detector.detect(snapshot([other], step=20), {1: lease(1, attack)}).tags == {1}


def test_signal_b_idle_is_not_a_take_back_but_short_of_target_is_stalled() -> None:
    """Storm scenario 2026-11-22: bumped marines stop short; a human stop shows in signal A."""
    detector, _ = make()
    arrived = detector.detect(snapshot([unit(1, pos=(40.3, 30.2))], step=20), {1: lease(1)})
    short = detector.detect(snapshot([unit(1, pos=(38.0, 30.0))], step=20), {1: lease(1)})
    assert arrived.tags == set() and arrived.stalled == set()
    assert short.tags == set() and short.stalled == {1}


def test_signal_b_auto_acquire_after_a_move_is_stalled_not_a_take_back() -> None:
    detector, _ = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, target=555)])  # idle marine found a target
    result = detector.detect(snapshot([marine], step=20), {1: lease(1)})
    assert result.tags == set() and result.stalled == {1}
    # SC2 attack-moves a damaged idle unit toward the source: also stalled, not a take-back.
    reacting = unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))])
    result = detector.detect(snapshot([reacting], step=20), {1: lease(1)})
    assert result.tags == set() and result.stalled == {1}
    # The human's own attack-move arrives in signal A.
    human = observed(150, ATTACK_ATTACK, [1], (70.0, 70.0))
    result = detector.detect(snapshot([reacting], step=20, commands=[human]), {1: lease(1)})
    assert result.tags == {1} and result.sources == {1: SIGNAL_A}
    hold = unit(1, orders=[order(HOLDPOSITION_HOLD)])  # no natural cause: signal B
    result = detector.detect(snapshot([hold], step=20), {1: lease(1)})
    assert result.tags == {1} and result.details[1].startswith("ability 18")


def test_signal_b_needs_a_bot_command_first() -> None:
    detector, _ = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, (9.0, 9.0))])
    assert detector.detect(snapshot([marine], step=20), {1: lease(1, issued=None)}).tags == set()


def test_signal_a_wins_the_source_when_both_fire() -> None:
    detector, _ = make()
    marine = unit(1, orders=[order(STOP_STOP)])
    snap = snapshot([marine], step=20, commands=[observed(150, STOP_STOP, [1])])
    assert detector.detect(snap, {1: lease(1)}).sources == {1: SIGNAL_A}


# ---------------------------------------------------------------- signal B on free units


def test_unleased_order_changes_are_ignored_by_default() -> None:
    detector, _ = make()
    detector.detect(snapshot([unit(1, orders=[order(MOVE_MOVE, (1.0, 1.0))])]), {})
    changed = snapshot([unit(1, orders=[order(ATTACK_ATTACK, target=9)])])
    assert detector.detect(changed, {}).tags == set()


def test_unleased_order_changes_when_enabled_skip_bot_echoes() -> None:
    detector, ledger = make(signal_b_unleased=True)
    detector.detect(snapshot([unit(1), unit(2)]), {})
    ledger.issue(2, MOVE, 100, 10)  # e.g. the restore command at a lease's end
    snap = snapshot(
        [
            unit(1, orders=[order(ATTACK_ATTACK, target=9)]),
            unit(2, orders=[order(MOVE_MOVE, MOVE.target_point)]),
        ],
        commands=[echo_of(2, MOVE, 100)],
    )
    result = detector.detect(snap, {})
    assert result.tags == {1} and result.sources == {1: SIGNAL_B}
