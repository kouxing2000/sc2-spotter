"""Scouting reminders (copilot/coach/scout.py; Steven, 2026-11-26: "我觉得我们的Copilot也可以
提醒一下去做侦查之类的"; deviation 186): the build's `scout:` format, its timings, the reminder
when the enemy was not seen, the reads (proxy, natural, rush), the report, every race. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import SCOUT, Sight, config, scout, unit, write_yaml
from fakes import SCOUT_POINTS as POINTS
from fakes import SCOUT_RAW as RAW
from fakes import scout_snap as snap

from copilot.coach.build_tracker import load_build
from copilot.coach.library import load_library
from copilot.coach.scout import parse_scouts
from copilot.snapshot import UnitView

CFG = config()
NATURAL = POINTS["enemy_natural"]


def building(tag: int, type_name: str, pos: tuple[float, float], **kw: Any) -> UnitView:
    return unit(tag, type_name, pos, is_structure=True, **kw)


# ------------------------------------------------------------ the file


def test_parse_scouts_reads_who_when_look_and_source() -> None:
    steps = parse_scouts(RAW, "x.yaml")
    assert [s.who for s in steps] == ["worker", "hallucination"]
    assert steps[0].look == ("gas", "natural") and steps[1].look == ("tech",)
    assert steps[0].source == "ours" and steps[1].source == "MaxPax"
    assert parse_scouts(None, "x.yaml") == ()


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ([{"who": "ninja", "when": {"time": 60}, "source": "ours"}], "who must be one of"),
        ([{"who": "worker", "source": "ours"}], "when is missing"),
        ([{"who": "worker", "when": {"supply": 14}}], "source is missing"),
        ([{"who": "worker", "when": {"supply": 14}, "look": ["x"], "source": "o"}], "look must"),
        ([{"who": "worker", "when": {"supply": 14}, "source": "o", "label": "侦查"}], "ASCII"),
        ([{"who": "worker", "when": {"supply": 14}, "source": "o", "go": 1}], "unknown keys"),
        ({"who": "worker"}, "non-empty list"),
    ],
)
def test_parse_scouts_names_the_problem(raw: Any, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        parse_scouts(raw, "x.yaml")


def test_every_protoss_build_has_scouting_with_a_source() -> None:
    builds = load_library().for_race("protoss")
    assert builds
    for b in builds:
        assert b.scout, f"{b.key}: no scout"
        assert all(s.source for s in b.scout), b.key


def test_a_build_file_with_scout_loads(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        name="b.yaml",
        data={
            "name": "t",
            "key": "t",
            "race": "terran",
            "steps": [{"supply": 14, "item": "SUPPLYDEPOT", "say": "补给站"}],
            "scout": [
                {"who": "scan", "when": {"ORBITALCOMMAND": 1}, "look": "tech", "source": "ours"}
            ],
        },
    )
    assert load_build(path).scout[0].who == "scan"


# ------------------------------------------------------------ the timings


@pytest.mark.parametrize(
    ("race", "worker"), [("protoss", "探机"), ("terran", "工程车"), ("zerg", "工蜂")]
)
def test_a_timing_is_said_once_when_due_in_each_race(race: str, worker: str) -> None:
    s = scout(race)
    assert s.step(snap(30.0, supply=(15, 200))) is None
    kind, words = s.step(snap(40.0, supply=(16, 200))) or ("", "")
    assert kind == "timing" and words == f"侦查：派{worker}去看气矿数、分矿"
    assert s.step(snap(41.0, supply=(17, 200))) is None
    sentry = unit(5, "SENTRY", (20.0, 20.0), energy=75.0)  # the cast waits for its energy
    kind, words = s.step(snap(240.0, own=[sentry], supply=(40, 200))) or ("", "")
    assert kind == "timing" and words == "侦查：用哨兵的幻象去看科技"


@pytest.mark.parametrize(
    ("race", "who", "caster", "energy"),
    [
        ("protoss", "hallucination", "SENTRY", 75.0),
        ("terran", "scan", "ORBITALCOMMAND", 50.0),
        ("zerg", "changeling", "OVERSEER", 50.0),
    ],
)
def test_a_cast_timing_waits_for_its_casters_energy(
    race: str, who: str, caster: str, energy: float
) -> None:
    raw = [{"who": who, "when": {caster: 1}, "look": "tech", "source": "ours"}]
    s = scout(race, raw)
    fresh = unit(1, caster, (20.0, 20.0), is_structure=caster == "ORBITALCOMMAND", energy=25.0)
    assert s.step(snap(100.0, own=[fresh])) is None  # out, not enough energy
    ready = replace(fresh, energy=energy)
    kind, words = s.step(snap(130.0, own=[ready])) or ("", "")
    assert kind == "timing" and words.endswith("去看科技")


def test_a_timing_with_its_own_words_says_them() -> None:
    raw = [{"who": "overlord", "when": {"time": 20}, "say": "领主去对面分矿", "source": "ours"}]
    s = scout("zerg", raw)
    assert s.step(snap(20.0)) == ("timing", "领主去对面分矿")


# ------------------------------------------------------------ not seen for a while


def nexus(tag: int = 50, pos: tuple[float, float] = (100.0, 100.0)) -> UnitView:
    return building(tag, "NEXUS", pos)


def test_the_stale_reminder_says_what_to_look_with_and_waits_again() -> None:
    s = scout("protoss", raw=[], stale_s=150.0)
    assert s.step(snap(149.0)) is None
    kind, words = s.step(snap(150.0)) or ("", "")
    assert kind == "stale" and words == "很久没看对面了，派一个探机去看一眼"
    assert s.step(snap(200.0)) is None  # said: stale_s again
    s.step(snap(210.0, theirs=[nexus()]))  # seen
    assert s.step(snap(359.0)) is None
    observer = unit(1, "OBSERVER", (60.0, 60.0))
    assert s.step(snap(360.0, own=[observer])) == ("stale", "很久没看对面了，用观察者去看一眼")


@pytest.mark.parametrize(
    ("race", "own", "words"),
    [
        ("terran", [unit(1, "ORBITALCOMMAND", (20.0, 20.0), energy=50.0)], "用扫描"),
        ("terran", [unit(1, "ORBITALCOMMAND", (20.0, 20.0), energy=49.0)], "派一个工程车"),
        ("protoss", [unit(1, "SENTRY", (20.0, 20.0), energy=75.0)], "用哨兵的幻象"),
        ("zerg", [unit(1, "OVERSEER", (20.0, 20.0), energy=50.0)], "用变形虫"),
        ("zerg", [unit(1, "ZERGLING", (20.0, 20.0))], "派一只小狗"),
        ("zerg", [unit(1, "OVERLORD", (20.0, 20.0))], "派一个领主"),
        ("terran", [unit(1, "REAPER", (20.0, 20.0))], "派死神"),
        ("protoss", [unit(1, "ORACLE", (20.0, 20.0))], "派先知"),
        ("protoss", [unit(1, "SENTRY", (20.0, 20.0), energy=50.0)], "派一个探机"),
    ],
)
def test_the_stale_reminder_uses_each_races_lookers(
    race: str, own: list[UnitView], words: str
) -> None:
    s = scout(race, raw=[])
    assert s.step(snap(150.0, own=own)) == ("stale", f"很久没看对面了，{words}去看一眼")


def test_a_timing_said_counts_as_a_look() -> None:
    s = scout("protoss", raw=[RAW[0]], stale_s=150.0)
    assert s.step(snap(100.0, supply=(16, 200))) is not None  # the timing
    assert s.step(snap(200.0, supply=(20, 200))) is None  # 100 s since the look
    assert (s.step(snap(250.0, supply=(20, 200))) or ("",))[0] == "stale"


# ------------------------------------------------------------ the reads


def test_a_proxy_is_read_and_holds_the_plan() -> None:
    s = scout("terran", raw=[])
    rax = building(60, "BARRACKS", (35.0, 30.0))  # nearer our main than theirs
    assert s.step(snap(70.0, theirs=[rax])) == ("proxy", "发现对面的野兵营：可能要早攻，先守")
    assert s.rush_at == 70.0
    assert s.step(snap(71.0, theirs=[rax])) is None


def test_a_building_on_their_side_or_late_is_no_proxy() -> None:
    s = scout("protoss", raw=[])
    assert s.step(snap(70.0, theirs=[building(61, "PYLON", (95.0, 96.0))])) is None
    late = scout("protoss", raw=[])
    assert late.step(snap(400.0, theirs=[building(62, "PYLON", (30.0, 30.0))])) is None
    tumor = scout("zerg", raw=[])
    assert (
        tumor.step(snap(100.0, theirs=[building(63, "CREEPTUMORBURROWED", (30.0, 30.0))])) is None
    )


def test_an_early_natural_is_read_once() -> None:
    s = scout("protoss", raw=[])
    kind, words = s.step(snap(100.0, theirs=[nexus(51, NATURAL)])) or ("", "")
    assert kind == "natural" and words == "对面1:40就开了分矿，不像要早攻，可以按计划压制"
    assert s.step(snap(101.0, theirs=[nexus(51, NATURAL)])) is None


def test_a_natural_first_seen_late_says_nothing_of_when() -> None:
    s = scout("protoss", raw=[], report_settle_s=999.0)
    assert s.step(snap(200.0, theirs=[nexus(51, NATURAL)])) is None
    assert s.natural_at == 200.0


@pytest.mark.parametrize(
    ("race", "buildings", "what"),
    [
        ("terran", ["BARRACKS"] * 3, "三个兵营"),
        ("protoss", ["GATEWAY", "WARPGATE", "GATEWAY"], "三个传送门"),
        ("zerg", ["SPAWNINGPOOL"], "一个血池"),
    ],
)
def test_no_natural_and_much_production_reads_a_rush(
    race: str, buildings: list[str], what: str
) -> None:
    s = scout(race, raw=[])
    main = [building(70 + i, b, (100.0 + i, 95.0)) for i, b in enumerate(buildings)]
    s.step(snap(140.0, theirs=main))
    assert "rush" not in s.reads  # their natural not seen empty after natural_by_s yet
    line = s.step(snap(160.0, sight=Sight(NATURAL)))
    assert line == ("rush", f"对面没开分矿，{what}：可能早期进攻，先守")
    assert s.rush_at == 160.0


def test_little_production_or_a_natural_reads_no_rush() -> None:
    s = scout("terran", raw=[], report_settle_s=999.0)
    s.step(snap(140.0, theirs=[building(80, "BARRACKS", (100.0, 95.0))]))
    assert s.step(snap(160.0, sight=Sight(NATURAL))) is None
    t = scout("terran", raw=[], report_settle_s=999.0)
    rax = [building(81 + i, "BARRACKS", (100.0 + i, 95.0)) for i in range(3)]
    t.step(snap(200.0, theirs=[*rax, building(90, "COMMANDCENTER", NATURAL)]))
    assert "rush" not in t.reads and t.natural_at == 200.0


# ------------------------------------------------------------ the report, the screen


def test_a_look_is_reported_once_it_settles_the_whole_list_when_new_only_is_off() -> None:
    s = scout("terran", raw=[], report_settle_s=3.0, report_new_only=False)
    seen = [
        building(1, "REFINERY", (104.0, 100.0)),
        building(2, "REFINERY", (96.0, 104.0)),
        building(3, "BARRACKS", (100.0, 95.0)),
        building(4, "SUPPLYDEPOT", (98.0, 95.0)),
    ]
    assert s.step(snap(200.0, theirs=seen)) is None
    assert s.step(snap(202.0, theirs=seen)) is None
    line = s.step(snap(203.0, theirs=seen))
    assert line == ("report", "看到了：两个气矿，一个兵营")
    assert s.step(snap(210.0, theirs=seen)) is None  # nothing new
    assert s.screen is not None and s.screen.startswith("SCOUT: seen 0:00 ago")
    assert "gas 2" in s.screen and "1 Barracks" in s.screen
    assert s.screen.isascii()


def test_dead_buildings_are_forgotten() -> None:
    s = scout("terran", raw=[], report_settle_s=999.0)
    s.step(snap(100.0, theirs=[building(1, "REFINERY", (104.0, 100.0))]))
    s.step(snap(101.0, dead=[1]))
    assert not s.seen


def test_the_screen_before_anything_is_seen() -> None:
    s = scout("zerg", raw=[])
    s.step(snap(10.0))
    assert s.screen == "SCOUT: not seen yet"


# ------------------------------------------------------------ only what is new (deviation 294)
# Steven, 2026-12-14: "前面那个发现敌方建筑的播报太烦人了" (runs/20261214-204641: the whole list
# every 60 s, 5:07 to 18:40)


def reports(s: Any, times: dict[float, list[UnitView]], end: float) -> list[tuple[float, str]]:
    """Step `s` every second up to `end`, the buildings of `times` in sight at their time: the
    reports said, (time, words)."""
    out = []
    for t in range(int(min(times)), int(end) + 1):
        line = s.step(snap(float(t), theirs=times.get(float(t), [])))
        if line is not None and line[0] == "report":
            out.append((float(t), line[1]))
    return out


def test_stevens_game_says_each_new_building_type_once_and_nothing_else() -> None:
    """The zerg buildings of runs/20261214-204641, first seen when its reports grew (5:07 their
    natural and pool, then the roach warren, gas, evolution chamber and hydralisk den...; later
    only more of the same, gas and crawlers): seven short lines, the last at 13:03."""
    s = scout("terran", raw=[])
    n = iter(range(100, 200))

    def at(*kinds: str) -> list[UnitView]:
        return [building(next(n), k, (100.0 + i, 95.0)) for i, k in enumerate(kinds)]

    times = {
        307.0: [
            building(1, "HATCHERY", (100.0, 100.0)),
            building(2, "HATCHERY", NATURAL),
            *at("SPAWNINGPOOL"),
        ],
        399.0: at("ROACHWARREN"),
        459.0: at("EXTRACTOR"),
        519.0: at("EXTRACTOR", "EVOLUTIONCHAMBER", "HYDRALISKDEN"),
        579.0: at("INFESTATIONPIT", "SPINECRAWLER"),
        657.0: at("EVOLUTIONCHAMBER", "BANELINGNEST", "SPIRE"),
        720.0: at("LURKERDENMP", "SPORECRAWLER"),
        776.0: at("EXTRACTOR", "EVOLUTIONCHAMBER", "SPORECRAWLER", "ULTRALISKCAVERN"),
        837.0: at("EXTRACTOR", "SPORECRAWLER", "SPORECRAWLER", "SPINECRAWLER", "SPINECRAWLER"),
        900.0: at("ROACHWARREN"),
        984.0: at("ROACHWARREN"),
        1120.0: at("INFESTATIONPIT"),
        1180.0: at("EXTRACTOR", "HYDRALISKDEN", "SPAWNINGPOOL"),
        1252.0: at("SPORECRAWLER", "SPORECRAWLER", "SPINECRAWLER", "SPINECRAWLERUPROOTED"),
    }
    assert reports(s, times, 1300.0) == [
        (310.0, "又开了一个分矿，新发现：血池"),
        (402.0, "新发现：蟑螂巢"),
        (522.0, "新发现：进化腔、刺蛇巢"),
        (582.0, "新发现：感染深渊"),
        (660.0, "新发现：毒爆巢、飞龙塔"),
        (723.0, "新发现：潜伏者巢穴"),
        (783.0, "新发现：雷兽窟"),  # seen at 12:56, 60 s after the last report
    ]
    assert s.screen is not None and s.screen.isascii()
    assert "| new 13:03: Ultraliskcavern" in s.screen and "gas" not in s.screen


def test_gas_supply_static_defense_and_counts_are_never_news() -> None:
    s = scout("terran", raw=[])
    seen = [
        building(1, "REFINERY", (104.0, 100.0)),
        building(2, "SUPPLYDEPOTLOWERED", (98.0, 95.0)),
        building(3, "BUNKER", (96.0, 96.0)),
        building(4, "MISSILETURRET", (97.0, 96.0)),
        building(5, "COMMANDCENTER", (100.0, 100.0)),  # on their start: their main, no base
    ]
    assert reports(s, {200.0: seen}, 270.0) == []
    rax = building(6, "BARRACKS", (100.0, 95.0))
    assert reports(s, {300.0: [rax]}, 310.0) == [(303.0, "新发现：兵营")]
    more = [building(7, "BARRACKSFLYING", (90.0, 80.0)), building(8, "SUPPLYDEPOT", (95.0, 80.0))]
    assert reports(s, {400.0: more}, 480.0) == []  # a second barracks, lifted: a count


def test_a_new_base_is_said_when_their_halls_off_the_start_grow() -> None:
    s = scout("protoss", raw=[])
    third = (60.0, 100.0)
    seen = {
        200.0: [nexus(1, (100.0, 100.0)), nexus(2, NATURAL)],  # seen after natural_by_s
        300.0: [nexus(3, third), nexus(4, (40.0, 100.0))],
        400.0: [building(5, "FORGE", (100.0, 95.0))],
    }
    assert reports(s, seen, 450.0) == [
        (203.0, "又开了一个分矿"),
        (303.0, "又开了两个分矿"),
        (403.0, "新发现：锻炉"),
    ]
    s.step(snap(451.0, dead=[3]))  # their third killed, rebuilt: no more bases than said
    assert reports(s, {500.0: [nexus(6, third)]}, 600.0) == []
    assert reports(s, {700.0: [nexus(7, (40.0, 40.0))]}, 710.0) == [(703.0, "又开了一个分矿")]


def test_a_command_center_floated_to_a_base_is_a_new_base() -> None:
    s = scout("terran", raw=[])
    assert reports(s, {200.0: [building(1, "COMMANDCENTER", (100.0, 100.0))]}, 210.0) == []
    floated = building(1, "COMMANDCENTER", NATURAL)
    assert reports(s, {300.0: [floated]}, 310.0) == [(303.0, "又开了一个分矿")]


def test_the_reads_count_as_said() -> None:
    proxy = scout("terran", raw=[])
    rax = building(60, "BARRACKS", (35.0, 30.0))
    assert (proxy.step(snap(70.0, theirs=[rax])) or ("",))[0] == "proxy"
    assert reports(proxy, {71.0: [rax]}, 140.0) == []  # "发现对面的野兵营": no "新发现: 兵营"
    early = scout("protoss", raw=[])
    assert (early.step(snap(100.0, theirs=[nexus(51, NATURAL)])) or ("",))[0] == "natural"
    assert reports(early, {101.0: [nexus(1, (100.0, 100.0))]}, 170.0) == []
    rush = scout("terran", raw=[])
    main = [building(70 + i, "BARRACKS", (100.0 + i, 95.0)) for i in range(3)]
    rush.step(snap(140.0, theirs=main))
    assert (rush.step(snap(160.0, sight=Sight(NATURAL))) or ("",))[0] == "rush"
    assert reports(rush, {161.0: main}, 230.0) == []
    hatch = scout("zerg", raw=[])
    proxy_hatch = building(61, "HATCHERY", (35.0, 30.0))
    assert (hatch.step(snap(80.0, theirs=[proxy_hatch])) or ("",))[0] == "proxy"
    assert reports(hatch, {81.0: [proxy_hatch]}, 150.0) == []  # no "又开了一个分矿"


def test_what_scout_run_said_counts_as_said() -> None:
    s = scout("zerg", raw=[])
    talking = True
    s.quiet = lambda: talking
    pool = building(1, "SPAWNINGPOOL", (100.0, 95.0))
    assert reports(s, {200.0: [pool]}, 210.0) == []
    talking = False
    assert reports(s, {300.0: [pool, building(2, "ROACHWARREN", (101.0, 95.0))]}, 310.0) == [
        (303.0, "新发现：蟑螂巢")
    ]


def test_only_what_is_new_in_english() -> None:
    from copilot.coach.messages import load_messages
    from copilot.coach.rules import all_unit_names

    s = scout("protoss", raw=[])
    s.messages = load_messages(race="protoss", language="en")
    names = all_unit_names("en")
    s.name_of = lambda t: names.get(t, t)
    seen = [nexus(2, NATURAL), building(3, "GATEWAY", (100.0, 95.0))]
    seen += [building(4, "CYBERNETICSCORE", (101.0, 95.0))]
    assert reports(s, {200.0: seen}, 210.0) == [
        (203.0, "They expanded again: one base, Newly seen: Gateway, Cybernetics Core")
    ]


# ------------------------------------------------------------ the coach


def test_the_coach_says_scouting_and_a_rush_read_holds_the_plan() -> None:
    from fakes import Game

    from copilot.coach.library import choose_build

    build = choose_build("chargearchon", "protoss", "zerg", {})
    assert build is not None and build.scout and build.plan
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": build.path}}))
    coach = game.copilot.coach
    coach.set_map(POINTS)
    assert coach.scout is not None and coach.plan is not None
    out = coach.step(snap(30.0, supply=(14, 23)))
    assert [r.text for r in out if r.rule == "scout"] == ["侦查：派探机去看气矿数、分矿"]
    gates = [building(70 + i, "GATEWAY", (100.0 + i, 95.0)) for i in range(3)]
    coach.step(snap(140.0, theirs=gates))
    out = coach.step(snap(160.0, sight=Sight(NATURAL)))
    assert [r.text for r in out if r.rule == "scout"] == [
        "对面没开分矿，三个传送门：可能早期进攻，先守"
    ]
    assert coach.plan.rush_until == 160.0 + SCOUT.rush_hold_s
    oracle = unit(11, "ORACLE", (30.0, 30.0), is_flying=True)
    coach.step(snap(161.0, own=[oracle]))
    assert coach.plan.phase.posture == "defend"  # the oracle's harass waits: "先守"
    coach.step(snap(160.0 + SCOUT.rush_hold_s + 1.0, own=[oracle]))
    assert coach.plan.phase.posture == "harass"
    assert coach.scout.screen is not None and "RUSH?" in coach.scout.screen


@pytest.mark.parametrize(
    ("race", "worker"), [("terran", "工程车"), ("protoss", "探机"), ("zerg", "工蜂")]
)
def test_the_coach_says_not_seen_for_a_while_in_every_race(race: str, worker: str) -> None:
    """No build: the stale reminder and a read still come through the coach's scout rule."""
    from fakes import Game

    coach = Game(config({"game": {"race": race}})).copilot.coach
    coach.set_map(POINTS)
    out = coach.step(snap(150.0))
    assert [r.text for r in out if r.rule == "scout"] == [f"很久没看对面了，派一个{worker}去看一眼"]
    proxy = building(60, "PYLON", (30.0, 30.0))
    out = coach.step(snap(151.0, theirs=[proxy]))
    assert [r.text for r in out if r.rule == "scout"] == ["发现对面的野水晶塔：可能要早攻，先守"]


def test_the_coach_has_a_scout_without_a_build_but_not_micro_only() -> None:
    from fakes import Game

    game = Game(config({"game": {"race": "zerg"}}))
    assert game.copilot.coach.scout is not None and game.copilot.coach.scout.race == "zerg"
    assert Game(micro_only=True).copilot.coach.scout is None
