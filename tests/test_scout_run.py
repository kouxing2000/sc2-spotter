"""scout_run: one key sends the units selected to scout (Steven, 2026-12-06/07: "设置某一个键，
就能让这个兵去探路"; "F9 is okay, make the key configurable, and cancel is just give it a new
command?"; after the route: "make this configurable in option page", home by default).
"""  # noqa: RUF002 (his words, full-width)

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, Sight, cc, config, marine, scv, snapshot, unit
from pydantic import ValidationError

from copilot.config import HotkeysConfig, ScoutRunConfig
from copilot.control.chat import SCOUT, ControlAction, parse_chat
from copilot.control.hotkeys import HotkeyListener
from copilot.lease.manager import LeaseManager
from copilot.lease.models import MOVE_MOVE, Command, LeaseRequest, TagState
from copilot.micro.behaviors.scout_run import (
    GATHER,
    Leg,
    ScoutRun,
    ground_point,
    main_tour,
    natural_of,
    next_bases,
    split_legs,
    walk_order,
)
from copilot.snapshot import BaseInfo, Point, Snapshot, UnitView, distance

OURS, THEIRS = (20.0, 20.0), (100.0, 100.0)
OTHER_START = (100.0, 20.0)  # a third start: where they are is not known
OUR_NATURAL, THEIR_NATURAL = (30.0, 22.0), (90.0, 98.0)
BASES = ((95.0, 60.0), (60.0, 90.0))  # nearer their main than ours: their likely next bases
EXPANSIONS = (OURS, OUR_NATURAL, THEIRS, THEIR_NATURAL, *BASES)
OUR_FIELDS = {500: (20.0, 27.0), 501: (22.0, 27.0)}
THEIR_FIELDS = {600: (100.0, 107.0), 601: (102.0, 107.0)}
RAMP = (26.0, 26.0)
SCV_SPEED = 3.94


def game(
    *units: UnitView, starts: tuple[Point, ...] = (THEIRS,), language: str = "zh", **scout: Any
) -> Game:
    """Our command center at OURS with its minerals, the map's bases and their start(s)."""
    changes: dict[str, Any] = {"game": {"language": language}}
    if scout:
        changes["behaviors"] = {"scout_run": scout}
    g = Game(config(changes))
    g.add(cc(100, OURS), *units)
    g.mineral_fields = {**OUR_FIELDS, **THEIR_FIELDS}
    g.extra = {
        "expansions": EXPANSIONS,
        "enemy_starts": starts,
        "base": BaseInfo(OURS, RAMP, (21.0, 27.0)),
    }
    return g


def worker(tag: int = 1, pos: Point = (24.0, 24.0), **kw: Any) -> UnitView:
    return scv(tag, pos, speed=SCV_SPEED, health_max=45.0, **kw)


def scout_of(g: Game) -> ScoutRun:
    behavior = g.copilot.behaviors["scout_run"]
    assert isinstance(behavior, ScoutRun)
    return behavior


def press(g: Game, *tags: int) -> tuple[Snapshot, list[tuple[int, Command]]]:
    """The units selected, the scout key pressed (HotkeyListener's action), one step."""
    g.selected = set(tags)
    g.hotkeys = ["scout"]
    return g.tick()


def move(g: Game, tag: int, pos: Point, **changes: Any) -> None:
    g.own[tag] = replace(g.own[tag], position=pos, **changes)


def said(g: Game) -> list[str]:
    return [text for text, _ in g.speaker.lines]


def keys(run_legs: list[Leg]) -> list[str]:
    return [leg.key for leg in run_legs]


def walk(g: Game, tag: int = 1, steps: int = 30) -> None:
    """The scout walks its route: each step it stands on its target (units do not move in the
    fake game by themselves)."""
    s = scout_of(g)
    for _ in range(steps):
        run = s.runs.get(tag)
        if run is None or run.phase != "route":
            return
        target = run.target()
        if target is not None:
            move(g, tag, target)
        g.tick()


def later(g: Game, seconds: float) -> None:
    """Steps for this long (a jump of the loop would echo our last command too late for the
    ledger to know it: his take-back)."""
    for _ in range(round(seconds * 22.4 / g.step_loops)):
        g.tick()


# ---------------------------------------------------------------- the route


