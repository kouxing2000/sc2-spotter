"""The build's plan (copilot/coach/plan.py; Steven, 2026-11-26: "我发现我们的 Copilot 不会根据
我们的战术告诉我们什么时候该去进攻, 以及进攻部队大概怎么分"; deviation 178): the file format,
when a phase begins, the words, the armies weighed, the screen. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import config, snapshot, unit, write_yaml

from copilot.coach.build_tracker import load_build
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.plan import GamePlan, parse_plan
from copilot.micro.strength import Strength
from copilot.snapshot import OrderView, Snapshot, UnitView

CFG = config()
PLAN = CFG.coach.plan
MESSAGES = load_messages(race="protoss")
VALUES = {"STALKER": 175.0, "ZEALOT": 100.0, "ORACLE": 250.0, "MARINE": 50.0, "NEXUS": 400.0}
POINTS = {
    "our_main": (20.0, 20.0),
    "our_natural": (30.0, 30.0),
    "enemy_natural": (90.0, 90.0),
    "enemy_mineral_line": (100.0, 98.0),
    "enemy_main": (100.0, 100.0),
}
RAW = [
    {
        "posture": "defend",
        "label": "Hold the natural",
        "say": "先守分矿",
        "squads": [{"name": "main", "units": "rest", "group": 1, "target": "our_natural"}],
    },
    {
        "posture": "harass",
        "when": {"ORACLE": 1},
        "label": "Oracle on the drones",
        "say": "先知好了，去杀工蜂",
        "squads": [
            {"name": "oracle", "units": {"ORACLE": 1}, "group": 3, "target": "enemy_mineral_line"},
            {"name": "main", "units": "rest", "group": 1, "target": "our_natural"},
        ],
    },
    {
        "posture": "attack",
        "when": {"CHARGE": "done", "time": "6:00"},
        "label": "Charge push",
        "say": "冲锋好了，进攻",
        "squads": [{"name": "main", "units": "rest", "group": 1, "target": "enemy_natural"}],
    },
]


def strength() -> Strength:
    s = Strength()
    s.value_of = VALUES.get
    return s


def game_plan(raw: list[dict[str, Any]] | None = None) -> GamePlan:
    phases = parse_plan(raw if raw is not None else RAW, "test")
    names = {"CHARGE": "冲锋", "BLINKTECH": "闪烁"}
    plan = GamePlan(
        phases, PLAN, MESSAGES, lambda i: names.get(i) or MESSAGES.unit_name(i), str.title
    )
    plan.points = POINTS
    return plan


def stalker(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(
        tag, "STALKER", pos=pos, ground_range=6.0, health_max=80.0, shield_max=80.0, shield=80.0
    )


def nexus(tag: int = 1, pos: tuple[float, float] = (20.0, 20.0)) -> UnitView:
    return unit(tag, "NEXUS", pos=pos, is_structure=True)


def snap_at(t: float, own: list[UnitView], enemies: list[UnitView] = (), **kw: Any) -> Snapshot:  # type: ignore[assignment]
    s = snapshot(own, enemies, loop=round(t * 22.4), time=t, **kw)
    return s


# ---------------------------------------------------------------- the file


def test_every_protoss_build_has_a_plan_that_says_defend_harass_or_attack() -> None:
    """Steven: "是龟缩防守还是主动骚扰?": each phase answers it; the defaults and onebase too."""
    builds = load_library().for_race("protoss")
    assert builds and all(b.plan for b in builds)
    for b in builds:
        assert all(p.posture in ("defend", "harass", "attack") for p in b.plan), b.key
        assert any(p.posture == "attack" for p in b.plan), b.key
        assert all(p.label.isascii() and p.say for p in b.plan), b.key


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"posture": "rush"}, "posture must be one of"),
        ({"label": "守"}, "ASCII"),
        ({"when": {"BLINK": "done"}}, "not time, supply"),
        ({"when": {"BLINKTECH": 1}}, "is an upgrade: say done"),
        ({"when": {"STALKER": "done"}}, "needs how many"),
        ({"squads": [{"name": "a", "units": "rest", "target": "their_base"}]}, "target must be"),
        ({"squads": [{"name": "a b", "units": "rest", "target": "our_main"}]}, "one ASCII word"),
        ({"squads": [{"name": "a", "units": "rest", "target": "our_main", "group": 12}]}, "0-9"),
        (
            {
                "squads": [
                    {"name": "a", "units": "rest", "target": "our_main"},
                    {"name": "b", "units": "rest", "target": "our_ramp"},
                ]
            },
            "at most one squad takes the rest",
        ),
        ({"tactic": 1}, "unknown keys"),
    ],
)
def test_a_wrong_plan_is_refused_when_the_file_loads(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    raw = [RAW[0], {**RAW[1], **change}]
    data = {"race": "protoss", "steps": [{"supply": 14, "item": "PYLON", "say": "x"}], "plan": raw}
    with pytest.raises(ValueError, match=message):
        load_build(write_yaml(tmp_path, name="b.yaml", data=data))
    no_when = {k: v for k, v in RAW[1].items() if k != "when"}
    data["plan"] = [RAW[0], no_when]
    with pytest.raises(ValueError, match="only the first phase starts at once"):
        load_build(write_yaml(tmp_path, name="c.yaml", data=data))


# ---------------------------------------------------------------- the phases


def test_phases_follow_in_order_when_their_conditions_hold() -> None:
    plan, s = game_plan(), strength()
    home = [nexus(), stalker(10, (30.0, 30.0))]
    assert plan.step(snap_at(60.0, home), s, {}) is None and plan.phase.posture == "defend"
    oracle = unit(11, "ORACLE", pos=(30.0, 30.0), is_flying=True)
    said = plan.step(snap_at(120.0, [*home, oracle]), s, {})
    assert said is not None and said[0] == "phase" and plan.phase.posture == "harass"
    assert said[1] == "先知好了，去杀工蜂：3队一个先知骚扰对面矿区，1队主力守分矿"
    charged = replace(snap_at(300.0, [*home, oracle]), upgrades=frozenset({"CHARGE"}))
    assert plan.step(charged, s, {}) is None  # 6:00 not yet: every condition must hold
    said = plan.step(replace(charged, time=361.0, loop=361 * 22), s, {})
    assert said is not None and said[1] == "冲锋好了，进攻：1队主力打对面分矿"
    assert plan.phase.posture == "attack" and plan.said[-1][1] == "phase"


def test_a_countdown_before_a_phase_it_can_time() -> None:
    """ "再30秒进攻, 等闪烁": the next phase's time and an upgrade being researched."""
    raw = [RAW[0], {**RAW[2], "when": {"BLINKTECH": "done", "time": "4:00"}}]
    plan, s = game_plan(raw), strength()
    plan.research_abilities = {1592: "BLINKTECH"}
    council = unit(5, "TWILIGHTCOUNCIL", is_structure=True, orders=(OrderView(1592),))
    research = {"BLINKTECH": 121.0}
    assert plan.step(snap_at(150.0, [nexus(), council]), s, research) is None  # 121 s left
    said = plan.step(snap_at(245.0, [nexus(), council]), s, research)
    assert said == ("countdown", "再25秒进攻，等闪烁")
    assert plan.step(snap_at(246.0, [nexus(), council]), s, research) is None  # said once
    assert plan.screen is not None and plan.screen.startswith(
        "PLAN: DEFEND (Hold the natural) -> ATTACK at Blinktech + 4:00 (0:25)"
    )


