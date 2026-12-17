"""Auto-macro behaviors (deviation 36): idle_worker, auto_supply, auto_repair, and their modes."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fakes import GATHER_SCV as GATHER
from fakes import (
    MAIN,
    NATURAL,
    TERRAN,
    FakeSink,
    Game,
    cc,
    config,
    miners_at,
    scv,
    snapshot,
    supply_snap,
    unit,
)
from fakes import MAIN_FIELDS as MAIN_MINERALS
from fakes import NATURAL_FIELDS as NATURAL_MINERALS
from fakes import macro_lease as lease
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.ledger import CommandLedger
from copilot.lease.models import Command, Lease, OrderSnapshot
from copilot.macro.auto_repair import EFFECT_REPAIR_SCV, AutoRepair
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.idle_worker import IdleWorker
from copilot.snapshot import ObservedToggle, OrderView, UnitView

CFG = config()
# idle_worker alone: auto_repair toggles also take macro lease slots.
NO_REPAIR = config({"macro": {"auto_repair": {"mode": "off"}}})
HARVEST_GATHER_SCV = AbilityId.HARVEST_GATHER_SCV.value
TERRANBUILD_SUPPLYDEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
IDLE_LOOPS = seconds_to_loops(CFG.macro.idle_worker.idle_s)


MINERALS = {900: (25.0, 30.0), 901: (25.0, 32.0), 950: (70.0, 70.0)}


# ---------------------------------------------------------------- defaults and modes


# ---------------------------------------------------------------- idle_worker


def test_idle_worker_waits_idle_s_then_sends_to_minerals() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    own = [cc(), scv(1)]
    assert worker.find_triggers(snapshot(own, loop=100, mineral_fields=MINERALS)) == []
    assert (
        worker.find_triggers(snapshot(own, loop=100 + IDLE_LOOPS - 1, mineral_fields=MINERALS))
        == []
    )
    (request,) = worker.find_triggers(snapshot(own, loop=100 + IDLE_LOOPS, mineral_fields=MINERALS))
    assert request.tag == 1 and request.macro and request.restore == "keep"
    snap = snapshot(own, loop=100 + IDLE_LOOPS, mineral_fields=MINERALS)
    command = worker.step(own[1], lease("idle_worker"), snap)
    assert command == Command(HARVEST_GATHER_SCV, target_tag=901)  # nearest field at that base


def test_idle_worker_prefers_a_base_with_room_and_skips_busy_or_building() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    full = cc(100, (30.0, 30.0), assigned=16)
    room = cc(101, (70.0, 75.0), assigned=4)
    lone = scv(1)
    snap = snapshot([full, room, lone], mineral_fields=MINERALS)
    assert worker.mineral_for(lone, snap) == 950
    busy = IdleWorker(CFG.macro.idle_worker, TERRAN)
    builders = [cc(), scv(1, gathering=True), scv(2, is_constructing=True)]
    for loop in (100, 100 + IDLE_LOOPS):
        assert busy.find_triggers(snapshot(builders, loop=loop, mineral_fields=MINERALS)) == []


def test_idle_worker_remind_once_per_cooldown() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    own = [cc(), scv(1)]
    worker.observe(snapshot(own, loop=100))
    assert worker.remind(snapshot(own, loop=100 + IDLE_LOOPS)) == "idle_worker"
    assert worker.remind(snapshot(own, loop=100 + IDLE_LOOPS + 10)) is None
    later = 100 + IDLE_LOOPS + seconds_to_loops(CFG.macro.idle_worker.remind_cooldown_s)
    assert worker.remind(snapshot(own, loop=later)) == "idle_worker"


def building(tag: int, ability: int) -> UnitView:
    order = OrderView(ability, target_point=(36.0, 36.0))
    return unit(tag, "SCV", pos=(32.0, 32.0), orders=(order,), is_constructing=True)


def test_a_depot_builder_goes_back_to_mining_at_once() -> None:
    """Steven, G3 game 2026-11-22: "the scv after build the supply should go back immediately"."""
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    for loop in (100, 102, 104):
        builder = building(1, TERRANBUILD_SUPPLYDEPOT)
        assert (
            worker.find_triggers(snapshot([cc(), builder], loop=loop, mineral_fields=MINERALS))
            == []
        )
    found = worker.find_triggers(snapshot([cc(), scv(1)], loop=106, mineral_fields=MINERALS))
    assert [r.tag for r in found] == [1]


def test_other_builders_still_wait_idle_s() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    rax = AbilityId.TERRANBUILD_BARRACKS.value
    worker.find_triggers(snapshot([cc(), building(1, rax)], loop=100, mineral_fields=MINERALS))
    assert worker.find_triggers(snapshot([cc(), scv(1)], loop=102, mineral_fields=MINERALS)) == []
    later = snapshot([cc(), scv(1)], loop=102 + IDLE_LOOPS, mineral_fields=MINERALS)
    assert [r.tag for r in worker.find_triggers(later)] == [1]


def test_quick_return_only_right_after_the_depot() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    worker.find_triggers(
        snapshot([cc(), building(1, TERRANBUILD_SUPPLYDEPOT)], loop=100, mineral_fields=MINERALS)
    )
    for loop in range(102, 160, 2):  # mining for a while
        worker.observe(snapshot([cc(), scv(1, gathering=True)], loop=loop))
    assert worker.find_triggers(snapshot([cc(), scv(1)], loop=160, mineral_fields=MINERALS)) == []


def test_quick_return_after_is_the_races_and_checked() -> None:
    from dataclasses import replace as changed

    assert TERRAN.quick_return_after == {"TERRANBUILD_SUPPLYDEPOT"}
    typo = changed(TERRAN, quick_return_after=frozenset({"TERRANBUILD_DEPOT"}))
    assert typo.problems() == ["terran: not an AbilityId: TERRANBUILD_DEPOT"]


def test_macro_cap_and_no_army_needed_keep_restores_nothing() -> None:
    game = Game(NO_REPAIR)
    cap = game.copilot.cfg.lease.macro_max_concurrent  # Terran's (config/races/terran.yaml)
    assert cap == 6  # 4 before deviation 250: four repairers on one target
    game.add(cc(), *[scv(t, (32.0, 30.0 + t)) for t in range(1, cap + 2)])
    game.mineral_fields = MINERALS
    first: list[int] = []
    for _ in range(IDLE_LOOPS // game.step_loops + 3):
        _, sent = game.tick()
        first = [t for t, c in sent if c.ability_id == HARVEST_GATHER_SCV]
        if first:
            break
    assert len(first) == cap  # macro_max_concurrent, with no army at all
    for _ in range(3):
        game.tick()
    releases = [e for e in game.telemetry.of("lease") if e["event"] == "release"]
    assert releases and all(e["restore"] is None for e in releases)  # keep: nothing sent
    assert len([c for _, c in game.sink.sent if c.ability_id == HARVEST_GATHER_SCV]) == cap + 1


def test_scv_the_human_parked_is_left_alone_for_human_park_s() -> None:
    """Steven's game 2026-11-22: an SCV he moved to a build spot was pulled to mine. (A park
    of 10 s here, not the 60 s of the yaml: the same rule in a sixth of the steps.)"""
    short = {"auto_repair": {"mode": "off"}, "idle_worker": {"human_park_s": 10.0}}
    game = Game(config({"macro": short}))
    game.add(cc(), scv(1))
    game.mineral_fields = MINERALS
    game.human_command(1, [1], (40.0, 40.0))  # SMART on the ground: walk there
    game.own[1] = replace(game.own[1], orders=())  # arrived, waiting for the build order
    park = seconds_to_loops(game.cfg.macro.idle_worker.human_park_s)
    assert park > IDLE_LOOPS  # parked: longer than an idle worker waits
    while game.loop < 100 + park - game.step_loops:
        _, sent = game.tick()
        assert not [c for _, c in sent if c.ability_id == HARVEST_GATHER_SCV]
    # Once the park time is over it counts as idle, and gets the usual idle_s wait.
    for _ in range(IDLE_LOOPS // game.step_loops + 3):
        game.tick()
    assert [c.ability_id for _, c in game.sink.sent] == [HARVEST_GATHER_SCV]


def test_idle_after_a_build_or_a_mineral_click_is_not_parked() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    from fakes import observed

    worker.note_human_command(1, observed(90, TERRANBUILD_SUPPLYDEPOT, [1], (40.0, 40.0)), 90)
    worker.note_human_command(2, observed(90, 1, [2], target=900), 90)  # right-click a mineral
    worker.note_human_command(3, observed(90, 18, [3]), 90)  # hold: parked
    own = [cc(), scv(1), scv(2, (33.0, 32.0)), scv(3, (34.0, 32.0))]
    worker.observe(snapshot(own, loop=100, mineral_fields=MINERALS))
    later = snapshot(own, loop=100 + IDLE_LOOPS, mineral_fields=MINERALS)
    assert sorted(r.tag for r in worker.find_triggers(later)) == [1, 2]


# ---------------------------------------------------------------- auto_supply


def test_auto_supply_thresholds_minerals_and_placement() -> None:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    assert supply.find_triggers(supply_snap(left=4)) == []  # early threshold 3
    assert supply.find_triggers(supply_snap(left=3, minerals=99)) == []
    assert supply.find_triggers(supply_snap(left=3)) == [] and supply.placement_wanted
    supply.placement = (34.0, 34.0)
    (request,) = supply.find_triggers(supply_snap(left=3))
    assert request.tag == 1  # mining and nearest the spot
    assert supply.find_triggers(supply_snap(left=6, cap=46)) != []  # later: threshold 6
    assert supply.find_triggers(supply_snap(left=0, cap=200)) == []


def test_auto_supply_builds_once_then_waits() -> None:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    supply.placement = (34.0, 34.0)
    snap = supply_snap(left=2)
    builder = snap.own[1]
    command = supply.step(builder, lease("auto_supply"), snap)
    assert command == Command(TERRANBUILD_SUPPLYDEPOT, target_point=(34.0, 34.0))
    assert supply.placement is None  # a fresh spot next time
    assert supply.in_progress(supply_snap(left=2, loop=110))  # just ordered
    walking = replace(builder, orders=(OrderView(TERRANBUILD_SUPPLYDEPOT, None, (34.0, 34.0)),))
    assert supply.in_progress(supply_snap(left=2, own=[cc(), walking], loop=500))
    depot = unit(300, "SUPPLYDEPOT", is_structure=True, build_progress=0.4)
    assert supply.in_progress(supply_snap(left=2, own=[cc(), depot], loop=500))
    assert not supply.in_progress(supply_snap(left=2, loop=500))


# auto_supply's remind mode is the coach's supply_soon / supply_blocked: tests/test_coach.py


# ---------------------------------------------------------------- auto_repair


def test_auto_repair_toggles_each_scv_once_and_respects_the_human() -> None:
    repair = AutoRepair(CFG.macro.auto_repair, TERRAN)
    own = [cc(), scv(1), scv(2), scv(3)]
    assert [r.tag for r in repair.find_triggers(snapshot(own))] == [1, 2, 3]
    command = repair.step(own[1], lease("auto_repair", 1), snapshot(own))
    assert command == Command(EFFECT_REPAIR_SCV, toggle=True)
    repair.note_human_toggles(EFFECT_REPAIR_SCV, [2])
    repair.note_human_toggles(999, [3])  # another ability: ignored
    assert [r.tag for r in repair.find_triggers(snapshot(own))] == [3]


def test_auto_repair_remind_for_unrepaired_damage() -> None:
    repair = AutoRepair(CFG.macro.auto_repair, TERRAN)
    hurt = replace(cc(), health_percentage=0.5)
    assert repair.remind(snapshot([hurt, scv(1)])) == "repair"
    fixing = replace(scv(2), orders=(OrderView(EFFECT_REPAIR_SCV, target_tag=100),))
    fresh = AutoRepair(CFG.macro.auto_repair, TERRAN)
    assert fresh.remind(snapshot([hurt, fixing])) is None


def test_toggle_goes_through_the_ledger_and_echoes_are_filtered() -> None:
    sink = FakeSink()
    ledger = CommandLedger(sink, {1}.__contains__, 8)
    assert ledger.issue(1, Command.toggle_autocast(EFFECT_REPAIR_SCV), 100, 10) is not None
    assert ledger.issue(2, Command.toggle_autocast(EFFECT_REPAIR_SCV), 100, 10) is None  # no lease
    echo = ObservedToggle(100, EFFECT_REPAIR_SCV, (1,))
    assert ledger.split_toggle(echo) == (set(), {1})
    assert ledger.split_toggle(ObservedToggle(102, EFFECT_REPAIR_SCV, (1,))) == ({1}, set())


def test_human_toggle_in_the_pipeline_reaches_auto_repair() -> None:
    game = Game()
    game.add(cc(), scv(1), scv(2), scv(3))
    game.toggles = [ObservedToggle(99, EFFECT_REPAIR_SCV, (3,))]
    game.tick()
    repair = game.copilot.behaviors["auto_repair"]
    assert isinstance(repair, AutoRepair) and repair.human_toggled == {3}
    assert game.telemetry.of("human_toggle")[0]["tags"] == [3]
    for _ in range(4):
        game.tick()
    toggled = {t for t, c in game.sink.sent if c.toggle}
    assert toggled == {1, 2}


# ---------------------------------------------------------------- modes in the pipeline


def test_remind_mode_speaks_instead_of_acting_and_off_is_silent() -> None:
    game = Game()
    game.add(cc(), scv(1, gathering=True), scv(2, (40.0, 40.0), gathering=True))
    game.minerals, game.supply = 150, (13, 15)
    game.chat = ["!supply remind", "!repair off", "!work off"]
    game.tick()
    assert game.copilot.switches.mode("auto_supply") == "remind"
    held = game.copilot.manager.leases.values()
    assert not [lease for lease in held if lease.behavior == "auto_supply"]
    spoken = [text for text, _ in game.speaker.lines]
    assert "快卡人口了" in spoken and "自动补给站：提醒" in spoken
    game.chat = ["!supply off"]
    game.tick()
    before = len(game.speaker.lines)
    for _ in range(10):
        game.tick()
    assert len(game.speaker.lines) == before
    assert game.telemetry.of("control")[-1]["mode"] == "off"


# ---------------------------------------------------------------- repair duty (Steven, 2026-11-22)


def tank(tag: int, pos: tuple[float, float], hp: float = 1.0) -> UnitView:
    return unit(tag, "SIEGETANK", pos=pos, is_mechanical=True, health_percentage=hp, radius=0.875)


def test_idle_scv_with_the_tanks_is_on_repair_duty_not_idle() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    escort = scv(1, (80.0, 80.0))
    lonely = scv(2, (60.0, 60.0))
    own = [cc(), tank(500, (82.0, 80.0)), escort, lonely]
    worker.observe(snapshot(own, loop=100, mineral_fields=MINERALS))
    later = snapshot(own, loop=100 + IDLE_LOOPS, mineral_fields=MINERALS)
    assert [r.tag for r in worker.find_triggers(later)] == [2]


def repair_game(hp: float = 0.5) -> Game:
    game = Game(NO_WORK)
    game.minerals = 200
    game.mineral_fields = MINERALS
    near, far = scv(1, (30.0, 33.0), gathering=True), scv(2, (36.0, 33.0), gathering=True)
    game.add(replace(cc(), health_percentage=hp), near, far)
    return game


NO_WORK = config({"macro": {"idle_worker": {"mode": "off"}, "auto_supply": {"mode": "off"}}})


def test_pull_a_miner_to_repair_a_building_at_home_then_back_to_mining() -> None:
    game = repair_game()
    _, sent = game.tick()
    repairs = [(t, c) for t, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle]
    assert repairs == [(1, Command(EFFECT_REPAIR_SCV, target_tag=100))]  # one, the nearest miner
    lease = game.copilot.manager.leases[1]
    assert lease.restore == "prior" and lease.max_loops == seconds_to_loops(30.0)
    game.tick()
    game.own[100] = replace(game.own[100], health_percentage=1.0)  # repaired
    _, sent = game.tick()
    assert (1, Command(GATHER, target_tag=900)) in sent  # back to its mineral
    assert 1 not in game.copilot.manager.leases


def test_repair_stops_when_minerals_run_low() -> None:
    game = repair_game()
    game.minerals = 49
    _, sent = game.tick()
    assert not [c for _, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle]
    game.minerals = 200
    # The autocast-toggle leases of the first step left both SCVs in the 1 s cooldown.
    for _ in range(15):
        game.tick()
        if 1 in game.copilot.manager.leases:
            break
    assert game.copilot.manager.leases[1].restore == "prior"
    game.minerals = 40  # under the start (50), over the stop (25): it keeps repairing
    game.tick()
    assert 1 in game.copilot.manager.leases
    game.minerals = 10
    _, sent = game.tick()
    assert 1 not in game.copilot.manager.leases  # done: broke, back to mining
    assert (1, Command(GATHER, target_tag=900)) in sent


def test_escort_scv_repairs_the_tank_and_stays_with_it() -> None:
    game = Game(NO_WORK)
    game.minerals = 200
    game.add(
        cc(),
        tank(500, (80.0, 80.0), hp=0.4),
        scv(1, (81.5, 80.0)),
        scv(2, (30.0, 33.0), gathering=True),
    )
    _, sent = game.tick()
    repairs = [(t, c) for t, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle]
    assert repairs == [(1, Command(EFFECT_REPAIR_SCV, target_tag=500))]
    assert game.copilot.manager.leases[1].restore == "keep"
    game.own[500] = replace(game.own[500], health_percentage=1.0)
    _, sent = game.tick()
    assert 1 not in game.copilot.manager.leases and not [t for t, _ in sent if t == 1]


# ---------------------------------------------------------------- what to repair (2026-11-25)
# Steven (his words: config/default.yaml, auto_repair): machines first; buildings only townhalls.


def hurt_building(
    tag: int, name: str, pos: tuple[float, float] = (33.0, 36.0), hp: float = 0.5
) -> UnitView:
    return unit(tag, name, pos=pos, is_structure=True, health_percentage=hp)


def repair_with(**changes: object) -> AutoRepair:
    cfg = config({"macro": {"auto_repair": changes}}) if changes else CFG
    return AutoRepair(cfg.macro.auto_repair, TERRAN)


def test_machines_and_townhalls_are_repaired_other_buildings_are_not() -> None:
    hurt = [
        replace(cc(), health_percentage=0.5),
        hurt_building(301, "BARRACKS"),
        hurt_building(302, "SUPPLYDEPOT"),
        hurt_building(303, "BUNKER"),
        hurt_building(304, "MISSILETURRET"),
        tank(500, (34.0, 34.0), hp=0.5),
        unit(1, "SCV", pos=(30.0, 33.0), health_percentage=0.3),  # never a worker
    ]
    snap = snapshot(hurt)
    assert {u.tag for u in repair_with().damaged(snap)} == {100, 500}  # townhalls, the default
    defense = repair_with(repair_structures="townhalls+defense").damaged(snap)
    assert {u.tag for u in defense} == {100, 303, 304, 500}
    everything = repair_with(repair_structures="all").damaged(snap)
    assert {u.tag for u in everything} == {100, 301, 302, 303, 304, 500}  # never the SCV
    assert {u.tag for u in repair_with(repair_structures="none").damaged(snap)} == {500}
    from sc2.ids.unit_typeid import UnitTypeId

    from copilot.macro.auto_repair import DEFENSE_STRUCTURES

    assert set(UnitTypeId.__members__) >= DEFENSE_STRUCTURES  # rule 3


def test_a_damaged_barracks_gets_no_scv_a_tank_and_a_cc_do() -> None:
    barracks = Game(NO_WORK)
    barracks.minerals = 200
    barracks.mineral_fields = MINERALS
    barracks.add(cc(), hurt_building(301, "BARRACKS"), scv(1, (30.0, 33.0), gathering=True))
    for _ in range(3):
        _, sent = barracks.tick()
        assert not [c for _, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle]
    assert barracks.copilot.behaviors["auto_repair"].remind(barracks.tick()[0]) is None
    machine = Game(NO_WORK)  # a tank at home: the nearest miner
    machine.minerals = 200
    machine.mineral_fields = MINERALS
    machine.add(cc(), tank(500, (34.0, 36.0), hp=0.5), scv(1, (30.0, 33.0), gathering=True))
    _, sent = machine.tick()
    assert (1, Command(EFFECT_REPAIR_SCV, target_tag=500)) in sent
    _, sent = repair_game().tick()  # the command center
    assert (1, Command(EFFECT_REPAIR_SCV, target_tag=100)) in sent


def test_machines_in_a_fight_first_then_a_townhall_under_attack() -> None:
    from fakes import enemy

    repair = repair_with()
    quiet = tank(500, (34.0, 50.0), hp=0.2)  # the worst, but no enemy within 10
    fighting = tank(501, (60.0, 60.0), hp=0.8)
    attacked = replace(cc(), health_percentage=0.5)
    hellion = unit(502, "HELLION", pos=(40.0, 40.0), is_mechanical=True, health_percentage=0.6)
    near_tank = enemy(900, (63.0, 60.0), "ZERGLING")
    near_cc = enemy(901, (cc().position[0] + 4.0, cc().position[1]), "ZERGLING")
    snap = snapshot([quiet, fighting, attacked, hellion], [near_tank, near_cc])
    assert [u.tag for u in repair.damaged(snap)] == [501, 100, 500, 502]
    calm = snapshot([quiet, fighting, attacked, hellion])  # no enemies: worst first
    assert [u.tag for u in repair.damaged(calm)] == [500, 100, 502, 501]


def test_no_miner_is_pulled_across_the_map() -> None:
    game = Game(NO_WORK)
    game.minerals = 200
    game.add(cc(), tank(500, (80.0, 80.0), hp=0.4), scv(2, (30.0, 33.0), gathering=True))
    for _ in range(3):
        _, sent = game.tick()
        assert not [c for _, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle]


def test_a_pulled_miner_does_not_follow_the_machine_out_of_the_base() -> None:
    """Value run 2026-11-25 (v-t-1v1-on-s1 8:40): four miners went after their hellions across
    the map until repair_max_s, and took every macro lease slot (a depot builder stood 20 s)."""
    game = Game(NO_WORK)
    game.minerals = 200
    game.mineral_fields = MINERALS
    game.add(cc(), tank(500, (38.0, 34.0), hp=0.4), scv(2, (30.0, 33.0), gathering=True))
    _, sent = game.tick()
    assert (2, Command(EFFECT_REPAIR_SCV, target_tag=500)) in sent  # at home: a miner is pulled
    assert game.copilot.manager.leases[2].restore == "prior"
    game.tick()
    game.own[500] = replace(game.own[500], position=(80.0, 80.0))  # the army moves out
    _, sent = game.tick()
    assert 2 not in game.copilot.manager.leases
    assert (2, Command(GATHER, target_tag=900)) in sent  # back to its mineral


def test_keep_after_a_group_order_restores_the_group_order() -> None:
    from copilot.lease.manager import restore_command

    held = Lease(1, "auto_repair", 10, 100, 600, OrderSnapshot(None), "keep")
    snap = snapshot([scv(1)])
    assert restore_command(held, snap) is None
    held.prior = OrderSnapshot(1, None, (60.0, 60.0))  # the human's group right-click
    held.group_order_step = 12
    assert restore_command(held, snap) == Command(1, target_point=(60.0, 60.0))


# ---------------------------------------------------------------- auto_supply keeps up (game 3)


def rising(
    supply: AutoSupply, rate: float, end_used: float, cap: float, own: list[UnitView]
) -> None:
    """Feed 30 s of history with supply rising at `rate` per second, ending at `end_used`."""
    for i in range(31):
        t = 100.0 + i
        used = end_used - rate * (130.0 - t)
        supply.rate(snapshot(own, supply=(used, cap), loop=round(t * 22.4), time=t))


def test_the_opening_keeps_one_depot_at_a_time_at_3_left() -> None:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    own = [cc(), scv(1, gathering=True)]
    rising(supply, 0.4, 12, 15, own)  # even with supply rising fast
    at = {"loop": 2912, "time": 130.0}
    assert not supply.needed(snapshot(own, supply=(11, 15), **at))  # 4 left
    assert supply.needed(snapshot(own, supply=(12, 15), **at))  # 3 left
    building = unit(200, "SUPPLYDEPOT", is_structure=True, build_progress=0.3)
    assert not supply.needed(snapshot([*own, building], supply=(15, 15), **at))  # one at a time


def test_auto_supply_orders_the_next_depot_before_supply_runs_out() -> None:
    def needed(progress: float, left: float, rate: float = 0.4) -> bool:
        supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
        depot = unit(200, "SUPPLYDEPOT", is_structure=True, build_progress=progress)
        own = [cc(), scv(1, gathering=True), scv(2, (40.0, 40.0), gathering=True), depot]
        rising(supply, rate, 76 - left, 76, own)  # about four barracks of marines
        return supply.needed(snapshot(own, supply=(76 - left, 76), loop=2912, time=130.0))

    # 0.4 x 25 + 2 = 12 in hand: with one depot coming (8), the next one at 4 left
    assert not needed(0.3, 5) and needed(0.3, 4) and needed(0.8, 4)
    assert not needed(0.3, 3, rate=0.3)  # slower: 0.3 x 25 + 2 = 9.5 -> 10: at 2 left
    assert needed(0.3, 2, rate=0.3)
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    three = [unit(200 + i, "SUPPLYDEPOT", is_structure=True, build_progress=0.1) for i in range(3)]
    assert not supply.needed(snapshot([cc(), *three], supply=(76, 76)))  # max_depots on the way


def test_a_just_sent_depot_counts_and_its_spot_is_reserved() -> None:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    supply.placement = (34.0, 34.0)
    snap = supply_snap(left=3)
    (request,) = supply.find_triggers(snap)
    held = lease("auto_supply", request.tag)
    command = supply.step(scv(request.tag, gathering=True), held, snap)
    assert command is not None and supply.reserved() == [(34.0, 34.0)]
    assert supply.on_the_way(supply_snap(left=3, loop=102)) == 1  # not in the orders yet
    build = (OrderView(TERRANBUILD_SUPPLYDEPOT, target_point=(34.0, 34.0)),)
    walking = unit(1, "SCV", pos=(32.0, 32.0), orders=build)
    assert supply.on_the_way(supply_snap(left=3, own=[cc(), walking], loop=120)) == 1
    started = unit(1, "SCV", pos=(34.0, 34.0), orders=build, is_constructing=True)
    depot = unit(200, "SUPPLYDEPOT", pos=(34.0, 34.0), is_structure=True, build_progress=0.01)
    assert supply.on_the_way(supply_snap(left=3, own=[cc(), started, depot], loop=200)) == 1
    assert supply.reserved() == []  # building now: the spot is taken for real


# ---------------------------------------------------------------- auto_worker (Steven, game 3)

from copilot.macro.auto_worker import AutoWorker, train_ability  # noqa: E402

TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value


def miners(n: int) -> list[UnitView]:
    return [scv(i, (32.0, 30.0 + i * 0.1), gathering=True) for i in range(1, n + 1)]


def test_train_ability_comes_from_burnysc2() -> None:
    assert train_ability("COMMANDCENTER", "SCV") == train_ability("ORBITALCOMMAND", "SCV")
    assert train_ability("COMMANDCENTER", "SCV") == TRAIN_SCV


def test_an_idle_command_center_trains_one_scv_at_a_time() -> None:
    worker = AutoWorker(CFG.macro.auto_worker, TERRAN)
    own = [cc(), *miners(12)]
    assert worker.find_triggers(snapshot(own, loop=100, minerals=50, supply=(12, 15))) == []
    later = snapshot(own, loop=100 + 12, minerals=50, supply=(12, 15))  # idle 0.5 s
    (request,) = worker.find_triggers(later)
    assert request.tag == 100 and request.structure and request.macro
    lease_ = lease("auto_worker", 100)
    assert worker.step(cc(), lease_, later) == Command(TRAIN_SCV)


def test_no_scv_when_poor_blocked_at_target_or_busy() -> None:
    def ask(
        own: list[UnitView], minerals: int = 50, supply: tuple[float, float] = (12, 15)
    ) -> list:  # type: ignore[type-arg]
        worker = AutoWorker(CFG.macro.auto_worker, TERRAN)
        worker.find_triggers(snapshot(own, loop=100, minerals=minerals, supply=supply))
        return worker.find_triggers(snapshot(own, loop=130, minerals=minerals, supply=supply))

    assert ask([cc(), *miners(12)], minerals=49) == []
    assert ask([cc(), *miners(12)], supply=(15, 15)) == []
    assert ask([cc(), *miners(16)]) == []  # 16 per base
    refinery = unit(400, "REFINERY", is_structure=True, ideal_harvesters=3)
    assert len(ask([cc(), refinery, *miners(16)])) == 1  # + 3 per gas
    mined_out = unit(400, "REFINERY", is_structure=True, ideal_harvesters=0)
    assert ask([cc(), mined_out, *miners(16)]) == []  # ideal_harvesters: nothing left there
    busy = replace(cc(), orders=(OrderView(TRAIN_SCV),))
    assert ask([busy, *miners(12)]) == []
    other = replace(cc(101, (60.0, 60.0)), orders=(OrderView(TRAIN_SCV),))
    assert len(ask([cc(), other, *miners(30)])) == 1  # 30 + 1 training, target 32: one more
    assert ask([cc(), other, *miners(31)]) == []  # 31 + 1 training = 32: done


def test_workers_inside_a_gas_building_still_count() -> None:
    """protoss_build 2026-11-24 (deviation 105): a worker inside a gas building is not in the
    observation, so counting the units seen came 2-3 short with 8 on gas and trained past the
    target (43 probes for 41). SC2's worker supply counts them; the larger of the two."""

    def ask(seen: int, supply_workers: float) -> list:  # type: ignore[type-arg]
        worker = AutoWorker(CFG.macro.auto_worker, TERRAN)
        refinery = unit(400, "REFINERY", is_structure=True, ideal_harvesters=3)
        own = [cc(), refinery, *miners(seen)]
        for loop in (100, 130):
            snap = snapshot(
                own, loop=loop, minerals=50, supply=(19, 23), supply_workers=supply_workers
            )
            requests = worker.find_triggers(snap)
        assert worker.worker_count(snap) == max(seen, int(supply_workers))
        return requests

    assert len(ask(17, 17)) == 1  # 17 of 19: one more
    assert ask(17, 19) == []  # two inside the refinery: 19 already
    assert len(ask(18, 0)) == 1  # no worker supply (a stand-in): the units seen


