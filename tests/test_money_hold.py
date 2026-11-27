"""Money the copilot holds (Steven, 2026-11-24: "如果前面想预留的钱, 结果被我不小心花掉了怎么办"):
shown on screen while held, as short as possible, and a warning when you spent it and supply
will block soon. No SC2: snapshots and the fake game. SC2 takes a building's money when the
worker gets the order, so what is held is the saving up before it (Protoss) and the step it
is paid in."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import Game, config, observed, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.lease.models import Lease, OrderSnapshot
from copilot.macro.auto_supply import SPENDING, AutoSupply
from copilot.macro.base import Budget, Hold
from copilot.overlay.draw import save_line
from copilot.races import get_race
from copilot.races.protoss_supply import ProtossSupply
from copilot.snapshot import OrderView, UnitView

CFG = config()
TERRAN, PROTOSS = get_race("terran"), get_race("protoss")
GATHER_SCV = AbilityId.HARVEST_GATHER_SCV.value
GATHER_PROBE = AbilityId.HARVEST_GATHER_PROBE.value
DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value


def miners(n: int, kind: str = "SCV", gather: int = GATHER_SCV) -> list[UnitView]:
    return [
        unit(1 + i, kind, pos=(28.0, 30.0 + 0.1 * i), orders=(OrderView(gather, target_tag=900),))
        for i in range(n)
    ]


def cc() -> UnitView:
    return unit(100, "COMMANDCENTER", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16)


def terran_supply() -> AutoSupply:
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    supply.budget.describe(supply.id, "SUPPLYDEPOT", 100)
    return supply


def snap(own: list[UnitView], minerals: int, left: float = 2, loop: int = 100, **kw: Any) -> Any:
    return snapshot(
        own, minerals=minerals, supply=(15 - left, 15), loop=loop, time=loop / 22.4, **kw
    )


# ---------------------------------------------------------------- the Budget


def test_a_described_hold_is_shown_and_its_length_kept() -> None:
    budget = Budget()
    budget.describe("auto_supply", "PYLON", 100)
    s1 = snap([], minerals=60, loop=100)
    assert budget.take(s1, "auto_supply", 60)  # saving up
    (hold,) = budget.holds(s1)
    assert hold == Hold("auto_supply", "PYLON", 100, 60, s1.time)
    assert budget.end_step(s1) == []
    s2 = snap([], minerals=100, loop=145)
    budget.take(s2, "auto_supply", 100)
    budget.end_step(s2)
    s3 = snap([], minerals=10, loop=190)  # spent: nothing held
    budget.left(s3)
    assert budget.holds(s3) == []
    ((who, item, seconds),) = budget.end_step(s3)
    assert (who, item) == ("auto_supply", "PYLON") and abs(seconds - 90 / 22.4) < 0.01
    assert budget.finished == [(who, item, seconds)]
    assert budget.holds(snap([], minerals=10, loop=300)) == []  # nobody took anything then


def test_saving_up_can_be_forbidden_for_a_step() -> None:
    budget = Budget()
    budget.describe("auto_supply", "PYLON", 100)
    s = snap([], minerals=60)
    budget.allow_saving(s, "auto_supply", False)
    assert not budget.take(s, "auto_supply", 60)  # less than the cost: saving, refused
    assert budget.left(s, "auto_worker")[0] == 60  # so the probe may have it
    s = snap([], minerals=160, loop=102)
    budget.allow_saving(s, "auto_supply", False)
    assert budget.take(s, "auto_supply", 100)  # the whole cost is no saving


# ---------------------------------------------------------------- auto_supply


def test_nothing_is_held_once_the_worker_has_the_order() -> None:
    """SC2 takes the 100 when the worker gets the build order (scenario money: 100 -> 0 in
    one step, the pylon placed 2.5 s later), so holding it while it walks would hold 100
    twice and keep the next worker from being trained."""
    supply = terran_supply()
    supply.placement = (34.0, 34.0)
    own = [cc(), *miners(12)]
    s = snap(own, minerals=120)
    (request,) = supply.find_triggers(s)
    (hold,) = supply.budget.holds(s)
    assert hold.held == 100 and supply.budget.left(s, "auto_worker")[0] == 20
    lease = Lease(request.tag, "auto_supply", 30, 100, 180, OrderSnapshot(None), "keep")
    supply.step(s.own[request.tag], lease, s)  # sends the builder
    walking = [
        replace(u, orders=(OrderView(DEPOT, (34.0, 34.0)),)) if u.tag == request.tag else u
        for u in own
    ]
    s = snap(walking, minerals=70, left=2, loop=104)  # SC2 took the 100
    assert supply.find_triggers(s) == []
    assert supply.budget.holds(s) == []
    assert supply.budget.left(s, "auto_worker")[0] == 70  # an SCV may be trained


def test_terran_looks_for_the_spot_only_when_the_money_is_near() -> None:
    supply = terran_supply()
    own = [cc(), *miners(12)]
    supply.find_triggers(snap(own, minerals=40))  # 60 short: 5.6 s
    assert not supply.placement_wanted
    supply.find_triggers(snap(own, minerals=70, loop=102))  # 30 short: 2.8 s
    assert supply.placement_wanted


def test_the_opening_supply_building_gets_its_minerals_first_for_every_race() -> None:
    """P10, shared since 2026-11-26 (Steven: "我们很多逻辑不是只在同一个种族上起作用"): in the
    opening, 2 supply left, the depot (the pylon) paid within max_hold_s: every mineral held,
    nothing for an SCV (a probe). Before, Terran never saved, and the SCVs spent each 50 first.
    Zerg's overlord has its own hold (zerg_macro.LarvaOverlords: Z3, Z21; tests/
    test_race_zerg_larva.py, the 13 overlord saved for from 9 s away)."""
    supply = terran_supply()
    own = [cc(), *miners(12)]
    far = snap(own, minerals=40)  # 5.6 s away: as short as possible, no hold yet
    supply.find_triggers(far)
    assert supply.budget.holds(far) == []
    near = snap(own, minerals=70, loop=102)  # 2.8 s away: all 70 held
    supply.find_triggers(near)
    (hold,) = supply.budget.holds(near)
    assert hold.held == 70 and supply.budget.left(near, "auto_worker")[0] == 0
    roomy = snap(own, minerals=70, left=4, loop=104)  # 4 left: not yet
    early = terran_supply()
    early.find_triggers(roomy)
    assert early.budget.holds(roomy) == []
    off = terran_supply()
    off.save_supply_left = 0  # macro.auto_supply.save_supply_left: 0 turns it off
    off.find_triggers(snap(own, minerals=70, loop=102))
    assert off.budget.holds(snap(own, minerals=70, loop=102)) == []
    assert CFG.macro.auto_supply.save_supply_left == 2


def test_protoss_saves_for_the_pylon_only_when_it_is_near() -> None:
    """ProtossSupply saves its minerals for the opening pylon; now only when it can be paid
    within max_hold_s (4 s): 12 probes bring about 10.8 a second."""
    supply = ProtossSupply(CFG.for_race().macro.auto_supply, PROTOSS, save_supply_left=2)
    supply.budget.describe(supply.id, "PYLON", 100)
    probes = miners(12, "PROBE", GATHER_PROBE)
    nexus = unit(100, "NEXUS", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16)
    far = snap([nexus, *probes], minerals=50, left=2)  # 50 short: 4.6 s away
    supply.find_triggers(far)
    assert supply.budget.holds(far) == [] and supply.budget.left(far, "auto_worker")[0] == 50
    near = snap([nexus, *probes], minerals=60, left=2, loop=102)  # 40 short: 3.7 s
    supply.find_triggers(near)
    (hold,) = supply.budget.holds(near)
    assert hold.held == 60 and supply.budget.left(near, "auto_worker")[0] == 0
    assert supply.placement_wanted  # the spot is found while it saves
    always = ProtossSupply(
        config({"game": {"race": "protoss"}, "macro": {"auto_supply": {"max_hold_s": 0}}})
        .for_race()
        .macro.auto_supply,
        PROTOSS,
        save_supply_left=2,
    )
    always.budget.describe(always.id, "PYLON", 100)
    always.find_triggers(far)
    assert always.budget.holds(far)  # 0: saves at once, as before


def protoss_saving() -> tuple[ProtossSupply, list[UnitView]]:
    supply = ProtossSupply(CFG.for_race().macro.auto_supply, PROTOSS, save_supply_left=2)
    supply.budget.describe(supply.id, "PYLON", 100)
    nexus = unit(100, "NEXUS", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16)
    return supply, [nexus, *miners(12, "PROBE", GATHER_PROBE)]


def look(supply: AutoSupply, s: Any) -> None:
    """One pipeline step: the behavior looks, then the Budget's step ends."""
    supply.find_triggers(s)
    supply.budget.end_step(s)