def test_markers_name_each_squads_target() -> None:
    plan = game_plan()
    plan.step(snap_at(10.0, [nexus()]), strength(), {})
    assert [(m.point, m.text) for m in plan.markers] == [((30.0, 30.0), "1: main -> our_natural")]


# ---------------------------------------------------------------- the armies


def test_an_attack_waits_while_the_army_is_short_then_goes() -> None:
    """ "兵力不够, 先守": an enemy army seen that ours cannot match holds the attack phase."""
    raw = [RAW[0], {**RAW[2], "when": {"time": "1:00"}}]
    plan, s = game_plan(raw), strength()
    ours = [nexus(), stalker(10, (30.0, 30.0)), stalker(11, (31.0, 30.0))]
    theirs = [stalker(900 + i, (60.0, 60.0)) for i in range(4)]
    said = plan.step(snap_at(61.0, ours, theirs), s, {})
    assert said == ("hold", MESSAGES.reminder("plan_hold")) and plan.held
    assert plan.phase.posture == "defend" and "HOLD" in (plan.screen or "")
    assert plan.step(snap_at(62.0, ours, theirs), s, {}) is None  # said once
    more = [*ours, *(stalker(20 + i, (30.0, 31.0)) for i in range(2))]  # 4 against 4
    said = plan.step(snap_at(63.0, more, theirs), s, {})
    assert said is not None and said[0] == "phase" and plan.phase.posture == "attack"