def test_pipeline_trains_scvs_and_the_coach_says_nothing_on_auto() -> None:
    game = Game(NO_REPAIR)
    game.add(cc(), *miners(12))
    game.mineral_fields = MINERALS
    game.minerals, game.supply = 100, (12, 23)
    for _ in range(40):  # about 3.6 s
        game.tick()
    trains = [(tag, c) for tag, c in game.sink.sent if c.ability_id == TRAIN_SCV]
    assert trains == [(100, Command(TRAIN_SCV))]  # one, then the CC is busy
    assert not [e for e in game.telemetry.of("coach") if e["rule"] == "worker_idle"]
    remind = Game(config({"macro": {"auto_worker": {"mode": "remind"}}}))
    remind.add(cc(), *miners(12))
    remind.minerals, remind.supply = 100, (12, 23)
    for _ in range(40):
        remind.tick()
    assert not [c for _, c in remind.sink.sent if c.ability_id == TRAIN_SCV]
    assert [e["text"] for e in remind.telemetry.of("coach") if e["rule"] == "worker_idle"]


def test_a_sudden_rise_counts_at_once() -> None:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    own = [cc(), scv(1, gathering=True)]
    for i in range(31):  # flat for 20 s, then 0.5 per second for 10 s
        t = 100.0 + i
        used = 40 + max(0.0, (t - 120.0) * 0.5)
        supply.rate(snapshot(own, supply=(used, 60), loop=round(t * 22.4), time=t))
    assert supply.rate(snapshot(own, supply=(45, 60), loop=round(130 * 22.4), time=130.0)) == 0.5


