"""The simulated player's army decisions (scenarios/sim_army.py), without SC2."""

from __future__ import annotations

from scenarios.sim_army import ArmyBrain, Seen, center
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
