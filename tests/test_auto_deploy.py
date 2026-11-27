"""auto_deploy (copilot/micro/behaviors/auto_deploy.py, deviation 183): units of its table deploy
when they stop, undeploy for your far order and carry it out, deploy on the way as enemies come,
and deploy again where they get to, each kind at its place. No SC2: snapshots by hand, the
pipeline through tests/fakes.Game."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, config, marine, observed, order, snapshot, unit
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
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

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
    values: dict[str, Any] = {"radius": 0.5, "health_max": 90.0, "is_burrowed": burrowed, **kw}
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
    assert run(d2, snapshot(mobile, loop=160)) == {1: command, 2: command}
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
    assert set(run(d, snapshot(still_going, loop=300 + SETTLE))) == {1, 2, 3, 4}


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
