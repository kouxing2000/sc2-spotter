"""Units that cannot take an order (simtest 2026-11-25, deviation 108): unseen_fire's moves to a
sentry were refused 10 times (YouCantIssueCommandsToThatUnit: an oracle's Stasis Ward), and its
restore of your group attack-move to a widow mine twice (NotSupported: it has no weapon). Rule 0
keeps such units out of every behavior's leases, a lease ends without a restore when its unit
is caught, a refusal that says so backs the unit off, and an attack restored to a unit with no
weapon is a move."""

from __future__ import annotations

from typing import Any

from fakes import FakeSink, FakeSwitches, config, snapshot, unit

from copilot.config import seconds_to_loops
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager, restore_command
from copilot.lease.models import (
    ATTACK_ATTACK,
    MOVE_MOVE,
    NO_ORDERS,
    ROOTED,
    Command,
    EndReason,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    can_move,
    takes_orders,
)
from copilot.snapshot import ObservedError, Snapshot, UnitView

CFG = config()
ON = FakeSwitches()
BACKOFF = seconds_to_loops(CFG.lease.refused_backoff_s)


class Never:
    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return False


def make() -> tuple[LeaseManager, CommandLedger, FakeSink]:
    sink = FakeSink()
    manager = LeaseManager(CFG.lease, step_loops=2)
    return manager, CommandLedger(sink, manager.is_leased, 8), sink


def req(tag: int, behavior: str = "unseen_fire", macro: bool = False, **kw: Any) -> LeaseRequest:
    return LeaseRequest(tag, behavior, 48, 67, "keep", macro=macro, **kw)


def army(*units: UnitView) -> list[UnitView]:
    return [unit(9, "MARINE"), unit(10, "MARINE"), *units]  # enough army for rule 5


def test_the_buff_names_are_burnysc2s_and_the_games() -> None:
    """Rule 3: in burnysc2 7.3.0 and in data/stableid-98745.json."""
    import json
    from pathlib import Path

    from sc2.ids.buff_id import BuffId

    from copilot.config import REPO_ROOT

    assert set(BuffId.__members__) >= NO_ORDERS | ROOTED
    data = json.loads(next(Path(REPO_ROOT, "data").glob("stableid-*.json")).read_text("utf-8"))
    game = {b["name"].upper() for b in data["Buffs"]}
    assert game >= NO_ORDERS | ROOTED


def test_rule_0_leaves_out_what_cannot_take_an_order_or_move() -> None:
    """Rule 0, every case in one table (it was four tests, two in test_lease_manager.py):
    - a unit missing, dead or a structure is no own living unit; an SCV that is constructing
      is busy;
    - test audit (2026-11-25): the game refused low_hp_retreat's and auto_join's orders to
      zealots and stalkers still warping in (NotSupported), and effect_dodge's move of larva;
      a macro behavior morphs larva;
    - a sentry in stasis takes no order of any behavior; a fungaled marine cannot move, but
      it may mine;
    - a sieged tank (range 13) qualifies for kite and low_hp_retreat by range alone; their
      step back would be refused like unseen_fire's moves to a widow mine. A burrowed roach
      moves with Tunneling Claws.
    Each row gets a manager of its own; a failure lists every row that went wrong."""
    sentry = unit(1, "SENTRY", buffs=frozenset({"ORACLESTASISTRAPTARGET"}))
    rooted = unit(2, "MARINE", buffs=frozenset({"FUNGALGROWTH"}))
    assert not takes_orders(sentry) and takes_orders(rooted) and not can_move(rooted)
    units = [
        sentry,
        rooted,
        unit(3, "SIEGETANKSIEGED"),
        unit(4, "WIDOWMINEBURROWED"),
        unit(5, "ZERGLINGBURROWED", is_burrowed=True),
        unit(6, "ROACHBURROWED", is_burrowed=True),
        unit(7, "STALKER", warping=True),
        unit(8, "LARVA"),
        unit(11, "STALKER"),
        unit(12, "SCV", is_constructing=True),
        unit(13, "BARRACKS", is_structure=True),
        unit(14, "MARINE"),  # dead this step
    ]
    snap = snapshot(army(*units), dead=[14])
    no_unit, no_orders, no_move = "not an own living unit", "cannot take orders", "cannot move"
    micro = ("unseen_fire", "kite", "low_hp_retreat", "auto_join", "effect_dodge")
    rows: list[tuple[int, str, bool, str | None]] = [  # tag, behavior, macro, why (None: taken)
        (99, "baneling_split", False, no_unit),  # missing
        (14, "baneling_split", False, no_unit),
        (13, "baneling_split", False, no_unit),
        (12, "baneling_split", False, "SCV is constructing"),
        *[(1, behavior, False, no_orders) for behavior in micro],
        (1, "auto_supply", True, no_orders),
        (2, "unseen_fire", False, "rooted"),
        (2, "auto_gas", True, None),
        *[(3, behavior, False, no_move) for behavior in ("kite", "low_hp_retreat", "effect_dodge")],
        *[(4, behavior, False, no_move) for behavior in ("kite", "low_hp_retreat", "effect_dodge")],
        *[
            (5, b, False, no_move + " (burrowed)")
            for b in ("kite", "low_hp_retreat", "effect_dodge")
        ],
        (6, "kite", False, None),
        (7, "low_hp_retreat", False, "not ready (warping in)"),
        (7, "auto_join", False, "not ready (warping in)"),
        (8, "effect_dodge", False, no_move),
        (8, "low_hp_retreat", True, None),
        (11, "low_hp_retreat", False, None),
    ]
    bad = []
    for tag, behavior, macro, why in rows:
        manager, _, _ = make()
        decision = manager.try_acquire(req(tag, behavior, macro=macro), snap, ON)
        if why is None and not decision.accepted:
            bad.append(
                f"{tag} {behavior} macro={macro}: refused, rule {decision.rule}: {decision.why}"
            )
        elif why is not None and (decision.accepted or (decision.rule, decision.why) != (0, why)):
            bad.append(f"{tag} {behavior} macro={macro}: {decision} (expected rule 0: {why})")
    assert not bad, "\n".join(bad)