def test_a_newly_trained_scv_goes_to_mine_at_once() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    worker.find_triggers(snapshot([cc(), *miners(12)], loop=100, mineral_fields=MINERALS))
    fresh = scv(50, (31.0, 33.0))  # just out of the CC, no rally
    found = worker.find_triggers(
        snapshot([cc(), *miners(12), fresh], loop=102, mineral_fields=MINERALS)
    )
    assert [r.tag for r in found] == [50]


def test_auto_supply_when_the_builder_leaves() -> None:
    """RaceProfile.builder_stays False (a probe places a pylon and is free): the lease ends once
    the order is taken, restore prior (back to mining). Terran's SCV stays: done only once it
    is constructing."""
    from copilot.lease.models import IssuedCommand

    leaves = replace(TERRAN, builder_stays=False)
    assert AutoSupply(CFG.macro.auto_supply, TERRAN).restore == "keep"
    spot = (34.0, 34.0)
    build = OrderView(TERRANBUILD_SUPPLYDEPOT, None, spot)

    def held() -> Lease:
        h = lease("auto_supply")
        h.last_issued = IssuedCommand(
            1, Command(TERRANBUILD_SUPPLYDEPOT, target_point=spot), 100, 10
        )
        return h

    def at(step: int, loop: int, *own: UnitView):  # type: ignore[no-untyped-def]
        return replace(supply_snap(left=2, own=[cc(), *own], loop=loop), step=step)

    supply = AutoSupply(CFG.macro.auto_supply, leaves)
    assert supply.restore == "prior"
    h = held()
    idle = unit(1, "SCV")
    walking = unit(1, "SCV", orders=(build,))
    assert not supply.done(idle, h, at(10, 100, idle))  # the same step: nothing yet
    assert not supply.done(idle, h, at(11, 102, idle))  # the order has not shown yet (lag)
    assert not supply.done(walking, h, at(12, 104, walking))  # walking to the spot
    assert supply.done(idle, h, at(30, 140, idle))  # the order was shown, now gone: taken
    placed = unit(300, "SUPPLYDEPOT", pos=spot, is_structure=True, build_progress=0.05)
    fresh = AutoSupply(CFG.macro.auto_supply, leaves)
    assert fresh.done(walking, held(), at(11, 102, walking, placed))  # standing at the spot
    never = AutoSupply(CFG.macro.auto_supply, leaves)
    settle = seconds_to_loops(2.0)
    assert not never.done(idle, held(), at(11, 100 + settle - 2, idle))
    assert never.done(idle, held(), at(12, 100 + settle, idle))  # refused: give the worker back
    stays = AutoSupply(CFG.macro.auto_supply, TERRAN)
    assert not stays.done(idle, held(), at(30, 140, idle))  # Terran: only once constructing
    gathering, building = scv(1, gathering=True), scv(1, is_constructing=True)
    assert not stays.done(gathering, held(), at(11, 100, gathering))
    assert stays.done(building, held(), at(11, 100, building))