def test_the_route_pieces_from_the_map() -> None:
    """Their natural is the base nearest their main; round their main its mineral line first,
    then three points out (behind it, away from the minerals: their tech); their next bases
    are nearer their main than ours, nearest first."""
    starts = [OURS, THEIRS]
    assert natural_of(THEIRS, EXPANSIONS, starts) == THEIR_NATURAL
    assert natural_of(OURS, EXPANSIONS, starts) == OUR_NATURAL
    tour = main_tour(THEIRS, THEIR_FIELDS.values(), 9.0)
    assert len(tour) == 4 and distance(tour[0], THEIRS) == pytest.approx(4.5)
    assert tour[0][1] > THEIRS[1]  # toward the fields
    assert all(distance(p, THEIRS) == pytest.approx(9.0) for p in tour[1:])
    assert tour[2][1] < THEIRS[1] - 8  # behind: away from the minerals
    assert len(main_tour(THEIRS, [], 9.0)) == 3  # no minerals known: no mineral line
    assert next_bases(THEIRS, THEIR_NATURAL, OURS, EXPANSIONS, starts, 2) == list(BASES)
    assert next_bases(THEIRS, THEIR_NATURAL, OURS, EXPANSIONS, starts, 1) == [BASES[0]]
    assert walk_order([(0.0, 10.0), (0.0, 1.0), (0.0, 5.0)], (0.0, 0.0)) == [
        (0.0, 1.0),
        (0.0, 5.0),
        (0.0, 10.0),
    ]


def test_a_ground_point_is_a_pathable_one_near() -> None:
    class Wall:
        def is_pathable(self, p: Point) -> bool:
            return p[0] < 50

    assert ground_point((40.0, 10.0), Wall()) == (40.0, 10.0)
    assert ground_point((51.0, 10.0), Wall()) == (49.0, 10.0)
    assert ground_point((60.0, 10.0), Wall()) is None  # more than 4 cells off: left out


def test_the_key_sends_the_worker_selected_on_the_route() -> None:
    g = game(worker())
    _, sent = press(g, 1)
    s = scout_of(g)
    run = s.runs[1]
    assert keys(run.legs) == ["natural", "main", "base@95,60", "base@60,90"]
    assert sent == [(1, Command.move_to(THEIR_NATURAL))]  # move only, never an attack
    assert g.copilot.manager.leases[1].behavior == "scout_run"
    assert "去探路：一个工程车" in said(g)
    walk(g)
    legs = [e["key"] for e in s.events if e["event"] == "leg"]
    assert legs == ["natural", "main", "base@95,60", "base@60,90"]
    moves = [c for t, c in g.sink.sent if t == 1]
    assert all(c.ability_id == MOVE_MOVE for c in moves[:-1])  # then the gather home
    assert moves[-1] == Command(GATHER["SCV"], target_tag=500)  # our nearest minerals


def test_an_unknown_start_checks_the_possible_starts_nearest_first() -> None:
    g = game(worker(), starts=(THEIRS, OTHER_START))
    press(g, 1)
    s = scout_of(g)
    assert s.main is None
    assert keys(s.runs[1].legs) == ["start@100,20", "start@100,100"]  # the nearer first
    move(g, 1, (97.0, 20.0))
    g.extra["sight"] = Sight(OTHER_START)  # seen: no town hall there
    g.tick()
    assert s.main == THEIRS
    assert keys(s.runs[1].legs) == ["natural", "main", "base@95,60", "base@60,90"]
    # a town hall seen at a start: their main
    h = game(worker(), starts=(THEIRS, OTHER_START))
    h.extra["enemy_halls"] = (OTHER_START,)
    press(h, 1)
    assert scout_of(h).main == OTHER_START and keys(scout_of(h).runs[1].legs)[0] == "natural"


def test_several_units_split_the_route() -> None:
    legs = [
        Leg(k, [p])
        for k, p in zip(
            "abcde", [(10.0, 0.0), (20.0, 0.0), (30.0, 0.0), (90.0, 0.0), (99.0, 0.0)], strict=True
        )
    ]
    parts = split_legs(legs, [(1, (95.0, 0.0)), (2, (5.0, 0.0))])
    assert keys(parts[2]) == ["a", "b", "c"] and keys(parts[1]) == ["d", "e"]  # nearest
    more = split_legs(legs[:2], [(1, (0.0, 0.0)), (2, (50.0, 0.0)), (3, (60.0, 0.0))])
    assert keys(more[1]) == ["a"] and keys(more[2]) == ["b"]
    assert keys(more[3]) == ["b", "a"]  # more scouts than legs: the route from its far end
    assert keys(split_legs(legs, [(7, (0.0, 0.0))])[7]) == list("abcde")
    # in the game: the two fastest of a selection of three (max_units 2), said by kind
    g = game(worker(1), worker(2, (24.0, 26.0)), marine(3, (25.0, 25.0)), max_units=2)
    press(g, 1, 2, 3)
    s = scout_of(g)
    assert set(s.runs) == {1, 2}
    assert sorted(keys(s.runs[1].legs) + keys(s.runs[2].legs)) == sorted(
        ["natural", "main", "base@95,60", "base@60,90"]
    )
    assert "去探路：两个工程车" in said(g)


