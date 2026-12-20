"""The simulated player's army: it fights (the 2v2 games it lost showed it as too weak a
player).

Before, the army only gathered at the natural and attack-moved onto enemies near our bases, so
a game the copilot cannot win alone (2v2 against two Medium AIs) was lost with 6-12 army
supply. `ArmyBrain.decide` is one decision a look (every army.every_s), pure, so it is tested
without SC2 (tests/test_sim_army.py); scenarios/simtest.py turns it into the player's orders
through the SyntheticHuman (attack-move, move), so the copilot's micro (kite, dodge, blink,
low_hp_retreat, unseen_fire) gets real fights:

  retreat  attacking, in a fight (enemy army within engage_radius of any of ours) while our
           units near them are worth less than retreat_below of theirs (minerals + gas): move
           back to the rally, and stay out for regroup_s. Not while defending a base: the rally
           is at home, and a Protoss 2v2 army that retreated from its own base 8 times let it
           die; an attack on a base ends the regroup too
  defend   enemy army within defend_radius of a base of ours or of the ally's (2v2): attack-move
           onto it
  attack   army supply at attack_supply, or attack_time_s passed with attack_min_supply: attack-
           move to the enemy base nearest the ally's army when it is out (together, 2v2), else
           nearest our army; a known enemy town hall first, else an enemy start. A building
           target is attacked until it is gone; a place is done once our nearest unit is within
           arrive_radius and no enemy army is left there. Then the next: the nearest known
           enemy building, else an enemy start not looked at yet, else a base of the map not
           looked at yet (`hunt`). Without it, in one game the army stood at the enemy main
           7 minutes while the Computer kept a hatchery and 6 buildings (replay): the army's
           center, pulled back by tanks the copilot sieged at home, never came within
           arrive_radius, and nothing told it where the rest was
  gather   else: idle army to the rally (the natural, toward the map center)

Orders go to every army unit when the plan changes (a new phase or target); otherwise only to
idle units, so a unit the copilot is micro-managing in a fight is not taken back every look.

The brain itself is in copilot/teammate/army.py (the copilot's 2v2 teammate uses it too, and
copilot/ never imports scenarios/); this module keeps the old names.
"""

from __future__ import annotations

from copilot.teammate.army import (
    BUILDING_HERE,
    GATHER_NEAR,
    ArmyBrain,
    Order,
    Plan,
    Seen,
    army_orders,
    center,
    count_mix,
    distance,
    front,
    produce_order,
    support_lead,
)

__all__ = [
    "BUILDING_HERE",
    "GATHER_NEAR",
    "ArmyBrain",
    "Order",
    "Plan",
    "Seen",
    "army_orders",
    "center",
    "count_mix",
    "distance",
    "front",
    "produce_order",
    "support_lead",
]
