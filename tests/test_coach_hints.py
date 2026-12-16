"""Two coach hints, every race (the main session, 2026-11-26; Steven: "我觉得你要确保, 如果适用的话,
我们很多逻辑不是只在同一个种族上起作用"; deviation 187): every production building busy with money
banked ("兵营都在忙, 钱也攒着: 再造一个兵营"; Zerg's form is its larva_short), and gas short with
every gas building full ("气不够, 气矿都满了: 再造一个气矿"). Neither on top of bank_minerals,
idle_production or auto_gas's lines. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import building, coach_for, worker, write_build
from fakes import coach_snap as snap
from sc2.ids.ability_id import AbilityId

from copilot.coach.facts import GameFacts
from copilot.coach.rules import Coach
from copilot.races.protoss_coach import ProtossCoach
from copilot.snapshot import OrderView, Snapshot, UnitView

LATE = "  - { supply: 190, item: ENGINEERINGBAY, say: 工程站, label: Engineering Bay }\n"
LATE_TOSS = "  - { supply: 190, item: FORGE, say: 锻炉, label: Forge }\n"
LATE_ZERG = "  - { supply: 190, item: EVOLUTIONCHAMBER, say: 进化腔, label: Evolution Chamber }\n"


def training(tag: int, name: str, ability: AbilityId) -> UnitView:
    return replace(building(tag, name), orders=(OrderView(ability.value),))


def at(own: list[UnitView], t: float, minerals: int, vespene: int = 0, **kw: Any) -> Snapshot:
    return replace(snap(own, t, supply=20), minerals=minerals, vespene=vespene, **kw)


def lines(coach: Coach, own: list[UnitView], start: float, end: float, minerals: int, **kw: Any):  # type: ignore[no-untyped-def]
    out = []
    t = start
    while t <= end:
        out += [(t, r) for r in coach.step(at(own, t, minerals, **kw), "auto", "auto")]
        t += 0.5
    return out


def rules_of(said: list) -> list[str]:  # type: ignore[type-arg]
    return [r.rule for _, r in said]


# ------------------------------------------------------------ build more production


RAX = [
    building(1, "COMMANDCENTER"),
    worker(90, "SCV"),
    training(2, "BARRACKS", AbilityId.BARRACKSTRAIN_MARINE),
    training(3, "BARRACKS", AbilityId.BARRACKSTRAIN_MARINE),
    training(4, "FACTORY", AbilityId.FACTORYTRAIN_HELLION),
]


def test_terran_all_production_busy_with_money_banked_says_build_another(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", LATE))
    said = lines(coach, RAX, 1.0, 30.0, 700)
    more = [(t, r) for t, r in said if r.rule == "idle_production"]
    assert more, rules_of(said)
    t, line = more[0]
    assert t >= 1.0 + coach.cfg.idle_production.more.short_s
    barracks = coach.messages.unit_name("BARRACKS")  # two barracks: the kind most made
    assert line.text == coach.messages.reminder("production_more").format(name=barracks)
    assert line.keys == coach.hotkeys.get("BARRACKS")
    assert coach.make_line is not None and coach.make_line.startswith("Make: Barracks")
    assert "bank_minerals" not in rules_of(said)  # 700 banked all along: not "花钱" on top


def test_one_idle_building_is_the_idle_line_and_little_money_nothing(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", LATE))
    idle = [*RAX[:3], building(3, "BARRACKS")]
    said = lines(coach, idle, 1.0, 30.0, 700)
    assert not [r for _, r in said if r.rule == "idle_production" and "都在忙" in r.text]
    poor = coach_for("terran", write_build(tmp_path, "terran", LATE))
    assert "idle_production" not in rules_of(lines(poor, RAX, 1.0, 30.0, 300))


def test_protoss_warp_gates_on_their_cooldown_count_as_busy(tmp_path: Path) -> None:
    """The Protoss coach's WarpTracker says which gates cool down (it counts the warping units;
    the shared coach counted warp-in commands by its own table before, 2026-11-27)."""
    coach = coach_for("protoss", write_build(tmp_path, "protoss", LATE_TOSS), cls=ProtossCoach)
    assert isinstance(coach, ProtossCoach)
    gates = [
        building(1, "NEXUS"),
        worker(90, "PROBE"),
        building(5, "PYLON"),
        building(6, "WARPGATE"),
        building(7, "WARPGATE"),
    ]
    warping = [(50, "STALKER"), (51, "STALKER")]  # both warped in at 0.5 (bot_query reads them)
    coach.warps.observe(round(0.5 * 22.4), [6, 7], warping)
    coach.step(at(gates, 0.5, 700), "auto", "auto")
    said = lines(coach, gates, 1.0, 22.0, 700)
    more = [r.text for _, r in said if r.rule == "idle_production"]
    assert more == ["传送门都在忙，钱也攒着：再造一个传送门"]


def test_zerg_has_its_own_form_and_it_quiets_bank_minerals(tmp_path: Path) -> None:
    """Zerg's production is larva: the shared line never comes; its larva_short (zerg_coach.py)
    is this hint, and bank_minerals is quiet after it as after ours."""
    coach = coach_for("zerg", write_build(tmp_path, "zerg", LATE_ZERG))
    hive = [building(1, "HATCHERY"), worker(90, "DRONE")]
    said = lines(coach, hive, 1.0, 12.0, 700)
    assert "bank_minerals" in rules_of(said)  # no larva_short: 花钱 as before
    other = coach_for("zerg", write_build(tmp_path, "zerg", LATE_ZERG))
    other._hatch_text = "幼虫不够了，家里补个孵化场"  # type: ignore[attr-defined]
    other._fired("idle_production", at(hive, 1.0, 700))
    assert "bank_minerals" not in rules_of(lines(other, hive, 1.5, 12.0, 700))


# ------------------------------------------------------------ another gas building

UPGRADE = {
    "terran": ("ENGINEERINGBAY", "TERRANINFANTRYWEAPONSLEVEL1", "REFINERY", "COMMANDCENTER", "SCV"),
    "protoss": ("FORGE", "PROTOSSGROUNDWEAPONSLEVEL1", "ASSIMILATOR", "NEXUS", "PROBE"),
    "zerg": ("EVOLUTIONCHAMBER", "ZERGMELEEWEAPONSLEVEL1", "EXTRACTOR", "HATCHERY", "DRONE"),
}
HALL = (50.0, 50.0)
GEYSERS = {801: (57.5, 50.5), 802: (43.5, 53.5)}


def gas_case(tmp_path: Path, race: str, assigned: int = 3, free: bool = True) -> tuple:  # type: ignore[type-arg]
    lab, upgrade, gas, hall, wkr = UPGRADE[race]
    step = f"  - {{ supply: 12, item: {upgrade}, say: 升级, label: Upgrade }}\n"
    facts = GameFacts(costs={upgrade: (100, 100)})
    coach = coach_for(race, write_build(tmp_path, race, step), facts=facts)
    full = replace(
        building(3, gas), position=GEYSERS[801], assigned_harvesters=assigned, ideal_harvesters=3
    )
    own = [replace(building(1, hall), position=HALL), worker(90, wkr), building(2, lab), full]
    if race == "protoss":
        own.append(building(4, "PYLON"))
    if not free:
        own.append(
            replace(
                building(5, gas), position=GEYSERS[802], assigned_harvesters=3, ideal_harvesters=3
            )
        )
    return coach, own


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_gas_short_with_every_gas_full_says_build_another(tmp_path: Path, race: str) -> None:
    coach, own = gas_case(tmp_path, race)
    said = lines(coach, own, 1.0, 35.0, 500, geysers=GEYSERS)
    gas = [(t, r) for t, r in said if r.rule == "gas_more"]
    assert gas, rules_of(said)
    t, line = gas[0]
    assert t >= 1.0 + coach.cfg.gas_more.window_s - 1.0
    assert line.text == "气不够，气矿都满了：再造一个气矿"
    item = UPGRADE[race][2]
    assert line.keys == coach.hotkeys.get(item)
    assert coach.make_line is not None and "(gas short, all full)" in coach.make_line
    assert len(gas) == 1  # its cooldown


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_no_gas_line_when_a_gas_is_short_of_workers_or_no_geyser_is_free(
    tmp_path: Path, race: str
) -> None:
    short, own = gas_case(tmp_path, race, assigned=2)
    assert "gas_more" not in rules_of(lines(short, own, 1.0, 35.0, 500, geysers=GEYSERS))
    taken, own = gas_case(tmp_path, race, free=False)
    assert "gas_more" not in rules_of(lines(taken, own, 1.0, 35.0, 500, geysers=GEYSERS))
    poor, own = gas_case(tmp_path, race)
    assert "gas_more" not in rules_of(lines(poor, own, 1.0, 35.0, 200, geysers=GEYSERS))