def test_a_way_round_is_not_stuck_but_standing_still_is() -> None:
    """The way to their natural can first lead away from it (out of our main by the ramp: the
    scenario's SCV gave their natural up that way). Only standing still for stuck_s gives a
    target up."""
    g = game(worker(), stuck_s=2.0)
    press(g, 1)
    s = scout_of(g)
    x, y = 24.0, 24.0
    for _ in range(round(4.0 * 22.4 / g.step_loops)):  # 4 s walking away from their natural
        x, y = x - 0.5, y - 0.5
        move(g, 1, (x, y))
        g.tick()
    assert keys(s.runs[1].legs)[0] == "natural" and s.counts["stuck"] == 0
    later(g, 2.5)  # then it stands: as near as it gets
    assert keys(s.runs[1].legs)[0] == "main" and s.counts["stuck"] == 1
    assert {"event": "leg", "key": "natural", "tag": 1, "seen": False} in s.events


def test_never_a_building_and_nothing_selected() -> None:
    g = game(worker())
    press(g, 100)  # the command center
    press(g)
    assert not scout_of(g).runs
    assert said(g).count("先选中要去探路的单位") == 2


# ---------------------------------------------------------------- safety


def test_shot_it_runs_straight_away_then_on_without_the_targets_near_the_shooter() -> None:
    g = game(worker(), flee_s=1.5)
    press(g, 1)
    move(g, 1, (86.0, 90.0))
    g.tick()  # watched once
    shooter = (90.0, 96.0)
    g.add_enemy(marine(900, shooter))
    move(g, 1, (86.0, 90.0), health_percentage=0.8)  # hit, not hurt
    _, sent = g.tick()
    s = scout_of(g)
    run = s.runs[1]
    assert run.flee_to is not None and sent == [(1, Command.move_to(run.flee_to))]
    assert distance(run.flee_to, shooter) > distance((86.0, 90.0), shooter) + 5
    assert "natural" not in keys(run.legs)
    assert all(distance(p, shooter) > 10 for leg in run.legs for p in leg.points)
    later(g, 2.0)
    assert g.sink.to(1)[-1] == Command.move_to(run.legs[0].points[0])  # on to the next one
    assert s.counts["shot"] == 1 and s.runs[1].phase == "route"


def test_hurt_it_goes_home_whatever_after_says() -> None:
    g = game(worker(), after="loop")
    press(g, 1)
    g.tick()
    move(g, 1, (60.0, 60.0), health_percentage=0.4)
    _, sent = g.tick()
    assert sent == [(1, Command(GATHER["SCV"], target_tag=500))]
    assert "探路的工程车受伤了，回家" in said(g)
    g.tick()  # its gather went: the run ends
    g.tick()  # and the lease (keep: it gathers)
    s = scout_of(g)
    assert not s.runs and s.counts["hurt"] == 1 and s.counts["home"] == 1
    assert 1 not in g.copilot.manager.leases


# ---------------------------------------------------------------- after the route


def test_after_home_a_unit_that_is_no_worker_goes_to_our_army_or_ramp() -> None:
    g = game(marine(3, (24.0, 24.0)), bases=0)
    press(g, 3)
    walk(g, 3)
    s = scout_of(g)
    assert s.runs[3].phase == "home" and s.runs[3].spot == RAMP  # no other army: our ramp
    assert g.sink.to(3)[-1] == Command.move_to(RAMP)
    move(g, 3, (28.0, 28.0))
    g.tick()
    assert not s.runs and s.report()["home"] == 1
    army = game(marine(3, (24.0, 24.0)), marine(4, (40.0, 30.0)), bases=0)
    press(army, 3)
    walk(army, 3)
    assert scout_of(army).runs[3].spot == (40.0, 30.0)


