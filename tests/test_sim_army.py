"""The simulated player's army decisions (scenarios/sim_army.py), without SC2."""

from __future__ import annotations

from scenarios.sim_army import (
    ArmyBrain,
    Order,
    Plan,
    Seen,
    army_orders,
    center,
    count_mix,
    front,
    produce_order,
    support_lead,
)
from scenarios.sim_profile import ArmyConfig

CFG = ArmyConfig(attack_supply=20, attack_time_s=None, regroup_s=10.0)
HOME = (20.0, 20.0)
RALLY = (30.0, 30.0)
ENEMY_MAIN = (100.0, 100.0)
OTHER = (100.0, 20.0)


def army(
    n: int, at: tuple[float, float] = RALLY, supply: float = 2.0, idle: bool = True
) -> list[Seen]:
    return [Seen((at[0] + i * 0.2, at[1]), 100.0, supply, idle) for i in range(n)]


def test_it_gathers_until_it_has_the_supply_then_attacks_the_nearest_target() -> None:
    brain = ArmyBrain(CFG)
    small = brain.decide(10.0, army(5), [], [HOME], RALLY, [ENEMY_MAIN, OTHER])
    assert (small.kind, small.target, small.phase) == ("attack", RALLY, "gather")
    assert not small.everyone  # gathering: only idle units, as before
    go = brain.decide(20.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN, OTHER])
    assert (go.kind, go.target, go.phase, go.everyone) == ("attack", OTHER, "attack", True)
    again = brain.decide(25.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN, OTHER])
    assert again.target == OTHER and not again.everyone  # the same plan: idle units only
    assert brain.attacks == 1


def test_it_attacks_by_time_with_enough_army() -> None:
    brain = ArmyBrain(ArmyConfig(attack_supply=99, attack_time_s=300, attack_min_supply=10))
    assert brain.decide(299.0, army(6), [], [HOME], RALLY, [ENEMY_MAIN]).phase == "gather"
    assert brain.decide(301.0, army(4), [], [HOME], RALLY, [ENEMY_MAIN]).phase == "gather"
    assert brain.decide(302.0, army(6), [], [HOME], RALLY, [ENEMY_MAIN]).phase == "attack"


def test_it_defends_our_bases_and_the_allys() -> None:
    brain = ArmyBrain(CFG)
    raid = [Seen((22.0, 22.0), 50.0)]
    plan = brain.decide(10.0, army(3), raid, [HOME], RALLY, [ENEMY_MAIN])
    assert (plan.kind, plan.target, plan.phase, plan.everyone) == (
        "attack",
        (22.0, 22.0),
        "defend",
        True,
    )
    ally_home = (20.0, 100.0)
    at_ally = [Seen((21.0, 99.0), 50.0)]
    plan = ArmyBrain(CFG).decide(10.0, army(3), at_ally, [HOME], RALLY, [ENEMY_MAIN], [ally_home])
    assert plan.phase == "defend" and plan.target == (21.0, 99.0)
    calm = brain.decide(20.0, army(3), [], [HOME], RALLY, [ENEMY_MAIN])
    assert calm.phase == "gather" and brain.defends == 1


def test_it_retreats_when_clearly_losing_and_regroups() -> None:
    brain = ArmyBrain(CFG)
    out = (60.0, 60.0)
    brain.decide(10.0, army(10, out), [], [HOME], RALLY, [ENEMY_MAIN])  # attacking
    big = [Seen((62.0, 60.0), 300.0) for _ in range(6)]  # 1800 vs our 1000
    back = brain.decide(15.0, army(10, out), big, [HOME], RALLY, [ENEMY_MAIN])
    assert (back.kind, back.target, back.phase, back.everyone) == ("move", RALLY, "retreat", True)
    assert brain.retreats == 1
    still = brain.decide(20.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN])
    assert still.phase == "retreat" and not still.everyone
    later = brain.decide(30.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN])
    assert later.phase == "attack"  # regrouped, and enough supply to go again
    even = [Seen((62.0, 60.0), 150.0) for _ in range(6)]  # 900 vs 1000: fight on
    assert brain.decide(35.0, army(10, out), even, [HOME], RALLY, [ENEMY_MAIN]).phase == "attack"


