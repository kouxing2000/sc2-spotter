"""The summary's supply blocks count only real waits (deviation 213; telemetry only). Steven's
3rax game (runs/20261206-210858) had two "blocks", 0:30-0:36 at 15/15 and 2:07-2:08 at 23/23,
both while an SCV was in production and the depot was done before it came out: nothing waited.
A block now is something that could start a unit but for the supply: an idle production
building (copilot/coach/economy.py `supply_waiting`), larva, a townhall short of workers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fakes import Game, coach_for, config, order, scv, snapshot, unit, write_build
from sc2.ids.ability_id import AbilityId

from copilot.coach.facts import GameFacts
from copilot.coach.rules import Coach
from copilot.snapshot import Snapshot, UnitView
from copilot.telemetry.summary import RunStats, format_summary

TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
TRAIN_MARINE = AbilityId.BARRACKSTRAIN_MARINE.value
BUILD_REACTOR = AbilityId.BUILD_REACTOR_BARRACKS.value
FACTS = GameFacts(
    supply={
        "SCV": 1.0,
        "MARINE": 1.0,
        "REAPER": 1.0,
        "MARAUDER": 2.0,
        "GHOST": 2.0,
        "HELLION": 2.0,
        "WIDOWMINE": 2.0,
        "CYCLONE": 3.0,
        "SIEGETANK": 3.0,
        "HELLIONTANK": 2.0,
        "THOR": 6.0,
        "VIKINGFIGHTER": 2.0,
        "MEDIVAC": 2.0,
        "LIBERATOR": 3.0,
        "DRONE": 1.0,
        "ZERGLING": 0.5,
        "OVERLORD": 0.0,
        "ROACH": 2.0,
        "QUEEN": 2.0,
        "PROBE": 1.0,
        "ZEALOT": 2.0,
        "STALKER": 2.0,
        "ADEPT": 2.0,
        "SENTRY": 2.0,
    }
)


def coach(tmp_path: Path, race: str = "terran") -> Coach:
    item = {"terran": "MARINE", "zerg": "ZERGLING", "protoss": "ZEALOT"}[race]
    build = write_build(tmp_path, race, f"  - {{ time: '9:00', item: {item}, say: x }}\n")
    return coach_for(race, build, facts=FACTS)


def at(own: list[UnitView], used: float, cap: float) -> Snapshot:
    return snapshot(own, supply=(used, cap), minerals=500)


def cc(**kw: Any) -> UnitView:
    return unit(1, "COMMANDCENTER", is_structure=True, ideal_harvesters=16, **kw)


def scvs(n: int) -> list[UnitView]:
    return [scv(100 + i, gathering=True) for i in range(n)]


def building(tag: int, kind: str, **kw: Any) -> UnitView:
    return unit(tag, kind, is_structure=True, **kw)


def test_a_unit_in_production_at_the_cap_is_no_block(tmp_path: Path) -> None:
    """Steven's two: 15/15 with the SCV in production (no barracks yet), and 23/23 with the
    SCV and the barracks' marine in production. Supply used counts them: nothing waits."""
    c = coach(tmp_path)
    training = cc(orders=(order(TRAIN_SCV),))
    assert c.supply_waiting(at([training, *scvs(14)], 15, 15)) is None
    rax = building(2, "BARRACKS", orders=(order(TRAIN_MARINE),))
    assert c.supply_waiting(at([training, rax, *scvs(20)], 23, 23)) is None


def test_an_idle_townhall_waits_while_workers_are_short(tmp_path: Path) -> None:
    """The SCV came out before the depot: the command center would train the next one."""
    c = coach(tmp_path)
    assert c.supply_waiting(at([cc(), *scvs(14)], 15, 15)) == "COMMANDCENTER"
    assert c.supply_waiting(at([cc(), *scvs(14)], 14, 15)) is None  # an SCV fits
    assert c.supply_waiting(at([cc(), *scvs(16)], 16, 16)) is None  # at the target: no SCV due
    c.worker_target, c.worker_count = (lambda s: 19), (lambda s: 16)  # auto_worker's (gas)
    assert c.supply_waiting(at([cc(), *scvs(16)], 16, 16)) == "COMMANDCENTER"
    flying = unit(1, "COMMANDCENTERFLYING", is_structure=True, is_flying=True)
    assert c.supply_waiting(at([flying, *scvs(14)], 15, 15)) is None
    morphing = cc(orders=(order(AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND.value),))
    assert c.supply_waiting(at([morphing, *scvs(14)], 15, 15)) is None


def test_idle_production_waits_when_its_least_unit_does_not_fit(tmp_path: Path) -> None:
    """A production building with a free slot (a reactor's second too) whose least unit (its
    tech lab, its required building: the game data's supply) needs more than is left."""
    c = coach(tmp_path)
    home = [cc(orders=(order(TRAIN_SCV),)), *scvs(14)]
    rax = building(2, "BARRACKS")
    assert c.supply_waiting(at([*home, rax], 30, 30)) == "BARRACKS"
    assert c.supply_waiting(at([*home, rax], 29, 30)) is None  # a marine fits
    factory = building(3, "FACTORY")
    assert c.supply_waiting(at([*home, factory], 29, 30)) == "FACTORY"  # a hellion is 2
    assert c.supply_waiting(at([*home, factory], 28, 30)) is None
    reactor = building(2, "BARRACKS", addon="REACTOR", orders=(order(TRAIN_MARINE),))
    assert c.supply_waiting(at([*home, reactor], 30, 30)) == "BARRACKS"  # its second slot
    full = building(2, "BARRACKS", addon="REACTOR", orders=(order(TRAIN_MARINE),) * 2)
    assert c.supply_waiting(at([*home, full], 30, 30)) is None
    addon = building(2, "BARRACKS", orders=(order(BUILD_REACTOR),))  # it cannot make a unit
    assert c.supply_waiting(at([*home, addon], 30, 30)) is None
    new = building(2, "BARRACKS", build_progress=0.5)
    assert c.supply_waiting(at([*home, new], 30, 30)) is None
    assert c.supply_waiting(at([*home, rax], 200, 200)) is None  # the 200 cap is no block


