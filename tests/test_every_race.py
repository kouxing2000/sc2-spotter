"""Shared behaviors with the races their other tests did not use (docs/agents.md: what can serve
all three races is tested for each, Steven 2026-11-26; the audit in docs/progress.md): unseen_fire,
low_hp_retreat and effect_dodge with Protoss and Zerg units, kite with Zerg's, auto_cancel and
auto_gas's plan for Protoss, the coach's bank_minerals for Protoss and Zerg and gas_wait for
Protoss. No SC2: units by hand with game-data numbers."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, config, effect, ling, snapshot, unit
from sc2.ids.ability_id import AbilityId
from test_auto_cancel import canceller, cancels
from test_auto_gas import ONLY_GAS, gas
from test_gas_plan import coach as gas_coach
from test_gas_plan import step, wanting, watching

from copilot.coach.build_tracker import BuildOrder, BuildStatus
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.macro.auto_cancel import CANCEL_BUILDING
from copilot.macro.auto_gas import AutoGas
from copilot.micro.behaviors.effect_dodge import EffectDodge
from copilot.micro.behaviors.kite import Kite
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat
from copilot.micro.behaviors.unseen_fire import UnseenFire
from copilot.races import get_race
from copilot.snapshot import OrderView, Point, UnitView

CFG = config()
SPEED = 2.95 * 1.4  # a stalker's, a zergling's (game data x 1.4 at faster)
STORM = "PSISTORMPERSISTENT"


def stalker(tag: int, pos: Point, hp: float = 1.0, shield: float = 80.0, **kw: Any) -> UnitView:
    """A stalker: range 6, 80 life and 80 shields, the game's radius and speed."""
    values: dict[str, Any] = {
        "radius": 0.625,
        "ground_range": 6.0,
        "health_max": 80.0,
        "shield": shield,
        "shield_max": 80.0,
        "speed": SPEED,
        "health_percentage": hp,
        **kw,
    }
    return unit(tag, "STALKER", pos=pos, **values)


def roach(tag: int, pos: Point, hp: float = 1.0, **kw: Any) -> UnitView:
    """A roach: range 4, 145 life, the game's radius and speed (3.15 x 1.4)."""
    values: dict[str, Any] = {
        "radius": 0.625,
        "ground_range": 4.0,
        "health_max": 145.0,
        "speed": 3.15 * 1.4,
        "health_percentage": hp,
        **kw,
    }
    return unit(tag, "ROACH", pos=pos, **values)


def zealot(tag: int, pos: Point) -> UnitView:
    return unit(tag, "ZEALOT", pos=pos, radius=0.5, ground_range=0.1, speed=3.15 * 1.4)


# ---------------------------------------------------------------- unseen_fire


@pytest.mark.parametrize("race", ["protoss", "zerg"])
def test_unseen_fire_pulls_a_protoss_or_zerg_unit_out_of_reach(race: str) -> None:
    """A stalker loses 16 shields (shields count: life + shields), a roach 16 life, to a roach
    on the cliff out of our vision: pulled away from it (the shared rule, tests/
    test_unseen_fire.py with marines)."""
    me = (
        stalker(1, (50.0, 50.0), height=10.0)
        if race == "protoss"
        else roach(1, (50.0, 50.0), height=10.0)
    )
    hurt = (
        replace(me, shield=64.0) if race == "protoss" else replace(me, health_percentage=129 / 145)
    )
    up = roach(900, (50.0, 55.0), height=12.0)  # out of vision on the cliff
    fire = UnseenFire(CFG.behaviors.unseen_fire)
    fire.find_triggers(snapshot([me], [up], loop=100, enemy_unseen=[900]))
    after = snapshot([hurt], [up], loop=102, enemy_unseen=[900], enemy_prev={900: up.position})
    (request,) = fire.find_triggers(after)
    assert request.tag == 1 and "ROACH" in request.reason
    seen = snapshot([hurt], [up], loop=102, enemy_prev={900: up.position})  # in vision: explained
    assert UnseenFire(CFG.behaviors.unseen_fire).find_triggers(seen) == []


# ---------------------------------------------------------------- low_hp_retreat

RETREAT = LowHpRetreat(CFG.behaviors.low_hp_retreat)


