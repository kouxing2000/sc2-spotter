"""Urgent holds (Steven, 2026-11-24: "Yes, hold longer"; deviation 170): when a supply block is
coming even if the supply building were ordered now, auto_supply saves up for it with no
max_hold_s limit until it is ordered, at most urgent_hold_max_s; the screen and the coach's
money_taken line know. Not urgent: as before. No SC2: snapshots."""

from __future__ import annotations

from typing import Any

from fakes import config, observed, snapshot, unit
from sc2.ids.ability_id import AbilityId
from test_money_hold import cc, look, miners, terran_supply

from copilot.config import with_overrides
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.base import Hold
from copilot.races import get_race
from copilot.races.zerg_macro import Larva, LarvaOverlords

CFG = config()
DEPOT_TIME = 21.4  # game seconds (the game data's)
RATE = 0.4  # supply a second the production takes (Coach.production_rate)


def mid(own: list[Any], minerals: int, left: float, loop: int = 100, cap: float = 85) -> Any:
    """Past the opening: cap 85, `left` free."""
    return snapshot(
        own, minerals=minerals, supply=(cap - left, cap), loop=loop, time=loop / 22.4
    )


def supply(rate: float = RATE, **changes: Any) -> AutoSupply:
    s = terran_supply()
    if changes:
        cfg = with_overrides(CFG, {"macro": {"auto_supply": changes}})
        s = AutoSupply(cfg.macro.auto_supply, get_race("terran"))
        s.budget.describe(s.id, "SUPPLYDEPOT", 100)
    s.production = lambda snap: rate
    s.build_time = lambda: DEPOT_TIME
    return s


def test_urgent_when_the_supply_left_will_not_last_until_a_depot_ordered_now() -> None:
    s = supply()
    own = [cc(), *miners(4)]
    assert s.lead() == DEPOT_TIME + CFG.macro.auto_supply.urgent_walk_s  # 24.4 s
    assert s.urgent(mid(own, 300, left=8))  # 8 < 0.4 x 24.4 = 9.8
    assert not s.urgent(mid(own, 300, left=12))  # 12 lasts: not urgent
    assert not supply(urgent_hold=False).urgent(mid(own, 300, left=2))
    zerg = LarvaOverlords(CFG.macro.auto_supply, get_race("zerg"), Larva())
    zerg.build_time = lambda: 18.0
    assert zerg.lead() == 18.0  # a larva morphs where it is: no walk


def test_urgent_saves_up_past_max_hold_s_and_says_so() -> None:
    """The simtest's 6:41 block: 60 minerals, money 44 s away at this income: not urgent,
    nothing held (Steven's 4 s); urgent, the 60 are held for the depot, marked urgent."""
    own = [cc(), *miners(1)]
    calm = supply()
    look(calm, mid(own, 60, left=12))  # needed (ahead is 12), not urgent
    assert calm.budget.last == {}
    hurry = supply()
    s = mid(own, 60, left=6)
    hurry.find_triggers(s)
    assert hurry.urgent_now and hurry.placement_wanted
    (hold,) = hurry.budget.holds(s)
    assert hold == Hold("auto_supply", "SUPPLYDEPOT", 100, 60, s.time, True)
    hurry.budget.end_step(s)
    assert hurry.budget.last == {"auto_supply": 60}


def test_the_urgent_hold_ends_when_the_depot_is_ordered() -> None:
    s = supply()
    own = [cc(), *miners(4)]
    s.placement = (34.0, 34.0)
    look(s, mid(own, 60, left=6, loop=100))
    assert s.budget.last == {"auto_supply": 60}
    (request,) = s.find_triggers(mid(own, 120, left=6, loop=110))  # the money is there
    s._sent[request.tag] = (110, (34.0, 34.0))  # the lease sent the build order (step())
    later = mid(own, 120, left=6, loop=112)
    look(s, later)
    assert s.budget.last == {} and not s.urgent_now  # on the way: nothing held, not urgent


def test_the_safety_cap_ends_an_urgent_hold_until_the_urgency_ends() -> None:
    s = supply(urgent_hold_max_s=20.0)
    own = [cc(), *miners(1)]
    look(s, mid(own, 60, left=6, loop=100))
    assert s.budget.last == {"auto_supply": 60}
    cap_loop = 100 + round(21.0 * 22.4)
    look(s, mid(own, 60, left=6, loop=cap_loop))  # 21 s on: past the cap, as before
    assert s.budget.last == {} and not s.urgent_now
    look(s, mid(own, 60, left=14, loop=cap_loop + 10))  # no longer needed: it ends
    look(s, mid(own, 60, left=6, loop=cap_loop + 20))  # a new urgency holds again
    assert s.budget.last == {"auto_supply": 60} and s.urgent_now


def test_money_you_spend_from_an_urgent_hold_is_said() -> None:
    """The coach's "钱被用了, 先补..." (money_taken) while urgent, also with more supply left
    than late_supply_left (6)."""
    s = supply(rate=0.5)  # 0.5 x 24.4 = 12.2: 8 left is urgent
    own = [cc(), *miners(1)]
    look(s, mid(own, 60, left=8, loop=100))
    assert s.budget.last == {"auto_supply": 60} and s.money_short is None
    s.note_human_command(100, observed(101, AbilityId.COMMANDCENTERTRAIN_SCV.value, [100]), 102)
    look(s, mid(own, 10, left=8, loop=102))
    assert s.money_short is not None and s.money_short[1] == "SUPPLYDEPOT"


def test_the_save_line_says_urgent() -> None:
    from types import SimpleNamespace

    from copilot.overlay.draw import save_line

    coach = SimpleNamespace(label=lambda item: "Supply Depot")
    hold = Hold("auto_supply", "SUPPLYDEPOT", 100, 60, 1.0, True)
    copilot = SimpleNamespace(holds=[hold], coach=coach)
    assert save_line(copilot) == "Save 100: Supply Depot (urgent)"  # type: ignore[arg-type]
    copilot.holds = [Hold("auto_supply", "SUPPLYDEPOT", 100, 100, 1.0)]
    assert save_line(copilot) == "Save 100: Supply Depot"  # type: ignore[arg-type]


def test_the_opening_is_never_urgent() -> None:
    """scenario money, 2026-11-24: at 13/15 the depot's 24 s against an SCV every 12 s is
    "urgent" by the numbers, and holding from 0:05 only kept auto_worker from training the
    SCVs. Below late_from_cap the opening's own rule (and Steven's 4 s) stays."""
    s = supply(rate=0.083)
    own = [cc(), *miners(4), unit(500, "SCV", pos=(29.0, 30.0))]
    for used in (12, 13, 14):  # 3, 2 and 1 left
        opening = snapshot(own, minerals=60, supply=(used, 15), loop=100, time=100 / 22.4)
        look(s, opening)
        assert not s.urgent_now and s.budget.last == {}
