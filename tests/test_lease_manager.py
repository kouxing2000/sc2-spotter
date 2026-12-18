"""LeaseManager: review rules 1-6 (plus rule 0), the state machine, restore, invariant 3."""

from __future__ import annotations

import itertools
from dataclasses import replace
from typing import Any

import pytest
from fakes import FakeSink, FakeSwitches, config, order, snapshot, unit

from copilot.config import RestoreMode, seconds_to_loops
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager, restore_command
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    STOP_STOP,
    Command,
    EndReason,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    TagState,
)
from copilot.snapshot import Snapshot, UnitView

HARVEST_GATHER_SCV = 295
CFG = config()
COOLDOWN = seconds_to_loops(CFG.lease.cooldown_s)  # 22
HUMAN_COOLDOWN = seconds_to_loops(CFG.lease.human_cooldown_s)  # 67


class Never:
    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return False


class Always:
    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return True


def make(step_loops: int = 2, **lease: Any) -> tuple[LeaseManager, CommandLedger, FakeSink]:
    cfg = config({"lease": lease}) if lease else CFG
    sink = FakeSink()
    manager = LeaseManager(cfg.lease, step_loops=step_loops)
    ledger = CommandLedger(sink, manager.is_leased, cfg.lease.ledger_match_loops)
    return manager, ledger, sink


def req(
    tag: int,
    behavior: str = "baneling_split",
    priority: int = 90,
    max_loops: int = 27,
    restore: RestoreMode = "prior",
    emergency: bool = False,
    quiet: int = 0,
) -> LeaseRequest:
    return LeaseRequest(tag, behavior, priority, max_loops, restore, emergency, quiet)


def army(n: int = 10, **kw: Any) -> list[UnitView]:
    return [unit(i, **kw) for i in range(1, n + 1)]


ON = FakeSwitches()


# ---------------------------------------------------------------- rule 0 (added)
# Every rule-0 case is in one table: test_unorderable.py,
# test_rule_0_leaves_out_what_cannot_take_an_order_or_move


# ---------------------------------------------------------------- rule 1


@pytest.mark.parametrize(
    "switches", [FakeSwitches(master=False), FakeSwitches(off=["baneling_split"])]
)
def test_rule1_master_and_behavior_switch(switches: FakeSwitches) -> None:
    m, _, _ = make()
    decision = m.try_acquire(req(1), snapshot(army()), switches)
    assert not decision.accepted and decision.rule == 1
    assert m.try_acquire(req(1), snapshot(army()), ON).accepted


# ---------------------------------------------------------------- rule 2


def test_rule2_human_cooldown_blocks_even_emergencies() -> None:
    m, _, _ = make()
    snap = snapshot(army(), loop=100)
    assert m.try_acquire(req(1), snap, ON).accepted
    m.human_override({1}, snap)
    assert m.state(1, 100) is TagState.HUMAN_COOLDOWN
    for loop in (101, 100 + HUMAN_COOLDOWN - 1):
        d = m.try_acquire(req(1, emergency=True), snapshot(army(), loop=loop), ON)
        assert not d.accepted and d.rule == 2
    assert m.state(1, 100 + HUMAN_COOLDOWN) is TagState.FREE
    assert m.try_acquire(req(1), snapshot(army(), loop=100 + HUMAN_COOLDOWN), ON).accepted


# ---------------------------------------------------------------- rule 3


def test_rule3_cooldown_blocks_unless_emergency() -> None:
    m, ledger, _ = make()
    assert m.try_acquire(req(1), snapshot(army(), loop=100), ON).accepted
    m.release(1, EndReason.DONE, snapshot(army(), loop=110), ledger)
    assert m.state(1, 111) is TagState.COOLDOWN
    d = m.try_acquire(req(1), snapshot(army(), loop=111), ON)
    assert not d.accepted and d.rule == 3
    assert m.try_acquire(
        req(1, emergency=True, priority=100), snapshot(army(), loop=111), ON
    ).accepted
    # a cast waits for no cooldown (deviation 202: march let a tank go as the fight started,
    # and auto_deploy's siege waited it out); the human's cooldown still holds it (rule 2)
    m3, ledger3, _ = make()
    assert m3.try_acquire(req(1), snapshot(army(), loop=100), ON).accepted
    m3.release(1, EndReason.DONE, snapshot(army(), loop=110), ledger3)
    siege = replace(req(1), behavior="auto_deploy", cast=True)
    assert m3.try_acquire(siege, snapshot(army(), loop=111), ON).accepted
    m3.human_override({1}, snapshot(army(), loop=112))
    d = m3.try_acquire(siege, snapshot(army(), loop=113), ON)
    assert not d.accepted and d.rule == 2
    m2, ledger2, _ = make()
    assert m2.try_acquire(req(1), snapshot(army(), loop=100), ON).accepted
    m2.release(1, EndReason.TIMEOUT, snapshot(army(), loop=110), ledger2)
    assert m2.state(1, 110 + COOLDOWN) is TagState.FREE
    assert m2.try_acquire(req(1), snapshot(army(), loop=110 + COOLDOWN), ON).accepted