def test_low_hp_retreat_takes_a_hurt_stalker_and_a_hurt_roach() -> None:
    """Below hp_threshold (35%) with an enemy within its range + 1: a stalker without shields,
    a roach (the zerg_lowhp scenario's unit)."""
    for me, enemy_at in (
        (stalker(1, (50.0, 50.0), hp=0.2, shield=0.0), 57.5),
        (roach(1, (50.0, 50.0), hp=0.2), 55.5),
    ):
        near = snapshot([me], [ling(900, (enemy_at, 50.0))])
        assert [r.tag for r in RETREAT.find_triggers(near)] == [1], me.type_name
        far = snapshot([me], [ling(900, (enemy_at + 2.0, 50.0))])
        assert RETREAT.find_triggers(far) == [], me.type_name


def test_a_stalker_with_full_shields_is_not_low() -> None:
    """Its shields count (deviation 191): 30% hull + 80 shields is 104 left, 1.3 of its hull's
    80, not below 0.35; with 3 shields left (27, 0.34) it is."""
    me = stalker(1, (50.0, 50.0), hp=0.3, shield=80.0)
    assert RETREAT.find_triggers(snapshot([me], [ling(900, (57.0, 50.0))])) == []
    almost = stalker(1, (50.0, 50.0), hp=0.3, shield=3.0)
    assert [
        r.tag for r in RETREAT.find_triggers(snapshot([almost], [ling(900, (57.0, 50.0))]))
    ] == [1]


def marine(tag: int, pos: Point, hp: float = 1.0) -> UnitView:
    values: dict[str, Any] = {"ground_range": 5.0, "radius": 0.375, "health_max": 45.0}
    return unit(tag, "MARINE", pos=pos, health_percentage=hp, **values)


def test_without_shields_the_hull_alone_decides_as_before() -> None:
    """Terran and Zerg (no shields): below 35% of the hull retreats, at it does not."""
    for make in (marine, roach):
        low = make(1, (50.0, 50.0), hp=0.34)
        ok = make(1, (50.0, 50.0), hp=0.35)
        assert [
            r.tag for r in RETREAT.find_triggers(snapshot([low], [ling(900, (55.0, 50.0))]))
        ] == [1]
        assert RETREAT.find_triggers(snapshot([ok], [ling(900, (55.0, 50.0))])) == []


# ---------------------------------------------------------------- effect_dodge


