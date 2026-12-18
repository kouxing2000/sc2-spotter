"""IntentDetector: signal A (observed actions minus the bot's echoes), signal B (order diffing)."""

from __future__ import annotations

import fakes
from fakes import SMART, FakeSink, config, echo_of, observed, order, snapshot, unit

from copilot.intent.detector import SIGNAL_A, SIGNAL_B, IntentDetector
from copilot.lease.ledger import CommandLedger
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    STOP_STOP,
    Command,
    Lease,
)

CFG = config()
MOVE = Command.move_to((40.0, 30.0))


def lease(tag: int, issued: Command | None = MOVE, step: int = 5) -> Lease:
    """baneling_split's, its last command `issued` (None: none yet) sent at `step`."""
    return fakes.lease(
        "baneling_split", tag, priority=90, max_loops=27, restore="prior", issued=issued, step=step
    )


def make(signal_b_unleased: bool = False) -> tuple[IntentDetector, CommandLedger]:
    cfg = config({"intent": {"signal_b_unleased": signal_b_unleased}})
    ledger = CommandLedger(FakeSink(), lambda tag: True, cfg.lease.ledger_match_loops)
    return IntentDetector(cfg.intent, ledger), ledger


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


def test_signal_b_reads_a_battlecruisers_own_orders_as_the_general_ones() -> None:
    """A BC's orders carry its own abilities (scenario terran_yamato, 2026-12-10; deviation 248):
    the bot's move shows as MOVE_BATTLECRUISER (3776), and once its Yamato is fired the game
    gives it ATTACK_BATTLECRUISER (3771) at the target. Neither is a take-back; a hold (3778)
    after the bot's move still is."""
    detector, _ = make()
    cases = {
        "own move": (3776, (40.5, 30.2), None, set()),
        "own hold": (3778, None, None, {1}),
    }
    for name, (ability, point, target, expected) in cases.items():
        bc = unit(1, "BATTLECRUISER", orders=[order(ability, point, target)])
        result = detector.detect(snapshot([bc], step=20), {1: lease(1)})
        assert result.tags == expected, name
    yamato = Command(401, target_tag=700)
    fired = unit(1, "BATTLECRUISER", orders=[order(3771, target=700)])
    snap = snapshot([fired], enemies=[unit(700, "THOR", pos=(48.0, 30.0))], step=20)
    result = detector.detect(snap, {1: lease(1, yamato)})
    assert result.tags == set() and result.stalled == {1}  # the game's attack


def test_signal_b_reads_a_carrier_past_its_interceptor_build() -> None:
    """Deviation 362: a carrier building interceptors shows BUILD_INTERCEPTORS (1042) first and
    the bot's attack after it: not a take-back (214 in the kept runs, air_focus's mostly). Only
    building: the attack is over, sent again. Your move under the build still takes it back."""
    detector, _ = make()
    attack = Command(ATTACK_ATTACK, target_tag=700)
    build = order(1042)
    cases = {
        "the bot's attack under it": ([build, order(ATTACK_ATTACK, target=700)], set(), set()),
        "only building": ([build], set(), {1}),
        "your move under it": ([build, order(MOVE_MOVE, (10.0, 10.0))], {1}, set()),
    }
    for name, (orders, taken, stalled) in cases.items():
        carrier = unit(1, "CARRIER", orders=orders)
        snap = snapshot([carrier], enemies=[unit(700, pos=(56.0, 50.0))], step=20)
        result = detector.detect(snap, {1: lease(1, attack)})
        assert (result.tags, result.stalled) == (taken, stalled), name


def test_signal_b_target_unit_changed() -> None:
    detector, _ = make()
    attack = Command(ATTACK_ATTACK, target_tag=700)
    same = unit(1, orders=[order(ATTACK_ATTACK, target=700)])
    other = unit(1, orders=[order(ATTACK_ATTACK, target=701)])
    enemies = [unit(700, "DRONE", pos=(42.0, 30.0)), unit(701, "DRONE", pos=(43.0, 30.0))]
    snap = snapshot([same], enemies=enemies, step=20)
    assert detector.detect(snap, {1: lease(1, attack)}).tags == set()
    snap = snapshot([other], enemies=enemies, step=20)
    assert detector.detect(snap, {1: lease(1, attack)}).tags == {1}