# ---------------------------------------------------------------- rule 4


def test_rule4_min_human_quiet() -> None:
    m, _, _ = make()
    quiet = CFG.behaviors.baneling_split.min_human_quiet_loops  # 9 (test_baneling_split)
    m.note_human_command(1, 100)
    d = m.try_acquire(req(1, quiet=quiet), snapshot(army(), loop=100 + quiet), ON)
    assert not d.accepted and d.rule == 4
    assert m.try_acquire(req(1, quiet=quiet), snapshot(army(), loop=100 + quiet + 1), ON).accepted


def test_rule4_zero_quiet_still_blocks_the_same_loop() -> None:
    """Dodge has min_human_quiet_ms 0, but a unit the human commands this loop stays his."""
    m, _, _ = make()
    m.note_human_command(1, 100)
    d = m.try_acquire(req(1, quiet=0, emergency=True), snapshot(army(), loop=100), ON)
    assert not d.accepted and d.rule == 4
    assert m.try_acquire(req(1, quiet=0), snapshot(army(), loop=101), ON).accepted


# ---------------------------------------------------------------- rule 5


def test_rule5_max_fraction_of_the_army() -> None:
    m, _, _ = make()
    snap = snapshot(army(10))  # 10 x 0.4 = 4
    assert [m.try_acquire(req(t), snap, ON).accepted for t in range(1, 6)] == [True] * 4 + [False]
    assert m.try_acquire(req(5), snap, ON).rule == 5


def test_rule5_workers_and_structures_do_not_count_as_army() -> None:
    m, _, _ = make()
    units = [
        *army(2),
        *[unit(100 + i, "SCV") for i in range(20)],
        unit(200, "BARRACKS", is_structure=True),
    ]
    snap = snapshot(units)  # army 2 -> 0.8: one lease
    assert m.try_acquire(req(1), snap, ON).accepted
    assert m.try_acquire(req(2), snap, ON).rule == 5


def test_rule5_max_concurrent() -> None:
    m, _, _ = make(max_concurrent=2)
    snap = snapshot(army(40))
    assert [m.try_acquire(req(t), snap, ON).accepted for t in (1, 2, 3)] == [True, True, False]


def uncapped(tag: int) -> LeaseRequest:
    """effect_dodge's request (behaviors.effect_dodge.capped: false; deviation 298)."""
    return replace(req(tag, "effect_dodge", priority=100, emergency=True), capped=False)


def test_rule5_an_uncapped_request_is_in_neither_cap_and_takes_no_room() -> None:
    """A battlecruiser and a viking under two biles (army 2 x 0.4 = 0.8: one lease) both dodge;
    with max_concurrent 2, a nuke's twenty do; with no army at all (SCVs), every one does.
    And dodges take no room from the others, on or ended: half of an army of 20 dodging still
    lets baneling_split take its 8 (20 x 0.4) of the other half, and max_concurrent's 2."""
    m, _, _ = make()
    snap = snapshot(army(2))
    assert [m.try_acquire(uncapped(t), snap, ON).accepted for t in (1, 2)] == [True, True]
    m2, _, _ = make(max_concurrent=2)
    snap = snapshot(army(40))
    assert all(m2.try_acquire(uncapped(t), snap, ON).accepted for t in range(1, 21))
    m3, _, _ = make()
    workers = snapshot([unit(100 + i, "SCV") for i in range(5)])  # army 0: no capped lease
    assert m3.try_acquire(req(100), workers, ON).rule == 5
    assert all(m3.try_acquire(uncapped(100 + i), workers, ON).accepted for i in range(5))
    # no room taken
    m, ledger, _ = make()
    snap = snapshot(army(20))
    assert all(m.try_acquire(uncapped(t), snap, ON).accepted for t in range(1, 11))
    assert all(not m.leases[t].capped for t in range(1, 11))
    split = [m.try_acquire(req(t), snap, ON).accepted for t in range(11, 20)]
    assert split == [True] * 8 + [False]
    for t in range(1, 11):  # the dodges end: the share is as it was
        m.release(t, EndReason.DONE, snap, ledger)
    assert m.try_acquire(req(19), snap, ON).rule == 5
    m2, _, _ = make(max_concurrent=2)
    assert all(m2.try_acquire(uncapped(t), snap, ON).accepted for t in range(1, 6))
    assert [m2.try_acquire(req(t), snap, ON).accepted for t in (6, 7, 8)] == [True, True, False]