# ---------------------------------------------------------------- the shared mineral budget


def test_budget_holds_per_behavior_for_one_step() -> None:
    from copilot.macro.base import Budget

    budget = Budget()
    now = snapshot([], minerals=120, loop=100)
    assert budget.take(now, "auto_supply", 100)
    assert budget.left(now) == (20, 0) and budget.left(now, "auto_supply") == (120, 0)
    assert not budget.take(now, "auto_worker", 50)  # 20 left: nothing held for it
    assert budget.take(now, "auto_supply", 100)  # asking again replaces its own hold
    assert budget.left(now) == (20, 0)
    later = snapshot([], minerals=120, loop=102)
    assert budget.left(later) == (120, 0)  # a new step starts from nothing


def test_a_depot_and_an_scv_never_spend_the_same_minerals() -> None:
    """Autotest 2026-11-23: both ordered in one step with 100-149 minerals; SC2 refused the
    SCV (never echoed) and it came 5 s later. Supply goes first (priority 30 > 25)."""
    from copilot.micro.registry import build_behaviors

    built = build_behaviors(CFG, TERRAN)
    supply, worker = built["auto_supply"], built["auto_worker"]
    assert isinstance(supply, AutoSupply) and isinstance(worker, AutoWorker)
    assert supply.budget is worker.budget  # one per game
    supply.placement = (34.0, 34.0)
    own = [cc(), *miners(12)]

    def both(minerals: int, loop: int) -> tuple[int, int]:
        snap = snapshot(own, loop=loop, minerals=minerals, supply=(12, 15))
        return len(supply.find_triggers(snap)), len(worker.find_triggers(snap))

    both(149, 100)  # the CC starts idling
    assert both(149, 112) == (1, 0)  # a depot (100), and 49 left: no SCV this step
    assert both(150, 114) == (1, 1)  # enough for both