def test_held_money_you_spend_is_seen() -> None:
    train = observed(101, AbilityId.NEXUSTRAIN_PROBE.value, [100])
    supply, own = protoss_saving()
    look(supply, snap(own, minerals=70, left=2, loop=100))  # saving: 70 held
    assert supply.budget.last == {"auto_supply": 70} and supply.money_short is None
    supply.note_human_command(100, train, 102)
    look(supply, snap(own, minerals=25, left=2, loop=102))  # you trained a probe
    assert supply.money_short == (100, "PYLON")
    look(supply, snap(own, minerals=60, left=2, loop=110))  # still short: still said
    assert supply.money_short == (100, "PYLON")
    look(supply, snap(own, minerals=100, left=2, loop=140))  # enough: it builds now
    assert supply.money_short is None

    # spending money that was not held is not taken
    supply, own = protoss_saving()
    look(supply, snap(own, minerals=40, left=2, loop=100))  # 5.6 s off: not saving
    assert supply.budget.last == {}
    supply.note_human_command(100, train, 102)
    look(supply, snap(own, minerals=0, left=2, loop=102))
    assert supply.money_short is None

    # money that dropped without a spending order of yours: the copilot's own order
    supply, own = protoss_saving()
    look(supply, snap(own, minerals=70, left=2, loop=100))
    look(supply, snap(own, minerals=30, left=2, loop=102))
    assert supply.money_short is None

    # supply roomy: no block soon, nothing to say
    supply, own = protoss_saving()
    supply.budget.allow_saving(snap(own, minerals=70, left=6, loop=100), supply.id, True)
    supply.budget.take(snap(own, minerals=70, left=6, loop=100), supply.id, 70)
    supply.budget.end_step(snap(own, minerals=70, left=6, loop=100))
    supply.note_human_command(100, train, 102)
    look(supply, snap(own, minerals=25, left=6, loop=102))
    assert supply.money_short is None

    assert TRAIN_SCV in SPENDING and GATHER_SCV not in SPENDING
    assert AbilityId.PROTOSSBUILD_PYLON.value in SPENDING
    assert AbilityId.RESEARCH_BLINK.value in SPENDING