def test_rule5_a_capped_dodge_is_held_as_before() -> None:
    """behaviors.effect_dodge.capped: true, the old rule: one of the two (deviation 296)."""
    m, _, _ = make()
    snap = snapshot(army(2))
    capped = req(1, "effect_dodge", priority=100, emergency=True)
    assert capped.capped and m.try_acquire(capped, snap, ON).accepted
    d = m.try_acquire(replace(capped, tag=2), snap, ON)
    assert not d.accepted and d.rule == 5


def test_rule5_does_not_block_a_preemption_at_the_cap() -> None:
    m, _, _ = make()
    snap = snapshot(army(10))
    for t in range(1, 5):
        assert m.try_acquire(req(t), snap, ON).accepted
    assert m.try_acquire(req(1, "effect_dodge", priority=100, emergency=True), snap, ON).accepted
    assert len(m.leases) == 4


# ---------------------------------------------------------------- rule 6


def test_rule6_higher_priority_preempts_without_a_command_and_keeps_prior() -> None:
    events: list[dict[str, Any]] = []
    sink = FakeSink()
    m = LeaseManager(CFG.lease, step_loops=2, on_event=lambda e, **f: events.append(f))
    ledger = CommandLedger(sink, m.is_leased, 8)
    marine = unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))])
    assert m.try_acquire(req(1), snapshot([marine, *army(10)[1:]]), ON).accepted
    original_prior = m.leases[1].prior
    moved = unit(1, orders=[order(MOVE_MOVE, (40.0, 40.0))])  # the split's own move
    d = m.try_acquire(req(1, "effect_dodge", priority=100), snapshot([moved, *army(10)[1:]]), ON)
    assert d.accepted
    lease = m.leases[1]
    assert lease.behavior == "effect_dodge"
    assert lease.prior is original_prior  # not the split's MOVE
    assert sink.sent == []
    assert [e["reason"] for e in events if e.get("event") == "release"] == ["preempted"]
    assert ledger.stats.issued == 0


@pytest.mark.parametrize(
    ("behavior", "priority", "why"),
    [
        ("effect_dodge", 90, "equal or higher"),
        ("low_hp_retreat", 50, "equal or higher"),
        ("baneling_split", 95, "already leased by this behavior"),
    ],
)
def test_rule6_rejects_equal_lower_or_same_behavior(behavior: str, priority: int, why: str) -> None:
    m, _, _ = make()
    snap = snapshot(army())
    assert m.try_acquire(req(1), snap, ON).accepted
    d = m.try_acquire(req(1, behavior, priority), snap, ON)
    assert not d.accepted and d.rule == 6 and why in d.why
    assert m.leases[1].behavior == "baneling_split"


def test_rules_are_checked_in_order() -> None:
    """Switched off (1) wins over human cooldown (2), which wins over cooldown (3)..."""
    m, _, _ = make()
    snap = snapshot(army(), loop=100)
    m.try_acquire(req(1), snap, ON)
    m.human_override({1}, snap)
    assert m.try_acquire(req(1), snapshot(army(), loop=101), FakeSwitches(master=False)).rule == 1
    assert m.try_acquire(req(1), snapshot(army(), loop=101), ON).rule == 2


# ---------------------------------------------------------------- tick and the state machine


def test_state_machine_free_leased_cooldown_free() -> None:
    m, ledger, _ = make()
    assert m.state(1, 100) is TagState.FREE
    m.try_acquire(req(1), snapshot(army(), loop=100), ON)
    assert m.state(1, 100) is TagState.LEASED
    ended = m.tick(snapshot(army(), loop=102), {"baneling_split": Always()}, ON, ledger)
    assert [e.reason for e in ended] == [EndReason.DONE]
    assert m.state(1, 103) is TagState.COOLDOWN
    assert m.state(1, 102 + COOLDOWN) is TagState.FREE


