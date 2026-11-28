"""auto_step: the build's step made for you when it is left behind (Steven, 2026-11-27: "如果我听不
到, 可不可以让他自己给我造一个?", "加, 可开关"; copilot/macro/auto_step.py). Every race: research
at an idle building, a unit at an idle production building or a larva, a building by a mining
worker at the bot's spot, a gas building on a free geyser, a townhall at the next expansion, a
warp-in; only between wait_s and late_s after the step is due, with its money, supply and
buildings; max_tries orders a step. The coach says "帮你造了..." once the step is done. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import building, coach_for, coach_snap, config, order, unit, write_build
from sc2.dicts.unit_research_abilities import RESEARCH_INFO
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.coach.messages import load_messages
from copilot.macro.auto_step import AutoStep
from copilot.macro.base import NextStep
from copilot.races import get_race
from copilot.snapshot import Snapshot

U = UnitTypeId
MAIN = (50.0, 50.0)
SPOT = (60.0, 60.0)


def train(maker: str, item: str) -> int:
    return TRAIN_INFO[U[maker]][U[item]]["ability"].value  # type: ignore[union-attr]


def research(maker: str, item: str) -> int:
    return RESEARCH_INFO[U[maker]][UpgradeId[item]]["ability"].value  # type: ignore[union-attr]


def helper(race: str, step: NextStep | None, **cfg: Any) -> AutoStep:
    played = config({"game": {"race": race}, "macro": {"auto_step": {"mode": "auto", **cfg}}})
    behavior = AutoStep(played.for_race().macro.auto_step, get_race(race))
    behavior.build_step = lambda: step
    return behavior


def step_of(
    item: str, due: float = 35.0, minerals: int = 150, gas: int = 0, supply: float = 0.0
) -> NextStep:
    return NextStep(item, 12, None, minerals, gas, due, index=3, supply_cost=supply)


def snap(own: list[Any], minerals: int = 1000, gas: int = 1000, **kw: Any) -> Snapshot:
    return replace(coach_snap(own, 100.0), minerals=minerals, vespene=gas, **kw)


def miner(race: str, tag: int = 90) -> Any:
    r = get_race(race)
    return unit(tag, r.worker, pos=(55.0, 55.0), orders=[order(next(iter(r.mining_ids)))])


LAB = {"terran": "ENGINEERINGBAY", "protoss": "FORGE", "zerg": "EVOLUTIONCHAMBER"}
LEVEL = {
    "terran": "TERRANINFANTRYWEAPONSLEVEL1",
    "protoss": "PROTOSSGROUNDWEAPONSLEVEL1",
    "zerg": "ZERGMELEEWEAPONSLEVEL1",
}
HALL = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}


def orders(behavior: AutoStep, s: Snapshot) -> list[tuple[int, Any]]:
    """The requests it makes now, and the order each lease would send."""
    out = []
    for request in behavior.find_triggers(s):
        lease = type("L", (), {"last_issued": None})()
        out.append((request, behavior.step(s.own[request.tag], lease, s)))  # type: ignore[arg-type]
    return out


# ---------------------------------------------------------------- research, units, larva


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_research_at_an_idle_building_between_wait_and_late(race: str) -> None:
    lab, item = LAB[race], LEVEL[race]
    own = [building(1, HALL[race]), building(12, lab)]
    made = orders(helper(race, step_of(item, gas=100)), snap(own))
    assert [(r.tag, r.structure, c.ability_id) for r, c in made] == [
        (12, True, research(lab, item))
    ]
    for due in (20.0, 100.0):  # not yet behind; its moment gone
        assert orders(helper(race, step_of(item, due=due, gas=100)), snap(own)) == []
    busy = [building(1, HALL[race]), unit(12, lab, is_structure=True, orders=[order(999)])]
    assert orders(helper(race, step_of(item, gas=100)), snap(busy)) == []
    assert orders(helper(race, step_of(item, gas=100)), snap(own, gas=50)) == []  # no money


def test_a_step_is_tried_twice_at_most() -> None:
    behavior = helper("protoss", step_of("PROTOSSGROUNDWEAPONSLEVEL1", gas=100))
    own = [building(1, "NEXUS"), building(12, "FORGE")]
    t = 100.0
    for _ in range(2):
        ((request, _command),) = orders(behavior, snap(own, loop=round(t * 22.4)))
        behavior._end(request.tag)  # the lease ended (refused by the game, say)
        assert orders(behavior, snap(own, loop=round((t + 1) * 22.4))) == []  # not at once
        t += 6.0  # RETRY_S later: once more
    assert orders(behavior, snap(own, loop=round(t * 22.4))) == []
    assert behavior.tries == {3: 2} and [i for i, _, _ in behavior.helped] == [3, 3]


def test_a_unit_at_an_idle_production_building_with_its_supply() -> None:
    own = [building(1, "COMMANDCENTER"), building(20, "BARRACKS")]
    made = orders(helper("terran", step_of("MARINE", minerals=50, supply=1)), snap(own))
    assert [(r.tag, c.ability_id) for r, c in made] == [(20, train("BARRACKS", "MARINE"))]
    full = snap(own, supply_used=200)
    assert orders(helper("terran", step_of("MARINE", minerals=50, supply=1)), full) == []
    # a marauder needs a tech lab on the barracks
    assert orders(helper("terran", step_of("MARAUDER", minerals=100, gas=25)), snap(own)) == []


def test_a_larva_unit_when_its_building_is_there() -> None:
    larva = unit(30, "LARVA")
    own = [building(1, "HATCHERY"), building(21, "ROACHWARREN"), larva]
    made = orders(helper("zerg", step_of("ROACH", minerals=75, gas=25, supply=2)), snap(own))
    assert [(r.tag, c.ability_id) for r, c in made] == [(30, train("LARVA", "ROACH"))]
    no_warren = [building(1, "HATCHERY"), larva]
    assert orders(helper("zerg", step_of("ROACH", minerals=75, gas=25)), snap(no_warren)) == []


def test_not_made_the_supply_building_or_an_add_on() -> None:
    own = [building(1, "COMMANDCENTER"), building(20, "BARRACKS"), miner("terran")]
    for item in ("SUPPLYDEPOT", "BARRACKSTECHLAB"):
        assert orders(helper("terran", step_of(item)), snap(own)) == []


# ---------------------------------------------------------------- buildings


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_a_building_at_the_bot_s_spot_by_a_mining_worker(race: str) -> None:
    lab = LAB[race]
    behavior = helper(race, step_of(lab))
    own = [building(1, HALL[race]), building(2, "PYLON"), miner(race)]
    assert orders(behavior, snap(own)) == []  # first it asks the bot for a spot
    assert behavior.wanted is not None and behavior.wanted.how == "build"
    behavior.spot = SPOT  # the bot's answer (placement.answer_step)
    ((request, command),) = orders(behavior, snap(own))
    worker = get_race(race).worker
    assert request.tag == 90 and command.target_point == SPOT
    assert command.ability_id == train(worker, lab)
    assert request.restore == ("keep" if get_race(race).builder_stays else "prior")


def test_gas_on_a_free_geyser_and_a_townhall_at_the_next_expansion() -> None:
    own = [unit(1, "COMMANDCENTER", pos=MAIN, is_structure=True), miner("terran")]
    geysers = {500: (57.0, 50.0), 501: (43.0, 50.0), 502: (120.0, 120.0)}
    taken = unit(40, "REFINERY", pos=(43.0, 50.0), is_structure=True)
    s = snap([*own, taken], geysers=geysers)
    ((_, command),) = orders(helper("terran", step_of("REFINERY", minerals=75)), s)
    assert command.target_tag == 500  # at the base, not taken; the far one is not ours
    expand = helper("terran", step_of("COMMANDCENTER", minerals=400))
    assert orders(expand, snap(own)) == [] and expand.wanted is not None
    assert expand.wanted.how == "expand"


def test_a_warp_in_needs_the_bot_s_spot_and_a_ready_gate() -> None:
    own = [building(1, "NEXUS"), building(2, "PYLON"), building(3, "CYBERNETICSCORE")]
    own.append(building(25, "WARPGATE"))
    behavior = helper("protoss", step_of("STALKER", minerals=125, gas=50, supply=2))
    assert orders(behavior, snap(own)) == []
    assert behavior.wanted is not None and behavior.wanted.how == "warp"
    behavior.spot, behavior.spot_unit = SPOT, 25
    ((request, command),) = orders(behavior, snap(own))
    assert request.tag == 25 and command.target_point == SPOT
    assert command.ability_id == train("WARPGATE", "STALKER")


def test_a_refused_lease_is_forgotten() -> None:
    behavior = helper("protoss", step_of("PROTOSSGROUNDWEAPONSLEVEL1", gas=100))
    own = [building(1, "NEXUS"), building(12, "FORGE")]
    (request,) = behavior.find_triggers(snap(own))
    assert behavior.find_triggers(snap(own)) == []  # one at a time
    behavior.note_rejected(request, 3, 0)  # the human ordered the forge just now
    assert [r.tag for r in behavior.find_triggers(snap(own))] == [12]


# ---------------------------------------------------------------- the coach's line


def test_the_coach_says_it_once_the_step_is_done(tmp_path: Path) -> None:
    """ "帮你造了锻炉" once the forge is on the way; an order whose step never gets done (refused)
    is forgotten without a word."""
    build = write_build(
        tmp_path, "protoss", "  - { supply: 12, item: FORGE, say: 锻炉, label: Forge }\n"
    )
    coach = coach_for("protoss", build)
    made = helper("protoss", None)
    coach.collect_tellers({"auto_step": made})
    base = [building(1, "NEXUS"), building(2, "PYLON")]
    coach.step(coach_snap(base, 1.0), "auto", "auto")
    made.helped.append((0, "FORGE", 1.0))
    said = coach.step(coach_snap([*base, building(12, "FORGE", progress=0.1)], 1.5), "auto", "auto")
    words = load_messages(race="protoss")
    assert [r.text for r in said if r.rule == "auto_step"] == [
        words.reminder("build_helped").format(name="锻炉")
    ]
    assert all(coach.still_true(r) for r in said)  # the voice says it (2026-11-27: it did not)
    assert made.helped == [] and coach.helped_lines == 1
    made.helped.append((0, "FORGE", 2.0))  # done already: said again only if done after it
    coach2 = coach_for(
        "protoss", write_build(tmp_path, "protoss", "  - { supply: 12, item: FORGE, say: 锻炉 }\n")
    )
    coach2.collect_tellers({"auto_step": made})
    t = 2.0
    while t < 9.0:
        assert [
            r for r in coach2.step(coach_snap(base, t), "auto", "auto") if r.rule == "auto_step"
        ] == []
        t += 0.5
    assert made.helped == []  # forgotten after HELP_SETTLE_S
