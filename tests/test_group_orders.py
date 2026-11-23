"""Group orders do not take leased units back (Steven, 2026-11-22: "No, keep helping").

A human command to >= lease.group_order_min_units units (default 3) keeps the leases of the leased
units in it: no HUMAN_COOLDOWN, the lease re-sends its own command, and the restore at the end is
the group order. Fewer units: an instant take-back with the 3 s cooldown, as before.
"""

from __future__ import annotations

from fakes import SMART, FakeSink, Game, config, echo_of, enemy, observed, order, snapshot, unit

from copilot.config import seconds_to_loops
from copilot.intent.detector import SIGNAL_A, IntentDetector
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager
from copilot.lease.models import (
    ATTACK_ATTACK,
    MOVE_MOVE,
    Command,
    IssuedCommand,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    TagState,
)
from copilot.telemetry.summary import RunStats, format_summary
from scenarios.banelings import DRILL_TASKS, drill_lines, drill_task

CFG = config()
HUMAN_COOLDOWN = seconds_to_loops(CFG.lease.human_cooldown_s)
MOVE = Command.move_to((40.0, 30.0))
GROUP_TARGET = (30.0, 30.0)


def detector(group_min_units: int = 3) -> tuple[IntentDetector, CommandLedger]:
    ledger = CommandLedger(FakeSink(), lambda tag: True, 8)
    return IntentDetector(CFG.intent, ledger, group_min_units=group_min_units), ledger


def lease(tag: int, step: int = 5) -> Lease:
    item = Lease(tag, "baneling_split", 90, 100, 27, OrderSnapshot(None), "prior")
    item.last_issued = IssuedCommand(tag, MOVE, 100, step)
    return item


def fight() -> Game:
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4)) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    return game


def lease_releases(game: Game) -> list[dict[str, object]]:
    return [e for e in game.telemetry.of("lease") if e["event"] == "release"]


# ---------------------------------------------------------------- config


def test_default_threshold_is_three() -> None:
    assert CFG.lease.group_order_min_units == 3


# ---------------------------------------------------------------- detector


def test_group_order_keeps_leased_units_and_ignores_the_rest() -> None:
    d, _ = detector()
    group = observed(150, SMART, [1, 2, 3], GROUP_TARGET)
    result = d.detect(
        snapshot([unit(1), unit(2), unit(3)], step=20, commands=[group]), {1: lease(1)}
    )
    assert result.tags == set()  # nobody is taken back, the unleased ones are not noted either
    assert result.group_kept == {1: group}
    assert result.human_commands == [group]


def test_orders_to_fewer_units_take_back() -> None:
    d, _ = detector()
    pair = observed(150, SMART, [1, 2], GROUP_TARGET)
    result = d.detect(snapshot([unit(1), unit(2)], step=20, commands=[pair]), {1: lease(1)})
    assert result.tags == {1, 2} and result.sources[1] == SIGNAL_A
    assert result.group_kept == {}


def test_threshold_zero_turns_group_orders_off() -> None:
    d, _ = detector(group_min_units=0)
    group = observed(150, SMART, [1, 2, 3, 4], GROUP_TARGET)
    result = d.detect(snapshot([unit(t) for t in (1, 2, 3, 4)], commands=[group]), {1: lease(1)})
    assert result.tags == {1, 2, 3, 4} and result.group_kept == {}


def test_dead_units_in_the_command_do_not_make_it_a_group() -> None:
    """G1 drill rerun (runs/drill-banelings-20261122-124823, loop 534): two of three selected
    marines had just died, the right-click still carried their tags. One living unit: take back."""
    d, _ = detector()
    click = observed(532, SMART, [1, 2, 3], GROUP_TARGET)
    gone = snapshot([unit(1)], step=20, commands=[click], dead=[2, 3])
    result = d.detect(gone, {1: lease(1)})
    assert result.tags == {1} and result.group_kept == {}
    assert not d.is_group(click, gone)
    alive = snapshot([unit(1), unit(2), unit(3)], step=20, commands=[click])
    assert d.is_group(click, alive)
    half = snapshot([unit(1), unit(2)], step=20, commands=[click], dead=[3])
    assert d.detect(half, {1: lease(1)}).tags == {1, 2}  # two living units: still a take-back


def test_a_direct_order_in_the_same_step_wins() -> None:
    d, _ = detector()
    group = observed(150, SMART, [1, 2, 3], GROUP_TARGET)
    single = observed(151, ATTACK_ATTACK, [1], (9.0, 9.0))
    snap = snapshot([unit(1), unit(2), unit(3)], step=20, commands=[group, single])
    result = d.detect(snap, {1: lease(1)})
    assert result.tags == {1} and result.group_kept == {}


