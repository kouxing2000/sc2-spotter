"""The build's plan (copilot/coach/plan.py; Steven, 2026-11-26: "我发现我们的 Copilot 不会根据
我们的战术告诉我们什么时候该去进攻, 以及进攻部队大概怎么分"; deviation 178): the file format,
when a phase begins, the words, the armies weighed, the screen. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import fakes
import pytest
from fakes import PLAN_POINTS as POINTS
from fakes import config, nexus, snapshot, unit, write_yaml
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import load_build
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.plan import GamePlan, parse_plan
from copilot.micro.strength import Strength
from copilot.races import non_army_types
from copilot.snapshot import OrderView, Snapshot, UnitView

CFG = config()
PLAN = CFG.coach.plan
MESSAGES = load_messages(race="protoss")
VALUES = {"STALKER": 175.0, "ZEALOT": 100.0, "ORACLE": 250.0, "MARINE": 50.0, "NEXUS": 400.0}
RAW = [
    {
        "posture": "defend",
        "label": "Hold the natural",
        "say": "先守分矿",
        "squads": [{"name": "main", "units": "rest", "target": "our_natural"}],
    },
    {
        "posture": "harass",
        "when": {"ORACLE": 1},
        "label": "Oracle on the drones",
        "say": "先知好了，去杀工蜂",
        "squads": [
            {"name": "oracle", "units": {"ORACLE": 1}, "target": "enemy_mineral_line"},
            {"name": "main", "units": "rest", "target": "our_natural"},
        ],
    },
    {
        "posture": "attack",
        "when": {"CHARGE": "done", "time": "6:00"},
        "label": "Charge push",
        "say": "冲锋好了，进攻",
        "squads": [{"name": "main", "units": "rest", "target": "enemy_natural"}],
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
    """fakes.stalker with the default radius and no speed, as these tests had it."""
    return fakes.stalker(tag, pos, radius=0.375, speed=0.0)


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
        (  # no control group in a plan (2026-11-30): an old file's group is refused
            {"squads": [{"name": "a", "units": "rest", "target": "our_main", "group": 2}]},
            "unknown keys",
        ),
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
    assert said[1] == "先知好了，去杀工蜂：一个先知骚扰对面矿区，主力守分矿"
    charged = replace(snap_at(300.0, [*home, oracle]), upgrades=frozenset({"CHARGE"}))
    assert plan.step(charged, s, {}) is None  # 6:00 not yet: every condition must hold
    said = plan.step(replace(charged, time=361.0, loop=361 * 22), s, {})
    assert said is not None and said[1] == "冲锋好了，进攻：主力打对面分矿"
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
    assert [(m.point, m.text) for m in plan.markers] == [((30.0, 30.0), "main -> our_natural")]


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


# Deviation 230: the plan weighs our army going out without queens or buildings, and a fight
# at our base with them, as auto_join does (copilot/micro/strength.py).
ZERG = non_army_types("zerg")
HOME_VALUES = {**VALUES, "QUEEN": 175.0, "SPINECRAWLER": 100.0, "HATCHERY": 300.0}


def zerg_home() -> tuple[GamePlan, Strength]:
    s = Strength()
    s.value_of = HOME_VALUES.get
    return game_plan(), s


def zqueen(tag: int, pos: tuple[float, float], **kw: Any) -> UnitView:
    return fakes.queen(tag, pos, ground_range=5.0, air_range=7.0, health_max=175.0, **kw)


def test_queens_and_buildings_do_not_go_out_with_the_army() -> None:
    """The attack waits for the army: four queens on an attack-move (auto_join sent them into
    a fight at home) and a spine crawler do not make up for it. They counted before (a
    non-army unit on an attack order)."""
    raw = [RAW[0], {**RAW[2], "when": {"time": "1:00"}}]
    plan, s = game_plan(raw), Strength()
    s.value_of = HOME_VALUES.get
    attack = OrderView(AbilityId.ATTACK_ATTACK.value)
    queens = [zqueen(30 + i, (24.0, 22.0), orders=(attack,)) for i in range(4)]
    spine = unit(40, "SPINECRAWLER", pos=(22.0, 24.0), is_structure=True, ground_range=7.0)
    ours = [fakes.hatchery(1, (20.0, 20.0)), stalker(10, (30.0, 30.0)), *queens, spine]
    theirs = [stalker(900 + i, (60.0, 60.0)) for i in range(4)]
    said = plan.step(snap_at(61.0, ours, theirs, non_army=ZERG), s, {})
    assert said == ("hold", MESSAGES.reminder("plan_hold"))
    assert plan.ours == 175.0 and plan.phase.posture == "defend"


def test_home_attacked_with_the_army_out_queens_and_defenses_hold_it() -> None:
    """Six marines (300) at the hatchery, our army far away: two queens and a spine crawler
    there (350 + 100 = 450, home_holds_at 1.5 x 300) hold it: no
    "主力回防", the screen shows the fight there. A spore crawler cannot shoot them and adds
    nothing. One queen alone (175) does not hold it: "主力回防" as before."""
    raid = [
        unit(900 + i, "MARINE", pos=(22.0, 20.0), ground_range=5.0, health_max=45.0)
        for i in range(6)
    ]
    away = [stalker(10 + i, (90.0, 90.0)) for i in range(4)]
    hatch = fakes.hatchery(1, (20.0, 20.0))
    spine = unit(40, "SPINECRAWLER", pos=(23.0, 22.0), is_structure=True, ground_range=7.0)
    spore = unit(41, "SPORECRAWLER", pos=(17.0, 22.0), is_structure=True, air_range=7.0)
    queens = [zqueen(30, (21.0, 24.0)), zqueen(31, (18.0, 23.0))]
    plan, s = zerg_home()
    held = snap_at(100.0, [hatch, *away, *queens, spine, spore], raid, non_army=ZERG)
    assert plan.step(held, s, {}) is None
    assert (plan.home_ours, plan.home_theirs) == (175.0 * 2 + 100.0, 300.0)
    assert plan.home_holds and "HOME 450 vs 300" in (plan.screen or "")
    plan2, s2 = zerg_home()
    alone = snap_at(100.0, [hatch, *away, queens[0], spore], raid, non_army=ZERG)
    assert plan2.step(alone, s2, {}) == ("home_away", MESSAGES.reminder("plan_home_away"))
    assert plan2.home_ours == 175.0 and not plan2.home_holds
    # the defenses switched off (behaviors.auto_join.count_defenses): the spine is out too
    plan3 = game_plan()
    s3 = Strength(count_defenses=False)
    s3.value_of = HOME_VALUES.get
    assert plan3.step(held, s3, {}) == ("home_away", MESSAGES.reminder("plan_home_away"))
    assert plan3.home_ours == 175.0 * 2


def test_the_plan_and_auto_join_weigh_a_fight_at_home_alike() -> None:
    """One implementation (Strength, from behaviors.auto_join): a queen, a spine and a roach
    at the hatchery against zerglings count the same on our side for both."""
    from copilot.micro.behaviors.auto_join import AutoJoin

    join_cfg = CFG.behaviors.auto_join
    join = AutoJoin(join_cfg, CFG.threats)
    join.value_of = {**HOME_VALUES, "ROACH": 100.0, "ZERGLING": 25.0}.get
    s = Strength.of_config(join_cfg)
    s.value_of = join.value_of
    lings = [fakes.ling(900 + i, (25.0, 20.0)) for i in range(8)]
    roach = unit(10, "ROACH", pos=(22.0, 18.0), ground_range=4.0, health_max=145.0)
    spine = unit(40, "SPINECRAWLER", pos=(23.0, 22.0), is_structure=True, ground_range=7.0)
    own = [fakes.hatchery(1, (20.0, 20.0)), zqueen(30, (21.0, 23.0)), spine, roach]
    snap = snap_at(100.0, own, lings, non_army=ZERG)
    join.weigh(snap)
    plan = game_plan()
    plan.step(snap, s, {})
    assert join.odds[0].ours == plan.home_ours == 175.0 + 100.0 + 100.0
    assert plan.ours == 100.0  # going out: the roach only


def test_carriers_and_void_rays_count_by_threats_weapon_ranges() -> None:
    """Deviation 300: the game data gives a carrier and a void ray no weapon (range 0, as
    UnitView has it); with threats.weapon_ranges (the pipeline's) they count for the plan, on
    both sides. A viking (an air weapon in the data, none against ground) still does not."""
    values = {"CARRIER": 600.0, "VOIDRAY": 400.0, "VIKINGFIGHTER": 225.0, "ROACH": 100.0}
    carrier = unit(1, "CARRIER", pos=(30.0, 30.0), is_flying=True, health_max=300.0)
    voidray = unit(2, "VOIDRAY", pos=(31.0, 30.0), is_flying=True, health_max=150.0)
    viking = unit(3, "VIKINGFIGHTER", pos=(32.0, 30.0), is_flying=True, air_range=9.0)
    enemy_carrier = unit(900, "CARRIER", pos=(60.0, 60.0), is_flying=True, health_max=300.0)
    roach = unit(901, "ROACH", pos=(61.0, 60.0), ground_range=4.0, health_max=145.0)
    snap = snap_at(100.0, [carrier, voidray, viking], [enemy_carrier, roach])
    with_ranges = Strength.of_config(CFG.behaviors.auto_join, CFG.threats)
    with_ranges.value_of = values.get
    plan = game_plan()
    plan.step(snap, with_ranges, {})
    # ours all in the air: their roach cannot shoot it, their carrier can (deviation 305)
    assert (plan.ours, plan.theirs) == (600.0 + 400.0, 600.0)
    bare = Strength()  # no ranges: as before (a test's, rules.py's before the pipeline sets it)
    bare.value_of = values.get
    plan2 = game_plan()
    plan2.step(snap, bare, {})
    assert (plan2.ours, plan2.theirs) == (0.0, 100.0)


def test_an_air_army_counts_only_what_can_shoot_it() -> None:
    """Deviation 305 (Steven, 2026-12-15, "教练算兵力时，还不知道没有防空的地面兵打不到航母"):
    ours all flying, theirs counts what can shoot air and support units, not zealots; seen but
    none of them can: ours are ahead ("可以提前打"). A ground unit of ours, or the switch off:
    every unit, as before."""  # noqa: RUF002 (his words)
    values = {"CARRIER": 600.0, "ZEALOT": 100.0, "STALKER": 175.0, "MEDIVAC": 200.0}
    s = Strength.of_config(CFG.behaviors.auto_join, CFG.threats)
    s.value_of = values.get
    carriers = [
        unit(10 + i, "CARRIER", pos=(30.0, 30.0), is_flying=True, health_max=300.0)
        for i in range(2)
    ]
    zealots = [
        unit(900 + i, "ZEALOT", pos=(60.0, 60.0), ground_range=0.1, health_max=100.0)
        for i in range(6)
    ]
    shooter = unit(910, "STALKER", pos=(61.0, 60.0), ground_range=6.0, air_range=6.0)
    medivac = unit(911, "MEDIVAC", pos=(61.0, 61.0), is_flying=True, health_max=150.0)
    plan = game_plan()
    plan.step(snap_at(100.0, [nexus(), *carriers], [*zealots, shooter, medivac]), s, {})
    assert plan.air_only and (plan.ours, plan.theirs) == (1200.0, 175.0 + 200.0)
    assert plan.screen is not None and plan.screen.endswith("[1200 vs 375 AA]")
    only_zealots = replace(snap_at(101.0, [nexus(), *carriers], zealots), supply_army=24)
    ahead = game_plan()
    assert ahead.step(only_zealots, s, {}) == ("early", MESSAGES.reminder("plan_early"))
    assert ahead.seen and ahead.theirs == 0.0
    mixed = game_plan()
    ground = unit(20, "STALKER", pos=(30.0, 31.0), ground_range=6.0, air_range=6.0)
    mixed.step(snap_at(100.0, [nexus(), *carriers, ground], zealots), s, {})
    assert not mixed.air_only and mixed.theirs == 600.0
    off = GamePlan(
        parse_plan(RAW, "test"),
        PLAN.model_copy(update={"air_counts_anti_air": False}),
        MESSAGES,
        MESSAGES.unit_name,
        str.title,
    )
    off.step(snap_at(100.0, [nexus(), *carriers], zealots), s, {})
    assert off.theirs == 600.0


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
    assert any(t.startswith("先知好了，去杀工蜂：一个先知骚扰对面矿区") for t in said), said
    assert coach.plan.screen is not None and coach.plan.screen.startswith("PLAN: HARASS")
    assert coach.plan.markers and coach.plan.markers[0].text == "oracle -> enemy_mineral_line"
    assert "ORACLE" in coach.wanted_units() and "CHARGE" in coach.wanted_upgrades()