def test_a_target_reached_and_empty_moves_to_the_next() -> None:
    brain = ArmyBrain(CFG)
    brain.decide(10.0, army(10), [], [HOME], RALLY, [OTHER, ENEMY_MAIN])
    there = brain.decide(40.0, army(10, OTHER), [], [HOME], RALLY, [OTHER, ENEMY_MAIN])
    assert there.target == ENEMY_MAIN and there.everyone
    done = brain.decide(60.0, army(10, ENEMY_MAIN), [], [HOME], RALLY, [ENEMY_MAIN])
    assert (done.phase, done.target) == ("gather", RALLY)


def test_in_2v2_it_attacks_with_the_ally() -> None:
    brain = ArmyBrain(CFG)
    ally_army = (95.0, 30.0)  # out, near the base at OTHER
    plan = brain.decide(10.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN, OTHER], (), ally_army)
    assert plan.target == OTHER


def test_no_army_no_order_and_the_center_weighs_value() -> None:
    assert ArmyBrain(CFG).decide(10.0, [], [], [HOME], RALLY, [ENEMY_MAIN]).kind == ""
    assert center([Seen((0.0, 0.0), 100.0), Seen((10.0, 0.0), 300.0)]) == (7.5, 0.0)
    assert center([]) is None


def test_a_split_army_compares_the_units_in_the_fight() -> None:
    """A first game retreated "losing: 0 vs 200": the split army's center was empty ground."""
    brain = ArmyBrain(CFG)
    split = army(5, (40.0, 40.0)) + army(5, (80.0, 80.0))  # center (60, 60): nobody there
    brain.decide(10.0, split, [], [HOME], RALLY, [ENEMY_MAIN])  # attacking
    two_lings = [Seen((81.0, 80.0), 50.0), Seen((81.0, 81.0), 50.0)]
    assert brain.decide(15.0, split, two_lings, [HOME], RALLY, [ENEMY_MAIN]).phase == "attack"
    many = [Seen((81.0, 80.0 + i), 200.0) for i in range(5)]  # 1000 vs the 500 there
    assert brain.decide(20.0, split, many, [HOME], RALLY, [ENEMY_MAIN]).phase == "retreat"


def test_it_does_not_retreat_from_its_own_base() -> None:
    """A Protoss 2v2 army retreated from its own base 8 times and the base died (2026-11-25)."""
    brain = ArmyBrain(CFG)
    wave = [Seen((21.0, 21.0 + i * 0.5), 300.0) for i in range(6)]  # 1800 at home
    plan = brain.decide(10.0, army(3, (20.0, 20.0)), wave, [HOME], RALLY, [ENEMY_MAIN])
    again = brain.decide(15.0, army(3, (20.0, 20.0)), wave, [HOME], RALLY, [ENEMY_MAIN])
    assert plan.phase == again.phase == "defend" and brain.retreats == 0


def test_an_attack_on_a_base_ends_the_regroup() -> None:
    brain = ArmyBrain(CFG)
    out = (60.0, 60.0)
    brain.decide(10.0, army(10, out), [], [HOME], RALLY, [ENEMY_MAIN])
    big = [Seen((62.0, 60.0), 300.0) for _ in range(6)]
    assert brain.decide(15.0, army(10, out), big, [HOME], RALLY, [ENEMY_MAIN]).phase == "retreat"
    raid = [Seen((22.0, 22.0), 50.0)]
    assert brain.decide(17.0, army(10), raid, [HOME], RALLY, [ENEMY_MAIN]).phase == "defend"


