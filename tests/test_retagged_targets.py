"""A gather whose target was a snapshot mineral (out of vision): SC2 gives the field a new tag
once it is seen, so the echo names another target (Protoss session, 2026-11-23: three of
idle_worker's balancing gathers read as human commands, released with the human cooldown,
3 echoes missing). The ledger matches it by the target's position; idle_worker targets visible
fields first and waits a step for a base whose fields are all still snapshots."""

from __future__ import annotations

from dataclasses import replace

from fakes import FakeSink, config, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.intent.detector import IntentDetector
from copilot.lease.ledger import CommandLedger
from copilot.lease.models import Command
from copilot.macro.idle_worker import IdleWorker
from copilot.races import get_race
from copilot.snapshot import ObservedCommand, OrderView

GATHER = AbilityId.HARVEST_GATHER_PROBE.value
SPOT = (65.0, 56.0)
OLD, NEW = 950, 99950  # the field's tag as a snapshot, and once seen


def ledger_with_gather(target_pos: tuple[float, float] | None = SPOT) -> CommandLedger:
    ledger = CommandLedger(FakeSink(), lambda _tag: True, match_loops=8)
    issued = ledger.issue(1, Command(GATHER, target_tag=OLD), 100, 5, target_pos=target_pos)
    assert issued is not None and issued.target_pos == target_pos
    return ledger


def echo(tag: int = 1, target: int = NEW) -> ObservedCommand:
    return ObservedCommand(100, GATHER, (tag,), None, target)


def test_an_echo_naming_the_field_by_its_new_tag_still_matches() -> None:
    ledger = ledger_with_gather()
    assert ledger.split(echo(), {NEW: SPOT}) == (set(), {1})
    assert ledger.stats.retagged == 1 and ledger.stats.as_dict()["retagged_targets"] == 1


def test_a_really_different_target_or_unit_is_still_a_human_command() -> None:
    far = ledger_with_gather()
    assert far.split(echo(), {NEW: (SPOT[0] + 1.0, SPOT[1])}) == ({1}, set())  # another field
    other = ledger_with_gather()
    assert other.split(echo(tag=2), {NEW: SPOT}) == ({2}, set())  # another unit
    unknown = ledger_with_gather()
    assert unknown.split(echo(), {}) == ({1}, set())  # the new tag is nowhere to be seen
    blind = ledger_with_gather(target_pos=None)  # no recorded position: exact tags only
    assert blind.split(echo(), {NEW: SPOT}) == ({1}, set())
    exact = ledger_with_gather()
    assert exact.split(echo(target=OLD), None) == (set(), {1})  # the old rule still holds


def test_intent_detection_does_not_take_it_for_a_human_command() -> None:
    cfg = config()
    ledger = ledger_with_gather()
    detector = IntentDetector(cfg.intent, ledger, group_min_units=cfg.lease.group_order_min_units)
    probe = unit(1, "PROBE", pos=(62.0, 58.0), orders=(OrderView(GATHER, target_tag=NEW),))
    snap = replace(
        snapshot([probe], loop=102, step=6, positions={1: probe.position, NEW: SPOT}),
        commands=(echo(),),
    )
    detection = detector.detect(snap, {})
    assert detection.human_commands == [] and 1 not in detection.tags


# ---------------------------------------------------------------- picking the field


TERRAN = get_race("terran")
NEXUS_LIKE = 200


def natural_snap(snapshots: set[int], loop: int = 200):  # type: ignore[no-untyped-def]
    from fakes import MAIN, cc, miners_at
    from fakes import MAIN_FIELDS as MAIN_MINERALS
    from fakes import NATURAL_FIELDS as NATURAL_MINERALS

    own = [
        cc(MAIN, (30.0, 30.0), assigned=22),
        cc(NEXUS_LIKE, (60.0, 60.0), assigned=0),
        *miners_at(MAIN_MINERALS, 1, 22, 28.0),
    ]
    snap = snapshot(own, loop=loop, mineral_fields={**MAIN_MINERALS, **NATURAL_MINERALS})
    return replace(snap, snapshot_minerals=frozenset(snapshots))


def test_a_visible_field_is_picked_before_a_nearer_snapshot() -> None:
    from fakes import NATURAL_FIELDS as NATURAL_MINERALS

    worker = IdleWorker(config().macro.idle_worker, TERRAN)
    fields = sorted(NATURAL_MINERALS)
    snap = natural_snap(set(fields[:-1]))  # only the last field is seen
    hall = snap.own[NEXUS_LIKE]
    near_first = unit(500, "SCV", pos=NATURAL_MINERALS[fields[0]])
    assert worker._field_at(hall, near_first, snap) == fields[-1]
    all_fog = natural_snap(set(fields))
    assert worker._field_at(all_fog.own[NEXUS_LIKE], near_first, all_fog) == fields[0]  # fallback


def test_balancing_waits_a_step_for_a_base_whose_fields_are_all_snapshots() -> None:
    from fakes import NATURAL_FIELDS as NATURAL_MINERALS

    worker = IdleWorker(config().macro.idle_worker, TERRAN)
    assert worker.find_triggers(natural_snap(set(NATURAL_MINERALS))) == []  # nothing seen yet
    requests = worker.find_triggers(natural_snap(set(), loop=202))  # seen the next step
    assert len(requests) == 4
