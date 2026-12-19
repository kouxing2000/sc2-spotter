"""The Computer's reinforcements (copilot/reinforce.py; Steven, 2026-12-14: "给电脑补兵",
deviation 264): the won fight, the ask, what is sent and where, the limits, the commands, the
summary and the run index. No SC2 (`copilot scenario reinforce` plays it)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import REINFORCE_VALUES, Game, config, marine_line, reinforcer, snapshot, unit
from pydantic import ValidationError

from copilot.assists import CHOICE, REINFORCE_PERCENTS, catalog
from copilot.coach.messages import load_messages
from copilot.config import ReinforceConfig
from copilot.control.chat import REINFORCE, ControlAction, hotkey_action, parse_chat
from copilot.feature_tables import block_of
from copilot.reinforce import Reinforce, parse_args
from copilot.snapshot import Point, Snapshot, UnitView
from copilot.telemetry import runs
from copilot.telemetry.recorder import reinforce_report

VALUES = REINFORCE_VALUES
MSG = load_messages(race="terran", language="zh")
START: Point = (100.0, 100.0)  # the Computer's main
HOME: Point = (30.0, 30.0)  # where our army stands


def make(changes: dict[str, Any] | None = None, race: str = "zerg") -> Reinforce:
    return reinforcer(changes, race)


def army(n: int, at: Point = HOME, first: int = 1) -> list[UnitView]:
    """n marines in a line at `at` (50 each)."""
    return marine_line(n, at, first)


def roach(tag: int, pos: Point) -> UnitView:
    return unit(tag, "ROACH", pos=pos, ground_range=4.0, health_max=145.0)


def snap(
    own: list[UnitView],
    t: float,
    killed: float = 0.0,
    lost: float = 0.0,
    enemies: list[UnitView] | None = None,
    halls: tuple[Point, ...] = (),
    starts: tuple[Point, ...] = (START,),
    **kw: Any,
) -> Snapshot:
    s = snapshot(own, enemies or [], loop=round(t * 22.4), time=t, **kw)
    return replace(s, killed_army=killed, lost_army=lost, enemy_halls=halls, enemy_starts=starts)


def won(r: Reinforce, t: float = 100.0, n: int = 50) -> str | None:
    """A fight in the window: nothing at t - 30, then 1600 of its army killed for 400 of ours."""
    r.step(snap(army(n), t - 30))
    return r.step(snap(army(n), t, killed=1600, lost=400))


# ---------------------------------------------------------------- the commands


def test_its_words() -> None:
    """English words only (Steven, 2026-12-14: typing Chinese in the game is awkward)."""
    assert parse_args([]) == ("now", None)
    assert parse_args(["120"]) == ("now", 120.0) and parse_args(["80%"]) == ("now", 80.0)
    assert parse_args(["auto"]) == ("auto", None) and parse_args(["off"]) == ("off", None)
    assert parse_args(["remind"]) == ("remind", None)
    for bad in (["0"], ["much"], ["1", "2"], ["自动"]):
        assert parse_args(bad) is None
    assert parse_chat("!reinforce") == ControlAction(REINFORCE, text="!reinforce")
    assert parse_chat("!reinforce 90") == ControlAction(
        REINFORCE, amount=90.0, text="!reinforce 90"
    )
    assert parse_chat("!Reinforce AUTO") == ControlAction(
        REINFORCE, mode="auto", text="!Reinforce AUTO"
    )
    for unknown in ("!reinforce lots", "!补兵"):
        action = parse_chat(unknown)
        assert action is not None and action.kind == "unknown", unknown
    assert hotkey_action("reinforce") == ControlAction(REINFORCE)


def test_its_settings() -> None:
    """Steven's answers (2026-12-14): remind, 70%; `off` in YAML is False: the mode off. No
    limits (2026-12-15, "没必要加任何限制for reinforce"; deviation 314)."""
    cfg = ReinforceConfig()
    assert (cfg.mode, cfg.percent, cfg.max_per_game, cfg.cooldown_s) == ("remind", 70, 0, 0)
    assert (cfg.percent_max, cfg.max_units) == (0, 0)  # 0: no cap
    assert ReinforceConfig(mode=False).mode == "off"  # type: ignore[arg-type]
    assert ReinforceConfig(percent=250).percent == 250
    with pytest.raises(ValidationError):
        ReinforceConfig(percent=200, percent_max=150)  # above a percent_max set
    assert config().hotkeys.reinforce is None  # no key unless you give it one


def test_how_much_is_chosen_before_the_game() -> None:
    """The start window's reinforce_percent (Steven, 2026-12-14: "可以让用户选是 70%、100%
    还是 120%"): one of 50-150, beside reinforce in the coach's block; --assist too."""
    cfg = config()
    a = catalog(cfg).by_id()["reinforce_percent"]
    assert a.kind == CHOICE and a.values == REINFORCE_PERCENTS and a.default("zerg") == "70"
    assert block_of(a) == "coach" and a.word is None
    chosen = catalog(cfg).apply(cfg, {"reinforce_percent": "120"})
    assert chosen.reinforce.percent == 120
    r = make({"percent": 120})
    r.request(snap(army(50), 60), "chat")
    assert r.sent[0].ratio == 1.2 and abs(r.sent[0].target - 3000) < 1