def test_a_tech_building_outside_the_army_mix_does_not_wait(tmp_path: Path) -> None:
    """With an army mix (coach.idle_production.mix_only), a production building that makes
    none of it is tech (deviation 205: the 3rax factory, idle for the starport): not a wait."""
    c = coach(tmp_path)
    c.army = {"MARINE": 12, "MARAUDER": 3, "MEDIVAC": 2}
    home = [cc(orders=(order(TRAIN_SCV),)), *scvs(14)]
    assert c.supply_waiting(at([*home, building(3, "FACTORY")], 29, 30)) is None
    assert c.supply_waiting(at([*home, building(4, "STARPORT")], 29, 30)) == "STARPORT"


def test_zerg_larva_wait(tmp_path: Path) -> None:
    """Larva wait while not even a drone or two zerglings (one egg) fit; an idle hatchery is
    not a wait for a queen."""
    c = coach(tmp_path, "zerg")
    hatch = building(1, "HATCHERY", ideal_harvesters=16)
    drones = [unit(100 + i, "DRONE") for i in range(14)]
    larva = unit(10, "LARVA")
    assert c.supply_waiting(at([hatch, larva, *drones], 14, 14)) == "LARVA"
    assert c.supply_waiting(at([hatch, larva, *drones], 13.5, 14)) == "LARVA"  # 2 lings: 1
    assert c.supply_waiting(at([hatch, larva, *drones], 13, 14)) is None
    assert c.supply_waiting(at([hatch, *drones], 13, 14)) is None  # no larva; queen 2
    assert c.supply_waiting(at([hatch, *drones], 14, 14)) is None


def test_protoss_gateway_waits_for_two_supply(tmp_path: Path) -> None:
    c = coach(tmp_path, "protoss")
    nexus = building(
        1, "NEXUS", ideal_harvesters=16, orders=(order(AbilityId.NEXUSTRAIN_PROBE.value),)
    )
    probes = [unit(100 + i, "PROBE") for i in range(16)]
    gate = building(2, "GATEWAY")
    assert c.supply_waiting(at([nexus, gate, *probes], 22, 23)) == "GATEWAY"  # a zealot is 2
    assert c.supply_waiting(at([nexus, gate, *probes], 21, 23)) is None


def test_run_stats_count_the_waits_and_keep_the_cap() -> None:
    """RunStats: a block while something waits (`waiting`), the old number (at the cap) as
    supply_capped_s; without `waiting` (micro only) the cap as before."""
    stats = RunStats()
    assert stats.record_supply(100, 0, 15, waiting=False) is None  # capped, the SCV coming
    assert stats.record_supply(200, 0, 15, waiting=True) is True  # it came out: waits
    assert stats.record_supply(256, 8, 23, waiting=False) is False  # the depot
    assert stats.record_supply(300, 1, 23, waiting=True) is True  # a factory with 1 left
    assert stats.record_supply(322, 3, 31, waiting=False) is False
    summary = stats.summary()
    assert summary["supply_blocks"] == 2
    assert summary["supply_blocked_s"] == round((56 + 22) / 22.4, 1)
    assert summary["supply_capped_s"] == round(156 / 22.4, 1)
    text = format_summary(summary)
    assert "supply blocked: 3.5 s in total, 2 times (at the cap 7.0 s)" in text
    quiet = RunStats()
    quiet.record_supply(100, 0, 15, waiting=False)
    quiet.record_supply(200, 8, 23, waiting=False)
    assert "supply blocked: never (at the cap 4.5 s)" in format_summary(quiet.summary())
    old = {"supply_blocks": 2, "supply_blocked_s": 6.1}  # a summary from before (runs/)
    assert "supply blocked: 6.1 s in total, 2 times" in format_summary(old)


def test_the_pipeline_counts_a_block_only_while_something_waits() -> None:
    """The whole pipeline (the fake game): the SCV in production at 15/15 is no block; once
    it is out and the command center idle, the block starts and its event says what waits."""
    game = Game(config({"game": {"race": "terran"}}))
    game.copilot.coach.facts = FACTS
    game.add(cc(orders=(order(TRAIN_SCV),)), *scvs(14))
    game.minerals, game.supply = 30, (15, 15)
    for _ in range(20):
        game.tick()
    stats = game.copilot.stats
    assert stats.supply_blocks == 0 and stats.supply_capped_loops > 0
    game.add(cc())  # the SCV is out
    game.add(scv(200, gathering=True))
    for _ in range(10):
        game.tick()
    assert stats.supply_blocks == 1
    events = game.telemetry.of("supply_block")
    assert [e["event"] for e in events] == ["start"]
    assert events[0]["waiting"] == "COMMANDCENTER"