# ---------------------------------------------------------------- group order on the builder


def builder_game(monkeypatch: object, builder_stays: bool) -> tuple[Game, int]:
    """auto_supply alone, 3 miners, a known spot; returns the game and the builder's tag after
    the build order was sent and shown."""
    import pytest

    import copilot.races.terran as terran_module

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setattr(terran_module, "PROFILE", replace(TERRAN, builder_stays=builder_stays))
    off = {"mode": "off"}
    game = Game(config({"macro": {"idle_worker": off, "auto_repair": off, "auto_worker": off}}))
    game.add(cc(), *(scv(t, (32.0 + t, 32.0), gathering=True) for t in (1, 2, 3)))
    game.minerals, game.supply, game.mineral_fields = 150, (12, 15), MINERALS
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    supply.placement = SPOT
    _, sent = game.tick()
    (builder,) = [t for t, c in sent if c.ability_id == TERRANBUILD_SUPPLYDEPOT]
    game.tick()  # the order shows on the builder
    return game, builder


SPOT = (34.0, 34.0)
GROUP_POINT = (45.0, 40.0)
BUILD = Command(TERRANBUILD_SUPPLYDEPOT, target_point=SPOT)
MOVE = AbilityId.MOVE_MOVE.value
AMOVE = AbilityId.ATTACK_ATTACK.value