# ---------------------------------------------------------------- the won fight


def test_a_won_fight_asks_once_in_remind() -> None:
    r = make()
    assert won(r) == MSG.reminder("reinforce_ask") and r.asks == 1
    f = r.fight
    assert (f.killed, f.lost, f.ours, f.won) == (1600, 400, 2500, True)
    assert r.step(snap(army(50), 110, killed=1600, lost=400)) is None  # ask_every_s
    assert r.drain() == [] and r.sent == []  # remind sends nothing on its own


def test_not_a_won_fight() -> None:
    cases = {
        "small army": (make(), 30, 1600.0, 400.0, []),  # 1500 < min_army_value
        "few killed": (make(), 50, 900.0, 100.0, []),  # < won_kill_min
        "a trade": (make(), 50, 1600.0, 1200.0, []),  # lost > 0.6 x killed
        "it has an army": (make(), 50, 1600.0, 400.0, [roach(900 + i, START) for i in range(10)]),
    }
    for name, (r, n, killed, lost, enemies) in cases.items():
        r.step(snap(army(n), 70, enemies=enemies))
        assert r.step(snap(army(n), 100, killed=killed, lost=lost, enemies=enemies)) is None, name
        assert not r.fight.won and r.asks == 0, name


def test_old_kills_leave_the_window() -> None:
    r = make()
    r.step(snap(army(50), 10))
    r.step(snap(army(50), 20, killed=1600))
    assert r.step(snap(army(50), 100, killed=1600)) is None  # 80 s later: none in the window


def test_off_and_not_allowed_say_nothing() -> None:
    off = make({"mode": "off"})
    assert won(off) is None
    shut = make()
    shut.allowed = False
    assert won(shut) is None and shut.fight.killed == 0  # not even weighed
    assert shut.request(snap(army(50), 100), "chat") == MSG.reminder("reinforce_not_here")


def test_auto_sends_after_a_won_fight() -> None:
    r = make({"mode": "auto"})
    line = won(r)
    assert line is not None and line.startswith("给电脑补了")
    (spawn,) = r.drain()
    assert spawn.source == "auto" and spawn.ratio == 0.7 and r.drain() == []
    assert abs(spawn.target - 0.7 * 2500) < 1 and abs(spawn.value - spawn.target) <= 100


# ---------------------------------------------------------------- what is sent


def test_the_mix_is_what_it_showed() -> None:
    r = make()
    seen = [roach(900 + i, (60.0, 60.0)) for i in range(8)]  # 800 >= mix_seen_min
    seen += [unit(950 + i, "QUEEN", pos=(61.0, 60.0), ground_range=5.0) for i in range(6)]
    r.step(snap(army(50), 50, enemies=seen))
    weights, mix = r.mix()
    assert mix == "seen" and set(weights) == {"ROACH"}  # a queen is not sent (skip_types)


def test_the_race_mix_when_little_was_seen() -> None:
    r = make(race="protoss")
    r.step(snap(army(50), 50, enemies=[roach(900, (60.0, 60.0))]))  # 100 < mix_seen_min
    weights, mix = r.mix()
    assert mix == "race" and weights == dict(ReinforceConfig().mixes["protoss"])
    r.enemy_race = "random"  # not seen yet: zerg's
    assert r.mix()[0] == dict(ReinforceConfig().mixes["zerg"])


def test_the_units_come_close_to_the_value_and_the_cap() -> None:
    r = make()
    units = r.composition(1400, {"ROACH": 4, "ZERGLING": 2})
    value = sum(n * VALUES[k] for k, n in units)
    assert abs(value - 1400) <= 50 and [k for k, _ in units] == ["ROACH", "ZERGLING"]
    capped = make({"max_units": 10}).composition(1400, {"ROACH": 1, "ZERGLING": 1})
    assert sum(n for _, n in capped) <= 10
    assert r.composition(1400, {}) == []