@pytest.mark.parametrize(
    ("snap_kw", "behaviors", "switches", "reason"),
    [
        ({"dead": [1]}, {"baneling_split": Never()}, ON, EndReason.UNIT_DIED),
        ({}, {"baneling_split": Never()}, FakeSwitches(master=False), EndReason.DISABLED),
        ({}, {"baneling_split": Never()}, FakeSwitches(off=["baneling_split"]), EndReason.DISABLED),
        ({}, {}, ON, EndReason.DISABLED),  # behavior not registered
        ({}, {"baneling_split": Always()}, ON, EndReason.DONE),
    ],
)
def test_tick_end_conditions(
    snap_kw: dict[str, Any], behaviors: dict[str, Any], switches: FakeSwitches, reason: EndReason
) -> None:
    m, ledger, _ = make()
    m.try_acquire(req(1), snapshot(army(), loop=100), ON)
    ended = m.tick(snapshot(army(), loop=102, **snap_kw), behaviors, switches, ledger)
    assert [e.reason for e in ended] == [reason]
    assert not m.leases


def test_unit_missing_from_snapshot_is_dead() -> None:
    m, ledger, sink = make()
    m.try_acquire(req(1), snapshot(army(), loop=100), ON)
    ended = m.tick(snapshot(army()[1:], loop=102), {"baneling_split": Never()}, ON, ledger)
    assert [e.reason for e in ended] == [EndReason.UNIT_DIED]
    assert sink.sent == [] and m.state(1, 103) is TagState.FREE


# ---------------------------------------------------------------- invariant 3


def test_invariant3_no_lease_outlasts_max_loops() -> None:
    """Every step_loops x max_loops x start offset (was a 36-test grid): one TIMEOUT within
    max_loops and not cut much shorter than asked. A failure lists every bad case."""
    bad: list[str] = []
    for step_loops, max_loops, start_offset in itertools.product(
        (1, 2, 4), (7, 27, 34, 45), (0, 1, 3)
    ):
        case = f"step_loops {step_loops}, max_loops {max_loops}, start_offset {start_offset}"
        m, ledger, _ = make(step_loops=step_loops)
        start = 100 + start_offset
        m.try_acquire(req(1, max_loops=max_loops), snapshot(army(), loop=start), ON)
        loop, ended = start, []
        while not ended and loop - start <= max_loops:
            loop += step_loops
            ended = m.tick(snapshot(army(), loop=loop), {"baneling_split": Never()}, ON, ledger)
        if [item.reason for item in ended] != [EndReason.TIMEOUT]:
            bad.append(f"{case}: ended {[item.reason for item in ended]} at +{loop - start}")
            continue
        held = ended[0].loop - start
        if not max_loops - step_loops < held <= max_loops:
            bad.append(f"{case}: held {held} loops")
    assert not bad, "\n".join(bad)


# ---------------------------------------------------------------- restore


def test_restore_prior_point_order_is_reissued_while_still_leased() -> None:
    m, ledger, sink = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))])
    m.try_acquire(req(1), snapshot([marine, *army(9)[1:]]), ON)
    seen_leased: list[bool] = []
    original = sink.send

    def spy(tag: int, command: Command) -> bool:
        seen_leased.append(m.is_leased(tag))
        return original(tag, command)

    sink.send = spy  # type: ignore[method-assign]
    m.release(1, EndReason.DONE, snapshot([marine]), ledger)
    assert sink.sent == [(1, Command(ATTACK_ATTACK, target_point=(70.0, 70.0)))]
    assert seen_leased == [True]  # the restore went out before the lease was dropped
    assert ledger.issue(1, Command.halt(), 101, 11) is None  # nothing after it


def test_restore_prior_idle_sends_nothing() -> None:
    m, ledger, sink = make()
    m.try_acquire(req(1), snapshot(army()), ON)
    ended = m.release(1, EndReason.TIMEOUT, snapshot(army()), ledger)
    assert ended.restore is None and sink.sent == []


def test_restore_prior_target_unit_alive_and_gone() -> None:
    scv = unit(5, "SCV", orders=[order(HARVEST_GATHER_SCV, target=900)])
    lease = Lease(5, "x", 1, 0, 10, OrderSnapshot.of(scv, {900: (10.0, 10.0)}), "prior")
    assert lease.prior.target_last_point == (10.0, 10.0)
    alive = snapshot([scv], positions={5: scv.position, 900: (10.0, 10.0)})
    assert restore_command(lease, alive) == Command(HARVEST_GATHER_SCV, target_tag=900)
    gone = snapshot([scv], positions={5: scv.position})
    assert restore_command(lease, gone) == Command.attack_move_to((10.0, 10.0))


