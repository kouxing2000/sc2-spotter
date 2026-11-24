"""Zerg's coach (copilot/races/zerg_coach.py): larva piling up as idle production, worker_idle
from larva, a queen's energy as a late inject, supply said with overlords, the build's overlord
steps left to auto_supply. No SC2: GameFacts are written by hand with burnysc2's ability ids."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from fakes import unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Reminder
from copilot.config import load_config
from copilot.races import get_race
from copilot.races.zerg_coach import ZergCoach
from copilot.races.zerg_macro import INJECT_BUFF
from copilot.snapshot import OrderView, Snapshot, UnitView

CFG = load_config()
ZERG = get_race("zerg")
SETTINGS = CFG.races["zerg"]
MSG = load_messages(race="zerg")
BUILDS = Path(__file__).resolve().parents[1] / "builds" / "zerg"

MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value
MORPH_OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value
MORPH_LINGS = AbilityId.LARVATRAIN_ZERGLING.value
INJECT = AbilityId.EFFECT_INJECTLARVA.value
FACTS = GameFacts(
    creation={
        "OVERLORD": MORPH_OVERLORD,
        "DRONE": MORPH_DRONE,
        "ZERGLING": MORPH_LINGS,
        "HATCHERY": AbilityId.ZERGBUILD_HATCHERY.value,
        "SPAWNINGPOOL": AbilityId.ZERGBUILD_SPAWNINGPOOL.value,
        "EXTRACTOR": AbilityId.ZERGBUILD_EXTRACTOR.value,
    },
    costs={"ZERGLING": (50, 0), "DRONE": (50, 0), "ROACH": (75, 25), "OVERLORD": (100, 0)},
)


def coach(build: BuildOrder | None = None) -> ZergCoach:
    return ZergCoach(CFG.coach, MSG, ZERG, SETTINGS, facts=FACTS, build=build)


def snap(
    own: Iterable[UnitView],
    t: float,
    minerals: int = 0,
    vespene: int = 0,
    supply: tuple[float, float] = (12, 30),
) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=minerals,
        vespene=vespene,
        supply_used=supply[0],
        supply_cap=supply[1],
    )


def hatchery(tag: int = 1, **kw: Any) -> UnitView:
    return unit(tag, "HATCHERY", (50.0, 50.0), is_structure=True, **kw)


POOL = unit(2, "SPAWNINGPOOL", (44.0, 44.0), is_structure=True)


def larva(n: int, start: int = 10) -> list[UnitView]:
    return [unit(start + i, "LARVA", (50.0 + 0.2 * i, 48.0)) for i in range(n)]


def drones(n: int, start: int = 100) -> list[UnitView]:
    return [unit(start + i, "DRONE", (55.0, 50.0), orders=(OrderView(1),)) for i in range(n)]


def queen(energy: float = 25.0, orders: tuple[OrderView, ...] = (), x: float = 53.0) -> UnitView:
    return unit(30, "QUEEN", (x, 50.0), energy=energy, orders=orders)


def rules(out: list[Reminder]) -> dict[str, Reminder]:
    return {r.rule: r for r in out}


def run(c: ZergCoach, own: list[UnitView], times: Iterable[float], **kw: Any) -> list[Reminder]:
    """The coach at these game times (auto_supply and auto_worker on auto unless given)."""
    supply_mode = kw.pop("supply_mode", "auto")
    worker_mode = kw.pop("worker_mode", "auto")
    out: list[Reminder] = []
    for t in times:
        out += c.step(snap(own, t, **kw), supply_mode, worker_mode)
    return out


# ---------------------------------------------------------------- larva piling up


def test_larva_piling_up_is_idle_production() -> None:
    c = coach()
    own = [hatchery(), POOL, *drones(16), *larva(3)]
    assert run(c, own, [10.0, 12.0], minerals=100) == []  # 2 s: not yet
    said = rules(run(c, own, [13.0], minerals=100))
    line = said["idle_production"]
    assert line.text == "幼虫攒满了：造跳虫" and line.keys == "S Z"
    assert c.make_line == "Make: Zergling [S Z] at Larva"


def test_fewer_larva_is_not_piling_up() -> None:
    c = coach()
    own = [hatchery(), POOL, *drones(16), *larva(2)]
    assert "idle_production" not in rules(run(c, own, [10.0, 14.0, 20.0], minerals=500))


def test_nothing_to_suggest_without_a_pool() -> None:
    c = coach()
    own = [hatchery(), *drones(16), *larva(3)]
    assert "idle_production" not in rules(run(c, own, [10.0, 14.0, 20.0], minerals=500))


def test_the_builds_army_shares_choose_the_unit() -> None:
    build = load_build(BUILDS / "roach.yaml")
    warren = unit(3, "ROACHWARREN", (40.0, 40.0), is_structure=True)
    c = coach(build)
    own = [hatchery(), POOL, warren, *drones(16), *larva(3)]
    said = rules(run(c, own, [10.0, 14.0], minerals=200, vespene=100, supply=(30, 60)))
    assert said["idle_production"].text == "幼虫攒满了：造蟑螂"  # ROACH has the biggest share


# ---------------------------------------------------------------- worker_idle from larva


def test_worker_idle_from_larva_when_auto_worker_is_off() -> None:
    c = coach()
    own = [hatchery(), *drones(12), *larva(1)]
    said = rules(run(c, own, [10.0, 13.5], minerals=50, worker_mode="off"))
    assert said["worker_idle"].text == "补农民" and said["worker_idle"].keys == "S D"
    c = coach()
    assert "worker_idle" not in rules(run(c, own, [10.0, 13.5], minerals=50))  # auto: quiet


def test_worker_idle_counts_drones_in_eggs() -> None:
    eggs = [unit(40 + i, "EGG", (50.0, 48.0), orders=(OrderView(MORPH_DRONE),)) for i in range(4)]
    c = coach()
    own = [hatchery(), *drones(12), *eggs, *larva(1)]
    assert "worker_idle" not in rules(run(c, own, [10.0, 13.5], minerals=50, worker_mode="off"))


# ---------------------------------------------------------------- a queen's energy: injects


def test_a_late_inject_is_said() -> None:
    c = coach()
    own = [hatchery(), queen()]
    assert "energy_ready" not in rules(run(c, own, [10.0, 13.5]))  # 3.5 s < late_s 4
    said = rules(run(c, own, [14.5]))
    assert said["energy_ready"].text == "注卵"


def test_no_inject_line_when_nothing_is_late() -> None:
    cases = [
        [hatchery(buffs=frozenset({INJECT_BUFF})), queen()],  # injected
        [hatchery(), queen(orders=(OrderView(INJECT, target_tag=1),))],  # on her way
        [hatchery(), queen(energy=20.0)],  # no energy
        [hatchery(), queen(x=70.0)],  # 20 away: not her hatchery
        [hatchery(build_progress=0.5), queen()],  # not finished
    ]
    for own in cases:
        c = coach()
        assert "energy_ready" not in rules(run(c, own, [10.0, 15.0, 20.0])), own


def test_a_busy_queen_still_reminds_you() -> None:
    """The copilot leaves a queen with your orders alone; the coach reminds you instead."""
    c = coach()
    moving = queen(orders=(OrderView(AbilityId.MOVE_MOVE.value, target_point=(60.0, 50.0)),))
    said = rules(run(c, [hatchery(), moving], [10.0, 14.5]))
    assert said["energy_ready"].text == "注卵"


# ---------------------------------------------------------------- supply, said with overlords


def test_supply_lines_say_overlord() -> None:
    c = coach()
    own = [hatchery(), *drones(13)]
    said = rules(run(c, own, [10.0], supply=(13, 14), supply_mode="remind"))
    assert said["supply_soon"].text == "快卡人口了，补领主"
    c = coach()
    said = rules(run(c, own, [10.0], supply=(14, 14), supply_mode="remind"))
    assert said["supply_blocked"].text == "卡人口！补领主"
    c = coach()
    assert run(c, own, [10.0], supply=(14, 14)) == []  # auto: quiet (Steven's rule)


def test_an_overlord_egg_is_one_on_the_way() -> None:
    c = coach()
    egg = unit(40, "EGG", (50.0, 48.0), orders=(OrderView(MORPH_OVERLORD),))
    own = [hatchery(), *drones(13), egg]
    assert "supply_soon" not in rules(run(c, own, [10.0], supply=(13, 14), supply_mode="remind"))


def test_game_facts_are_not_asked_for_larva() -> None:
    wanted = coach().wanted_units()
    assert "LARVA" not in wanted  # burnysc2's calculate_cost logs an error for it
    assert {"OVERLORD", "DRONE", "ZERGLING", "ROACH"} <= wanted


# ---------------------------------------------------------------- the build


def test_the_overlord_steps_are_left_to_auto_supply() -> None:
    build = load_build(BUILDS / "hgp.yaml")
    start = [hatchery(), *drones(12), unit(50, "OVERLORD", (40.0, 40.0)), *larva(3)]
    c = coach(build)
    run(c, start, [1.0], supply=(13, 14))
    assert c.status is not None and c.status.current is not None
    assert c.status.current.item == "HATCHERY"  # step 1 (13 overlord) skipped on auto
    c = coach(build)
    run(c, start, [1.0], supply=(13, 14), supply_mode="remind")
    assert c.status is not None and c.status.current is not None
    assert c.status.current.item == "OVERLORD" and c.next_line == "Next: Overlord [S V] @13"


def test_a_drone_walking_to_build_counts() -> None:
    build = load_build(BUILDS / "hgp.yaml")
    walking = unit(
        120, "DRONE", (60.0, 60.0), orders=(OrderView(AbilityId.ZERGBUILD_HATCHERY.value),)
    )
    c = coach(build)
    run(c, [hatchery(), *drones(12), unit(50, "OVERLORD", (40.0, 40.0))], [1.0], supply=(12, 14))
    run(c, [hatchery(), *drones(15), walking], [30.0], supply=(16, 22))
    assert c.status is not None and c.status.current is not None
    assert c.status.current.item == "EXTRACTOR"  # the hatchery step is on its way