def group_order(game: Game, ability: int = AMOVE) -> list[tuple[int, Command]]:
    """The human orders the builder and two miners at once (3 units: a group order), an a-move
    on the ground by default (the one group order that keeps a lease: deviation 355)."""
    from fakes import observed

    for tag in (1, 2, 3):
        game.own[tag] = replace(game.own[tag], orders=(OrderView(ability, None, GROUP_POINT),))
    game.human = [observed(game.loop, ability, [1, 2, 3], GROUP_POINT)]
    _, sent = game.tick()
    return sent


@pytest.mark.parametrize("builder_stays", [True, False])
def test_a_group_amove_keeps_the_builder_on_its_build_order(
    monkeypatch: pytest.MonkeyPatch, builder_stays: bool
) -> None:
    """Steven's rule ("No, keep helping"; since deviation 355 only for an a-move on the
    ground): the lease is kept and the build order sent again; it is not done while the
    building is not placed (the Protoss session's protoss_cocontrol: the probe followed the
    move and the lease ended)."""
    game, builder = builder_game(monkeypatch, builder_stays)
    sent = group_order(game)
    assert (builder, BUILD) in sent  # the same build order again, at once
    assert game.telemetry.of("group_order_kept")[-1]["tag"] == builder
    assert game.copilot.manager.leases[builder].behavior == "auto_supply"  # not ended
    # exactly one re-send: a second identical one was dropped by burnysc2, never echoed
    # (Protoss session, 2026-11-23: one echo missing per group order)
    _, sent = game.tick()
    assert sent == [] and builder in game.copilot.manager.leases
    reasserts = game.telemetry.of("group_order_reassert")
    assert [e["tag"] for e in reasserts] == [builder]
    _, sent = game.tick()
    assert sent == [] and builder in game.copilot.manager.leases
    overrides = [e for e in game.telemetry.of("lease") if e.get("reason") == "human_override"]
    assert overrides == []


def test_an_scv_builds_then_follows_the_group_amove(monkeypatch: pytest.MonkeyPatch) -> None:
    """Terran: the SCV stays for the whole build; the group a-move is queued behind it, so it
    goes there when the depot is done (not back to mining)."""
    game, builder = builder_game(monkeypatch, builder_stays=True)
    group_order(game)
    game.tick()
    game.own[builder] = replace(
        game.own[builder],
        orders=(OrderView(TERRANBUILD_SUPPLYDEPOT, None, SPOT),),
        is_constructing=True,
    )
    _, sent = game.tick()
    assert (builder, Command(AMOVE, target_point=GROUP_POINT, queue=True)) in sent
    assert builder not in game.copilot.manager.leases