def test_the_value_is_the_ratio_less_its_army() -> None:
    r = make()
    enemies = [roach(900 + i, START) for i in range(3)]  # 300, remembered
    r.step(snap(army(60), 50, enemies=enemies))
    assert r.request(snap(army(60), 60), "chat").startswith("给电脑补了")
    (spawn,) = r.sent
    assert spawn.ours == 3000 and spawn.theirs == 300 and abs(spawn.target - (2100 - 300)) < 1


def test_the_percent_asked_is_clamped() -> None:
    limits = {"percent_min": 20, "percent_max": 150}
    big = make(limits)
    big.request(snap(army(80), 60), "chat", percent=500)
    small = make(limits)
    small.request(snap(army(80), 60), "chat", percent=5)
    assert big.sent[0].ratio == 1.5 and small.sent[0].ratio == 0.2  # ratio_max, ratio_min


def test_no_cap_on_the_percent_or_the_units_by_default() -> None:
    """Deviation 314: `!reinforce 300` sends 300%, as many units as that takes."""
    r = make()
    r.request(snap(army(80), 60), "chat", percent=300)
    (spawn,) = r.drain()
    assert spawn.ratio == 3.0 and sum(n for _, n in spawn.units) > 60


def test_enough_when_its_army_is_big() -> None:
    r = make()
    enemies = [roach(900 + i, START) for i in range(20)]  # 2000 > 0.7 x 2500 - min_value
    r.step(snap(army(50), 50, enemies=enemies))
    assert r.request(snap(army(50), 55), "chat") == MSG.reminder("reinforce_enough")
    assert r.sent == []


def test_its_memory_of_what_it_had() -> None:
    r = make({"enemy_memory_s": 20})
    far = roach(900, (80.0, 80.0))
    near = roach(901, (32.0, 30.0))  # beside our army
    dead = roach(902, (85.0, 80.0))
    r.step(snap(army(10), 10, enemies=[far, near, dead]))
    r.step(snap(army(10), 11, dead=[902]))  # out of sight: the near one is gone, the dead one
    assert set(r._enemies) == {900}
    r.step(snap(army(10), 40))
    assert r._enemies == {}  # too long ago


# ---------------------------------------------------------------- where


def test_behind_its_main_far_from_your_army() -> None:
    r = make()
    natural: Point = (60.0, 40.0)
    at, where, nearest = r.spot(snap(army(20), 50, halls=(START, natural)))
    assert where == "main" and nearest >= 25
    assert at[0] > START[0] and at[1] > START[1]  # behind it, seen from your army


def test_another_base_when_your_army_is_at_its_main() -> None:
    r = make()
    third: Point = (40.0, 100.0)
    at, where, nearest = r.spot(snap(army(20, at=(95.0, 60.0)), 50, halls=(START, third)))
    assert where == "base" and nearest >= 25 and at[0] < third[0]


def test_pushed_out_when_your_army_is_at_its_door() -> None:
    r = make()
    at, where, nearest = r.spot(snap(army(20, at=(92.0, 92.0)), 50, halls=(START,)))
    assert where == "main" and nearest >= 25
    assert at[0] > START[0] and math.dist(at, START) <= 25 + 5  # not past min_distance + BEHIND


class Walled:
    """Pathable only where x < 110 (a cliff behind its main)."""

    def is_pathable(self, p: Point) -> bool:
        return p[0] < 110


def test_not_pushed_over_a_cliff() -> None:
    r = make()
    s = snap(army(20, at=(92.0, 100.0)), 50, halls=(START,), terrain=Walled())
    at, _, _ = r.spot(s)
    assert at[0] < 110


class Corner:
    """Pathable only within 0-106 both ways: its main in the map's corner (no room behind)."""

    def __init__(self, low: float = 0.0, high: float = 106.0) -> None:
        self.low, self.high = low, high

    def is_pathable(self, p: Point) -> bool:
        return self.low <= p[0] <= self.high and self.low <= p[1] <= self.high


def nearest_to(at: Point, units: list[UnitView]) -> float:
    return min(math.dist(at, u.position) for u in units)


