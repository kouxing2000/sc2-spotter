"""march's front line (Steven, 2026-12-04: "让 Copilot 每次自动把那些重甲的放在前面"), without
SC2: front-liners walk in front of the other ground fighters (copilot/micro/behaviors/march.py,
the docstring's Front)."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import config, fighter, snapshot, unit
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.lease.models import STOP_STOP, Command, Lease, OrderSnapshot
from copilot.micro.behaviors.march import ATTACKS, Marcher, along
from copilot.snapshot import ObservedCommand, Point, UnitView

CFG = config()
ATTACK = min(ATTACKS)
TARGET = (80.0, 30.0)
SPEED = 3.15  # marine, marauder, hellbat, zealot, roach (the game data's, at faster)


def marines(x: float, n: int = 8) -> list[UnitView]:
    return [fighter(i, "MARINE", (x + (i % 2) * 0.5, 27.0 + i * 0.75), SPEED) for i in range(n)]


def marauders(x: float, n: int = 4) -> list[UnitView]:
    return [
        fighter(20 + i, "MARAUDER", (x, 28.0 + i * 1.2), SPEED, ground_range=6.0) for i in range(n)
    ]


def medivac(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MEDIVAC", pos=pos, is_flying=True, speed=4.9, health_max=150.0)


def lease(tag: int) -> Lease:
    return Lease(tag, "march", 20, 100, 1344, OrderSnapshot(None), "prior")


def ordered(m: Marcher, units: list[UnitView], at: Point = TARGET) -> None:
    order = ObservedCommand(98, ATTACK, tuple(u.tag for u in units), target_point=at)
    for u in units:
        m.note_human_command(u.tag, order, 100)


def marcher(**changes: Any) -> Marcher:
    cfg: Config = with_overrides(CFG, {"behaviors": {"march": changes}}) if changes else CFG
    return Marcher(cfg.behaviors.march)


def held(m: Marcher, units: list[UnitView], **kw: Any) -> list[int]:
    return sorted(r.tag for r in m.find_triggers(snapshot(units, **kw)))


def test_the_defaults_and_the_names() -> None:
    c = CFG.behaviors.march
    assert c.front_first and c.front_gap == 2.0
    assert c.front_types == [
        "MARAUDER",
        "HELLIONTANK",
        "THOR",
        "THORAP",
        "ZEALOT",
        "IMMORTAL",
        "ARCHON",
        "ROACH",
        "ULTRALISK",
    ]
    assert all(hasattr(UnitTypeId, name) for name in c.front_types)  # rule 3
    # armored, but behind (Steven): tanks, stalkers, colossi
    assert not {"SIEGETANK", "STALKER", "COLOSSUS"} & set(c.front_types)
    # the gap fits in the lead: else the others wait for a front line held at front + lead
    assert c.front_gap <= c.lead
    with pytest.raises(ValueError, match="front_gap"):
        with_overrides(CFG, {"behaviors": {"march": {"front_gap": 3.5}}})


def test_marines_and_marauders_are_mixed_though_as_fast() -> None:
    units = [*marines(30.0), *marauders(30.0)]
    m = marcher()
    ordered(m, units)
    m.find_triggers(snapshot(units))
    assert m.started == 1
    off = marcher(front_first=False)  # as before: one speed, no support, nothing to hold
    ordered(off, units)
    off.find_triggers(snapshot(units))
    assert off.started == 0 and off.marches == []
    only = marcher()  # no other ground fighter: nothing to put behind
    ordered(only, marauders(30.0, 6))
    only.find_triggers(snapshot(marauders(30.0, 6)))
    assert only.started == 0


def test_the_others_line_is_the_gap_behind_the_farthest_front_liner() -> None:
    m = marcher()
    behind = [*marines(36.0), *marauders(40.0)]
    ordered(m, behind)
    assert held(m, behind) == []  # marines 2+ behind the marauders: let walk
    march = m.marches[0]
    pace = m.state(march, snapshot(behind))
    assert pace is not None and pace.first is not None
    assert abs(pace.first - along((40.0, 31.6), march)) < 1e-6  # the farthest marauder
    assert m.line(behind[0], pace) == pytest.approx(pace.first - 2.0)
    assert m.line(behind[8], pace) == pytest.approx(pace.front + 3.0)  # a marauder: lead
    level = [*marines(39.5), *marauders(40.0)]  # level with them: 1.5+ past their line
    assert held(m, level, loop=104) == list(range(8))


def test_marines_ahead_wait_while_the_marauders_pass_then_follow() -> None:
    m = marcher()
    start = [*marines(34.0), *marauders(30.0), medivac(40, (29.0, 30.0))]
    ordered(m, start)
    snap = snapshot(start)
    assert held(m, start) == list(range(8))  # the marauders, the front line, walk on
    marine = snap.own[3]
    first = m.step(marine, lease(3), snap)
    assert first == Command.halt() and first.ability_id == STOP_STOP  # stop: pushed aside
    assert m.step(marine, lease(3), snap) is None  # still waiting: nothing sent again
    assert not m.done(marine, lease(3), snap)
    # the marauders walk through: not yet 2 past this marine, it still waits
    going = [*marines(34.0), *marauders(35.0)]
    assert m.step(going[3], lease(3), snapshot(going, loop=104)) is None
    # 2.5 past it: the line has come by, it follows at once, forward, not back
    passed = [*marines(34.0), *marauders(36.5)]
    later = snapshot(passed, loop=108)
    move = m.step(passed[3], lease(3), later)
    assert move is not None and move.target_point is not None
    march = m.marches[0]
    assert along(move.target_point, march) >= along(passed[3].position, march) - 1e-6
    assert along(move.target_point, march) == pytest.approx(along((36.5, 31.6), march) - 2.0)
    assert m.report()["let_pass"] == 1 and "let the front line pass" in str(m.report()["line"])
    # the march's promise: it only sets the pace; the lease ends with your attack-move
    paced = lease(3)
    roach = unit(900, "ROACH", pos=(44.0, 30.0), ground_range=4.0)
    assert m.done(passed[3], paced, snapshot(passed, [roach], loop=112))
    assert paced.restore == "prior"


def test_one_just_past_its_line_is_moved_to_it_not_stopped() -> None:
    """Within slack of its line (a follower the front line slowed for): as the paced always
    were, a move to the line when it moved repath; stopped only when slack past it."""
    m = marcher()
    units = [*marines(38.3), *marauders(40.0)]
    ordered(m, units)
    snap = snapshot(units)
    assert held(m, units) == []  # 0.3-0.8 past: under slack
    command = m.step(snap.own[0], lease(0), snap)
    assert command is not None and command.ability_id != STOP_STOP


def test_no_front_liner_or_the_switch_off_is_as_before() -> None:
    hellions = [fighter(10 + i, "HELLION", (36.0, 29.0 + i), 5.95) for i in range(2)]
    plain = [*marines(30.0, 4), *hellions, medivac(40, (33.0, 30.0))]  # no front-liner
    with_marauders = [*marines(34.0), *marauders(30.0), medivac(40, (37.0, 30.0))]
    for units in (plain, with_marauders):
        on, off = marcher(), marcher(front_first=False)
        before = marcher()
        before.front_first = False  # the scenario's switch: the same as the config's
        results = []
        for m in (on, off, before):
            ordered(m, units)
            snap = snapshot(units)
            triggers = held(m, units)
            commands = [m.step(snap.own[t], lease(t), snap) for t in triggers]
            results.append((triggers, commands))
        assert results[1] == results[2]
        if units is plain:
            assert results[0] == results[1]  # no front-liner: exactly as before
            assert results[0][0] == [10, 11, 40]
        else:
            assert results[1][0] == [40]  # off: only the medivac, marines lead as they stand
            assert results[0][0] == [*range(8), 40]


def test_fast_front_liners_are_still_held_by_lead() -> None:
    """Charging zealots (4.72) ahead of the immortals (the core): lead caps them as any fast
    unit; the stalkers keep behind the zealots, and never past the front + lead."""
    immortals = [fighter(20 + i, "IMMORTAL", (30.0, 28.0 + i * 1.5), SPEED) for i in range(2)]
    zealots = [fighter(30 + i, "ZEALOT", (42.0, 28.0 + i), 4.72) for i in range(4)]
    stalkers = [fighter(40 + i, "STALKER", (36.0, 28.0 + i), 4.13) for i in range(4)]
    units = [*immortals, *zealots, *stalkers]
    m = marcher()
    ordered(m, units)
    snap = snapshot(units)
    assert held(m, units) == [*range(30, 34), *range(40, 44)]
    march = m.marches[0]
    pace = m.state(march, snap)
    assert pace is not None
    zealot = m.step(snap.own[30], lease(30), snap)  # a front-liner: back to front + lead
    assert zealot is not None and zealot.target_point is not None
    assert along(zealot.target_point, march) == pytest.approx(pace.front + 3.0)
    # the stalkers: the zealots are 12 ahead, so lead binds (front + 3), not zealots - 2
    assert m.line(snap.own[40], pace) == pytest.approx(pace.front + 3.0)
    assert m.step(snap.own[40], lease(40), snap) == Command.halt()  # 6 past: waits


def test_support_flying_and_deployed_units_are_as_before() -> None:
    sieged = fighter(50, "SIEGETANKSIEGED", (45.0, 31.0), 0.0, ground_range=13.0)
    viking = fighter(51, "VIKINGFIGHTER", (40.0, 33.0), 3.85, is_flying=True, air_range=9.0)
    tank = fighter(52, "SIEGETANK", (31.0, 26.0), SPEED, ground_range=7.0)
    units = [*marines(28.0), *marauders(30.0), medivac(40, (31.0, 30.0)), sieged, viking, tank]
    m = marcher()
    ordered(m, units)
    snap = snapshot(units)
    triggers = held(m, units)
    march = m.marches[0]
    pace = m.state(march, snap)
    assert pace is not None and pace.first is not None
    assert m.line(snap.own[40], pace) == pytest.approx(pace.front - 2.0)  # support
    assert m.line(viking, pace) == pytest.approx(pace.front + 3.0)  # flying: lead
    assert m.line(tank, pace) == pytest.approx(pace.first - 2.0)  # a mobile tank: behind
    assert 50 not in {u.tag for u in pace.units}  # sieged: deploy's, not of the march
    # the front: the tank (as fast as the marines and marauders: of the core). The medivac (2
    # past its line) and the viking (6 past) go back to it as before; the tank, 3 past the
    # marauders' front - 2, waits for them; the sieged tank is never paced
    assert triggers == [40, 51, 52]
    for tag, line in ((40, pace.front - 2.0), (51, pace.front + 3.0)):
        back = m.step(snap.own[tag], lease(tag), snap)
        assert back is not None and back.target_point is not None
        assert along(back.target_point, march) == pytest.approx(line)
    assert m.step(tank, lease(52), snap) == Command.halt()


def test_the_scenario_needs_the_front_line_ahead_a_short_walk_and_your_order_back() -> None:
    """scenarios/march_front.py judged without SC2: a run that put nobody in front, waited
    too long, left a unit without your attack-move or tested nothing must not pass."""
    from scenarios.march_front import MORE_S, MarchFrontSpec
    from scenarios.trials import Trial, TrialRig

    def verdict(on: dict[str, float], off: dict[str, float]) -> str:
        rig = TrialRig(MarchFrontSpec([(True, ""), (False, "")]))
        rig.trials = [Trial(0, True, measures=on), Trial(1, False, measures=off)]
        rig.finished = True
        return str(rig.report(None)["verdict"])

    good = {"front_ahead": 4.0, "walk_s": 6.5, "not_amoving": 0.0, "waited": 8.0}
    off = {"front_ahead": 0.0, "walk_s": 6.0, "not_amoving": 0.0, "waited": 0.0}
    assert verdict(good, off) == "PASS"
    assert "front-liners ahead with it on" in verdict({**good, "front_ahead": 2.0}, off)
    assert "no better" in verdict(good, {**off, "front_ahead": 4.0})
    assert "the walk" in verdict({**good, "walk_s": 6.0 + MORE_S + 0.1}, off)
    assert "not attack-moving" in verdict({**good, "not_amoving": 2.0}, off)
    assert "no unit waited" in verdict({**good, "waited": 0.0}, off)
    assert "no contact in trials [2]" in verdict(good, {})
    spec = MarchFrontSpec([(True, ""), (False, "")])
    assert (spec.switch_at, spec.micro_only, spec.race, spec.behavior) == (
        "never",
        True,
        "terran",
        "march",
    )