def test_a_probe_places_then_follows_the_group_amove(monkeypatch: pytest.MonkeyPatch) -> None:
    """builder_stays False: once the building stands, the group a-move at once (restore prior
    is that a-move now)."""
    game, builder = builder_game(monkeypatch, builder_stays=False)
    group_order(game)
    game.tick()
    game.own[builder] = replace(game.own[builder], orders=())  # placed it, free again
    game.add(unit(300, "SUPPLYDEPOT", pos=SPOT, is_structure=True, build_progress=0.05))
    _, sent = game.tick()
    assert (builder, Command(AMOVE, target_point=GROUP_POINT)) in sent
    assert builder not in game.copilot.manager.leases


@pytest.mark.parametrize("ability", [MOVE, AbilityId.SMART.value])
def test_a_group_move_takes_the_builder_back_and_another_one_builds(
    monkeypatch: pytest.MonkeyPatch, ability: int
) -> None:
    """Deviation 355 (Steven, 2026-12-17, "Right-click gives back"): a group move or
    right-click with the builder in it takes it back, as an order to it alone: the build order
    is not sent again, it is his for human_cooldown_s. auto_supply drops it: once the order is
    given up (ORDER_SETTLE_S) the spot is free and another miner, one he did not order, builds."""
    from copilot.lease.models import TagState

    game, builder = builder_game(monkeypatch, builder_stays=True)
    game.add(scv(4, (36.0, 33.0), gathering=True))  # a miner he did not order
    sent = group_order(game, ability)
    assert sent == []  # no build order again, no restore
    manager = game.copilot.manager
    assert builder not in manager.leases
    assert manager.state(builder, game.loop) is TagState.HUMAN_COOLDOWN
    ended = [e for e in game.telemetry.of("lease") if e.get("reason") == "human_override"]
    assert [e["tag"] for e in ended] == [builder]
    assert [e["tag"] for e in game.telemetry.of("group_order_taken")] == [builder]
    assert game.telemetry.of("group_order_kept") == []
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    new: list[int] = []
    for _ in range(40):  # the bot answers placement_wanted after the step
        if supply.placement is None and supply.placement_wanted:
            supply.placement = SPOT
        _, sent = game.tick()
        new = [t for t, c in sent if c.ability_id == TERRANBUILD_SUPPLYDEPOT]
        if new:
            break
        assert all(t not in (1, 2, 3) for t, _ in sent)  # nothing to the ones he ordered
    assert new == [4]


# ---------------------------------------------------------------- balancing bases (27/16)

REFINERY_TAG = 500
TWO_BASES_MINERALS = {**MAIN_MINERALS, **NATURAL_MINERALS}


def two_bases(main_workers: int, natural_workers: int, gas: int = 0) -> list[UnitView]:
    natural = cc(NATURAL, (60.0, 60.0), assigned=natural_workers)
    refinery_miners = [
        unit(700 + i, "SCV", pos=(33.0, 33.0), orders=(OrderView(GATHER, target_tag=REFINERY_TAG),))
        for i in range(gas)
    ]
    return [
        cc(MAIN, (30.0, 30.0), assigned=main_workers),
        natural,
        *miners_at(MAIN_MINERALS, 1, main_workers, 28.0),
        *miners_at(NATURAL_MINERALS, 300, natural_workers, 62.0),
        *refinery_miners,
    ]


def balance_snap(own: list[UnitView], loop: int = 200):  # type: ignore[no-untyped-def]
    return snapshot(own, loop=loop, mineral_fields=TWO_BASES_MINERALS)


def test_a_full_main_sends_its_surplus_to_the_base_with_room() -> None:
    """Steven, 2026-11-23: "I see there are 27/16 workers" (new workers mine where trained)."""
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    own = two_bases(main_workers=22, natural_workers=4)
    snap = balance_snap(own)
    assert worker.base_counts(snap, worker.townhalls(snap)) == {MAIN: 22, NATURAL: 4}
    requests = worker.find_triggers(snap)
    assert len(requests) == 4  # balance_per_step
    assert all(
        r.reason.startswith(f"balance: base {MAIN} 22/16 to base {NATURAL}") for r in requests
    )
    mover = snap.own[requests[0].tag]
    command = worker.step(mover, lease("idle_worker", mover.tag), snap)
    assert command is not None and command.target_tag in NATURAL_MINERALS


def test_how_many_the_main_sends_to_the_natural() -> None:
    """Down to ideal and never past the room, balance_per_step at most; none when the bases are
    even, nowhere has room or there is one base. Steven, 2026-11-23 ("not works for 2nd, 3rd
    bases"): the main at 18/16 and the natural at 3/16 moved nothing (18 = ideal + slack).
    With a base balance_min_room (4) short, the main sends its 2 extra; with room 3 it still
    waits for the slack."""
    table = [
        # the main's miners, the natural's, idle_worker's changes, how many are sent
        (21, 4, {}, 4),  # cap 4 of surplus 5
        (22, 14, {}, 2),  # room for 2
        (26, 0, {"balance_per_step": 1}, 1),
        (18, 13, {}, 0),  # within slack, room 3
        (16, 15, {}, 0),
        (20, 16, {}, 0),  # nowhere with room
        (22, 4, {"balance": False}, 0),
        (18, 3, {}, 2),  # a new base takes the extra even within the slack
        (17, 13, {}, 0),  # room 3 < 4
        (18, 3, {"balance_min_room": 0}, 0),  # the old rule
    ]
    wrong = []
    for main, natural, changes, sent in table:
        worker = IdleWorker(CFG.macro.idle_worker.model_copy(update=changes), TERRAN)
        requests = worker.find_triggers(balance_snap(two_bases(main, natural)))
        reasons = [r.reason for r in requests]
        if len(requests) != sent or not all(
            f"{MAIN} {main}/16 to base {NATURAL}" in x for x in reasons
        ):
            wrong.append(f"{main}/{natural} {changes}: {len(requests)} sent, not {sent}: {reasons}")
    assert not wrong, wrong
    one_base = [cc(MAIN, (30.0, 30.0), assigned=24), *miners_at(MAIN_MINERALS, 1, 24, 28.0)]
    assert IdleWorker(CFG.macro.idle_worker, TERRAN).find_triggers(balance_snap(one_base)) == []


def test_gas_workers_and_parked_workers_are_never_pulled() -> None:
    from fakes import observed

    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    gas_heavy = two_bases(main_workers=18, natural_workers=13, gas=6)  # minerals 18: in slack
    assert worker.find_triggers(balance_snap(gas_heavy)) == []
    gas_heavy = two_bases(main_workers=18, natural_workers=4, gas=6)  # a base with room 12
    assert {r.tag for r in worker.find_triggers(balance_snap(gas_heavy))}.isdisjoint(
        range(700, 706)
    )
    own = two_bases(main_workers=22, natural_workers=4, gas=3)
    for tag in (1, 2, 3, 4):  # the human parked four of the main's miners (moved them away)
        worker.note_human_command(tag, observed(150, MOVE_MOVE_ID, [tag], (40.0, 40.0)), 150)
    tags = {r.tag for r in worker.find_triggers(balance_snap(own))}
    assert len(tags) == 4 and tags.isdisjoint({1, 2, 3, 4}) and tags.isdisjoint(range(700, 703))