def test_away_when_your_army_is_on_its_only_hall() -> None:
    """Steven's 2v4 (deviation 369): his army on player 3's only hall, its main in a corner;
    the spot behind it was 4.9 from his army (before: 9.8 here). Now rings farther out: at
    least min_distance from every unit, and `nearest` is the spot's."""
    r = make()
    on_it = army(30, at=(95.0, 96.0))
    s = snap(on_it, 50, halls=(START,), terrain=Corner())
    at, where, nearest, hall, how = r._place(s)
    assert (where, hall, how) == ("main", START, "away")
    assert nearest >= 25 and math.isclose(nearest, nearest_to(at, on_it))
    assert math.dist(at, START) <= 2 * 25 + 5  # AWAY_REACH x min_distance + BEHIND
    r.request(s, "chat")
    (spawn,) = r.sent
    assert spawn.spot == "away" and spawn.record()["spot"] == "away" and spawn.nearest >= 25


def test_the_next_hall_when_the_farthest_is_too_close() -> None:
    """Its farthest hall (its main, 12.5 away) has a cliff right behind it; the other one (10
    away) has room behind: there, at least min_distance away."""
    r = make()
    main, other = (97.0, 100.0), (70.0, 100.0)
    line = army(10, at=(80.0, 100.0))
    s = snap(line, 50, halls=(main, other), starts=(main,), terrain=Walled100())
    at, where, nearest, hall, how = r._place(s)
    assert (hall, where, how) == (other, "base", "behind")
    assert nearest >= 25 and at[0] < other[0]


class Walled100:
    """Pathable only where x <= 100."""

    def is_pathable(self, p: Point) -> bool:
        return p[0] <= 100


def test_the_rings_keep_off_your_town_halls() -> None:
    """A spot min_distance from your army but beside your command center is not taken."""
    r = make()
    on_it = army(30, at=(95.0, 96.0))
    cc = unit(800, "COMMANDCENTER", pos=(106.0, 72.0), is_structure=True)
    s = snap([*on_it, cc], 50, halls=(START,), terrain=Corner())
    at, _, nearest, _, how = r._place(s)
    assert how == "away" and nearest >= 25 and math.dist(at, cc.position) >= 25


def test_the_closest_when_nowhere_is_far_enough() -> None:
    """Your army everywhere it could go (a small box): the farthest spot tried, said so."""
    r = make()
    everywhere = army(30, at=(86.0, 86.0))
    s = snap(everywhere, 50, halls=(START,), terrain=Corner(low=70.0))
    at, _, nearest, _, how = r._place(s)
    assert how == "closest" and nearest < 25
    assert math.isclose(nearest, nearest_to(at, everywhere))


# ---------------------------------------------------------------- the limits


def test_no_limits_by_default() -> None:
    """Deviation 314: one after another, as many as you ask."""
    r = make()
    for t in (100, 101, 102, 103, 104):
        assert r.request(snap(army(60), t), "chat").startswith("给电脑补了")
    assert len(r.sent) == 5


def test_auto_waits_ask_every_s_after_one_it_sent() -> None:
    """No cooldown_s now: auto is paced by ask_every_s (what it sent shows a step late)."""
    r = make({"mode": "auto"})
    assert won(r) is not None and len(r.sent) == 1
    assert won(r, t=130) is None and len(r.sent) == 1  # within ask_every_s (90 s)


def test_the_limits() -> None:
    r = make({"max_per_game": 3, "cooldown_s": 90})
    s = snap(army(60), 100)
    assert r.request(s, "chat").startswith("给电脑补了")
    wait = r.request(snap(army(60), 130), "chat")
    assert wait == MSG.reminder("reinforce_wait").format(seconds=60)
    r.request(snap(army(60), 200), "chat")
    r.request(snap(army(60), 300), "chat")
    assert len(r.sent) == 3
    assert r.request(snap(army(60), 500), "chat") == MSG.reminder("reinforce_limit").format(count=3)
    assert won(r, t=600, n=60) is None  # remind asks no more either


def test_no_question_right_after_one_was_sent() -> None:
    r = make()
    r.request(snap(army(50), 60), "chat")
    assert won(r, t=200) == MSG.reminder("reinforce_ask")  # after the cooldown it may ask
    r2 = make({"cooldown_s": 0})
    r2.request(snap(army(50), 60), "chat")
    assert won(r2, t=100) is None  # within ask_every_s of the one sent


# ---------------------------------------------------------------- what is said and kept


