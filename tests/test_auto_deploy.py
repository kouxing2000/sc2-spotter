"""auto_deploy (copilot/micro/behaviors/auto_deploy.py, deviation 185): units of its table deploy
when they stop, undeploy for your far order and carry it out, deploy on the way as enemies come,
and deploy again where they get to, each kind at its place. No SC2: snapshots by hand, the
pipeline through tests/fakes.Game."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest
from fakes import Game, config, ling, marine, observed, order, snapshot, unit
from pydantic import ValidationError
from sc2.ids.ability_id import AbilityId

from copilot.coach.messages import load_messages
from copilot.config import AutoDeployConfig, DeployUnitConfig, seconds_to_loops
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command, Lease, OrderSnapshot
from copilot.micro.behaviors.auto_deploy import (
    ENGAGE,
    GO_ON,
    QUIET_UNDEPLOY,
    STOPPED_DEPLOY,
    TO_PLACE,
    YOUR_ORDER,
    YOUR_UNDEPLOY,
    AutoDeploy,
)
from copilot.overlay.draw import SHORT_NAMES
from copilot.races import get_race
from copilot.snapshot import GridCreep, ObservedCommand, Point, Snapshot, UnitView, distance

CFG = config()
DEPLOY = CFG.macro.auto_deploy
TERRAN = get_race("terran")
TANK, SIEGED, MINE, BURROWED = "SIEGETANK", "SIEGETANKSIEGED", "WIDOWMINE", "WIDOWMINEBURROWED"
SIEGE = AbilityId.SIEGEMODE_SIEGEMODE.value
UNSIEGE = AbilityId.UNSIEGE_UNSIEGE.value
BURROW = AbilityId.BURROWDOWN_WIDOWMINE.value
UNBURROW = AbilityId.BURROWUP_WIDOWMINE.value
SETTLE = seconds_to_loops(DEPLOY.settle_s)
ARRIVE = seconds_to_loops(DEPLOY.arrive_s)
TANK_ROW, MINE_ROW = DEPLOY.units[TANK], DEPLOY.units[MINE]
# the liberator's row switched on (it is yours by default, deviation 297): its tests as before
LIB_ON = DEPLOY.model_copy(
    update={
        "units": {
            **DEPLOY.units,
            "LIBERATOR": DEPLOY.units["LIBERATOR"].model_copy(update={"auto": True}),
        }
    }
)


def tank(tag: int = 1, pos: Point = (50.0, 50.0), sieged: bool = False, **kw: Any) -> UnitView:
    values: dict[str, Any] = {
        "radius": 0.875,
        "ground_range": 13.0 if sieged else 7.0,
        "health_max": 175.0,
        "is_mechanical": True,
        **kw,
    }
    return unit(tag, SIEGED if sieged else TANK, pos=pos, **values)


def mine(tag: int = 2, pos: Point = (50.0, 50.0), burrowed: bool = False, **kw: Any) -> UnitView:
    """A widow mine: no weapon of its own (an own unit without one reads -1, snapshot.py)."""
    values: dict[str, Any] = {
        "radius": 0.5,
        "health_max": 90.0,
        "is_burrowed": burrowed,
        "weapon_cooldown": -1.0,
        **kw,
    }
    return unit(tag, BURROWED if burrowed else MINE, pos=pos, **values)


def roach(x: float, y: float = 50.0, tag: int = 800) -> UnitView:
    return unit(tag, "ROACH", pos=(x, y), ground_range=4.0, radius=0.625)


def mutalisk(x: float, y: float = 50.0, tag: int = 801) -> UnitView:
    return unit(tag, "MUTALISK", pos=(x, y), radius=0.5, is_flying=True)


def deployer(cfg: AutoDeployConfig = DEPLOY) -> AutoDeploy:
    return AutoDeploy(cfg, TERRAN)


def run(d: AutoDeploy, s: Snapshot) -> dict[int, Command]:
    """Its commands this step, stepped (as the leases would)."""
    out = {}
    for ask in d.find_triggers(s):
        lease = Lease(ask.tag, "auto_deploy", 38, s.loop, 11, OrderSnapshot(None), "keep")
        command = d.step(s.own[ask.tag], lease, s)
        if command is not None:
            out[ask.tag] = command
    return out


def why(d: AutoDeploy, s: Snapshot) -> dict[int, str]:
    """The reason of each planned command (find_triggers' lease reason)."""
    return {ask.tag: ask.reason for ask in d.find_triggers(s)}


def hear(d: AutoDeploy, obs: ObservedCommand, loop: int, own: set[int] | None = None) -> None:
    """The pipeline's note_human_command for each own unit in your command."""
    for tag in obs.unit_tags:
        if own is None or tag in own:
            d.note_human_command(tag, obs, loop)


# ---------------------------------------------------------------- the shared files


def test_auto_deploy_is_shared_configured_named_and_switchable() -> None:
    for race in ("terran", "protoss", "zerg"):
        built = Game(config({"game": {"race": race}})).copilot.behaviors
        assert isinstance(built["auto_deploy"], AutoDeploy), race
    built = Game().copilot.behaviors
    d = built["auto_deploy"]
    assert d.priority < built["auto_join"].priority  # never takes a micro lease
    assert d.label == "AI-deploy" and d.color == (200, 160, 255) and d.restore == "keep"
    assert SHORT_NAMES["auto_deploy"] == "deploy"
    words = load_messages(race="terran")
    assert words.names["auto_deploy"] and words.reminder("deploy_now")
    assert load_messages().reminder("undeploy_now") != words.reminder("undeploy_now")
    # rule 3: the table's names are burnysc2's (checked at load), and the ids match them
    assert TANK_ROW.deployed == SIEGED and MINE_ROW.deployed == BURROWED
    kinds = d.kinds  # type: ignore[attr-defined]
    assert (kinds[TANK].deploy, kinds[TANK].undeploy) == (SIEGE, UNSIEGE) == (388, 390)
    assert (kinds[BURROWED].deploy, kinds[BURROWED].undeploy) == (BURROW, UNBURROW) == (2095, 2097)
    assert AbilityId.BURROWDOWN.value in kinds[MINE].yours  # your generic burrow counts too
    assert (TANK_ROW.place, MINE_ROW.place) == ("behind", "ahead")
    assert MINE_ROW.air and not TANK_ROW.air
    game = Game()
    game.chat = ["!deploy remind"]
    game.tick()
    assert game.copilot.switches.mode("auto_deploy") == "remind"
    game.chat = ["!siege off"]  # Terran's old word for it
    game.tick()
    assert game.copilot.switches.mode("auto_deploy") == "off"


def test_the_table_is_checked() -> None:
    row = {"deployed": SIEGED, "deploy": "SIEGEMODE_SIEGEMODE", "undeploy": "UNSIEGE_UNSIEGE"}
    with pytest.raises(ValidationError):
        DeployUnitConfig.model_validate({**row, "deploy": "SIEGEMODE"})  # no such AbilityId
    with pytest.raises(ValidationError):
        DeployUnitConfig.model_validate({**row, "deployed": "SIEGETANKSIEGE"})
    with pytest.raises(ValidationError):  # one type in two rows
        DEPLOY.model_validate({**DEPLOY.model_dump(), "units": {TANK: row, "THOR": row}})
    with pytest.raises(ValidationError):
        DeployUnitConfig.model_validate({**row, "place": "sideways"})


# ---------------------------------------------------------------- stopped: deploy


def test_a_stopped_unit_deploys_after_settle_s() -> None:
    d = deployer()
    units = [tank(1), mine(2, (60.0, 50.0))]
    assert run(d, snapshot(units, loop=100)) == {}
    assert run(d, snapshot(units, loop=100 + SETTLE - 2)) == {}
    assert set(why(deployer(), snapshot(units, loop=100)).values()) == set()
    assert why(d, snapshot(units, loop=100 + SETTLE)) == {1: STOPPED_DEPLOY, 2: STOPPED_DEPLOY}
    assert run(d, snapshot(units, loop=100 + SETTLE)) == {1: Command(SIEGE), 2: Command(BURROW)}
    assert d.stats["deploys"] == 2
    # the order shows a step or two later: no second command meanwhile
    assert run(d, snapshot(units, loop=100 + SETTLE + 4)) == {}
    sieging = [tank(1, orders=(order(SIEGE),))]
    assert run(d, snapshot(sieging, loop=300)) == {}


def test_a_moving_unit_or_one_with_an_enemy_at_its_side_stays_mobile() -> None:
    d = deployer()
    moving = tank(1, orders=(order(MOVE_MOVE, (80.0, 50.0)),))
    for loop in (100, 200, 300):
        assert run(d, snapshot([moving], loop=loop)) == {}
    d = deployer()
    beside = [roach(52.5)]  # 2.5 - 0.875 - 0.625 = 1.0 edge to edge: within too_close (4)
    assert run(d, snapshot([tank(1)], beside, loop=100)) == {}
    assert run(d, snapshot([tank(1)], beside, loop=100 + SETTLE * 2)) == {}
    assert run(d, snapshot([tank(1)], loop=100 + SETTLE * 3)) == {1: Command(SIEGE)}


# ---------------------------------------------------------------- on the way: deploy there


def test_an_enemy_coming_into_reach_deploys_it_on_the_way() -> None:
    a_move = (order(ATTACK_ATTACK, (90.0, 50.0)),)
    edge = 0.875 + 0.625
    reach = TANK_ROW.reach + TANK_ROW.engage_margin
    near = [roach(50.0 + reach + edge - 0.5)]
    far = [roach(50.0 + reach + edge + 0.5)]
    assert run(deployer(), snapshot([tank(1, orders=a_move)], far)) == {}
    d = deployer()
    assert why(d, snapshot([tank(1, orders=a_move)], near)) == {1: ENGAGE}
    assert run(deployer(), snapshot([tank(1, orders=a_move)], near)) == {1: Command(SIEGE)}
    # a plain move: you are placing it (on_move off), it goes on
    moving = tank(1, orders=(order(MOVE_MOVE, (90.0, 50.0)),))
    assert run(deployer(), snapshot([moving], near)) == {}
    # air: a mine burrows for a mutalisk (it shoots air), a tank does not
    flier = [mutalisk(54.0)]
    assert run(deployer(), snapshot([tank(1, orders=a_move)], flier)) == {}
    assert run(deployer(), snapshot([mine(2, orders=a_move)], flier)) == {2: Command(BURROW)}


def test_deployed_on_the_way_it_goes_on_with_your_order_once_quiet() -> None:
    d = deployer()
    target = (90.0, 50.0)
    a_move = (order(ATTACK_ATTACK, target),)
    hear(d, observed(99, ATTACK_ATTACK, [1], target), 100)  # your A-move
    s = snapshot([tank(1, orders=a_move)], [roach(62.0)], loop=100)
    assert run(d, s) == {1: Command(SIEGE)}
    sieged = tank(1, sieged=True)
    assert run(d, snapshot([sieged], [roach(62.0)], loop=200)) == {}  # still an enemy in reach
    quiet = seconds_to_loops(DEPLOY.resume_quiet_s)
    assert run(d, snapshot([sieged], loop=200 + quiet - 2)) == {}
    assert why(d, snapshot([sieged], loop=200 + quiet)) == {1: QUIET_UNDEPLOY}
    assert run(d, snapshot([sieged], loop=200 + quiet)) == {1: Command(UNSIEGE)}
    unsieging = tank(1, sieged=True, orders=(order(UNSIEGE),))
    assert run(d, snapshot([unsieging], loop=200 + quiet + 40)) == {}
    assert why(d, snapshot([tank(1)], loop=200 + quiet + 80)) == {1: GO_ON}
    assert run(d, snapshot([tank(1)], loop=200 + quiet + 80)) == {
        1: Command(ATTACK_ATTACK, target_point=target)
    }
    assert d.stats["engaged"] == 1 and d.stats["resumed"] == 1
    # deployed where it stood (no far order): it stays deployed
    d = deployer()
    assert run(d, snapshot([tank(1)], [roach(62.0)], loop=100)) == {1: Command(SIEGE)}
    assert run(d, snapshot([sieged], loop=1000)) == {}
    # an attack the game picked (no order of yours), on a unit: nothing to go on with
    d = deployer()
    picked = (order(ATTACK_ATTACK, target=800),)
    assert run(d, snapshot([tank(1, orders=picked)], [roach(62.0)], loop=100)) == {
        1: Command(SIEGE)
    }
    assert d.tracks[1].interrupted is None
    assert run(d, snapshot([sieged], loop=200 + quiet * 3)) == {}


def test_the_review_cases() -> None:
    """An independent review (2026-11-26) found these; each was a sequence that went wrong."""
    target = (80.0, 50.0)
    # your order a step after the copilot's siege (not shown yet): undeployed once it is sieged
    d = deployer()
    run(d, snapshot([tank(1)], loop=100))
    assert run(d, snapshot([tank(1)], loop=100 + SETTLE)) == {1: Command(SIEGE)}
    hear(d, group_order(target, [1, 10, 11, 12]), 100 + SETTLE + 2)
    run(d, snapshot([tank(1), *bio()], loop=100 + SETTLE + 2))
    sieged = [tank(1, sieged=True), *bio()]
    assert run(d, snapshot(sieged, loop=100 + SETTLE + 60)) == {1: Command(UNSIEGE)}
    # a mine: burrowed for an enemy within reach + engage_margin, not unburrowed while it stays
    d = deployer()
    hear(d, observed(99, MOVE_MOVE, [2], target), 100)
    walking = mine(2, (50.0, 50.0), orders=(order(ATTACK_ATTACK, target),))
    ling = unit(810, "ZERGLING", pos=(57.5, 50.0), radius=0.375)  # 7.5: within 5 + 3
    assert run(d, snapshot([walking], [ling], loop=100)) == {2: Command(BURROW)}
    quiet = seconds_to_loops(DEPLOY.resume_quiet_s)
    for loop in (200, 200 + quiet, 200 + 3 * quiet):
        assert run(d, snapshot([mine(2, burrowed=True)], [ling], loop=loop)) == {}, loop
    # your A-move to a mobile mine that the game shows as a move: still burrows on the way
    d = deployer()
    hear(d, group_order(target, [2, 10, 11, 12]), 100)
    as_move = mine(2, (50.0, 50.0), orders=(order(MOVE_MOVE, target),))
    assert run(d, snapshot([as_move, *bio()], [ling], loop=100)) == {2: Command(BURROW)}
    # your A-move then your own unsiege in the same step: the A-move is still carried out
    d = deployer()
    hear(d, group_order(target, [1, 10, 11, 12]), 100)
    hear(d, observed(99, UNSIEGE, [1]), 100)
    assert run(d, snapshot([tank(1, sieged=True), *bio()], loop=100)) == {1: Command(UNSIEGE)}
    assert run(d, snapshot([tank(1), *bio()], loop=160)) == {
        1: Command(ATTACK_ATTACK, target_point=target)
    }
    # a mobile tank you A-move that meets enemies at once deploys there (no walk first)
    d = deployer()
    hear(d, group_order(target, [1, 10, 11, 12]), 100)
    s = snapshot([tank(1, orders=(order(ATTACK_ATTACK, target),)), *bio()], [roach(62.0)])
    assert run(d, s) == {1: Command(SIEGE)}
    # off for a while (no plan): what it knew is not carried on
    d = deployer()
    hear(d, observed(99, ATTACK_ATTACK, [1], target), 100)
    s = snapshot([tank(1, orders=(order(ATTACK_ATTACK, target),))], [roach(62.0)], step=10)
    assert run(d, s) == {1: Command(SIEGE)}
    assert d.tracks[1].interrupted is not None
    run(d, snapshot([tank(1, sieged=True)], loop=900, step=40))  # 30 steps later
    assert 1 not in d.tracks or d.tracks[1].interrupted is None
    # max_adjust 0: no walk at all
    d = deployer(DEPLOY.model_copy(update={"max_adjust": 0.0}))
    there = arrived(d)
    run(d, snapshot(there, loop=300))
    out = run(d, snapshot(there, loop=300 + ARRIVE))
    assert {c.ability_id for c in out.values()} == {SIEGE, BURROW}


# ---------------------------------------------------------------- your order


def group_order(point: Point, tags: list[int], loop: int = 99) -> ObservedCommand:
    return observed(loop, ATTACK_ATTACK, tags, point)


def bio(n: int = 3, x: float = 48.0) -> list[UnitView]:
    return [marine(10 + i, (x, 48.0 + 2 * i)) for i in range(n)]


def test_your_far_order_undeploys_it_and_is_carried_out() -> None:
    d = deployer()
    target = (70.0, 50.0)
    units = [tank(1, sieged=True), mine(2, (50.0, 53.0), burrowed=True), *bio()]
    hear(d, group_order(target, [1, 2, 10, 11, 12]), 100)
    s = snapshot(units, loop=100)
    assert why(d, s) == {1: YOUR_UNDEPLOY, 2: YOUR_UNDEPLOY}
    asks = d.find_triggers(snapshot(units, loop=100))
    assert all(a.min_human_quiet_loops == 0 for a in asks)  # your own order: no quiet time
    d = deployer()
    hear(d, group_order(target, [1, 2, 10, 11, 12]), 100)
    assert run(d, snapshot(units, loop=100)) == {1: Command(UNSIEGE), 2: Command(UNBURROW)}
    busy = [
        tank(1, sieged=True, orders=(order(UNSIEGE),)),
        mine(2, (50.0, 53.0), burrowed=True, orders=(order(UNBURROW),)),
        *bio(),
    ]
    assert run(d, snapshot(busy, loop=130)) == {}
    mobile = [tank(1), mine(2, (50.0, 53.0)), *bio()]
    assert why(d, snapshot(mobile, loop=160)) == {1: YOUR_ORDER, 2: YOUR_ORDER}
    d2 = deployer()
    hear(d2, group_order(target, [1, 2, 10, 11, 12]), 100)
    run(d2, snapshot(units, loop=100))
    command = Command(ATTACK_ATTACK, target_point=target)
    as_move = Command(MOVE_MOVE, target_point=target)  # the mine: no weapon (NotSupported)
    assert run(d2, snapshot(mobile, loop=160)) == {1: command, 2: as_move}
    assert d2.stats["your_orders"] == 2 and d2.stats["carried"] == 2
    # just set off: no deploy on the spot for an enemy already in reach
    walking = [tank(1, orders=(order(ATTACK_ATTACK, target),)), *bio()]
    assert run(d2, snapshot(walking, [roach(60.0)], loop=200)) == {}


def test_a_near_order_or_focus_fire_leaves_it_deployed() -> None:
    d = deployer()
    units = [tank(1, sieged=True), *bio()]
    hear(d, group_order((52.0, 50.0), [1, 10, 11, 12]), 100)  # 2 away: within far (3)
    assert run(d, snapshot(units, loop=100)) == {}
    d = deployer()
    enemy = roach(60.0)
    focus = observed(99, ATTACK_ATTACK, [1, 10, 11, 12], target=enemy.tag)
    hear(d, focus, 100)
    assert run(d, snapshot(units, [enemy], loop=100)) == {}
    d = deployer()  # an enemy beyond its reach: it goes there
    hear(d, observed(99, ATTACK_ATTACK, [1], target=enemy.tag), 100)
    far_enemy = roach(70.0)
    assert run(d, snapshot([tank(1, sieged=True)], [far_enemy], loop=100)) == {1: Command(UNSIEGE)}


def test_a_deployed_unit_you_had_selected_counts_as_ordered() -> None:
    """SC2 drops a move to a sieged tank without an echo (terran_siege, 2026-11-26): your
    order shows only the others' tags; the tank was in your selection."""
    units = [tank(1, sieged=True), *bio()]
    d = deployer()
    hear(d, group_order((70.0, 50.0), [10, 11, 12]), 100)
    assert run(d, snapshot(units, loop=100, selected=[1, 10, 11, 12])) == {1: Command(UNSIEGE)}
    assert d.stats["by_selection"] == 1
    d = deployer()  # not selected: not yours to move
    hear(d, group_order((70.0, 50.0), [10, 11, 12]), 100)
    assert run(d, snapshot(units, loop=100, selected=[10, 11, 12])) == {}
    d = deployer()  # last step's order is not this step's
    hear(d, group_order((70.0, 50.0), [10, 11, 12]), 98)
    assert run(d, snapshot(units, loop=100, selected=[1, 10, 11, 12])) == {}


def test_your_own_deploy_or_undeploy_is_respected() -> None:
    d = deployer()
    hear(d, observed(99, UNSIEGE, [1]), 100)
    respect = seconds_to_loops(DEPLOY.respect_s)
    for loop in (100, 110, 100 + SETTLE * 2, 100 + respect - 2):
        assert run(d, snapshot([tank(1)], [roach(62.0)], loop=loop)) == {}, loop
    assert run(d, snapshot([tank(1)], loop=100 + respect)) == {}  # stopped from now on
    assert run(d, snapshot([tank(1)], loop=100 + respect + SETTLE)) == {1: Command(SIEGE)}
    assert d.stats["yours"] == 1
    d = deployer()  # you unburrowed it (the generic id): not burrowed again meanwhile
    hear(d, observed(99, AbilityId.BURROWUP.value, [2]), 100)
    for loop in (100, 100 + SETTLE * 2):
        assert run(d, snapshot([mine(2)], [roach(55.0)], loop=loop)) == {}
    d = deployer()  # your next order ends it: deployed again where it gets to
    hear(d, observed(99, UNSIEGE, [1]), 100)
    run(d, snapshot([tank(1)], loop=100))
    hear(d, observed(120, MOVE_MOVE, [1], (60.0, 50.0)), 121)
    run(d, snapshot([tank(1, orders=(order(MOVE_MOVE, (60.0, 50.0)),))], loop=121))
    assert run(d, snapshot([tank(1, (60.0, 50.0))], loop=200)) == {}
    assert run(d, snapshot([tank(1, (60.0, 50.0))], loop=200 + SETTLE)) == {1: Command(SIEGE)}


# ---------------------------------------------------------------- where it gets to


def arrived(d: AutoDeploy, *, start_x: float = 50.0, at_x: float = 70.0) -> list[UnitView]:
    """Your A-move of 4 marines, 2 tanks and 2 mines from x=50 to x=70, along +x; returns them
    there, stopped."""
    marines = [(0.0, -2.0), (0.0, 0.0), (0.0, 2.0), (-1.0, 0.0)]
    tanks = [(-0.5, -1.0), (-0.5, 1.0)]
    mines = [(0.5, -1.0), (0.5, 1.0)]

    def group(x: float, *orders: Any) -> list[UnitView]:
        at = [(x + dx, 50.0 + dy) for dx, dy in (*marines, *tanks, *mines)]
        return [
            *(marine(10 + i, at[i], orders=orders) for i in range(4)),
            *(tank(1 + i, at[4 + i], orders=orders) for i in range(2)),
            *(mine(3 + i, at[6 + i], orders=orders) for i in range(2)),
        ]

    hear(d, group_order((at_x, 50.0), [1, 2, 3, 4, 10, 11, 12, 13]), 100)
    run(d, snapshot(group(start_x, order(ATTACK_ATTACK, (at_x, 50.0))), loop=100))
    return group(at_x)


def test_each_kind_deploys_at_its_place() -> None:
    """Steven: "寡妇雷稍微靠前埋一点, 坦克可能往后架一点"."""
    d = deployer()
    there = arrived(d)
    assert run(d, snapshot(there, loop=300)) == {}
    s = snapshot(there, loop=300 + ARRIVE)
    assert set(why(d, s).values()) == {TO_PLACE}
    out = run(d, s)
    assert set(out) == {1, 2, 3, 4} and all(c.ability_id == MOVE_MOVE for c in out.values())
    spots = {tag: c.target_point for tag, c in out.items() if c.target_point is not None}
    assert len(spots) == 4
    front, rear = 70.0 - 69.75, 69.0 - 69.75  # the marines along +x, from their middle
    for tag in (1, 2):  # tanks: offset behind the rear of the marines
        assert spots[tag][0] == pytest.approx(69.75 + rear - TANK_ROW.offset)
    for tag in (3, 4):  # mines: offset before their front
        assert spots[tag][0] == pytest.approx(69.75 + front + MINE_ROW.offset)
    ys = sorted(spots[t][1] for t in (1, 2))
    assert ys[1] - ys[0] == pytest.approx(TANK_ROW.spacing)
    ys = sorted(spots[t][1] for t in (3, 4))
    assert ys[1] - ys[0] == pytest.approx(MINE_ROW.spacing)
    assert d.stats["placed"] == 4
    # at their places: deployed there, without another walk
    placed = [u for u in there if u.tag not in spots] + [
        tank(t, spots[t]) if t in (1, 2) else mine(t, spots[t]) for t in (1, 2, 3, 4)
    ]
    assert run(d, snapshot(placed, loop=400)) == {}
    out = run(d, snapshot(placed, loop=400 + ARRIVE))
    assert out == {1: Command(SIEGE), 2: Command(SIEGE), 3: Command(BURROW), 4: Command(BURROW)}


def test_a_place_is_at_most_max_adjust_away_and_waits_for_the_army() -> None:
    d = deployer(DEPLOY.model_copy(update={"max_adjust": 2.0}))
    there = arrived(d)
    run(d, snapshot(there, loop=300))
    out = run(d, snapshot(there, loop=300 + ARRIVE))
    assert set(out) == {1, 2, 3, 4}
    for u in there:
        point = out[u.tag].target_point if u.tag in out else None
        if point is not None:
            assert distance(point, u.position) <= 2.0 + 1e-6
    d = deployer()
    there = arrived(d)
    still_going = [
        replace(u, orders=(order(ATTACK_ATTACK, (70.0, 50.0)),)) if u.tag == 10 else u
        for u in there
    ]
    assert run(d, snapshot(still_going, loop=300)) == {}
    assert run(d, snapshot(still_going, loop=300 + ARRIVE)) == {}  # a marine still on its way
    assert run(d, snapshot(still_going, loop=300 + SETTLE)) == {}  # up to 2 x settle_s
    assert set(run(d, snapshot(still_going, loop=300 + 2 * SETTLE))) == {1, 2, 3, 4}


def test_an_order_to_one_unit_alone_deploys_it_where_it_stops() -> None:
    d = deployer()
    hear(d, observed(99, MOVE_MOVE, [1], (60.0, 50.0)), 100)
    run(d, snapshot([tank(1, orders=(order(MOVE_MOVE, (60.0, 50.0)),))], loop=100))
    assert run(d, snapshot([tank(1, (60.0, 50.0))], loop=200)) == {}
    assert run(d, snapshot([tank(1, (60.0, 50.0))], loop=200 + SETTLE)) == {1: Command(SIEGE)}


def test_a_point_deploy_takes_its_place_as_the_target() -> None:
    """The interface for a deploy at a point (a liberator's zone, a spine crawler's root):
    `at_spot` gives the deploy ability the place instead of walking there."""
    row = DeployUnitConfig(
        deployed="LIBERATORAG",
        deploy="MORPH_LIBERATORAGMODE",
        undeploy="MORPH_LIBERATORAAMODE",
        place="ahead",
        offset=5.0,
        at_spot=True,
    )
    d = deployer(DEPLOY.model_copy(update={"units": {"LIBERATOR": row}}))
    lib = unit(1, "LIBERATOR", pos=(70.0, 50.0), is_flying=True)
    group = [lib, *bio(3, 70.0)]
    hear(d, group_order((70.0, 50.0), [1, 10, 11, 12]), 100)
    walking = (order(ATTACK_ATTACK, (70.0, 50.0)),)
    start = [replace(u, position=(50.0, u.position[1]), orders=walking) for u in group]
    run(d, snapshot(start, loop=100))
    assert run(d, snapshot(group, loop=200)) == {}  # stopped: wait arrive_s
    out = run(d, snapshot(group, loop=200 + ARRIVE))
    assert out[1].ability_id == AbilityId.MORPH_LIBERATORAGMODE.value
    assert out[1].target_point is not None and out[1].target_point[0] > 70.0


# ---------------------------------------------------------------- remind


def test_remind_mode_says_what_it_would_do() -> None:
    d = deployer()
    assert d.remind(snapshot([tank(1)], loop=100)) is None
    assert d.remind(snapshot([tank(1)], loop=100 + SETTLE)) == "deploy_now"
    d = deployer()
    hear(d, group_order((70.0, 50.0), [1, 10, 11, 12]), 100)
    assert d.remind(snapshot([tank(1, sieged=True), *bio()], loop=100)) == "undeploy_now"
    d = deployer()  # where your order to a group took them (a walk to its place first)
    there = arrived(d)
    assert d.remind(snapshot(there, loop=300)) is None
    assert d.remind(snapshot(there, loop=300 + ARRIVE)) == "deploy_now"


# ---------------------------------------------------------------- in the pipeline


def test_every_tank_deploys_in_one_step_in_no_lease_cap() -> None:
    game = Game()
    game.add(*(tank(i, (40.0 + 3 * i, 50.0)) for i in range(1, 9)))
    sieges: list[list[int]] = []
    for _ in range(SETTLE // game.step_loops + 3):
        _, sent = game.tick()
        tags = [tag for tag, c in sent if c.ability_id == SIEGE]
        if tags:
            sieges.append(tags)
    assert sieges == [list(range(1, 9))]  # 8 at once: more than macro_max_concurrent (4)


def test_your_order_in_a_game_unsieges_and_goes() -> None:
    game = Game()
    game.add(tank(1, sieged=True), *bio())
    game.human_command(ATTACK_ATTACK, [1, 10, 11, 12], (80.0, 50.0))
    _, sent = game.tick()
    assert (1, Command(UNSIEGE)) in sent  # a sieged tank is leased (macro: not "cannot move")
    game.tick()
    game.own[1] = tank(1)  # unsieged
    sent = []
    for _ in range(15):  # after pending_s: the unsiege's order shows first
        sent += game.tick()[1]
    assert (1, Command(ATTACK_ATTACK, target_point=(80.0, 50.0))) in sent
    report = game.copilot.reports()["auto_deploy"]
    assert report["your_orders"] == 1 and report["carried"] == 1 and "line" in report


# ---------------------------------------------------------------- a mine: your attack as a move


def test_a_mine_gets_your_attack_as_a_move_and_still_deploys_on_the_way() -> None:
    """SC2 refuses an attack to a widow mine alone (NotSupported; scenario terran_deploy,
    2026-11-26): the copilot gives it your A-move as a move to the same place."""
    d = deployer()
    hear(d, group_order((80.0, 50.0), [2, 10, 11, 12]), 100)
    units = [mine(2, burrowed=True, weapon_cooldown=-1.0), *bio()]
    assert run(d, snapshot(units, loop=100)) == {2: Command(UNBURROW)}
    mobile = [mine(2, weapon_cooldown=-1.0), *bio()]
    assert run(d, snapshot(mobile, loop=160)) == {2: Command(MOVE_MOVE, target_point=(80.0, 50.0))}
    walking = mine(2, (55.0, 50.0), weapon_cooldown=-1.0, orders=(order(MOVE_MOVE, (80.0, 50.0)),))
    assert run(d, snapshot([walking, *bio()], [roach(61.0)], loop=200)) == {2: Command(BURROW)}


# ---------------------------------------------------------------- the liberator

LIB, LIBAG = "LIBERATOR", "LIBERATORAG"
AG = AbilityId.MORPH_LIBERATORAGMODE.value
AA = AbilityId.MORPH_LIBERATORAAMODE.value
LIB_ROW = DEPLOY.units[LIB]


def liberator(tag: int = 5, pos: Point = (50.0, 50.0), ground: bool = False, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"radius": 0.75, "is_flying": True, "is_mechanical": True, **kw}
    return unit(tag, LIBAG if ground else LIB, pos=pos, **values)


def test_the_liberator_row() -> None:
    """Steven, 2026-11-26: "人族好像也有一个飞机, 也有类似的特性" (the liberator's ground mode)."""
    assert LIB_ROW.deployed == LIBAG and LIB_ROW.at_spot and LIB_ROW.place == "ahead"
    kind = deployer(LIB_ON).kinds[LIB]
    assert (kind.deploy, kind.undeploy) == (AG, AA) == (2558, 2560)
    assert {2554, 2556} <= kind.yours and {2554, 2556} <= kind.busy  # its morphs are yours too
    assert LIB_ROW.keep_for_air > LIB_ROW.cast_range > 0 and not LIB_ROW.air


def test_a_liberator_sets_its_circle_before_it_when_it_stops() -> None:
    d = deployer(LIB_ON)
    lib = liberator(5, (50.0, 50.0))  # facing 0: +x (no enemy, no base in the snapshot)
    assert run(d, snapshot([lib], loop=100)) == {}
    ahead = (50.0 + LIB_ROW.offset, 50.0)
    assert run(d, snapshot([lib], loop=100 + SETTLE)) == {5: Command(AG, target_point=ahead)}
    assert d.zones[5] == ahead
    d = deployer(LIB_ON)  # toward a visible enemy within enemy_radius (beyond its reach + margin)
    far = unit(800, "ROACH", pos=(50.0, 64.5), ground_range=4.0, radius=0.625)
    run(d, snapshot([lib], [far], loop=100))
    out = run(d, snapshot([lib], [far], loop=100 + SETTLE))
    assert out == {5: Command(AG, target_point=(50.0, 50.0 + LIB_ROW.offset))}


def test_a_liberator_stays_in_air_mode_with_enemy_air_near() -> None:
    d = deployer(LIB_ON)
    lib = liberator(5, (50.0, 50.0))
    muta = mutalisk(57.0)  # within keep_for_air
    for loop in (100, 100 + SETTLE, 100 + 2 * SETTLE):
        assert run(d, snapshot([lib], [muta], loop=loop)) == {}, loop
    a_move = (order(ATTACK_ATTACK, (90.0, 50.0)),)
    on_way = [liberator(5, orders=a_move)]
    assert run(deployer(LIB_ON), snapshot(on_way, [roach(58.0), muta])) == {}
    # no air near: its circle on the nearest ground enemy in reach
    assert run(deployer(LIB_ON), snapshot(on_way, [roach(58.0)])) == {
        5: Command(AG, target_point=(58.0, 50.0))
    }


def test_your_far_order_lifts_a_liberator_and_it_circles_before_the_army() -> None:
    d = deployer(LIB_ON)
    target = (70.0, 50.0)
    walking = (order(ATTACK_ATTACK, target),)
    start = [liberator(5, ground=True), *(replace(m, orders=walking) for m in bio())]
    hear(d, group_order(target, [5, 10, 11, 12]), 100)
    assert run(d, snapshot(start, loop=100)) == {5: Command(AA)}
    lifted = [liberator(5), *(replace(m, orders=walking) for m in bio())]
    assert run(d, snapshot(lifted, loop=160)) == {5: Command(ATTACK_ATTACK, target_point=target)}
    there = [liberator(5, target), *bio(3, 70.0)]
    assert run(d, snapshot(there, loop=300)) == {}
    out = run(d, snapshot(there, loop=300 + ARRIVE))  # the marines' front 70: its circle at 74
    assert out == {5: Command(AG, target_point=(70.0 + LIB_ROW.offset, 50.0))}


def test_your_own_liberator_morph_is_respected() -> None:
    d = deployer(LIB_ON)
    hear(d, observed(99, AbilityId.LIBERATORMORPHTOAA_LIBERATORAAMODE.value, [5]), 100)
    for loop in (100, 100 + 2 * SETTLE):
        assert run(d, snapshot([liberator(5)], loop=loop)) == {}
    assert d.stats["yours"] == 1


# ---------------------------------------------------------------- with march (common logic)


def test_march_may_pace_them_only_while_they_walk_your_order() -> None:
    """The coordinator, 2026-11-26: deploy goes first. `holding()` tells march (common logic's,
    not in try-all yet) which units are auto_deploy's: deployed, undeploying for your order,
    walking to their place; not the fast units, not a tank walking your order."""
    from fakes import FakeSwitches

    from copilot.lease.manager import LeaseManager
    from copilot.lease.models import LeaseRequest

    d = deployer(LIB_ON)
    target = (80.0, 50.0)
    hellions = [unit(20 + i, "HELLION", (48.0, 45.0 + 2 * i), speed=5.95) for i in range(3)]
    sieged = [tank(1, sieged=True), tank(2, (50.0, 53.0), sieged=True)]
    fast = [20, 21, 22, 10, 11, 12]
    hear(d, group_order(target, fast), 100)  # the tanks: by the selection
    s = snapshot([*sieged, *hellions, *bio()], loop=100, selected=[1, 2, *fast])
    assert run(d, s) == {1: Command(UNSIEGE), 2: Command(UNSIEGE)}  # nothing for the hellions
    assert d.holding(1, 100) and d.holding(2, 100) and not d.holding(20, 100)
    assert {SIEGED, BURROWED, LIBAG} <= d.deployed_types
    mobile = [tank(1), tank(2, (50.0, 53.0)), *hellions, *bio()]
    assert set(run(d, snapshot(mobile, loop=160)).values()) == {
        Command(ATTACK_ATTACK, target_point=target)
    }
    walking = [
        tank(1, (60.0, 50.0), orders=(order(ATTACK_ATTACK, target),)),
        tank(2, (60.0, 53.0), orders=(order(ATTACK_ATTACK, target),)),
        *hellions,
        *bio(),
    ]
    assert run(d, snapshot(walking, loop=200)) == {}
    assert not d.holding(1, 200) and not d.holding(2, 200)  # walking your order: march's
    assert not d.holding(1, 200 + 100)  # an old plan (mode off) says nothing
    # the leases: march below auto_deploy (38) paces a walking tank; deploy's one-step cast
    # rides on it at arrival and gives it back (march then sees holding() and lets go)
    m = LeaseManager(CFG.lease)
    s = snapshot(walking, loop=200)
    pace = LeaseRequest(1, "march", 30, 200, "prior")
    assert m.try_acquire(pace, s, FakeSwitches()).accepted
    assert m.try_acquire(d.request(1, reason=STOPPED_DEPLOY), s, FakeSwitches()).accepted
    above = LeaseRequest(2, "march", 40, 200, "prior")  # march above 38: deploy could not
    assert m.try_acquire(above, s, FakeSwitches()).accepted
    assert not m.try_acquire(d.request(2, reason=STOPPED_DEPLOY), s, FakeSwitches()).accepted


# ---------------------------------------------------------------- every race

# A row each race could add (docs/races/terran.md, "接口"); here for the test only: the Zerg
# and Protoss sessions add their real rows to config/default.yaml
RACE_ROWS: dict[str, tuple[str, dict[str, Any]]] = {
    "terran": ("SIEGETANK", {}),  # the shipped row
    "zerg": ("LURKERMP", {}),  # the shipped row (the Zerg session, Z42)
    "protoss": (
        "OBSERVER",
        {
            "deployed": "OBSERVERSIEGEMODE",
            "deploy": "MORPH_SURVEILLANCEMODE",
            "undeploy": "MORPH_OBSERVERMODE",
            "place": "with_army",
        },
    ),
}


@pytest.mark.parametrize("race", ["terran", "zerg", "protoss"])
def test_every_race_deploys_its_rows_in_a_game(race: str) -> None:
    """agents.md (2026-11-26): a shared behavior is tested for each race. A unit of the table
    deploys once stopped, and undeploys for your far order, in a game of that race."""
    mobile, row = RACE_ROWS[race]
    changes: dict[str, Any] = {"game": {"race": race}}
    if row:
        changes["macro"] = {"auto_deploy": {"units": {mobile: row}}}
    game = Game(config(changes))
    d = game.copilot.behaviors["auto_deploy"]
    assert isinstance(d, AutoDeploy)
    kind = d.kinds[mobile]
    game.add(unit(1, mobile, (50.0, 50.0), is_flying=mobile == "OBSERVER"), *bio())
    sent: list[tuple[int, Command]] = []
    for _ in range(SETTLE // game.step_loops + 3):
        sent += game.tick()[1]
    assert (1, Command(kind.deploy)) in sent, race
    game.own[1] = unit(1, kind.deployed, (50.0, 50.0))
    for _ in range(15):
        game.tick()
    game.human_command(ATTACK_ATTACK, [1, 10, 11, 12], (80.0, 50.0))
    _, now = game.tick()
    assert (1, Command(kind.undeploy)) in now, race


# ---------------------------------------------------------------- Zerg's rows (Z42)

ZERG = get_race("zerg")
LURKER, LURKER_DOWN = "LURKERMP", "LURKERMPBURROWED"
SPINE_UP, SPINE = "SPINECRAWLERUPROOTED", "SPINECRAWLER"
SPORE_UP, SPORE = "SPORECRAWLERUPROOTED", "SPORECRAWLER"
LURKER_BURROW = AbilityId.BURROWDOWN_LURKER.value  # 2108
LURKER_UP = AbilityId.BURROWUP_LURKER.value  # 2110
ROOT_SPINE = AbilityId.SPINECRAWLERROOT_SPINECRAWLERROOT.value  # 1729
UPROOT_SPINE = AbilityId.SPINECRAWLERUPROOT_SPINECRAWLERUPROOT.value  # 1725
ROOT_SPORE = AbilityId.SPORECRAWLERROOT_SPORECRAWLERROOT.value  # 1731
UPROOT_SPORE = AbilityId.SPORECRAWLERUPROOT_SPORECRAWLERUPROOT.value  # 1727
SCAN_MOVE = AbilityId.SCAN_MOVE.value  # an unburrowed lurker's attack-move (no weapon)


def lurker(tag: int, pos: Point = (50.0, 50.0), burrowed: bool = False, **kw: Any) -> UnitView:
    """A lurker; up, it has no weapon (an own unit without one reads -1)."""
    values: dict[str, Any] = {"radius": 0.75, "health_max": 190.0, "is_burrowed": burrowed}
    if not burrowed:
        values["weapon_cooldown"] = -1.0
    return unit(tag, LURKER_DOWN if burrowed else LURKER, pos=pos, **{**values, **kw})


def crawler(
    tag: int, pos: Point = (50.0, 50.0), rooted: bool = False, spore: bool = False, **kw: Any
) -> UnitView:
    """A spine (or spore) crawler: a structure, rooted or not (the game's, scenario zerg_deploy)."""
    name = (SPORE if spore else SPINE) if rooted else (SPORE_UP if spore else SPINE_UP)
    values: dict[str, Any] = {"radius": 1.0, "health_max": 300.0, "is_structure": True, **kw}
    return unit(tag, name, pos=pos, **values)


def ground(box: tuple[int, int, int, int] | None = None, size: int = 100) -> GridCreep:
    """Placeable everywhere; creep everywhere, or only in the cells x0 <= x < x1, y0 <= y < y1."""
    creep = np.ones((size, size)) if box is None else np.zeros((size, size))
    if box is not None:
        x0, y0, x1, y1 = box
        creep[y0:y1, x0:x1] = 1
    return GridCreep(creep, np.ones((size, size)))


def zerg_deployer(grid: GridCreep | None = None) -> AutoDeploy:
    d = AutoDeploy(DEPLOY, ZERG)
    d.ground = grid
    return d


def test_zergs_rows_a_lurker_and_two_crawlers() -> None:
    rows = DEPLOY.units
    assert rows[LURKER].deployed == LURKER_DOWN and rows[LURKER].place == "ahead"
    assert rows[LURKER].engage and not rows[LURKER].on_creep
    for mobile, rooted in ((SPINE_UP, SPINE), (SPORE_UP, SPORE)):
        row = rows[mobile]
        assert row.deployed == rooted and row.on_creep and row.at_spot and not row.engage, mobile
        assert row.footprint == 2 and row.place == "here"
    kinds = zerg_deployer().kinds
    assert (kinds[LURKER].deploy, kinds[LURKER].undeploy) == (LURKER_BURROW, LURKER_UP)
    assert AbilityId.BURROWDOWN.value in kinds[LURKER].yours  # the generic burrow is yours too
    assert (kinds[SPINE].deploy, kinds[SPINE].undeploy) == (ROOT_SPINE, UPROOT_SPINE)
    assert (kinds[SPORE].deploy, kinds[SPORE].undeploy) == (ROOT_SPORE, UPROOT_SPORE)
    generic = {AbilityId.MORPH_ROOT.value, AbilityId.MORPH_UPROOT.value}  # 3680, 3681
    assert generic <= kinds[SPINE].yours and generic <= kinds[SPORE].busy
    with pytest.raises(ValidationError):  # the root takes its point
        DeployUnitConfig.model_validate({**rows[SPINE_UP].model_dump(), "at_spot": False})
    words = load_messages(race="zerg")
    assert words.reminder("no_creep") != "no_creep"
    assert words.reminder("deploy_now") != load_messages().reminder("deploy_now")
    game = Game(config({"game": {"race": "zerg"}}))
    game.chat = ["!crawler remind"]
    game.tick()
    assert game.copilot.switches.mode("auto_deploy") == "remind"


def test_lurkers_burrow_at_the_armys_front() -> None:
    """Steven: "潜伏者跟着部队前沿钻地". Your A-move of 4 zerglings and 2 lurkers to x=70."""
    d = zerg_deployer()
    lings = [(0.0, -2.0), (0.0, 0.0), (0.0, 2.0), (-1.0, 0.0)]
    lurkers = [(-1.0, -1.0), (-1.0, 1.0)]

    def group(x: float, *orders: Any) -> list[UnitView]:
        at = [(x + dx, 50.0 + dy) for dx, dy in (*lings, *lurkers)]
        return [
            *(ling(10 + i, at[i], orders=orders) for i in range(4)),
            *(lurker(1 + i, at[4 + i], orders=orders) for i in range(2)),
        ]

    hear(d, group_order((70.0, 50.0), [1, 2, 10, 11, 12, 13]), 100)
    run(d, snapshot(group(50.0, order(SCAN_MOVE, (70.0, 50.0))), loop=100))
    there = group(70.0)
    assert run(d, snapshot(there, loop=300)) == {}
    out = run(d, snapshot(there, loop=300 + ARRIVE))
    assert set(out) == {1, 2} and all(c.ability_id == MOVE_MOVE for c in out.values())
    spots = {tag: c.target_point for tag, c in out.items() if c.target_point is not None}
    front = 70.0  # the zerglings' front, along +x
    for tag in (1, 2):  # offset before the front, side by side
        assert spots[tag][0] == pytest.approx(front + DEPLOY.units[LURKER].offset)
    ys = sorted(spots[t][1] for t in (1, 2))
    assert ys[1] - ys[0] == pytest.approx(DEPLOY.units[LURKER].spacing)
    # lurker 2 stopped 2 short (zerglings in its way: scenario zerg_deploy): it walks once
    # more; lurker 1 got there and burrows
    short = (spots[2][0] - 2.0, spots[2][1])
    placed = [u for u in there if u.tag >= 10] + [lurker(1, spots[1]), lurker(2, short)]
    run(d, snapshot(placed, loop=400))
    out = run(d, snapshot(placed, loop=400 + ARRIVE))
    assert out == {1: Command(LURKER_BURROW), 2: Command.move_to(spots[2])}
    # short again: it burrows where it is (MAX_WALKS)
    run(d, snapshot(placed, loop=500))
    assert run(d, snapshot(placed, loop=500 + ARRIVE)) == {2: Command(LURKER_BURROW)}
    assert d.stats["placed"] == 3


def test_a_lurker_burrows_on_the_way_and_gets_your_attack_as_a_move() -> None:
    d = zerg_deployer()
    walking = [lurker(1, orders=(order(SCAN_MOVE, (80.0, 50.0)),))]
    assert run(d, snapshot(walking, [marine(900, (62.5, 50.0))], loop=100)) == {}  # beyond 10
    near = run(d, snapshot(walking, [marine(900, (60.5, 50.0))], loop=104))
    assert near == {1: Command(LURKER_BURROW)}
    # burrowed, your far A-move: up, then your order again as a move (no weapon up: the game
    # refuses an attack to it alone), still an attack (it burrows on the way)
    d = zerg_deployer()
    hear(d, observed(99, ATTACK_ATTACK, [1], (80.0, 50.0)), 100)
    assert run(d, snapshot([lurker(1, burrowed=True)], loop=100)) == {1: Command(LURKER_UP)}
    again = run(d, snapshot([lurker(1)], loop=130))
    assert again == {1: Command(MOVE_MOVE, target_point=(80.0, 50.0))}
    assert d.tracks[1].attack_move


def test_a_crawler_roots_on_creep_where_it_stops() -> None:
    d = zerg_deployer(ground())
    up = [crawler(1, (50.3, 49.6)), crawler(2, (60.0, 50.0), spore=True)]
    assert run(d, snapshot(up, loop=100)) == {}
    assert run(d, snapshot(up, loop=100 + SETTLE)) == {
        1: Command(ROOT_SPINE, target_point=(50.0, 50.0)),  # a 2 x 2: its center on a grid point
        2: Command(ROOT_SPORE, target_point=(60.0, 50.0)),
    }
    assert d.stats["deploys"] == 2
    # no grid read yet (the first step): where it stands, the game says if not
    fresh = zerg_deployer()
    assert fresh.creep_spot(up[0], fresh.kinds[SPINE_UP], (50.3, 49.6), snapshot(up)) == (
        50.3,
        49.6,
    )


def test_a_crawlers_lease_asks_for_a_structure() -> None:
    """The game calls crawlers structures, rooted or not: the lease manager refuses a lease on
    one unless the request says so (zerg_deploy's first run: 629 refusals, rule 0)."""
    from fakes import FakeSwitches

    from copilot.lease.manager import LeaseManager

    d = zerg_deployer(ground())
    up = [crawler(1)]
    d.find_triggers(snapshot(up, loop=100))
    s = snapshot(up, loop=100 + SETTLE)
    asks = d.find_triggers(s)
    assert [a.structure for a in asks] == [True]
    assert LeaseManager(CFG.lease).try_acquire(asks[0], s, FakeSwitches()).accepted
    lurkers = zerg_deployer()
    lurkers.find_triggers(snapshot([lurker(2)], loop=100))
    asks = lurkers.find_triggers(snapshot([lurker(2)], loop=100 + SETTLE))
    assert [a.structure for a in asks] == [False]


def test_crawlers_root_side_by_side_and_never_on_a_building() -> None:
    d = zerg_deployer(ground())
    tumor = unit(500, "CREEPTUMORBURROWED", (50.0, 50.0), is_structure=True, radius=0.5)
    up = [crawler(1, (50.2, 50.1)), crawler(2, (50.6, 49.8), spore=True), tumor]
    run(d, snapshot(up, loop=100))
    out = run(d, snapshot(up, loop=100 + SETTLE))
    assert {c.ability_id for c in out.values()} == {ROOT_SPINE, ROOT_SPORE}
    a, b = (c.target_point for c in out.values())
    assert a is not None and b is not None
    assert max(abs(a[0] - b[0]), abs(a[1] - b[1])) >= 2.0  # two 2 x 2 squares, apart
    for p in (a, b):  # not over the tumor's cell
        assert max(abs(p[0] - 50.0), abs(p[1] - 50.0)) >= 1.5
        assert distance(p, (50.4, 50.0)) <= DEPLOY.max_adjust + 1.0


def test_off_creep_a_crawler_stays_says_so_once_and_roots_when_creep_comes() -> None:
    d = zerg_deployer(ground((0, 0, 30, 30)))  # creep far away only
    up = [crawler(1, (50.0, 50.0))]
    run(d, snapshot(up, loop=100))
    assert run(d, snapshot(up, loop=100 + SETTLE)) == {}
    assert d.stats["no_creep"] == 1
    s = snapshot(up, loop=100 + SETTLE + 1)
    assert d.notice(s) == "no_creep" and d.notice(s) is None  # said once
    assert run(d, snapshot(up, loop=100 + SETTLE + 10)) == {}
    assert d.stats["no_creep"] == 1  # once a stop
    assert "1 stopped off creep" in d.report()["line"]
    d.ground = ground((53, 48, 56, 52))  # a tumor spread creep 4 away: it roots there
    out = run(d, snapshot(up, loop=100 + SETTLE + 20))
    assert out == {1: Command(ROOT_SPINE, target_point=(54.0, 50.0))}


def test_a_crawler_never_roots_on_the_way() -> None:
    d = zerg_deployer(ground())
    for ability in (MOVE_MOVE, ATTACK_ATTACK):
        walking = [crawler(1, orders=(order(ability, (70.0, 50.0)),))]
        for loop in (100, 100 + SETTLE * 2):
            assert run(d, snapshot(walking, [roach(53.0)], loop=loop)) == {}, ability


def test_your_far_order_uproots_crawlers_and_they_root_where_they_get_to() -> None:
    """Steven: "你 A 或移动它们时, 拔起、走过去, 到了在菌毯上扎下"."""
    d = zerg_deployer(ground())
    rooted = [crawler(1, rooted=True), crawler(2, (53.0, 50.0), rooted=True, spore=True)]
    hear(d, observed(99, MOVE_MOVE, [1, 2], (70.0, 50.0)), 100)
    assert run(d, snapshot(rooted, loop=100)) == {
        1: Command(UPROOT_SPINE),
        2: Command(UPROOT_SPORE),
    }
    up = [crawler(1), crawler(2, (53.0, 50.0), spore=True)]
    go = Command(MOVE_MOVE, target_point=(70.0, 50.0))
    assert run(d, snapshot(up, loop=160)) == {1: go, 2: go}
    there = [crawler(1, (70.0, 49.0)), crawler(2, (70.0, 51.0), spore=True)]
    assert run(d, snapshot(there, loop=400)) == {}
    assert run(d, snapshot(there, loop=400 + ARRIVE)) == {
        1: Command(ROOT_SPINE, target_point=(70.0, 49.0)),
        2: Command(ROOT_SPORE, target_point=(70.0, 51.0)),
    }


def test_the_liberator_is_yours_by_default() -> None:
    """Steven, 2026-12-14 ("拿掉解放者"; deviation 297): never deployed or lifted by the copilot."""
    assert not DEPLOY.units[LIB].auto and DEPLOY.units[TANK].auto and DEPLOY.units[MINE].auto
    d = deployer()
    assert LIB not in d.kinds and LIBAG not in d.deployed_types
    stopped = liberator(5, (50.0, 50.0))
    assert run(d, snapshot([stopped], loop=SETTLE + 10)) == {}
