"""The bases this map gives us (deviation 313; copilot/coach/map_bases.py). Steven, 2026-12-15,
masscarrier on Simple64 (runs/20261215-204223): the coach said "下一步: 开三矿", "落后了: 开三矿",
"先跳过开三矿", "开四矿", bank_minerals "开分矿" on two bases, and the plan "开三矿了……守三矿" at
5:10 on two bases: "本来就只有两矿, 你怎么让我开三基地、四基地啊? 能把地图的情况考虑进去吗?".
A map with more bases is as before. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import (
    FIELDS,
    Game,
    bases_coach,
    coach_for,
    config,
    hall,
    left,
    snapshot,
    unit,
    write_build,
)

from copilot.coach import rules_build, spend
from copilot.coach.build_tracker import load_build
from copilot.coach.facts import GameFacts
from copilot.coach.map_bases import names_missing, read_map_bases
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.snapshot import BaseInfo, Point, Snapshot

# Simple64 as burnysc2 reads it (runs/20261215-204223's plan targets): a main and a natural a side
MAIN, NATURAL, ENEMY_NATURAL, ENEMY_MAIN = (28.5, 60.5), (62.5, 64.5), (25.5, 23.5), (59.5, 27.5)
SIMPLE64 = (MAIN, NATURAL, ENEMY_NATURAL, ENEMY_MAIN)
# a map with five bases a side (masscarrier takes five): ours round (30, 30), theirs mirrored
START, NAT4 = (30.0, 30.0), (60.0, 60.0)
ENEMY_START = (150.0, 150.0)
FIVE = (START, NAT4, (30.0, 70.0), (70.0, 30.0), (75.0, 75.0))
FIVE = (*FIVE, *((180.0 - x, 180.0 - y) for x, y in FIVE))
HALL = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}
GAS = {"terran": "REFINERY", "protoss": "ASSIMILATOR", "zerg": "EXTRACTOR"}
BUILD = "builds/protoss/masscarrier.yaml"


def geysers(spots: tuple[Point, ...]) -> dict[int, Point]:
    """Two geysers 7 from each base, as on the ladder maps."""
    out: dict[int, Point] = {}
    for i, (x, y) in enumerate(spots):
        out[1000 + 2 * i], out[1001 + 2 * i] = (x + 7.0, y), (x - 7.0, y + 1.0)
    return out


def on_map(
    s: Snapshot, spots: tuple[Point, ...] = SIMPLE64, start: Point = MAIN, enemy: Point = ENEMY_MAIN
) -> Snapshot:
    return replace(
        s,
        expansions=spots,
        base=BaseInfo(start, None, None),
        enemy_starts=(enemy,),
        geysers=geysers(spots),
    )


def five(s: Snapshot) -> Snapshot:
    return on_map(s, FIVE, START, ENEMY_START)


def halls(race: str, *at: Point, progress: float = 1.0) -> list[Any]:
    return [hall(100 + i, p, name=HALL[race], progress=progress) for i, p in enumerate(at)]


def game(race: str, own: list[Any], t: float, supply: float = 12, **kw: Any) -> Snapshot:
    return snapshot(own, loop=round(t * 22.4), time=t, supply=(supply, 200), **kw)


def lines(coach: Coach, s: Snapshot) -> list[str]:
    return [r.text for r in coach.step(s, "auto", "auto")]


# ---------------------------------------------------------------- the map's bases


def test_simple64_gives_two_bases_a_bigger_map_five() -> None:
    s = game("protoss", halls("protoss", MAIN), 0.0)
    bases = read_map_bases(on_map(s))
    assert bases is not None and (bases.ours, bases.geysers) == (2, 4)
    assert bases.spots == (MAIN, NATURAL)  # the enemy's natural is nearer their start
    bases = read_map_bases(five(s))
    assert bases is not None and (bases.ours, bases.geysers) == (5, 10)
    assert read_map_bases(s) is None  # a snapshot without the map's bases: not known
    taken = replace(on_map(s), enemy_halls=(NATURAL,))  # held by the enemy at the start
    assert read_map_bases(taken) == replace(bases, ours=1, geysers=2, spots=(MAIN,))
    four = read_map_bases(replace(five(s), enemy_halls=((75.0, 75.0),)))
    assert four is not None and four.ours == 4  # one held by the enemy at the start


def test_the_words_for_a_base_the_map_lacks() -> None:
    zh = load_messages(race="protoss").reminders
    words = {n: zh[f"map_base_{n}"] for n in range(3, 9)}
    missing = names_missing(words, 2)
    assert missing("开三矿了，光子炮守三矿") and missing("四矿光子炮") and missing("开五矿")
    assert not missing("开分矿") and not missing("第二个气矿") and not missing("先守分矿")
    assert not names_missing(words, 4)("开四矿") and names_missing(words, 4)("开五矿")
    en = load_messages(race="protoss", language="en").reminders
    assert names_missing({n: en[f"map_base_{n}"].lower() for n in range(3, 9)}, 2)(
        "The third is up: hold it"
    )


# ---------------------------------------------------------------- the build's steps


def test_masscarrier_on_simple64_skips_the_third_and_later_nexus_silently() -> None:
    coach = coach_for("protoss", load_build(BUILD))
    said = lines(coach, on_map(game("protoss", halls("protoss", MAIN), 0.0)))
    line = "这张图只有两个矿，后面的开矿步骤跳过，钱多了就多造兵和科技"
    assert said[:1] == [line]  # first, at the start, once
    assert coach.make_line == "Map: 2 bases for us, more skipped"  # on screen, ASCII
    tracker = coach.tracker
    assert tracker is not None
    steps = tracker.order.steps
    skipped = sorted(coach._off_map)
    nexus = [s.index for s in steps if s.item == "NEXUS"]
    gas = [s.index for s in steps if s.item == "ASSIMILATOR"]
    assert nexus[1:] == [i for i in skipped if steps[i].item == "NEXUS"]  # all but the natural
    assert gas[4:] == [i for i in skipped if steps[i].item == "ASSIMILATOR"]  # four geysers
    assert [steps[i].say for i in (24, 25, 37, 39)] == [
        "护盾充能器",
        "光子炮",
        "光子炮",
        "护盾充能器",
    ]
    kept = [s.say for s in steps if s.index not in coach._off_map]
    assert not any("三矿" in say or "四矿" in say or "五矿" in say for say in kept)
    assert [s for s in coach.build_summary()["not_on_map"]] == [steps[i].label for i in skipped]
    # the build goes on past them: never current, never a line
    skip = rules_build.skipper(coach, True)  # the pipeline's peek (auto_step) reads the same
    assert all(skip(steps[i]) for i in skipped) and not skip(steps[3])
    record = coach.map_record
    assert record is not None and record["bases"] == 2 and "22 NEXUS" in record["off_map"]
    assert lines(coach, on_map(game("protoss", halls("protoss", MAIN), 100.0))).count(line) == 0


def test_every_race_on_a_two_base_map(tmp_path: Path) -> None:
    for race in ("terran", "protoss", "zerg"):
        h, g = HALL[race], GAS[race]
        build = write_build(
            tmp_path,
            race,
            f"  - {{ supply: 13, item: {h}, say: 开分矿, label: Expand }}\n"
            + "".join(f"  - {{ supply: 13, item: {g}, say: 气矿, label: Gas }}\n" for _ in range(5))
            + f"  - {{ supply: 14, item: {h}, say: 开三矿, label: Third }}\n"
            f"  - {{ supply: 14, item: {h}, say: 开四矿, label: Fourth }}\n",
        )
        coach = coach_for(race, build)
        said = lines(coach, on_map(game(race, halls(race, MAIN), 0.0)))
        assert said == [
            load_messages(race=race).reminder("map_bases").format(count="两"),
            "下一步：开分矿",
        ]
        assert sorted(coach._off_map) == [5, 6, 7]  # the fifth gas, the third and fourth base
        own = [
            *halls(race, MAIN, NATURAL),
            *(unit(200 + i, g, is_structure=True) for i in range(4)),
        ]
        coach.step(on_map(game(race, own, 10.0, supply=14)), "auto", "auto")
        assert coach.status is not None and coach.status.current is None  # the build is done
        assert coach._completed == [] or all(s.index < 5 for s in coach._completed)


def test_a_map_with_more_bases_is_as_before() -> None:
    plain = coach_for("protoss", load_build(BUILD))
    coach = coach_for("protoss", load_build(BUILD))
    assert lines(coach, five(game("protoss", halls("protoss", START), 0.0))) == []
    assert coach.map_bases is not None and coach.map_bases.ours == 5
    assert coach._off_map == frozenset()
    assert coach.tracker is not None and plain.tracker is not None
    assert coach.tracker.order.steps == plain.tracker.order.steps  # "四矿光子炮" says it
    assert coach.plan is not None and plain.plan is not None
    assert coach.plan.phases == plain.plan.phases


def test_switched_off_as_before() -> None:
    off = {"map_bases": {"enabled": False}}
    coach = coach_for("protoss", load_build(BUILD), off)
    assert lines(coach, on_map(game("protoss", halls("protoss", MAIN), 0.0))) == []
    assert coach.map_bases is None and coach._off_map == frozenset()
    plain = coach_for("protoss", load_build(BUILD))
    assert coach.plan is not None and plain.plan is not None
    assert coach.plan.phases == plain.plan.phases


# ---------------------------------------------------------------- the plan


def test_masscarrier_plan_follows_our_two_bases() -> None:
    """Steven's 5:10 line, "开三矿了, 光子炮、护盾充能器和航母守三矿: 主力守三矿" on two bases: the
    phase is the one before it again (hold the natural), so it is passed; the attack goes to
    their natural (the map's third from our main is theirs)."""
    coach = coach_for("protoss", load_build(BUILD))
    coach.step(on_map(game("protoss", halls("protoss", MAIN), 0.0)), "auto", "auto")
    plan = coach.plan
    assert plan is not None
    assert [p.label for p in plan.phases] == ["Hold the natural", "Carrier fleet push"]
    assert [q.target for p in plan.phases for q in p.squads] == ["our_natural", "enemy_natural"]
    words = " ".join(plan.phase_words(p) for p in plan.phases)
    assert "三矿" not in words and "对面分矿" in words


def test_a_phase_waiting_for_a_third_base_is_passed() -> None:
    """pvtcarrier's "开三矿了……守三矿" waits for three nexuses: never on Simple64."""
    plain = coach_for("protoss", load_build("builds/protoss/pvtcarrier.yaml"))
    coach = coach_for("protoss", load_build("builds/protoss/pvtcarrier.yaml"))
    coach.step(on_map(game("protoss", halls("protoss", MAIN), 0.0)), "auto", "auto")
    assert coach.plan is not None and plain.plan is not None
    gone = [
        p.label for p in plain.plan.phases if p.label not in {q.label for q in coach.plan.phases}
    ]
    assert gone == ["Hold the third"]
    assert not any("三矿" in coach.plan.phase_words(p) for p in coach.plan.phases)


def test_a_phase_naming_a_missing_base_says_its_posture(tmp_path: Path) -> None:
    """A phase about the third that is not the one before it again: its posture and squads."""
    build = write_build(
        tmp_path,
        "protoss",
        "  - { supply: 13, item: NEXUS, say: 开分矿, label: Nexus }\n"
        "  - { supply: 14, item: NEXUS, say: 开三矿, label: Nexus }\n"
        "plan:\n"
        "  - posture: defend\n"
        "    label: Home\n"
        "    say: 守家\n"
        "    squads: [{ name: main, units: rest, target: our_main }]\n"
        "  - posture: defend\n"
        "    when: { time: '1:00' }\n"
        "    label: Hold the third\n"
        "    say: 开三矿了，守三矿\n"
        "    squads: [{ name: main, units: rest, target: our_third, say: 主力去三矿 }]\n",
    )
    coach = coach_for("protoss", build)
    coach.step(on_map(game("protoss", halls("protoss", MAIN), 0.0)), "auto", "auto")
    assert coach.plan is not None
    phase = coach.plan.phases[1]
    assert phase.label == "Defend (2 bases here)" and phase.squads[0].target == "our_natural"
    words = coach.plan.phase_words(phase)
    assert "三矿" not in words and "分矿" in words


# ---------------------------------------------------------------- bank_minerals, expand_soon


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_bank_minerals_no_expand_with_every_base_of_the_map_held(race: str, tmp_path: Path) -> None:
    build = write_build(tmp_path, race, "  - { supply: 200, item: " + GAS[race] + ", say: 气 }\n")
    facts = GameFacts(costs={HALL[race]: (300, 0), "HATCHERY": (300, 0)})

    def expand(spots: tuple[Point, ...], at: tuple[Point, ...], start: Point, enemy: Point) -> bool:
        coach = coach_for(race, build, facts=facts)
        worker = coach.race.worker if coach.race is not None else "SCV"
        n = coach.cfg.worker_idle.max_workers
        own = [*halls(race, *at), *(unit(300 + i, worker) for i in range(n))]
        s = on_map(game(race, own, 0.0, minerals=2000), spots, start, enemy)
        coach.step(s, "auto", "auto")
        return [a.key for a in spend.expand(coach, s)] == ["expand"]

    assert not expand(SIMPLE64, (MAIN, NATURAL), MAIN, ENEMY_MAIN)  # Steven's game
    assert expand(SIMPLE64, (MAIN,), MAIN, ENEMY_MAIN)  # the natural to take
    assert expand(FIVE, (START, NAT4), START, ENEMY_START)  # two more to take


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_expand_soon_quiet_with_every_base_of_the_map_held(race: str) -> None:
    """The main running low (runs/20261215-204223 at 7:49: "主矿快挖完了, 该开分矿了" with two
    nexuses on Simple64): nowhere to go."""
    spots = ((30.0, 30.0), (60.0, 60.0), (110.0, 110.0), (90.0, 90.0))  # fakes' FIELDS round
    many = (*spots, (30.0, 90.0), (90.0, 30.0))  # two more of ours to take

    def low(at: tuple[Point, ...], bases: tuple[Point, ...]) -> list[str]:
        coach = bases_coach(race)
        out: list[str] = []
        for t, contents in ((1.0, left(1500)), (2.0, left(500, 1500))):
            own = [hall(100 + i, p, 16, name=HALL[race]) for i, p in enumerate(at)]
            s = game(race, own, t, mineral_fields=FIELDS, mineral_left=contents)
            s = on_map(s, bases, (30.0, 30.0), (110.0, 110.0))
            out += [r.rule for r in coach.step(s, "auto", "auto") if r.rule == "expand_soon"]
        return out

    assert low(((30.0, 30.0), (60.0, 60.0)), spots) == []  # both of the map's bases held
    assert low(((30.0, 30.0),), spots) == ["expand_soon"]  # the natural free
    assert low(((30.0, 30.0), (60.0, 60.0)), many) == ["expand_soon"]  # a bigger map


# ---------------------------------------------------------------- the pipeline


def test_the_game_logs_the_maps_bases_and_auto_step_skips_the_third() -> None:
    """The `map_bases` event once; the build step auto_step would make (the pipeline's peek)
    is never one the map does not give."""
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": "masscarrier"}}))
    game.extra = dict(
        expansions=SIMPLE64,
        base=BaseInfo(MAIN, None, None),
        enemy_starts=(ENEMY_MAIN,),
        geysers=geysers(SIMPLE64),
    )
    game.add(hall(100, MAIN, name="NEXUS"), hall(101, NATURAL, name="NEXUS"))
    game.supply = (66, 100)
    for _ in range(3):
        game.tick()
        game.loop += 30
    events = game.telemetry.of("map_bases")
    assert len(events) == 1 and events[0]["bases"] == 2 and "22 NEXUS" in events[0]["off_map"]
    step = game.copilot._build_step()  # what auto_step reads
    off = game.copilot.coach._off_map
    assert step is not None and step.index not in off
    assert not any(e["index"] in off for e in game.telemetry.of("build_step"))
    assert [x for x, _ in game.speaker.lines if x.startswith("这张图")] == [
        "这张图只有两个矿，后面的开矿步骤跳过，钱多了就多造兵和科技"
    ]
    assert not any("三矿" in x or "四矿" in x for x, _ in game.speaker.lines)