def test_after_watch_it_stands_outside_their_natural_and_says_their_army_moving_out() -> None:
    g = game(worker(), after="watch", bases=0)
    press(g, 1)
    walk(g)
    s = scout_of(g)
    run = s.runs[1]
    assert run.phase == "watch" and run.spot is not None
    assert distance(run.spot, THEIR_NATURAL) == pytest.approx(12.0, abs=0.5)
    assert distance(run.spot, OURS) < distance(THEIR_NATURAL, OURS)  # toward us
    assert g.sink.to(1)[-1] == Command.move_to(run.spot)
    move(g, 1, run.spot)
    _, sent = g.tick()
    assert sent == []  # there: it stands
    g.add_enemy(marine(901, (run.spot[0] + 5, run.spot[1] + 5)), marine(902, THEIR_NATURAL))
    g.tick()
    later(g, 1.5)
    g.tick()
    assert "对面出兵了：一个陆战队" in said(g)  # the one in sight, once
    assert not any("兵力" in line for line in said(g))  # said as coming out, not as seen
    later(g, 5.0)
    g.tick()
    assert sum("对面出兵了" in line for line in said(g)) == 1
    # shot while watching: home
    move(g, 1, run.spot, health_percentage=0.9)
    _, sent = g.tick()
    assert s.runs[1].phase == "home" and sent == [(1, Command(GATHER["SCV"], target_tag=500))]


def test_after_loop_it_goes_round_again_without_where_it_was_shot() -> None:
    g = game(worker(), after="loop", bases=0)
    press(g, 1)
    walk(g, steps=8)
    s = scout_of(g)
    run = s.runs[1]
    assert run.phase == "route" and run.lap >= 1 and run.route_done
    assert set(keys(run.legs)) <= {"natural", "main"}
    assert s.report()["after"] == "loop"


# ---------------------------------------------------------------- taking it back


def test_any_command_of_his_takes_it_back() -> None:
    g = game(worker())
    press(g, 1)
    g.tick()
    g.human_command(MOVE_MOVE, [1], (30.0, 30.0))
    g.tick()
    s = scout_of(g)
    assert not s.runs and s.counts["taken_back"] == 1
    assert 1 not in g.copilot.manager.leases
    before = len(g.sink.to(1))
    for _ in range(5):
        g.tick()
    assert len(g.sink.to(1)) == before  # nothing more to it
    assert s.final is None  # taken back before its route was done: no final line


def test_the_key_again_calls_it_back() -> None:
    g = game(worker())
    press(g, 1)
    g.tick()
    _, sent = press(g, 1)
    assert "探路取消：一个工程车" in said(g)
    assert sent == [(1, Command.halt())]  # it stops where it is
    g.tick()
    s = scout_of(g)
    assert not s.runs and 1 not in g.copilot.manager.leases and s.counts["called_back"] == 1
    _, sent = press(g, 1)  # pressed once more: it goes again
    assert scout_of(g).runs and sent[0][1].ability_id == MOVE_MOVE


def test_the_first_request_is_asked_so_his_last_command_does_not_hold_it() -> None:
    """LeaseRequest.asked: the key is his newest order; his take-back cooldown (rule 2), the
    cooldown (3) and his last command (4) do not hold it back. The rest still do."""
    cfg = config()
    m = LeaseManager(cfg.lease, step_loops=2)
    units = [unit(1, "SCV"), unit(2)]
    snap = snapshot(units, loop=100)
    m.note_human_command(1, 100)
    plain = LeaseRequest(1, "scout_run", 58, 1000, "keep", False, 0)
    decision = m.try_acquire(plain, snap, FakeOn())
    assert not decision.accepted and decision.rule == 4
    assert m.try_acquire(replace(plain, asked=True), snap, FakeOn()).accepted
    m.human_override({1}, snapshot(units, loop=102))
    assert m.state(1, 104) is TagState.HUMAN_COOLDOWN
    later_snap = snapshot(units, loop=104)
    assert m.try_acquire(plain, later_snap, FakeOn()).rule == 2
    assert m.try_acquire(replace(plain, asked=True), later_snap, FakeOn()).accepted
    off = FakeOn(master=False)
    assert m.try_acquire(replace(plain, tag=2, asked=True), later_snap, off).rule == 1


class FakeOn:
    def __init__(self, master: bool = True) -> None:
        self.master = master

    def enabled(self, behavior_id: str) -> bool:
        return True


# ---------------------------------------------------------------- the report


def structure(tag: int, name: str, pos: Point) -> UnitView:
    return unit(tag, name, pos=pos, is_structure=True, radius=1.5)