def test_latest_group_order_is_kept() -> None:
    d, _ = detector()
    first = observed(150, SMART, [1, 2, 3], GROUP_TARGET)
    second = observed(152, ATTACK_ATTACK, [1, 2, 3], (60.0, 60.0))
    snap = snapshot([unit(1), unit(2), unit(3)], step=20, commands=[second, first])
    assert d.detect(snap, {1: lease(1)}).group_kept == {1: second}


def test_signal_b_ignores_a_unit_following_the_group_order() -> None:
    d, _ = detector()
    marine = unit(1, orders=[order(MOVE_MOVE, (60.0, 60.0))])  # the group order's move
    following = lease(1, step=5)
    following.group_order_step = 6  # the group order came after the bot's last command
    assert d.detect(snapshot([marine], step=20), {1: following}).tags == set()
    following.last_issued = IssuedCommand(1, MOVE, 104, 7)  # the bot re-asserted at step 7
    assert d.detect(snapshot([marine], step=20), {1: following}).tags == {1}  # B is back


def test_superseded_group_order_is_deliberate_and_a_take_back_is_not() -> None:
    d, ledger = detector()
    ledger.issue(1, MOVE, 101, 10)
    ledger.issue(4, MOVE, 101, 10)
    group = observed(100, SMART, [1, 2, 3], GROUP_TARGET)
    single = observed(100, SMART, [4], GROUP_TARGET)
    snap = snapshot(
        [unit(t) for t in (1, 2, 3, 4)],
        loop=103,
        commands=[group, single, echo_of(1, MOVE, 101), echo_of(4, MOVE, 101)],
    )
    result = d.detect(snap, {1: lease(1), 4: lease(4)})
    assert sorted(result.superseded) == [(1, 100, 101, True), (4, 100, 101, False)]


# ---------------------------------------------------------------- manager


def test_keep_through_group_order_replaces_prior_without_cooldown() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    m = LeaseManager(CFG.lease, step_loops=2, on_event=lambda k, **f: events.append((k, f)))
    snap = snapshot(
        [unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))]), *[unit(t) for t in range(2, 11)]]
    )
    m.try_acquire(LeaseRequest(1, "baneling_split", 90, 27, "prior"), snap, _On())
    group = observed(150, SMART, [1, 2, 3], GROUP_TARGET)
    after = snapshot([unit(1), unit(2), unit(3)], loop=152, step=21)
    assert m.keep_through_group_order(1, group, after)
    kept = m.leases[1]
    assert (kept.prior.ability_id, kept.prior.target_point) == (SMART, GROUP_TARGET)
    assert kept.group_order_step == 21 and kept.following_group_order() is True
    assert m.state(1, 153) is TagState.LEASED
    assert m.last_human_loop == {}  # no rule-4 quiet time either
    assert events[-1][0] == "group_order_kept" and events[-1][1]["units"] == 3
    assert not m.keep_through_group_order(99, group, snapshot([unit(1)]))


class _On:
    master = True

    def enabled(self, behavior_id: str) -> bool:
        return True


# ---------------------------------------------------------------- the whole pipeline


def test_group_order_keeps_helping_and_restores_the_group_order() -> None:
    game = fight()
    game.tick()
    leased = set(game.copilot.manager.leases)
    assert len(leased) == 4
    game.move_enemy(900, (52.6, 50.0))
    game.human_command(SMART, range(1, 8), GROUP_TARGET)  # box-select 7, right-click
    _, sent = game.tick()
    assert set(game.copilot.manager.leases) == leased  # all leases survive
    assert {tag for tag, cmd in sent if cmd.ability_id == MOVE_MOVE} >= leased  # re-asserted
    assert len(game.telemetry.of("group_order_reassert")) == len(leased)
    assert [e for e in lease_releases(game) if e["reason"] == "human_override"] == []
    assert all(game.copilot.manager.state(t, game.loop) is TagState.LEASED for t in leased)
    # The banelings are gone: each lease ends and puts its unit on the human's group order.
    game.enemies.clear()
    _, sent = game.tick()
    restores = dict(sent)
    assert set(restores) == leased
    assert all(cmd == Command(SMART, target_point=GROUP_TARGET) for cmd in restores.values())
    assert {e["reason"] for e in lease_releases(game)} == {"done"}


