"""Group orders: only an a-move on the ground keeps the help (Steven, 2026-11-22: "No, keep
helping"; 2026-12-17: "Right-click gives back", deviation 355).

A human command to >= lease.group_order_min_units units (default 3) is a group order. A group
a-move on the ground (lease.group_order_keeps, on a point) keeps the leases of the leased units
in it: no HUMAN_COOLDOWN, the lease re-sends its own command, and the restore at the end is the
a-move. Every other group order (a right-click, a move, an attack on a unit, stop, hold...) takes
the units back as an order to one unit does: HUMAN_OVERRIDE, no restore, HUMAN_COOLDOWN, and it
counts as his command. Fewer units: an instant take-back with the 3 s cooldown, as before.
"""

from __future__ import annotations

import fakes
import pytest
from fakes import (
    SMART,
    FakeSink,
    Game,
    config,
    echo_of,
    enemy,
    fight,
    observed,
    order,
    snapshot,
    unit,
)

from copilot.config import seconds_to_loops
from copilot.intent.detector import SIGNAL_A, IntentDetector
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    STOP_STOP,
    Command,
    IssuedCommand,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    TagState,
)
from copilot.micro.registry import BEHAVIOR_IDS
from copilot.snapshot import Point, UnitView
from copilot.telemetry.summary import RunStats, format_summary
from scenarios.banelings import DRILL_TASKS, drill_lines, drill_task

CFG = config()
HUMAN_COOLDOWN = seconds_to_loops(CFG.lease.human_cooldown_s)
MOVE = Command.move_to((40.0, 30.0))
GROUP_TARGET = (30.0, 30.0)
PATROL = 17  # PATROL_PATROL
BLINK = 3687  # EFFECT_BLINK_STALKER: an ability


def lease(tag: int, step: int = 5) -> Lease:
    """baneling_split's, its last command a move sent at `step`."""
    return fakes.lease(
        "baneling_split", tag, priority=90, max_loops=27, restore="prior", issued=MOVE, step=step
    )


def detector(
    group_min_units: int = 3, keeps: tuple[int, ...] | None = None
) -> tuple[IntentDetector, CommandLedger]:
    ledger = CommandLedger(FakeSink(), lambda tag: True, 8)
    ids = CFG.lease.group_order_keep_ids if keeps is None else keeps
    return IntentDetector(CFG.intent, ledger, group_min_units, ids), ledger


def lease_releases(game: Game) -> list[dict[str, object]]:
    return [e for e in game.telemetry.of("lease") if e["event"] == "release"]


def three() -> list[UnitView]:
    return [unit(1), unit(2), unit(3)]


# ---------------------------------------------------------------- detector