def test_in_an_attack_support_units_move_to_the_fighters_instead_of_the_target() -> None:
    """Steven, 2026-12-01: the medivac flew alone into the enemy base (111: an attack, then the
    idle ones attack-moved again, medivacs first each time)."""
    marines = army(4, at=(50.0, 50.0))
    medivac = Seen((40.0, 40.0), 200.0, 2.0, idle=True)
    ours = [*marines, medivac]
    support = [False] * 4 + [True]
    new = Plan("attack", ENEMY_MAIN, "attack", "supply", everyone=True)
    orders = army_orders(new, ours, support)
    assert orders[0] == Order("attack", ENEMY_MAIN, [0, 1, 2, 3])
    assert orders[1].kind == "move" and orders[1].units == [4]
    assert orders[1].target == front(ours, support, ENEMY_MAIN)  # the marines, not the base
    assert distance_to(orders[1].target, center(marines)) < 1.0
    # a later look: only the idle ones; the medivac follows again, the busy marines are left
    busy = [Seen(s.position, s.value, s.supply, idle=False) for s in marines]
    later = Plan("attack", ENEMY_MAIN, "attack", "supply", everyone=False)
    body = front([*busy, medivac], support, ENEMY_MAIN)
    assert army_orders(later, [*busy, medivac], support) == [Order("move", body, [4])]
    # no fighters: no order for it
    assert army_orders(new, [medivac], [True]) == []
    # a move (retreat, gather) takes everyone there, support units too
    back = Plan("move", RALLY, "retreat", "losing", everyone=True)
    assert army_orders(back, ours, support) == [Order("move", RALLY, [0, 1, 2, 3, 4])]


def test_the_mix_counts_a_units_other_modes() -> None:
    """2026-12-01: an observer in surveillance mode (auto_deploy) was not an OBSERVER, so the
    simulated player made another each time (6 in blinkcolossus; the mix has 1)."""
    aliases = {"OBSERVER": ("OBSERVERSIEGEMODE",), "SIEGETANK": ("SIEGETANKSIEGED",)}

    def same_as(name: str) -> frozenset[str]:
        return frozenset({name, *aliases.get(name, ())})

    types = ["OBSERVERSIEGEMODE", "STALKER", "STALKER", "SIEGETANKSIEGED", "SIEGETANK"]
    have = count_mix(types, ["OBSERVER", "STALKER", "SIEGETANK", "IMMORTAL"], same_as)
    assert (have["OBSERVER"], have["STALKER"], have["SIEGETANK"], have["IMMORTAL"]) == (
        1.0,
        2.0,
        2.0,
        0.0,
    )
    assert have["OBSERVERSIEGEMODE"] == 1.0  # every type is still there


def test_support_lead_measures_a_support_unit_ahead_of_the_fighters() -> None:
    marines = [Seen((50.0, 50.0), 50.0), Seen((50.0, 52.0), 50.0)]
    ahead = Seen((90.0, 90.0), 200.0)  # nearer ENEMY_MAIN than the marines by about 57
    attack = Plan("attack", ENEMY_MAIN, "attack", "supply", everyone=False)
    assert 55.0 < support_lead(attack, [*marines, ahead], [False, False, True]) < 58.0
    behind = Seen((40.0, 40.0), 200.0)
    assert support_lead(attack, [*marines, behind], [False, False, True]) == 0.0
    back = Plan("move", RALLY, "retreat", "losing", everyone=True)
    assert support_lead(back, [*marines, ahead], [False, False, True]) == 0.0