def test_the_lines_and_the_report() -> None:
    r = make()
    r.step(snap(army(60), 50, enemies=[roach(900 + i, (70.0, 70.0)) for i in range(8)]))
    assert won(r, t=150, n=60) == MSG.reminder("reinforce_ask")
    r.request(snap(army(60), 152), "chat")
    (spawn,) = r.sent
    chat = r.chat_line(spawn)
    assert chat.startswith(f"补兵 {round(spawn.value)}（你的70%）") and "蟑螂" in chat
    assert r.notice_line(152) == f"AI-reinforce: {round(spawn.value)} (70%) at main"
    assert r.notice_line(152 + 9) is None and r.notice_line(152).isascii()
    report = r.report()
    assert report["count"] == 1 and report["value"] == round(spawn.value) and report["asks"] == 1
    assert report["line"].startswith("1 sent to the Computer (remind)")
    assert "70% of yours, chat: " in report["line"] and report["line"].endswith("asked 1 times")


def game(**changes: Any) -> Game:
    g = Game(config({"reinforce": changes}))
    g.copilot.reinforce.allowed = True
    g.add(*army(50))
    g.extra = {"enemy_starts": (START,)}
    return g


def test_chat_sends_one_and_the_pipeline_logs_it() -> None:
    g = game()
    g.tick()
    g.chat = ["!reinforce 100"]
    g.tick()
    (event,) = g.telemetry.of("reinforce")
    assert event["source"] == "chat" and event["ratio"] == 1.0 and event["where"] == "main"
    assert event["target"] == 2500 and abs(event["value"] - 2500) <= 100
    (spawn,) = g.copilot.reinforce.drain()  # the bot sends it after the step
    assert round(spawn.value) == event["value"] and g.copilot.reinforce.drain() == []
    chat = g.copilot.drain_chat()
    assert g.copilot.reinforce.chat_line(spawn) in chat  # the team chat: what was sent
    said = [(text, urgent) for text, urgent in g.speaker.lines if "给电脑补了" in text]
    assert said == [
        (
            MSG.reminder("reinforce_sent").format(
                value=round(spawn.value), percent=100, where=MSG.reminder("reinforce_where_main")
            ),
            True,
        )
    ]


def test_the_hotkey_sends_one() -> None:
    """hotkeys.reinforce (none by default): the key's action sends them, as !reinforce does."""
    cfg = config({"hotkeys": {"reinforce": "f13"}})
    assert cfg.hotkeys.bindings()["f13"] == "reinforce"
    g = game()
    g.hotkeys = ["reinforce"]
    g.tick()
    (event,) = g.telemetry.of("reinforce")
    assert event["source"] == "hotkey" and event["ratio"] == 0.7


def test_chat_changes_the_mode() -> None:
    g = game()
    g.chat = ["!reinforce auto"]
    g.tick()
    assert g.copilot.reinforce.mode == "auto" and g.copilot.reinforce.sent == []
    g.chat = ["!reinforce off"]
    g.tick()
    assert g.copilot.reinforce.mode == "off"


def test_not_in_a_game_that_does_not_allow_it() -> None:
    g = Game(config())
    g.add(*army(50))
    assert g.copilot.reinforce.allowed is False  # only a person's game (the bot) or a scenario
    g.chat = ["!reinforce"]
    g.tick()
    assert g.copilot.reinforce.sent == [] and g.telemetry.of("reinforce") == []
    assert reinforce_report(g.copilot) == {}


def test_its_switch_in_status() -> None:
    g = game()
    (switch,) = [s for s in g.copilot.controls.switch_list() if s.id == "reinforce"]
    assert (switch.value, switch.word) == ("remind", "reinforce")  # !status: ASCII, en too


# ---------------------------------------------------------------- the run index


def test_a_reinforced_game_is_kept_apart(tmp_path: Path) -> None:
    cfg = config()
    summary: dict[str, Any] = {
        "result": "Victory",
        "reports": {"reinforce": {"count": 2, "value": 2900}},
    }
    record = runs.index_record(summary, cfg, tmp_path / "run", ["play"], {})
    assert (record["reinforced"], record["reinforce_value"]) == (2, 2900)
    plain = runs.index_record({"result": "Victory"}, cfg, tmp_path / "run2", ["play"], {})
    assert plain["reinforced"] == 0
    assert runs.result_text(record) == "Victory+R" and runs.result_text(plain) == "Victory"
    totals = runs.totals([record, plain])
    assert totals["results"] == {"Victory (reinforced)": 1, "Victory": 1}