def coach(race: str = "terran") -> Coach:
    played = config({"game": {"race": race}}).for_race()
    return Coach(played.coach, load_messages(race=race), get_race(race), played.race)


def test_the_coach_says_it_twice_per_occasion_on_auto_too() -> None:
    c = coach()
    c.money_short = (100, "SUPPLYDEPOT")
    said = []
    for i in range(60):  # 30 s
        s = snapshot([], loop=200 + 11 * i, time=10.0 + 0.5 * i, supply=(14, 15))
        said += [r.text for r in c.step(s, "auto", "auto") if r.rule == "money_taken"]
    words = load_messages(race="terran")
    line = words.reminder("money_taken").format(name=words.unit_name("SUPPLYDEPOT"))
    assert said == [line, line]
    c.money_short = (900, "SUPPLYDEPOT")  # another occasion
    s = snapshot([], loop=2000, time=60.0, supply=(14, 15))
    assert [r.text for r in c.step(s, "auto", "auto") if r.rule == "money_taken"]
    for race in ("protoss", "zerg"):
        c = coach(race)
        c.money_short = (1, get_race(race).supply_item)
        s = snapshot([], loop=200, time=10.0, supply=(14, 15))
        (line,) = [r.text for r in c.step(s, "auto", "auto") if r.rule == "money_taken"]
        words = load_messages(race=race)
        supply = words.unit_name(get_race(race).supply_item)
        assert line == words.reminder("money_taken").format(name=supply)


def test_the_screen_shows_what_is_held_and_the_summary_how_long() -> None:
    game = Game(
        config(
            {
                "game": {"race": "protoss"},
                "macro": {"auto_worker": {"mode": "off"}, "idle_worker": {"mode": "off"}},
            }
        )
    )
    nexus = unit(100, "NEXUS", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16)
    game.add(nexus, *miners(12, "PROBE", GATHER_PROBE))
    game.minerals, game.supply = 70, (13, 15)
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    game.tick()  # saving up for the pylon
    assert save_line(game.copilot) == "Save 100: Pylon"
    for _ in range(5):
        game.tick()
    assert save_line(game.copilot) == "Save 100: Pylon"
    game.supply = (13, 23)  # a pylon done (not needed any more)
    game.tick()
    assert save_line(game.copilot) is None
    holds = [e for e in game.telemetry.events if e.get("kind") == "hold"]
    assert len(holds) == 1 and holds[0]["item"] == "PYLON" and holds[0]["seconds"] > 0
    summary = game.copilot.summary()
    assert summary["holds"]["PYLON"]["count"] == 1