def test_effect_dodge_takes_a_stalker_and_a_roach_out_of_a_storm() -> None:
    """Inside storm 1.5 + the unit's radius 0.625 + margin 0.5 = 2.625; not outside it."""
    dodge = EffectDodge(CFG.behaviors.effect_dodge, CFG.threats)
    for make in (stalker, roach):
        inside = snapshot([make(1, (52.5, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
        outside = snapshot([make(1, (52.7, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
        assert [r.tag for r in dodge.find_triggers(inside)] == [1], make.__name__
        assert dodge.find_triggers(outside) == [], make.__name__


# ---------------------------------------------------------------- kite


def test_a_roach_kites_a_zealot_but_not_a_stalker() -> None:
    """Roach 4 against a zealot's 0.1 at the same speed: kited; a stalker outranges it."""
    k = Kite(CFG.behaviors.kite)
    me = roach(1, (50.0, 50.0))
    s = snapshot([me], [zealot(10, (54.0, 50.0))])
    assert k.can_kite(me, s.enemies[0], s)
    s = snapshot([me], [stalker(11, (56.0, 50.0))])
    assert not k.can_kite(me, s.enemies[0], s)


# ---------------------------------------------------------------- auto_cancel

PYLON = 60


def test_a_pylon_about_to_die_is_cancelled() -> None:
    """A Protoss building under construction (life and shields both count): 200 + 200, 120 a
    step (shields first): gone in about a second while 9 s are left; 75% of 100 back."""
    pylon = unit(
        PYLON, "PYLON", (60.0, 50.0), is_structure=True, build_progress=0.5,
        health_max=200.0, shield=200.0, shield_max=200.0,
    )  # fmt: skip
    game = Game(config({"game": {"race": "protoss"}}))
    game.add(pylon)
    cancel = canceller(game)
    cancel.build_s["PYLON"], cancel.costs["PYLON"] = 18.0, (100, 0)
    sent: list[tuple[int, int]] = []
    for _ in range(6):
        u = game.own[PYLON]
        shield = max(0.0, u.shield - 120.0)
        life = u.health_percentage * u.health_max - max(0.0, 120.0 - u.shield)
        game.own[PYLON] = replace(u, shield=shield, health_percentage=max(1.0, life) / 200.0)
        sent += cancels(game.tick()[1])
    assert sent == [(PYLON, CANCEL_BUILDING)]
    assert canceller(game).report()["saved"] == 75


# ---------------------------------------------------------------- auto_gas's plan

PROTOSS_GAS = config({**ONLY_GAS, "game": {"race": "protoss"}})
GATHER_PROBE = AbilityId.HARVEST_GATHER_PROBE.value
ASSIMILATOR = 300


def protoss_gas_game() -> Game:
    """A nexus with six probes on minerals and an assimilator, auto_gas alone."""
    game = Game(PROTOSS_GAS)
    game.mineral_fields = {900: (25.0, 30.0), 901: (25.0, 32.0)}
    nexus = unit(
        100,
        "NEXUS",
        pos=(30.0, 30.0),
        is_structure=True,
        ideal_harvesters=16,
        assigned_harvesters=6,
    )
    game.add(nexus, gas(ASSIMILATOR, kind="ASSIMILATOR"))
    mining = [OrderView(GATHER_PROBE, target_tag=900)]
    game.add(*(unit(t, "PROBE", pos=(27.0 + t * 0.1, 30.0), orders=mining) for t in range(1, 7)))
    return game


def test_auto_gas_plan_takes_probes_off_piled_up_gas() -> None:
    """Protoss: three probes go on, then gas piles up unspent with minerals short: one probe
    less each min_change_s (the shared plan, tests/test_gas_plan.py with a refinery)."""
    game = protoss_gas_game()
    auto = game.copilot.behaviors["auto_gas"]
    assert isinstance(auto, AutoGas)
    auto.watch, auto.demand = watching(None), wanting(0)
    for _ in range(int(2.0 * 22.4 / game.step_loops)):
        game.tick()
    to_gas = [
        t for t, c in game.sink.sent if c.ability_id == GATHER_PROBE and c.target_tag == ASSIMILATOR
    ]
    assert len(to_gas) == 3
    c = PROTOSS_GAS.macro.auto_gas
    game.vespene, game.minerals = c.bank_high + 100, 50
    seen: list[int] = []
    for _ in range(int((c.watch_s + 2 * c.min_change_s + 5.0) * 22.4 / game.step_loops)):
        game.tick()
        now = auto.target.get(ASSIMILATOR)
        if now is not None and (not seen or seen[-1] != now):
            seen.append(now)
    assert seen[:3] == [3, 2, 1]


# ---------------------------------------------------------------- the coach


def race_coach(race: str) -> Coach:
    played = config({"game": {"race": race}}).for_race()
    profile = get_race(race)
    make = profile.coach or Coach  # Protoss's and Zerg's own coaches
    return make(played.coach, load_messages(race=race), profile, played.race)


BUSY = {
    "protoss": ("NEXUS", AbilityId.NEXUSTRAIN_PROBE.value),
    "zerg": ("HATCHERY", AbilityId.RESEARCH_BURROW.value),  # a hatchery that is busy
}


@pytest.mark.parametrize("race", ["protoss", "zerg"])
def test_bank_minerals_after_five_seconds_over_600(race: str) -> None:
    """The shared rule (tests/test_coach.py with a command center): 600+ minerals for 5 s."""
    name, ability = BUSY[race]
    hall = unit(100, name, is_structure=True, orders=(OrderView(ability),))

    def fired(c: Coach, t: float, minerals: int) -> bool:
        s = snapshot([hall], loop=round(t * 22.4), time=t, minerals=minerals, supply=(12, 30))
        return "bank_minerals" in [r.rule for r in c.step(s, "auto", "auto")]

    c = race_coach(race)
    assert not fired(c, 1.0, 700) and not fired(c, 4.0, 700)
    assert fired(c, 6.0, 700)
    again = race_coach(race)
    fired(again, 1.0, 700)
    fired(again, 3.0, 500)  # spent: the clock restarts
    assert not fired(again, 6.5, 700)


def test_protoss_gas_wait_names_the_step_short_of_gas() -> None:
    """The coach's gas_wait for auto_gas (the Zerg one: tests/test_gas_plan.py): a twilight
    council due, its minerals there and not its gas, waits on gas; with the gas, nothing."""
    order = BuildOrder("p", "protoss", (step(0, "TWILIGHTCOUNCIL", supply=30),))
    c = gas_coach("protoss", order, GameFacts(costs={"TWILIGHTCOUNCIL": (150, 100)}))
    nexus = unit(1, "NEXUS", is_structure=True)
    c.status = BuildStatus(order.steps[0], True, True, 3.0, ())
    s = snapshot([nexus], minerals=200, vespene=40, time=200.0, supply=(32, 46))
    assert c.gas_wait(s) == (True, "Twilightcouncil")
    s = snapshot([nexus], minerals=200, vespene=120, time=200.0, supply=(32, 46))
    assert c.gas_wait(s) == (True, None)