def test_ahead_before_an_attack_the_coach_says_attack_early() -> None:
    plan, s = game_plan(), strength()
    ours = [nexus(), *(stalker(10 + i, (30.0, 30.0)) for i in range(8))]
    theirs = [stalker(900, (60.0, 60.0))]
    early = replace(snap_at(100.0, ours, theirs), supply_army=24)
    assert plan.step(early, s, {}) == ("early", MESSAGES.reminder("plan_early"))
    assert plan.step(replace(early, time=101.0), s, {}) is None  # once a phase


def test_an_attack_going_badly_is_called_back() -> None:
    """ "撤回来, 补兵再打": half the army gone since the attack began."""
    raw = [RAW[0], {**RAW[2], "when": {"time": "1:00"}}]
    plan, s = game_plan(raw), strength()
    army = [stalker(10 + i, (60.0, 60.0)) for i in range(6)]
    assert plan.step(snap_at(61.0, [nexus(), *army]), s, {}) is not None  # the attack begins
    assert plan.step(snap_at(65.0, [nexus(), *army[:2]]), s, {}) is None  # too soon to tell
    said = plan.step(snap_at(75.0, [nexus(), *army[:2]]), s, {})
    assert said == ("fall_back", MESSAGES.reminder("plan_fall_back"))


def test_home_attacked_while_the_army_is_out() -> None:
    plan, s = game_plan(), strength()
    away = [nexus(), *(stalker(10 + i, (90.0, 90.0)) for i in range(4))]
    raid = [
        unit(900 + i, "MARINE", pos=(22.0, 20.0), ground_range=5.0, health_max=45.0)
        for i in range(6)
    ]
    assert plan.step(snap_at(100.0, away, raid), s, {}) == (
        "home_away",
        MESSAGES.reminder("plan_home_away"),
    )
    home = [nexus(), *(stalker(10 + i, (24.0, 22.0)) for i in range(4))]
    plan2 = game_plan()
    assert plan2.step(snap_at(100.0, home, raid), s, {}) == (
        "home_hold",
        MESSAGES.reminder("plan_home_hold"),
    )


def test_2v2_the_allys_home_and_the_allys_attack() -> None:
    plan, s = game_plan(), strength()
    ally_hall = unit(500, "COMMANDCENTER", pos=(20.0, 80.0), is_structure=True)
    raid = [
        unit(900 + i, "MARINE", pos=(22.0, 80.0), ground_range=5.0, health_max=45.0)
        for i in range(6)
    ]
    snap = snap_at(100.0, [nexus()], raid, allies=[ally_hall])
    assert plan.step(snap, s, {}) == ("ally_help", MESSAGES.reminder("plan_ally_help"))
    marines = [
        unit(600 + i, "MARINE", pos=(92.0, 90.0), ground_range=5.0, health_max=45.0)
        for i in range(6)
    ]
    plan2 = game_plan()
    snap = snap_at(100.0, [nexus()], allies=marines)
    assert plan2.step(snap, s, {}) == ("ally_attack", MESSAGES.reminder("plan_ally_attack"))


# ---------------------------------------------------------------- in the coach


def test_the_coach_says_the_plan_and_shows_it() -> None:
    from fakes import Game

    from copilot.coach.library import choose_build

    build = choose_build("chargearchon", "protoss", "zerg", {})
    assert build is not None and build.plan
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": build.path}}))
    coach = game.copilot.coach
    assert coach.plan is not None and coach.plan.phase.posture == "defend"
    coach.set_map(POINTS)
    game.add(nexus(), unit(11, "ORACLE", pos=(30.0, 30.0), is_flying=True))
    for _ in range(3):
        game.tick()
    said = [text for text, _ in game.speaker.lines]
    assert any(t.startswith("先知好了，去杀工蜂：3队一个先知骚扰对面矿区") for t in said), said
    assert coach.plan.screen is not None and coach.plan.screen.startswith("PLAN: HARASS")
    assert coach.plan.markers and coach.plan.markers[0].text == "3: oracle -> enemy_mineral_line"
    assert "ORACLE" in coach.wanted_units() and "CHARGE" in coach.wanted_upgrades()