def test_a_carriers_interceptor_build_is_never_given_back() -> None:
    """Deviation 362: a carrier building interceptors shows BUILD_INTERCEPTORS (1042) first and
    your a-move after it. The lease's prior is your a-move, given back at the end, while it builds
    again (the copilot's attack under the build); a carrier only building gets nothing back: the
    game refused the build as a restore (NotSupported) and backed the carrier off 10 s."""
    build, amove = order(1042), order(ATTACK_ATTACK, (70.0, 70.0))
    cases = {
        "your a-move under the build": (
            (build, amove),
            [(1, Command.attack_move_to((70.0, 70.0)))],
        ),
        "only building": ((build,), []),
    }
    for name, (orders, sent) in cases.items():
        m, ledger, sink = make()
        carrier = unit(1, "CARRIER", orders=orders)
        m.try_acquire(req(1, "air_focus", 44), snapshot([carrier, *army(9)[1:]]), ON)
        at_end = replace(carrier, orders=(build, order(ATTACK_ATTACK, target=900)))
        m.release(1, EndReason.DONE, snapshot([at_end]), ledger)
        assert sink.sent == sent, name
    old = Lease(1, "x", 1, 0, 10, OrderSnapshot(1042), "prior")  # never captured so: still none
    assert restore_command(old, snapshot([unit(1, "CARRIER", orders=[build])])) is None


def test_tick_tracks_the_prior_targets_last_position() -> None:
    m, ledger, sink = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, target=900)])
    m.try_acquire(
        req(1),
        snapshot([marine, *army(9)[1:]], positions={1: marine.position, 900: (60.0, 60.0)}),
        ON,
    )
    m.tick(
        snapshot([marine], loop=102, positions={1: marine.position, 900: (64.0, 61.0)}),
        {"baneling_split": Never()},
        ON,
        ledger,
    )
    m.tick(
        snapshot([marine], loop=104, positions={1: marine.position}),
        {"baneling_split": Always()},
        ON,
        ledger,
    )
    assert sink.sent == [(1, Command.attack_move_to((64.0, 61.0)))]


@pytest.mark.parametrize(("restore", "ability"), [("idle", STOP_STOP), ("hold", HOLDPOSITION_HOLD)])
def test_restore_idle_and_hold(restore: RestoreMode, ability: int) -> None:
    m, ledger, sink = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))])
    m.try_acquire(req(1, restore=restore), snapshot([marine, *army(9)[1:]]), ON)
    m.release(1, EndReason.DONE, snapshot([marine]), ledger)
    assert sink.sent == [(1, Command(ability))]


@pytest.mark.parametrize(
    "reason", [EndReason.HUMAN_OVERRIDE, EndReason.UNIT_DIED, EndReason.PREEMPTED]
)
def test_no_restore_for_override_death_preemption(reason: EndReason) -> None:
    m, ledger, sink = make()
    marine = unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))])
    m.try_acquire(req(1), snapshot([marine, *army(9)[1:]]), ON)
    ended = m.release(1, reason, snapshot([marine]), ledger)
    assert ended.restore is None and sink.sent == []


def test_human_override_ends_only_leased_units_and_notes_all() -> None:
    m, _, sink = make()
    m.try_acquire(req(1), snapshot(army(), loop=100), ON)
    ended = m.human_override({1, 2}, snapshot(army(), loop=104), {1: "A"})
    assert [(e.lease.tag, e.reason) for e in ended] == [(1, EndReason.HUMAN_OVERRIDE)]
    assert m.last_human_loop == {1: 104, 2: 104}
    assert m.state(2, 105) is TagState.FREE  # commanding a free unit is not a takeover
    assert sink.sent == []


def test_a_unit_taken_back_again_and_again_stays_yours_longer() -> None:
    """Round 2 (2026-11-25, deviation 171, the coordinator's call): a unit taken back 3 times
    in 30 s, the copilot back each time after 3 s. Each take-back within takeback_window_s
    doubles the cooldown (3, 6, 12 s, at most takeback_max_s); a quiet window starts over."""
    from fakes import config as make_config

    from copilot.config import seconds_to_loops
    from copilot.lease.manager import LeaseManager

    cfg = make_config()
    m = LeaseManager(cfg.lease)
    base = seconds_to_loops(cfg.lease.human_cooldown_s)
    longest = seconds_to_loops(cfg.lease.takeback_max_s)
    got = [m.human_cooldown(1, loop) for loop in (100, 300, 500, 700)]
    assert got == [base, 2 * base, 4 * base, longest]  # 3, 6, 12 s, then the cap
    quiet = 700 + seconds_to_loops(cfg.lease.takeback_window_s) + 1
    assert m.human_cooldown(1, quiet) == base  # a quiet window: Steven's 3 s again
    assert m.human_cooldown(2, 100) == base  # per unit
    off = LeaseManager(make_config({"lease": {"takeback_backoff": False}}).lease)
    assert [off.human_cooldown(1, loop) for loop in (100, 300, 500)] == [base] * 3