def test_a_support_unit_is_made_only_up_to_its_share() -> None:
    """blinkcolossus, 2026-12-01: with nothing else makeable, observer after observer."""
    mix = {"STALKER": 8.0, "ZEALOT": 6.0, "OBSERVER": 1.0, "COLOSSUS": 5.0}  # 20
    support = frozenset({"OBSERVER"})
    # 16 units: the observer's share is 0.85; it has one: not tried, the others are
    have = {"STALKER": 9.0, "ZEALOT": 6.0, "OBSERVER": 1.0, "COLOSSUS": 0.0}
    assert produce_order(mix, have, 17.0, support) == ["COLOSSUS", "ZEALOT", "STALKER"]
    # none yet: tried, even below a share of one
    assert "OBSERVER" in produce_order(mix, {**have, "OBSERVER": 0.0}, 17.0, support)
    # 59 units: a share of 3, it has 2: a third
    assert "OBSERVER" in produce_order(mix, {**have, "OBSERVER": 2.0}, 60.0, support)


def test_tanks_left_at_home_do_not_keep_the_army_from_moving_on() -> None:
    """2026-12-14: tanks the copilot sieged at home pulled the army's center back, the start
    was never "reached", and the army stood at the enemy main for 7 minutes."""
    brain = ArmyBrain(CFG)
    brain.decide(10.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    there = army(10, ENEMY_MAIN) + army(8, HOME)  # the center is far from ENEMY_MAIN
    plan = brain.decide(60.0, there, [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    assert (plan.target, plan.phase, plan.everyone) == (OTHER, "attack", True)
    assert plan.reason == "looking for their other bases"


def test_a_known_building_is_attacked_until_it_is_gone_then_the_next() -> None:
    brain = ArmyBrain(CFG)
    evo, spore = (104.0, 100.0), (60.0, 100.0)
    brain.decide(10.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN], buildings=[ENEMY_MAIN, evo])
    at = brain.decide(
        40.0, army(10, ENEMY_MAIN), [], [HOME], RALLY, [ENEMY_MAIN], buildings=[ENEMY_MAIN, evo]
    )
    assert at.target == ENEMY_MAIN  # the hatchery still stands: keep at it
    gone = brain.decide(
        45.0, army(10, ENEMY_MAIN), [], [HOME], RALLY, [ENEMY_MAIN], buildings=[evo, spore]
    )
    assert gone.target == evo  # the nearest building left
    last = brain.decide(50.0, army(10, evo), [], [HOME], RALLY, [ENEMY_MAIN], buildings=[spore])
    assert last.target == spore


def test_broodlings_do_not_hold_the_army_at_an_empty_base() -> None:
    brain = ArmyBrain(CFG)
    brain.decide(10.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    broodlings = [Seen((101.0, 101.0), 0.0) for _ in range(4)]
    plan = brain.decide(
        60.0, army(10, ENEMY_MAIN), broodlings, [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER]
    )
    assert plan.target == OTHER


def test_every_base_looked_at_and_nothing_found_it_gathers() -> None:
    brain = ArmyBrain(CFG)
    brain.decide(10.0, army(10), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    brain.decide(60.0, army(10, ENEMY_MAIN), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    back = brain.decide(90.0, army(10, ENEMY_MAIN), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    assert back.target == OTHER  # not back to the start it has looked at
    done = brain.decide(120.0, army(10, OTHER), [], [HOME], RALLY, [ENEMY_MAIN], hunt=[OTHER])
    assert (done.phase, done.target) == ("gather", RALLY)


def test_medivacs_go_with_the_front_not_with_tanks_left_at_home() -> None:
    """Steven, 2026-12-14: "运输机从来都不动", "就躲在家里 躲在后方": the center of every fighter,
    tanks sieged at home and units just made there too, kept the medivacs at home."""
    out = army(10, at=(90.0, 90.0), idle=False)
    home = army(10, at=HOME, idle=False)
    medivac = Seen(HOME, 200.0, 2.0, idle=True)
    ours = [*out, *home, medivac]
    support = [False] * 20 + [True]
    plan = Plan("attack", ENEMY_MAIN, "attack", "supply", everyone=False)
    [order] = army_orders(plan, ours, support)
    assert order.units == [20] and distance_to(order.target, (91.0, 90.0)) < 1.0


def distance_to(a: tuple[float, float], b: tuple[float, float]) -> float:
    return float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)