def test_a_unit_caught_mid_lease_ends_without_a_restore() -> None:
    manager, ledger, sink = make()
    free = unit(1, "MARINE")
    assert manager.try_acquire(req(1), snapshot(army(free)), ON).accepted
    caught = unit(1, "MARINE", buffs=frozenset({"ORACLESTASISTRAPTARGET"}))
    (ended,) = manager.tick(snapshot(army(caught), loop=110), {"unseen_fire": Never()}, ON, ledger)
    assert ended.reason is EndReason.CANNOT_ORDER and ended.restore is None and sink.sent == []


def test_a_refusal_that_says_the_unit_cannot_take_it_backs_it_off() -> None:
    manager, ledger, sink = make()
    snap = snapshot(army(unit(1, "SENTRY")), loop=100)
    assert manager.try_acquire(req(1), snap, ON).accepted
    issued = ledger.issue(1, Command.move_to((40.0, 40.0)), 100, 10, behavior="unseen_fire")
    assert issued is not None
    refused = ledger.note_errors(
        [ObservedError(1, MOVE_MOVE, "YouCantIssueCommandsToThatUnit")], 102
    )
    assert refused == [(1, "unseen_fire", "YouCantIssueCommandsToThatUnit")]
    later = snapshot(army(unit(1, "SENTRY")), loop=102)
    ended = manager.game_refused(1, refused[0][2], "unseen_fire", later, ledger)
    assert ended is not None and ended.reason is EndReason.CANNOT_ORDER and ended.restore is None
    assert len(sink.sent) == 1  # the move only: no restore after it
    for loop, behavior in ((104, "kite"), (102 + BACKOFF - 2, "low_hp_retreat")):
        decision = manager.try_acquire(req(1, behavior), snapshot(army(unit(1)), loop=loop), ON)
        assert not decision.accepted and "backing off" in decision.why
    after = snapshot(army(unit(1)), loop=102 + BACKOFF + 1)
    assert manager.try_acquire(req(1, "kite"), after, ON).accepted
    # a refusal of another kind is the behavior's own business: no back-off
    assert manager.game_refused(9, "NotEnoughMinerals", "auto_worker", later, ledger) is None
    assert manager.try_acquire(req(9, "auto_worker", macro=True), later, ON).accepted


def test_an_attack_restored_to_a_unit_with_no_weapon_is_a_move() -> None:
    """Your group's attack-move ran through unseen_fire's lease on a widow mine; restore keep
    gave it back as ATTACK, which SC2 refuses to the mine alone (NotSupported)."""
    group = OrderSnapshot(ATTACK_ATTACK, target_point=(60.0, 60.0))

    def lease(tag: int) -> Lease:
        out = Lease(tag, "unseen_fire", 48, 100, 67, group, "keep")
        out.group_order_step = 12
        return out

    mine = unit(1, "WIDOWMINE", weapon_cooldown=-1.0)  # the snapshot's -1: no weapon
    marine = unit(2, "MARINE", weapon_cooldown=0.0)
    carrier = unit(3, "CARRIER", weapon_cooldown=-1.0, is_flying=True)  # no weapon in the data
    snap = snapshot([mine, marine, carrier])
    assert restore_command(lease(1), snap) == Command(MOVE_MOVE, target_point=(60.0, 60.0))
    assert restore_command(lease(2), snap) == Command(ATTACK_ATTACK, target_point=(60.0, 60.0))
    # a carrier attacks all the same (threats.weapon_ranges, the pipeline's LeaseManager):
    # its a-move stays an a-move (deviation 312; before, it flew on with a MOVE)
    armed = frozenset(CFG.threats.weapon_ranges)
    assert "CARRIER" in armed
    attack = Command(ATTACK_ATTACK, target_point=(60.0, 60.0))
    assert restore_command(lease(3), snap, armed) == attack
    assert restore_command(lease(1), snap, armed) == Command(MOVE_MOVE, target_point=(60.0, 60.0))


def test_unseen_fire_does_not_plan_a_pull_for_a_unit_in_stasis() -> None:
    from copilot.micro.behaviors.unseen_fire import UnseenFire

    fire = UnseenFire(CFG.behaviors.unseen_fire)
    held = unit(1, "SENTRY", speed=3.15, buffs=frozenset({"ORACLESTASISTRAPTARGET"}))
    free = unit(2, "SENTRY", speed=3.15)
    snap = snapshot([held, free])
    assert not fire.eligible(held, snap) and fire.eligible(free, snap)