def test_signal_b_the_next_target_after_the_bots_target_died_is_the_games() -> None:
    """simtest 2026-11-24 (deviation 166): kite attacked a drone, the drone died (or went into
    its extractor) and the reaper auto-acquired the next one; no human command was observed,
    yet signal B took the lease back 8 times in 85 s (a tug of war)."""
    detector, _ = make()
    attack = Command(ATTACK_ATTACK, target_tag=700)
    reaper = unit(1, "REAPER", orders=[order(ATTACK_ATTACK, target=701)])
    next_one = [unit(701, "DRONE", pos=(43.0, 30.0))]
    for snap in (
        snapshot([reaper], enemies=next_one, step=20),  # 700 out of sight
        snapshot([reaper], enemies=next_one, step=20, dead=[700]),  # 700 died
    ):
        result = detector.detect(snap, {1: lease(1, attack)})
        assert result.tags == set() and result.stalled == set()
    moving = unit(1, "REAPER", orders=[order(MOVE_MOVE, (60.0, 60.0))])  # not an attack: human
    result = detector.detect(snapshot([moving], enemies=next_one, step=20), {1: lease(1, attack)})
    assert result.tags == {1}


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


def test_signal_b_a_stopped_unit_pushed_aside_is_not_a_take_back() -> None:
    """t-micro game 2026-12-04 (deviation 201): march stops marines for the marauders to walk
    past; SC2 gives a stopped unit it pushes aside a short move (16 after the bot's 4). Not the
    human's, and nothing to re-send (it goes idle again). A move after a bot move is still read
    (test_signal_b_different_ability_or_target), and the human's move arrives in signal A."""
    detector, _ = make()
    stop = Command.halt()
    pushed = unit(1, pos=(40.0, 30.0), orders=[order(MOVE_MOVE, (40.8, 31.1))])
    result = detector.detect(snapshot([pushed], step=20), {1: lease(1, stop)})
    assert result.tags == set() and result.stalled == set()
    hold = unit(1, orders=[order(HOLDPOSITION_HOLD)])  # not a push: signal B as before
    assert detector.detect(snapshot([hold], step=20), {1: lease(1, stop)}).tags == {1}
    human = observed(150, MOVE_MOVE, [1], (60.0, 60.0))
    moved = unit(1, orders=[order(MOVE_MOVE, (60.0, 60.0))])
    result = detector.detect(snapshot([moved], step=20, commands=[human]), {1: lease(1, stop)})
    assert result.tags == {1} and result.sources == {1: SIGNAL_A}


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


def test_signal_b_skips_a_bot_command_the_game_never_carried_out() -> None:
    """simtest 2026-11-24 (deviation 166): kite's attack was answered Success and never
    carried out (no echo); the reaper kept attacking its old target and signal B took the
    lease back 6 loops later. Not echoed (waited for, or gone missing): not compared."""
    detector, ledger = make()
    attack = Command(ATTACK_ATTACK, target_tag=700)
    issued = ledger.issue(1, attack, 100, 5, behavior="kite")
    assert issued is not None
    held = lease(1, None)
    held.last_issued = issued
    old = unit(1, "REAPER", orders=[order(ATTACK_ATTACK, target=701)])
    enemies = [unit(700, "ZERGLING", pos=(42.0, 30.0)), unit(701, "ZERGLING", pos=(43.0, 30.0))]
    snap = snapshot([old], enemies=enemies, step=9, loop=110)
    assert detector.detect(snap, {1: held}).tags == set()  # still waited for
    ledger.begin_frame(140, positions={700: (42.0, 30.0), 701: (43.0, 30.0)})  # gone missing
    assert ledger.stats.echoes_missing == 1
    snap = snapshot([old], enemies=enemies, step=20, loop=140)
    assert detector.detect(snap, {1: held}).tags == set()
    echoed = ledger.issue(1, attack, 150, 21, behavior="kite")  # this one echoes
    assert echoed is not None
    ledger.split(observed(150, ATTACK_ATTACK, [1], target=700))
    held.last_issued = echoed
    snap = snapshot([old], enemies=enemies, step=30, loop=170)
    assert detector.detect(snap, {1: held}).tags == {1}  # carried out, then changed: B