def test_it_says_what_it_sees_once_and_then_only_what_is_new() -> None:
    g = game(worker(), stuck_s=60.0, bases=0)
    press(g, 1)
    seen = [
        structure(700, "COMMANDCENTER", THEIR_NATURAL),
        structure(701, "REFINERY", (94.0, 100.0)),
        structure(702, "BARRACKS", (86.0, 96.0)),
        structure(703, "SUPPLYDEPOT", (88.0, 94.0)),  # not named
    ]
    g.extra["enemy_structures"] = tuple(seen)
    move(g, 1, (88.0, 95.0))
    g.tick()
    later(g, 1.5)
    g.tick()
    lines = [x for x in said(g) if x.startswith("探路：")]
    assert lines == ["探路：一个基地，一个气矿，一个兵营"]
    later(g, 5.0)
    g.tick()
    later(g, 5.0)
    g.tick()
    assert [x for x in said(g) if x.startswith("探路：")] == lines  # nothing new: nothing said
    g.extra["enemy_structures"] = (*seen, structure(704, "FACTORY", (84.0, 96.0)))
    g.tick()
    later(g, 1.5)
    g.tick()
    lines = [x for x in said(g) if x.startswith("探路：")]
    assert lines[1:] == ["探路：一个工厂"]  # only the new one
    walk(g)
    s = scout_of(g)
    final = "探路完：一个基地，一个气矿，一个兵营、一个工厂"
    assert final in said(g) and s.report()["line"] == final
    assert s.report()["sent"] == 1


def test_the_report_in_english_and_nothing_seen() -> None:
    g = game(worker(), language="en", bases=0)
    press(g, 1)
    assert any(x.startswith("Scouting: ") and "SCV" in x for x in said(g))
    walk(g)
    assert "Scouting done: nothing seen" in said(g)


def test_a_scout_lost_is_said_and_its_route_goes_to_another() -> None:
    g = game(worker(1), worker(2, (24.0, 26.0)))
    press(g, 1, 2)
    s = scout_of(g)
    mine = keys(s.runs[1].legs)
    g.kill(1)
    g.tick()
    assert "探路的工程车没了" in said(g)
    assert set(mine) <= set(keys(s.runs[2].legs))


# ---------------------------------------------------------------- the key and the switches


def test_the_hotkey_and_the_chat_word_reach_it() -> None:
    listener = HotkeyListener(config().hotkeys)
    listener.press_combo("f9")  # F9 alone: SC2's achievements panel, not ours (deviation 214)
    assert listener.drain() == []
    listener.press_combo("ctrl+f9")  # SC2 opens its panel for this too (deviation 217)
    listener.press_combo("e")  # E alone is SC2's (the MULE, a build key)
    assert listener.drain() == []
    listener.press_combo("ctrl+e")
    assert listener.drain() == ["scout"]
    other = HotkeyListener(config({"hotkeys": {"scout": "f13"}}).hotkeys)
    other.press_combo("ctrl+e")
    other.press_combo("f13")
    assert other.drain() == ["scout"]
    assert "ctrl+e" not in config({"hotkeys": {"scout": None}}).hotkeys.bindings()
    assert parse_chat("!scout") == ControlAction(SCOUT)
    assert parse_chat("!scout off") != ControlAction(SCOUT)  # the coach's scout rule
    g = game(worker())
    g.selected = {1}
    g.chat = ["!scout"]
    g.tick()
    assert scout_of(g).runs


def test_switched_off_the_key_says_so_and_sends_nobody() -> None:
    g = game(worker(), enabled=False)
    press(g, 1)
    assert not scout_of(g).runs and "一键探路关着" in said(g)
    on = game(worker())
    on.chat = ["!scoutrun off"]
    on.tick()
    press(on, 1)
    assert not scout_of(on).runs


def test_the_coach_scout_is_quiet_while_a_scout_is_out() -> None:
    g = game(worker())
    scout = g.copilot.coach.scout
    assert scout is not None and scout.quiet is not None and not scout.quiet()
    press(g, 1)
    assert scout.quiet()
    g.human_command(MOVE_MOVE, [1], (30.0, 30.0))
    g.tick()
    assert not scout.quiet()


# ---------------------------------------------------------------- the config


def test_the_config_checks_its_values() -> None:
    assert ScoutRunConfig.model_fields["after"].default == "home"
    base = config().behaviors.scout_run.model_dump()
    with pytest.raises(ValidationError):
        ScoutRunConfig(**{**base, "after": "stay"})
    with pytest.raises(ValidationError):
        ScoutRunConfig(**{**base, "hp_share": 1.5})
    with pytest.raises(ValidationError):
        HotkeysConfig(scout="f99")
    with pytest.raises(ValidationError):
        HotkeysConfig(scout="mouse5")  # the kill switch's
    assert HotkeysConfig(scout=None).bindings().get("ctrl+e") is None
    cfg = config()
    assert cfg.hotkeys.scout == "ctrl+e" and cfg.behaviors.scout_run.after == "home"
    assert cfg.behaviors.scout_run.label == "AI-scout" and cfg.behaviors.scout_run.label.isascii()