def test_a_worker_the_human_just_ordered_is_not_moved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule 4 in the lease manager (idle_worker's min_human_quiet_ms, 5 s) still applies."""
    from fakes import observed

    off = {"mode": "off"}
    game = Game(config({"macro": {"auto_supply": off, "auto_repair": off, "auto_worker": off}}))
    game.add(*two_bases(22, 4))
    game.mineral_fields = TWO_BASES_MINERALS
    game.human = [observed(game.loop, GATHER, [1], target=901)]  # sent to mine by the human
    game.tick()
    leased = set(game.copilot.manager.leases)
    assert leased and 1 not in leased


def test_auto_worker_trains_first_where_the_base_has_room() -> None:
    worker = AutoWorker(CFG.macro.auto_worker, TERRAN)
    full_main = cc(MAIN, (30.0, 30.0), assigned=20)
    open_natural = cc(NATURAL, (60.0, 60.0), assigned=4)
    own = [full_main, open_natural, *miners(24)]
    worker.find_triggers(snapshot(own, loop=100, minerals=50, supply=(24, 31)))
    (request,) = worker.find_triggers(snapshot(own, loop=112, minerals=50, supply=(24, 31)))
    assert request.tag == NATURAL  # one SCV affordable: at the base with room


MOVE_MOVE_ID = AbilityId.MOVE_MOVE.value


def test_a_base_that_started_sending_goes_down_to_its_ideal() -> None:
    """Started past ideal + slack, it keeps sending until at ideal (the expand scenario's first
    run stopped at 18/16 with the natural at 4/16); a base within the slack never starts."""
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    assert len(worker.find_triggers(balance_snap(two_bases(22, 0)))) == 4  # starts: 22 > 18
    assert len(worker.find_triggers(balance_snap(two_bases(18, 4), loop=202))) == 2  # to 16
    assert worker.find_triggers(balance_snap(two_bases(16, 6), loop=204)) == []
    assert worker.find_triggers(balance_snap(two_bases(18, 13), loop=206)) == []  # within slack


def test_two_bases_over_by_as_much_do_not_crash() -> None:
    """8940bac crashed protoss_build at 3:00: two draining bases with the same surplus made
    sorted() compare UnitViews (TypeError). Equal room on the receiving side too."""
    third = 400
    third_minerals = {960 + i: (95.0, 26.0 + i) for i in range(8)}
    fourth_minerals = {980 + i: (95.0, 86.0 + i) for i in range(8)}
    own = [
        cc(MAIN, (30.0, 30.0), assigned=22),
        cc(NATURAL, (60.0, 60.0), assigned=22),
        cc(third, (90.0, 30.0), assigned=0),
        cc(third + 1, (90.0, 90.0), assigned=0),
        *miners_at(MAIN_MINERALS, 1, 22, 28.0),
        *miners_at(NATURAL_MINERALS, 300, 22, 62.0),
    ]
    snap = snapshot(
        own, loop=200, mineral_fields={**TWO_BASES_MINERALS, **third_minerals, **fourth_minerals}
    )
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    requests = worker.find_triggers(snap)  # used to raise TypeError
    assert len(requests) == 4
    assert {worker._balance_to[r.tag] for r in requests} == {third, third + 1}  # both get some


def test_no_repair_that_costs_gas_while_there_is_none() -> None:
    """Test audit (2026-11-25): the game refused 36 repairs (NotEnoughVespene): SCVs on
    stalkers in the kite scenario, a siege tank, with 0 gas. With the game data's costs, a
    machine that cost gas waits for gas; one that cost none is repaired."""
    repair = AutoRepair(CFG.macro.auto_repair, TERRAN)
    costs = {"SIEGETANK": (150, 125), "HELLION": (100, 0)}
    repair.costs = costs.get
    tank = unit(300, "SIEGETANK", pos=(32.0, 32.0), is_mechanical=True, health_percentage=0.5)
    hellion = unit(301, "HELLION", pos=(33.0, 32.0), is_mechanical=True, health_percentage=0.5)
    mystery = unit(302, "THOR", pos=(34.0, 32.0), is_mechanical=True, health_percentage=0.5)
    broke = snapshot([tank, hellion, mystery], vespene=0)
    # no gas: not the tank; the hellion (no gas) and a type without a cost (as before)
    assert {u.tag for u in repair.damaged(broke)} == {301, 302}
    rich = snapshot([tank, hellion, mystery], vespene=50)
    assert {u.tag for u in repair.damaged(rich)} == {300, 301, 302}


# ---------------------------------------------------------------- depot spots (2026-11-26)
# v-t-1v1-on-s1: seven depots flush on a 2-cell grid walled an SCV in at (94, 32); it stood
# idle 11 times and idle_worker sent it to mine 12 times.


def test_depots_stand_in_rows_with_a_lane_between_them() -> None:
    from copilot.macro.placement import spaced_spots

    near = (95.1, 31.0)
    placed: list[tuple[float, float]] = []
    for _ in range(12):
        taken = [(x, y, 1.0) for x, y in placed]
        spots = spaced_spots(near, 2, 12, taken)
        assert spots
        placed.append(spots[0])
    for i, a in enumerate(placed):
        assert a == (round(a[0]), round(a[1]))  # a 2x2 building's center is on whole cells
        for b in placed[i + 1 :]:
            gap = max(abs(a[0] - b[0]), abs(a[1] - b[1])) - 2.0
            assert gap >= 1.0, (a, b)  # a lane: a unit always gets out


def test_depot_spots_keep_off_structures_mining_paths_and_add_on_spots() -> None:
    from copilot.macro.placement import MINING_LANE, spaced_spots

    hall, mineral = (30.0, 30.0), (23.0, 30.0)
    barracks = (40.5, 30.5, 1.5)
    addon = (43.0, 30.0, 1.0)  # its add-on spot, not built yet
    taken = [(*hall, 2.5), barracks, addon]
    spots = spaced_spots((33.0, 30.0), 2, 12, taken, [(hall, mineral)])
    assert spots
    for x, y in spots:
        for cx, cy, h in taken:
            assert max(abs(x - cx), abs(y - cy)) - 1.0 - h >= 1.0
        if 23.0 <= x <= 30.0:  # beside the mining path: far enough from it
            assert abs(y - 30.0) >= 1.0 + MINING_LANE
    assert len(spaced_spots((33.0, 30.0), 2, 12, [])) <= 64
    odd = spaced_spots((10.2, 10.7), 3, 6, [])
    assert all(x % 1 == 0.5 and y % 1 == 0.5 for x, y in odd)  # 3x3: half cells