def test_group_order_does_not_hold_off_new_leases() -> None:
    """Unleased units in a group order get no rule-4 quiet time: the bot keeps helping."""
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.5)) for i in range(1, 6)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.human_command(ATTACK_ATTACK, range(1, 6), (80.0, 50.0))  # A-move all five
    _, sent = game.tick()
    assert sent and game.copilot.manager.leases  # leased in the very step of the group order
    tag = next(iter(game.copilot.manager.leases))
    assert game.copilot.manager.leases[tag].prior.ability_id == ATTACK_ATTACK  # restores it


def test_two_unit_order_still_takes_back_with_the_cooldown() -> None:
    game = fight()
    game.tick()
    a, b = sorted(game.copilot.manager.leases)[:2]
    game.human_command(SMART, [a, b], GROUP_TARGET)
    override_loop = game.loop
    _, sent = game.tick()
    assert not ({a, b} & {tag for tag, _ in sent})
    assert {a, b}.isdisjoint(game.copilot.manager.leases)
    reasons = {e["tag"]: e["reason"] for e in lease_releases(game)}
    assert reasons[a] == reasons[b] == "human_override"
    for tag in (a, b):
        assert (
            game.copilot.manager.state(tag, override_loop + HUMAN_COOLDOWN - 1)
            is TagState.HUMAN_COOLDOWN
        )


def test_summary_counts_group_orders_apart() -> None:
    game = fight()
    game.tick()
    game.move_enemy(900, (52.6, 50.0))
    game.human_command(SMART, range(1, 8), GROUP_TARGET)
    game.tick()
    game.enemies.clear()
    game.tick()
    summary = game.copilot.summary()
    assert summary["group_orders_kept"] == 4
    assert summary["group_order_reasserts"] == 4
    assert summary["superseded_human_commands"] == 0
    assert summary["behaviors"]["baneling_split"]["human_override_rate"] == 0.0
    text = format_summary(summary)
    assert "group orders that kept a lease: 4" in text and text.isascii()


def test_run_stats_split_superseded() -> None:
    stats = RunStats()
    stats.emit("superseded_human_command", deliberate=True)
    stats.emit("superseded_human_command", deliberate=False)
    stats.emit("superseded_human_command", deliberate=True)
    summary = stats.summary()
    assert summary["superseded_human_commands"] == 1
    assert summary["superseded_group_orders"] == 2


# ---------------------------------------------------------------- drill text


def test_drill_waves_go_watch_single_group() -> None:
    assert [drill_task(i) for i in range(8)] == [
        "watch",
        "watch",
        "single",
        "single",
        "group",
        "group",
        "watch",
        "watch",
    ]
    for i in range(6):
        for phase in ("settle", "fight", "cleanup"):
            lines = drill_lines(phase, i, 6)
            assert lines[0] == f"DRILL wave {i + 1}/6"
            assert all(line.isascii() for line in lines)
    assert "ONE" in " ".join(drill_lines("fight", 2, 6))
    assert "ALL" in " ".join(drill_lines("fight", 4, 6))
    assert set(DRILL_TASKS) == {"watch", "single", "group"}


def test_one_group_order_is_re_asserted_exactly_once() -> None:
    """Re-asserted in the group order's own step, then the lease is no longer "following":
    with `<=` it re-asserted again on the next step (an identical command burnysc2 drops, so
    never echoed; Protoss session, 2026-11-23)."""
    from copilot.lease.models import IssuedCommand, Lease, OrderSnapshot

    lease = Lease(1, "baneling_split", 90, 100, 27, OrderSnapshot(None), "prior")
    lease.group_order_step = 10
    assert lease.following_group_order()  # nothing sent since
    lease.last_issued = IssuedCommand(1, Command(MOVE_MOVE, (1.0, 1.0)), 100, 9)
    assert lease.following_group_order()  # sent before the group order
    lease.last_issued = IssuedCommand(1, Command(MOVE_MOVE, (1.0, 1.0)), 102, 10)
    assert not lease.following_group_order()  # re-asserted in the group order's step
    game = fight()
    game.tick()
    leased = set(game.copilot.manager.leases)
    game.move_enemy(900, (52.6, 50.0))
    game.human_command(SMART, range(1, 8), GROUP_TARGET)
    game.tick()
    game.move_enemy(900, (52.3, 50.0))
    game.tick()  # the next step: no second re-assert
    reasserts = [e["tag"] for e in game.telemetry.of("group_order_reassert")]
    assert sorted(reasserts) == sorted(leased)