def test_group_amove_keeps_leased_units_and_ignores_the_rest() -> None:
    d, _ = detector()
    group = observed(150, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    result = d.detect(snapshot(three(), step=20, commands=[group]), {1: lease(1)})
    assert result.tags == set()  # nobody is taken back, the unleased ones are not noted either
    assert result.group_kept == {1: group} and result.group_taken == {}
    assert result.human_commands == [group]


@pytest.mark.parametrize(
    ("ability", "point", "target"),
    [
        (SMART, GROUP_TARGET, None),  # a right-click on the ground (Steven's void rays)
        (SMART, None, 900),  # a right-click on a unit
        (MOVE_MOVE, GROUP_TARGET, None),
        (ATTACK_ATTACK, None, 900),  # an attack on a unit he picked
        (STOP_STOP, None, None),
        (HOLDPOSITION_HOLD, None, None),
        (PATROL, GROUP_TARGET, None),
        (BLINK, GROUP_TARGET, None),  # an ability
    ],
)
def test_any_other_group_order_takes_back_like_an_order_to_one_unit(
    ability: int, point: tuple[float, float] | None, target: int | None
) -> None:
    """Deviation 355 (Steven, 2026-12-17, "Right-click gives back"): every unit of it is his,
    signal A; the leased one is reported as taken back by a group order."""
    d, _ = detector()
    group = observed(150, ability, [1, 2, 3], point, target)
    result = d.detect(snapshot(three(), step=20, commands=[group]), {1: lease(1)})
    assert result.tags == {1, 2, 3} and result.sources == dict.fromkeys((1, 2, 3), SIGNAL_A)
    assert result.group_kept == {} and result.group_taken == {1: group}
    kind = "unit" if target is not None else "point" if point is not None else "none"
    assert result.details == {1: f"group of 3: ability {ability} on {kind}"}


def test_an_empty_keeps_list_takes_every_group_order_back() -> None:
    d, _ = detector(keeps=())
    group = observed(150, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    result = d.detect(snapshot(three(), step=20, commands=[group]), {1: lease(1)})
    assert result.tags == {1, 2, 3} and result.group_kept == {}


def test_orders_to_fewer_units_take_back() -> None:
    d, _ = detector()
    pair = observed(150, SMART, [1, 2], GROUP_TARGET)
    result = d.detect(snapshot([unit(1), unit(2)], step=20, commands=[pair]), {1: lease(1)})
    assert result.tags == {1, 2} and result.sources[1] == SIGNAL_A
    assert result.group_kept == {} and result.group_taken == {} and result.details == {}


def test_threshold_zero_turns_group_orders_off() -> None:
    d, _ = detector(group_min_units=0)
    group = observed(150, ATTACK_ATTACK, [1, 2, 3, 4], GROUP_TARGET)
    result = d.detect(snapshot([unit(t) for t in (1, 2, 3, 4)], commands=[group]), {1: lease(1)})
    assert result.tags == {1, 2, 3, 4} and result.group_kept == {} and result.group_taken == {}


def test_dead_units_in_the_command_do_not_make_it_a_group() -> None:
    """G1 drill rerun (runs/drill-banelings-20261122-124823, loop 534): two of three selected
    marines had just died, the command still carried their tags. One living unit: take back."""
    d, _ = detector()
    click = observed(532, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    gone = snapshot([unit(1)], step=20, commands=[click], dead=[2, 3])
    result = d.detect(gone, {1: lease(1)})
    assert result.tags == {1} and result.group_kept == {} and result.group_taken == {}
    assert not d.is_group(click, gone)
    alive = snapshot(three(), step=20, commands=[click])
    assert d.is_group(click, alive)
    half = snapshot([unit(1), unit(2)], step=20, commands=[click], dead=[3])
    assert d.detect(half, {1: lease(1)}).tags == {1, 2}  # two living units: still a take-back


def test_an_order_that_takes_back_in_the_same_step_wins() -> None:
    d, _ = detector()
    amove = observed(150, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    single = observed(151, ATTACK_ATTACK, [1], (9.0, 9.0))
    result = d.detect(snapshot(three(), step=20, commands=[amove, single]), {1: lease(1)})
    assert result.tags == {1} and result.group_kept == {} and result.group_taken == {}
    click = observed(151, SMART, [1, 2, 3], GROUP_TARGET)  # a group right-click: his too
    result = d.detect(snapshot(three(), step=20, commands=[amove, click]), {1: lease(1)})
    assert result.tags == {1, 2, 3} and result.group_kept == {} and result.group_taken == {1: click}


def test_latest_group_amove_is_kept() -> None:
    d, _ = detector()
    first = observed(150, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    second = observed(152, ATTACK_ATTACK, [1, 2, 3], (60.0, 60.0))
    snap = snapshot(three(), step=20, commands=[second, first])
    assert d.detect(snap, {1: lease(1)}).group_kept == {1: second}


def test_signal_b_ignores_a_unit_following_the_group_amove() -> None:
    d, _ = detector()
    shoot = Command(ATTACK_ATTACK, target_tag=900)  # air_focus's, on an anti-air unit
    marine = unit(1, orders=[order(ATTACK_ATTACK, (60.0, 60.0))])  # the group a-move
    there = [enemy(900, (53.0, 50.0), "MARINE")]
    following = fakes.lease("air_focus", 1, priority=44, max_loops=179, issued=shoot, step=5)
    following.group_order_step = 6  # the group order came after the bot's last command
    assert d.detect(snapshot([marine], there, step=20), {1: following}).tags == set()
    following.last_issued = IssuedCommand(1, shoot, 104, 7)  # the bot re-asserted at step 7
    assert d.detect(snapshot([marine], there, step=20), {1: following}).tags == {1}  # B is back


def test_superseded_group_amove_is_deliberate_and_a_take_back_is_not() -> None:
    d, ledger = detector()
    ledger.issue(1, MOVE, 101, 10)
    ledger.issue(4, MOVE, 101, 10)
    group = observed(100, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    single = observed(100, SMART, [4], GROUP_TARGET)
    snap = snapshot(
        [unit(t) for t in (1, 2, 3, 4)],
        loop=103,
        commands=[group, single, echo_of(1, MOVE, 101), echo_of(4, MOVE, 101)],
    )
    result = d.detect(snap, {1: lease(1), 4: lease(4)})
    assert sorted(result.superseded) == [(1, 100, 101, True), (4, 100, 101, False)]


# ---------------------------------------------------------------- manager


def test_keep_through_group_order_replaces_prior_without_cooldown() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    m = LeaseManager(CFG.lease, step_loops=2, on_event=lambda k, **f: events.append((k, f)))
    snap = snapshot(
        [unit(1, orders=[order(ATTACK_ATTACK, (70.0, 70.0))]), *[unit(t) for t in range(2, 11)]]
    )
    m.try_acquire(LeaseRequest(1, "baneling_split", 90, 27, "prior"), snap, _On())
    group = observed(150, ATTACK_ATTACK, [1, 2, 3], GROUP_TARGET)
    after = snapshot(three(), loop=152, step=21)
    assert m.keep_through_group_order(1, group, after)
    kept = m.leases[1]
    assert (kept.prior.ability_id, kept.prior.target_point) == (ATTACK_ATTACK, GROUP_TARGET)
    assert kept.group_order_step == 21 and kept.following_group_order() is True
    assert m.state(1, 153) is TagState.LEASED
    assert m.last_human_loop == {}  # no rule-4 quiet time either
    assert events[-1][0] == "group_order_kept" and events[-1][1]["units"] == 3
    assert not m.keep_through_group_order(99, group, snapshot([unit(1)]))


def test_a_group_take_back_ends_the_lease_with_the_cooldown_and_says_so() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    m = LeaseManager(CFG.lease, step_loops=2, on_event=lambda k, **f: events.append((k, f)))
    snap = snapshot([unit(t) for t in range(1, 11)])
    m.try_acquire(LeaseRequest(1, "air_focus", 44, 179, "prior"), snap, _On())
    click = observed(150, SMART, [1, 2, 3], GROUP_TARGET)
    after = snapshot(three(), loop=152, step=21)
    ended = m.human_override([1, 2, 3], after, dict.fromkeys((1, 2, 3), "A"), {}, {1: click})
    assert [e.lease.tag for e in ended] == [1] and ended[0].restore is None
    assert m.state(1, 152 + HUMAN_COOLDOWN - 1) is TagState.HUMAN_COOLDOWN
    assert m.last_human_loop == dict.fromkeys((1, 2, 3), 152)  # his command, rule 4
    kinds = [k for k, _ in events]
    assert kinds[-2:] == ["lease", "group_order_taken"]
    taken = events[-1][1]
    assert (taken["tag"], taken["behavior"], taken["ability"]) == (1, "air_focus", SMART)
    assert (taken["target"], taken["units"]) == ("point", 3)


class _On:
    master = True

    def enabled(self, behavior_id: str) -> bool:
        return True


# ---------------------------------------------------------------- the whole pipeline


def test_group_amove_keeps_helping_and_restores_the_amove() -> None:
    """Re-asserted exactly once: in the group order's own step, then the lease is no longer
    "following": with `<=` it re-asserted again on the next step (an identical command
    burnysc2 drops, so never echoed; Protoss session, 2026-11-23). The summary counts group
    orders apart from take-backs."""
    held = Lease(1, "baneling_split", 90, 100, 27, OrderSnapshot(None), "prior")
    held.group_order_step = 10
    assert held.following_group_order()  # nothing sent since
    held.last_issued = IssuedCommand(1, Command(MOVE_MOVE, (1.0, 1.0)), 100, 9)
    assert held.following_group_order()  # sent before the group order
    held.last_issued = IssuedCommand(1, Command(MOVE_MOVE, (1.0, 1.0)), 102, 10)
    assert not held.following_group_order()  # re-asserted in the group order's step
    game = fight()
    game.tick()
    leased = set(game.copilot.manager.leases)
    assert len(leased) == 4
    game.move_enemy(900, (52.6, 50.0))
    game.human_command(ATTACK_ATTACK, range(1, 8), GROUP_TARGET)  # box-select 7, A, ground
    _, sent = game.tick()
    assert set(game.copilot.manager.leases) == leased  # all leases survive
    assert {tag for tag, cmd in sent if cmd.ability_id == MOVE_MOVE} >= leased  # re-asserted
    assert len(game.telemetry.of("group_order_reassert")) == len(leased)
    assert [e for e in lease_releases(game) if e["reason"] == "human_override"] == []
    assert all(game.copilot.manager.state(t, game.loop) is TagState.LEASED for t in leased)
    assert game.telemetry.of("human_command")[-1]["keeps"] is True
    game.move_enemy(900, (52.3, 50.0))
    game.tick()  # the next step: no second re-assert
    reasserts = [e["tag"] for e in game.telemetry.of("group_order_reassert")]
    assert sorted(reasserts) == sorted(leased)
    # The banelings are gone: each lease ends and puts its unit on the human's a-move.
    game.enemies.clear()
    _, sent = game.tick()
    restores = dict(sent)
    assert set(restores) == leased
    assert all(
        cmd == Command(ATTACK_ATTACK, target_point=GROUP_TARGET) for cmd in restores.values()
    )
    assert {e["reason"] for e in lease_releases(game)} == {"done"}
    summary = game.copilot.summary()
    assert summary["group_orders_kept"] == 4
    assert summary["group_order_reasserts"] == 4
    assert summary["group_order_takebacks"] == 0
    assert summary["superseded_human_commands"] == 0
    assert summary["behaviors"]["baneling_split"]["human_override_rate"] == 0.0
    text = format_summary(summary)
    assert "group orders that kept a lease: 4" in text and text.isascii()
    assert "took a lease back" not in text


@pytest.mark.parametrize(
    ("ability", "point", "target"),
    [
        (SMART, GROUP_TARGET, None),  # right-click on the ground
        (MOVE_MOVE, GROUP_TARGET, None),
        (ATTACK_ATTACK, None, 900),  # A on the baneling: he picked the target
        (STOP_STOP, None, None),
    ],
)
def test_a_group_order_takes_back_at_once_with_the_cooldown(
    ability: int, point: Point | None, target: int | None
) -> None:
    """Deviation 355: as an order to one unit. Nothing is re-sent, nothing restored, each unit
    is in HUMAN_COOLDOWN, and the summary says so (take-backs, signal A, by group order)."""
    game = fight()
    game.tick()
    leased = set(game.copilot.manager.leases)
    assert len(leased) == 4
    game.move_enemy(900, (52.6, 50.0))
    game.human_command(ability, range(1, 8), point, target)
    override_loop = game.loop
    _, sent = game.tick()
    assert leased.isdisjoint(game.copilot.manager.leases)
    assert leased.isdisjoint(tag for tag, _ in sent)  # no re-assert, no restore
    for tag in leased:
        state = game.copilot.manager.state(tag, override_loop + HUMAN_COOLDOWN - 1)
        assert state is TagState.HUMAN_COOLDOWN
    overrides = [e for e in lease_releases(game) if e["reason"] == "human_override"]
    assert {e["tag"] for e in overrides} == leased
    assert all(e["signal"] == SIGNAL_A and e["restore"] is None for e in overrides)
    kind = "unit" if target is not None else "point" if point is not None else "none"
    assert {e["signal_detail"] for e in overrides} == {f"group of 7: ability {ability} on {kind}"}
    assert game.telemetry.of("group_order_kept") == []
    assert game.telemetry.of("group_order_reassert") == []
    assert {e["tag"] for e in game.telemetry.of("group_order_taken")} == leased
    command = game.telemetry.of("human_command")[-1]
    assert command["group"] is True and command["keeps"] is False
    # every unit in it is his: rule 4 holds off the ones that were not leased too
    manager = game.copilot.manager
    assert all(manager.last_human_loop[t] == override_loop for t in range(1, 8))
    game.move_enemy(900, (52.3, 50.0))
    for _ in range(4):  # the baneling still comes: none of them is taken again meanwhile
        _, sent = game.tick()
        assert leased.isdisjoint(manager.leases) and leased.isdisjoint(t for t, _ in sent)
    summary = game.copilot.summary()
    assert summary["group_order_takebacks"] == 4
    assert summary["group_orders_kept"] == 0
    assert summary["behaviors"]["baneling_split"]["releases"]["human_override"] == 4
    text = format_summary(summary)
    assert "group orders that took a lease back: 4" in text and text.isascii()


def test_group_amove_does_not_hold_off_new_leases() -> None:
    """Unleased units in a group a-move get no rule-4 quiet time: the bot keeps helping."""
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.5)) for i in range(1, 6)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.human_command(ATTACK_ATTACK, range(1, 6), (80.0, 50.0))  # A-move all five
    _, sent = game.tick()
    assert sent and game.copilot.manager.leases  # leased in the very step of the group order
    tag = next(iter(game.copilot.manager.leases))
    assert game.copilot.manager.leases[tag].prior.ability_id == ATTACK_ATTACK  # restores it


def test_two_unit_order_still_takes_back_with_the_cooldown() -> None:
    game = fight()
    game.tick()
    a, b = sorted(game.copilot.manager.leases)[:2]
    game.human_command(SMART, [a, b], GROUP_TARGET)
    override_loop = game.loop
    _, sent = game.tick()
    assert not ({a, b} & {tag for tag, _ in sent})
    assert {a, b}.isdisjoint(game.copilot.manager.leases)
    reasons = {e["tag"]: e["reason"] for e in lease_releases(game)}
    assert reasons[a] == reasons[b] == "human_override"
    assert game.telemetry.of("group_order_taken") == []  # an order to two: not a group
    for tag in (a, b):
        assert (
            game.copilot.manager.state(tag, override_loop + HUMAN_COOLDOWN - 1)
            is TagState.HUMAN_COOLDOWN
        )


# ---------------------------------------------------------------- Steven's void rays, 13:05


def voidray(tag: int, pos: Point) -> UnitView:
    """weapon_ranges' range (6), no weapon in the data (as the game gives a void ray)."""
    amove = (order(ATTACK_ATTACK, (80.0, 50.0)),)
    return unit(
        tag, "VOIDRAY", pos=pos, is_flying=True, weapon_cooldown=-1.0, radius=1.0,
        health_max=150.0, orders=amove,
    )  # fmt: skip


def anti_air(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MARINE", pos=pos, ground_range=5.0, air_range=5.0, health_max=45.0)


def air_game() -> Game:
    """Four void rays on an a-move, marines in their range; air_focus the only behavior on."""
    behaviors = {b: {"enabled": b == "air_focus"} for b in BEHAVIOR_IDS}
    game = Game(config({"game": {"race": "protoss"}, "behaviors": behaviors}), micro_only=True)
    game.add(*[voidray(t, (50.0, 48.0 + t)) for t in (1, 2, 3, 4)])
    game.add_enemy(*[anti_air(t, (55.0, 49.0 + t - 900)) for t in (900, 901, 902)])
    return game


def test_repeated_group_right_clicks_take_the_void_rays_and_none_is_taken_again() -> None:
    """runs/20261217-083840, 13:05-13:16: Steven right-clicked his 13 void rays about 26 times;
    air_focus kept its leases (group_order_kept) and re-sent its attack each time until its
    8 s ran out ("有时候怎么硬拉我的兵都拉不动"). Now the first right-click takes them all back,
    nothing is sent to them while he keeps clicking, through the cooldown and after it (his
    last order was no a-move); his next group a-move gets the help again."""
    game = air_game()
    game.tick()
    manager = game.copilot.manager
    rays = {1, 2, 3, 4}
    assert {t for t, lease in manager.leases.items() if lease.behavior == "air_focus"} == rays
    first = game.loop
    for click in range(40):  # a right-click every other step, for 3.6 s
        if click % 2 == 0:
            game.human_command(SMART, sorted(rays), (30.0, 50.0))
        _, sent = game.tick()
        assert rays.isdisjoint(manager.leases), click
        assert rays.isdisjoint(t for t, _ in sent), click
        if click == 0:
            assert all(manager.state(t, game.loop) is TagState.HUMAN_COOLDOWN for t in rays)
    assert game.loop - first > HUMAN_COOLDOWN  # past the cooldown: still his
    for _ in range(int(HUMAN_COOLDOWN / game.step_loops) + 2):
        _, sent = game.tick()
        assert rays.isdisjoint(manager.leases) and rays.isdisjoint(t for t, _ in sent)
    stats = game.copilot.stats
    assert stats.releases["air_focus"]["human_override"] == 4
    assert stats.group_order_takebacks == 4  # the first right-click; the rest found no lease
    assert stats.group_orders_kept == 0 and stats.group_order_reasserts == 0
    assert stats.acquires["air_focus"] == 4  # never leased again
    # His group a-move: air_focus helps again, and a second a-move keeps it
    game.human_command(ATTACK_ATTACK, sorted(rays), (80.0, 50.0))
    _, sent = game.tick()
    assert {t for t, lease in manager.leases.items() if lease.behavior == "air_focus"} == rays
    assert {t for t, c in sent if c.ability_id == ATTACK_ATTACK and c.target_tag} == rays
    game.human_command(ATTACK_ATTACK, sorted(rays), (85.0, 50.0))
    _, sent = game.tick()
    assert rays <= set(manager.leases)
    assert stats.group_orders_kept == 4 and stats.group_order_reasserts == 4
    assert stats.releases["air_focus"]["human_override"] == 4  # no new take-back


def test_run_stats_split_superseded() -> None:
    stats = RunStats()
    stats.emit("superseded_human_command", deliberate=True)
    stats.emit("superseded_human_command", deliberate=False)
    stats.emit("superseded_human_command", deliberate=True)
    summary = stats.summary()
    assert summary["superseded_human_commands"] == 1
    assert summary["superseded_group_orders"] == 2


# ---------------------------------------------------------------- drill text


def test_drill_waves_go_watch_single_group() -> None:
    assert [drill_task(i) for i in range(8)] == [
        "watch",
        "watch",
        "single",
        "single",
        "group",
        "group",
        "watch",
        "watch",
    ]
    for i in range(6):
        for phase in ("settle", "fight", "cleanup"):
            lines = drill_lines(phase, i, 6)
            assert lines[0] == f"DRILL wave {i + 1}/6"
            assert all(line.isascii() for line in lines)
    assert "ONE" in " ".join(drill_lines("fight", 2, 6))
    group = " ".join(drill_lines("fight", 4, 6))
    assert "ALL" in group and "A-move" in group and "right-click" in group  # 355
    assert set(DRILL_TASKS) == {"watch", "single", "group"}


# ---------------------------------------------------------------- scenario air_focus's group kind


def test_scenario_air_focus_plays_the_group_kind_and_names_a_failed_check() -> None:
    """The in-game check of deviation 355: void rays a-moved twice (kept), then right-clicked
    away (taken back). A failed check is named in the verdict."""
    from scenarios.air_focus import FocusTrial, spec
    from scenarios.trials import TrialRig

    assert spec(CFG).plan == [
        (True, "carriers"),
        (False, "carriers"),
        (True, "mixed"),
        (True, "group"),
        (True, "topup"),  # deviation 362
    ]
    played = spec(CFG, matchup="group")
    assert played.plan == [(True, "group")]
    rig = TrialRig(played)
    checks = {"released_at_once": True, "not_leased_again": False}
    rig.trials = [FocusTrial(index=0, on=True, kind="group", measures={"clicks": 3.0})]
    rig.trials[0].checks = checks
    assert played.verdict(rig) == ["trial 1 (group on) ['not_leased_again']"]
    checks["not_leased_again"] = True
    rig.trials[0].ok = True
    assert played.verdict(rig) == []
    assert played.report(rig)["trials"]["group checks"] == checks
