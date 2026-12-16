"""The coach (section 8, Phase 3): each rule, cooldowns and priorities, Steven's requirements
(supply quiet on auto, hotkeys with "next"), the build tracker and build files, the pipeline
wiring (!coach, telemetry), and the G3 summary lines. No SC2: GameFacts are written by hand with
the real ability ids from burnysc2."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from fakes import Game, unit
from fakes import config as cached_config
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder, BuildStep, load_build, parse_time
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, Reminder
from copilot.coach.voice import full_text
from copilot.config import with_overrides
from copilot.pipeline import chat_line
from copilot.races import get_race
from copilot.snapshot import OrderView, Snapshot, UnitView
from copilot.telemetry.summary import RunStats, format_summary

CFG = cached_config()  # fakes' copy: the yaml is read once for the whole run
TERRAN = get_race("terran")
MSG = load_messages(race="terran")


def idle_line(building: str, unit: str) -> str:
    """idle_production's words for this building and unit (the message files)."""
    template = MSG.reminder("idle_production")
    return template.format(name=MSG.unit_name(building), unit=MSG.unit_name(unit))


def step_line(say: str, key: str = "build_next") -> str:
    """build_next / build_behind for a step that says `say` (the frozen build's words)."""
    return MSG.build_line(key, say)


# a frozen copy of the 211 build: changing the shipped build must not break these tests
EXAMPLE = Path(__file__).resolve().parent / "data" / "build_211.yaml"

BUILD_DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
BUILD_BARRACKS = AbilityId.TERRANBUILD_BARRACKS.value
TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
TRAIN_MARINE = AbilityId.BARRACKSTRAIN_MARINE.value
ORBITAL = AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND.value
STIM = AbilityId.BARRACKSTECHLABRESEARCH_STIMPACK.value
FACTS = GameFacts(
    creation={
        "SUPPLYDEPOT": BUILD_DEPOT,
        "BARRACKS": BUILD_BARRACKS,
        "SCV": TRAIN_SCV,
        "MARINE": TRAIN_MARINE,
        "ORBITALCOMMAND": ORBITAL,
    },
    research={"STIMPACK": STIM},
    costs={"MARINE": (50, 0), "SCV": (50, 0), "HELLION": (100, 0), "WIDOWMINE": (75, 25)},
)


def snap(
    own: Iterable[UnitView] = (),
    t: float = 10.0,
    minerals: int = 0,
    vespene: int = 0,
    supply: tuple[float, float] = (12, 23),  # 11 left: no supply line unless a test wants one
    upgrades: Iterable[str] = (),
) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=minerals,
        vespene=vespene,
        supply_used=supply[0],
        supply_cap=supply[1],
        upgrades=frozenset(upgrades),
    )


def structure(tag: int, type_name: str, progress: float = 1.0, **kw: Any) -> UnitView:
    return unit(tag, type_name, is_structure=True, build_progress=progress, **kw)


def scvs(n: int, start: int = 1, orders: tuple[OrderView, ...] = ()) -> list[UnitView]:
    return [unit(start + i, "SCV", orders=orders) for i in range(n)]


def busy_cc(tag: int = 100) -> UnitView:
    return structure(tag, "COMMANDCENTER", orders=(OrderView(TRAIN_SCV),))


def make_coach(changes: dict[str, Any] | None = None, build: BuildOrder | None = None) -> Coach:
    cfg = with_overrides(CFG, {"coach": changes}) if changes else CFG
    return Coach(cfg.coach, MSG, TERRAN, cfg.race, FACTS, build)


def fired(coach: Coach, s: Snapshot, mode: str = "remind") -> list[str]:
    return [r.rule for r in coach.step(s, mode)]


# ---------------------------------------------------------------- supply (and Steven's "auto")


def test_supply_soon_and_blocked_speak_unless_auto_supply_is_on_auto() -> None:
    base = [busy_cc(), *scvs(12)]
    assert fired(make_coach(), snap(base, supply=(13, 15)), "auto") == []
    assert fired(make_coach(), snap(base, supply=(15, 15)), "auto") == []
    for mode in ("remind", "off"):
        assert fired(make_coach(), snap(base, supply=(13, 15)), mode) == ["supply_soon"]
        assert fired(make_coach(), snap(base, supply=(15, 15)), mode) == ["supply_blocked"]
    line = make_coach().step(snap(base, supply=(15, 15)), "off")
    assert line == [Reminder("supply_blocked", MSG.reminder("supply_blocked"), 90)]


def test_supply_soon_thresholds_and_a_depot_on_the_way() -> None:
    base = [busy_cc(), *scvs(12)]
    assert fired(make_coach(), snap(base, supply=(11, 15))) == []  # 4 left > 3
    assert fired(make_coach(), snap(base, supply=(12, 15))) == ["supply_soon"]
    assert fired(make_coach(), snap(base, supply=(25, 31))) == ["supply_soon"]  # later: 6
    assert fired(make_coach(), snap(base, supply=(24, 31))) == []
    assert fired(make_coach(), snap(base, supply=(199, 200))) == []  # at the cap: nothing
    building = structure(200, "SUPPLYDEPOT", progress=0.3)
    assert fired(make_coach(), snap([*base, building], supply=(13, 15))) == []
    walking = unit(50, "SCV", orders=(OrderView(BUILD_DEPOT, target_point=(40.0, 40.0)),))
    assert fired(make_coach(), snap([*base, walking], supply=(13, 15))) == []
    morphing_egg = unit(60, "EGG", orders=(OrderView(AbilityId.LARVATRAIN_OVERLORD.value),))
    assert fired(make_coach(), snap([*base, morphing_egg], supply=(13, 15))) == ["supply_soon"]


def test_cooldowns_and_the_half_second_interval() -> None:
    coach = make_coach()
    base = [busy_cc(), *scvs(12)]
    assert fired(coach, snap(base, t=10.0, supply=(13, 15))) == ["supply_soon"]
    assert fired(coach, snap(base, t=10.2, supply=(15, 15))) == []  # inside interval_s
    assert fired(coach, snap(base, t=10.6, supply=(15, 15))) == ["supply_blocked"]
    assert fired(coach, snap(base, t=13.0, supply=(15, 15))) == []  # blocked: 5 s
    assert fired(coach, snap(base, t=15.0, supply=(13, 15))) == []  # supply_soon: 8 s
    assert fired(coach, snap(base, t=15.7, supply=(15, 15))) == ["supply_blocked"]
    assert fired(coach, snap(base, t=18.0, supply=(13, 15))) == ["supply_soon"]


def test_priorities_come_out_highest_first() -> None:
    coach = make_coach()
    rax = structure(300, "BARRACKS")
    coach.step(snap([busy_cc(), rax], t=1.0, minerals=700, supply=(10, 15)), "remind")
    out = coach.step(snap([busy_cc(), rax], t=10.0, minerals=700, supply=(14, 15)), "remind")
    # bank_minerals is quiet while a production building is idle: idle_production says what to
    # spend on (2026-11-27, copilot/coach/spend.py)
    assert [r.rule for r in out] == ["supply_soon", "idle_production"]
    assert [r.priority for r in out] == [70, 50]


# ---------------------------------------------------------------- idle production / workers


def test_idle_production_after_three_seconds_when_a_unit_is_affordable() -> None:
    coach = make_coach()
    rax = structure(300, "BARRACKS")
    base = [busy_cc(), rax]
    assert fired(coach, snap(base, t=1.0, minerals=60)) == []  # idle just now
    assert fired(coach, snap(base, t=3.5, minerals=60)) == []
    line = coach.step(snap(base, t=4.1, minerals=60), "auto")
    assert line == [Reminder("idle_production", idle_line("BARRACKS", "MARINE"), 50, "A")]
    other = make_coach()
    other.step(snap(base, t=1.0, minerals=40))
    assert fired(other, snap(base, t=5.0, minerals=40)) == []  # a marine is 50


def test_idle_production_skips_busy_flying_unfinished_and_blocked() -> None:
    def after_wait(units: list[UnitView], supply: tuple[float, float] = (12, 15)) -> list[str]:
        coach = make_coach()
        coach.step(snap(units, t=1.0, minerals=500, supply=supply), "auto")
        return fired(coach, snap(units, t=5.0, minerals=500, supply=supply), "auto")

    cc = busy_cc()
    training = structure(300, "BARRACKS", orders=(OrderView(TRAIN_MARINE),))
    assert after_wait([cc, training]) == []
    assert after_wait([cc, structure(300, "BARRACKSFLYING", is_flying=True)]) == []
    assert after_wait([cc, structure(300, "BARRACKS", progress=0.5)]) == []
    assert after_wait([cc, structure(300, "BARRACKS")], supply=(15, 15)) == []
    assert after_wait([cc, structure(301, "FACTORY")]) == ["idle_production"]


def test_idle_production_names_the_building_idle_longest() -> None:
    coach = make_coach()
    factory = structure(301, "FACTORY")
    coach.step(snap([busy_cc(), factory], t=1.0, minerals=500), "auto")
    out = coach.step(snap([busy_cc(), factory, structure(300, "BARRACKS")], t=4.5, minerals=500))
    said = [r.said for r in out if r.rule == "idle_production"]
    assert said == [full_text(idle_line("FACTORY", "HELLION"), "E")]


def test_worker_idle_until_the_target() -> None:
    def after_wait(units: list[UnitView], minerals: int = 100) -> list[str]:
        coach = make_coach()
        coach.step(snap(units, t=1.0, minerals=minerals), "auto")
        return fired(coach, snap(units, t=5.0, minerals=minerals), "auto")

    idle_cc = structure(100, "COMMANDCENTER")
    assert after_wait([idle_cc, *scvs(15)]) == ["worker_idle"]
    assert after_wait([idle_cc, *scvs(16)]) == []  # 16 per base
    refinery = structure(400, "REFINERY")
    assert after_wait([idle_cc, refinery, *scvs(18)]) == ["worker_idle"]  # + 3 per gas
    assert after_wait([idle_cc, *scvs(12)], minerals=40) == []  # an SCV is 50
    assert after_wait([busy_cc(), *scvs(12)]) == []
    orbital = structure(100, "ORBITALCOMMAND")
    assert after_wait([orbital, *scvs(12)]) == ["worker_idle"]
    many = [structure(100 + i, "COMMANDCENTER") for i in range(5)]
    assert after_wait([*many, *scvs(70)]) == []  # 70 at most


def test_bank_minerals_after_five_seconds_over_600() -> None:
    coach = make_coach()
    base = [busy_cc()]
    assert fired(coach, snap(base, t=1.0, minerals=700)) == []
    assert fired(coach, snap(base, t=4.0, minerals=700)) == []
    assert fired(coach, snap(base, t=6.0, minerals=700)) == ["bank_minerals"]
    again = make_coach()
    again.step(snap(base, t=1.0, minerals=700))
    again.step(snap(base, t=3.0, minerals=500))  # spent: the clock restarts
    assert fired(again, snap(base, t=6.5, minerals=700)) == []
    assert fired(again, snap(base, t=11.6, minerals=700)) == ["bank_minerals"]


def test_energy_ready_for_a_caster() -> None:
    """The rule, with the orbital as a caster again (the shipped Terran config has none: its
    energy is auto_mule's and auto_scan's, 2026-11-26)."""
    orbital = structure(100, "ORBITALCOMMAND", orders=(OrderView(TRAIN_SCV),), energy=50.0)
    assert fired(make_coach(), snap([orbital]), "auto") == []  # casters: {}
    cfg = with_overrides(CFG, {"races": {"terran": {"casters": {"ORBITALCOMMAND": 50}}}})

    def caster_coach() -> Coach:
        return Coach(cfg.coach, MSG, TERRAN, cfg.race, FACTS)

    out = caster_coach().step(snap([orbital]), "auto")
    assert out == [Reminder("energy_ready", MSG.energy_line("ORBITALCOMMAND"), 50)]
    low = structure(100, "ORBITALCOMMAND", orders=(OrderView(TRAIN_SCV),), energy=49.0)
    assert fired(caster_coach(), snap([low]), "auto") == []


def test_a_rule_can_be_turned_off_and_the_coach_switch_silences_all() -> None:
    off = make_coach({"bank_minerals": {"enabled": False}})
    off.step(snap([busy_cc()], t=1.0, minerals=700))
    assert fired(off, snap([busy_cc()], t=7.0, minerals=700)) == []
    coach = make_coach()
    coach.enabled = False
    assert fired(coach, snap([busy_cc()], supply=(15, 15))) == []


# ---------------------------------------------------------------- the build order


def opening(units: Iterable[UnitView] = ()) -> list[UnitView]:
    return [busy_cc(), *scvs(12), *units]


def test_example_build_loads_and_counts_steps() -> None:
    build = load_build(EXAMPLE)
    assert build.race == "terran" and len(build.steps) == 16
    first = build.steps[0]
    assert (first.item, first.kind, first.supply, first.count) == ("SUPPLYDEPOT", "unit", 14, 1)
    assert build.steps[5].item == "SUPPLYDEPOT" and build.steps[5].count == 2
    assert build.steps[4].time_s == 105.0 and build.steps[4].when() == "@1:45"
    assert {"STIMPACK", "TERRANINFANTRYWEAPONSLEVEL1", "SHIELDWALL"} == build.upgrade_items()
    assert all(s.label.isascii() for s in build.steps)
    assert set(build.unit_items()) <= set(CFG.race.hotkeys)  # every step has its hotkey


def test_build_next_says_the_step_and_its_hotkeys_once() -> None:
    coach = make_coach(build=load_build(EXAMPLE))
    out = coach.step(snap(opening(), t=1.0, supply=(12, 15)), "remind")
    assert Reminder("build_next", step_line("补给站"), 50, "B S") in out
    assert coach.next_line == "Next: Supply Depot [B S] @14"
    assert "build_next" not in fired(coach, snap(opening(), t=2.0, supply=(12, 15)))


def test_a_step_is_done_when_the_scv_has_the_order_and_the_next_one_is_announced() -> None:
    coach = make_coach(build=load_build(EXAMPLE))
    coach.step(snap(opening(), t=1.0, supply=(12, 15)), "remind")
    walking = unit(50, "SCV", orders=(OrderView(BUILD_DEPOT, target_point=(40.0, 40.0)),))
    out = coach.step(snap(opening([walking]), t=2.0, supply=(14, 15)), "remind")
    assert [s.item for s in coach.drain_completed()] == ["SUPPLYDEPOT"]
    assert [r.said for r in out if r.rule == "build_next"] == [full_text(step_line("兵营"), "B B")]
    assert coach.next_line == "Next: Barracks [B B] @16"


def test_depot_steps_are_left_to_auto_supply_on_auto() -> None:
    coach = make_coach(build=load_build(EXAMPLE))
    out = coach.step(snap(opening(), t=1.0, supply=(14, 15)), "auto")
    assert [r.said for r in out if r.rule == "build_next"] == [full_text(step_line("兵营"), "B B")]
    assert [s.item for s in coach.drain_completed()] == ["SUPPLYDEPOT", "SUPPLYDEPOT"]


def test_build_behind_after_fifteen_seconds_due() -> None:
    coach = make_coach(build=load_build(EXAMPLE))
    depot = structure(200, "SUPPLYDEPOT")
    units = opening([depot])
    coach.step(snap(units, t=40.0, supply=(16, 23)), "auto")  # barracks due from 40 s
    assert "build_behind" not in fired(coach, snap(units, t=54.0, supply=(16, 23)), "auto")
    out = coach.step(snap(units, t=55.5, supply=(16, 23)), "auto")
    assert Reminder("build_behind", step_line("兵营", "build_behind"), 80, "B B") in out
    assert coach.next_line == "Next: Barracks [B B] @16  BEHIND"
    assert "build_behind" not in fired(coach, snap(units, t=60.0, supply=(16, 23)), "auto")


def test_an_upgrade_is_done_once_research_starts() -> None:
    build = BuildOrder(
        "t",
        "terran",
        (
            BuildStep(0, "STIMPACK", "upgrade", "兴奋剂", "Stimpack", supply=10),
            BuildStep(1, "MARINE", "unit", "陆战队", "Marine", supply=10),
        ),
    )
    coach = make_coach(build=build)
    out = coach.step(snap(opening(), t=1.0), "auto")
    assert [r.said for r in out if r.rule == "build_next"] == [full_text(step_line("兴奋剂"), "T")]
    lab = structure(301, "BARRACKSTECHLAB", orders=(OrderView(STIM),))
    coach.step(snap(opening([lab]), t=2.0), "auto")
    assert [s.item for s in coach.drain_completed()] == ["STIMPACK"]
    researched = make_coach(build=build)
    researched.step(snap(opening(), t=1.0, upgrades=["STIMPACK"]), "auto")
    assert [s.item for s in researched.drain_completed()] == ["STIMPACK"]
    # no tech lab to research it at: not behind (Steven, 2026-11-24: counted from when it
    # can be done); with a finished one, behind_s after that
    waiting = make_coach(build=build)
    waiting.step(snap(opening(), t=1.0), "auto")
    late = waiting.step(snap(opening(), t=17.0), "auto")
    assert [r.said for r in late if r.rule == "build_behind"] == []
    idle_lab = structure(301, "BARRACKSTECHLAB")
    behind = make_coach(build=build)
    behind.step(snap(opening([idle_lab]), t=1.0), "auto")
    late = behind.step(snap(opening([idle_lab]), t=17.0), "auto")
    behind_line = full_text(step_line("兴奋剂", "build_behind"), "T")
    assert [r.said for r in late if r.rule == "build_behind"] == [behind_line]
    assert [r.shown_keys for r in late if r.rule == "build_behind"] == ["Barracks Tech Lab: T"]


def test_the_expansion_counts_a_cc_that_became_an_orbital() -> None:
    build = BuildOrder(
        "t",
        "terran",
        (
            BuildStep(0, "ORBITALCOMMAND", "unit", "升轨道", "Orbital", supply=10),
            BuildStep(1, "COMMANDCENTER", "unit", "开分矿", "CC", time_s=60.0),
        ),
    )
    coach = make_coach(build=build)
    coach.step(snap([structure(100, "COMMANDCENTER"), *scvs(12)], t=1.0), "auto")
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "ORBITALCOMMAND"
    morphing = structure(100, "COMMANDCENTER", orders=(OrderView(ORBITAL),))
    coach.step(snap([morphing, *scvs(12)], t=2.0), "auto")
    assert [s.item for s in coach.drain_completed()] == ["ORBITALCOMMAND"]
    orbital = structure(100, "ORBITALCOMMAND")
    coach.step(snap([orbital, *scvs(12)], t=3.0), "auto")
    assert coach.status.current is not None and coach.status.current.item == "COMMANDCENTER"
    new_cc = structure(101, "COMMANDCENTER", progress=0.1)
    coach.step(snap([orbital, new_cc, *scvs(12)], t=4.0), "auto")
    assert [s.item for s in coach.drain_completed()] == ["COMMANDCENTER"]
    assert coach.next_line == "Build done"


def test_one_scv_building_a_depot_is_one_depot_not_two() -> None:
    build = BuildOrder(
        "t",
        "terran",
        (
            BuildStep(0, "SUPPLYDEPOT", "unit", "补给站", "Depot", supply=10, count=1),
            BuildStep(1, "SUPPLYDEPOT", "unit", "补给站", "Depot", supply=10, count=2),
        ),
    )
    coach = make_coach(build=build)
    coach.step(snap([busy_cc()], t=0.5), "remind")  # the start: no depot
    building = unit(50, "SCV", orders=(OrderView(BUILD_DEPOT, target_point=(40.0, 40.0)),))
    half = structure(200, "SUPPLYDEPOT", progress=0.4)
    coach.step(snap([busy_cc(), building, half], t=1.0), "remind")
    assert [s.index for s in coach.drain_completed()] == [0]
    second = unit(51, "SCV", orders=(OrderView(BUILD_DEPOT, target_point=(44.0, 40.0)),))
    coach.step(snap([busy_cc(), building, half, second], t=2.0), "remind")
    assert [s.index for s in coach.drain_completed()] == [1]


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"supply": 14, "item": "SUPPLYDEPO", "say": "x"}, "not a UnitTypeId or UpgradeId"),
        ({"supply": 14, "time": "1:00", "item": "BARRACKS", "say": "x"}, "exactly one"),
        ({"item": "BARRACKS", "say": "x"}, "exactly one"),
        ({"supply": 14, "item": "BARRACKS"}, "say"),
        ({"supply": 14, "item": "BARRACKS", "say": "x", "label": "兵营"}, "ASCII"),
        ({"time": "1h", "item": "BARRACKS", "say": "x"}, "game time"),
        ({"supply": 14, "item": "BARRACKS", "say": "x", "wait": 1}, "unknown keys"),
    ],
)
def test_build_files_are_checked_when_they_load(
    tmp_path: Path, step: dict[str, Any], message: str
) -> None:
    import yaml

    path = tmp_path / "b.yaml"
    path.write_text(
        yaml.safe_dump({"race": "terran", "steps": [step]}, allow_unicode=True), encoding="utf-8"
    )
    with pytest.raises(ValueError, match=message):
        load_build(path)


def test_parse_time() -> None:
    assert parse_time("1:45") == 105.0 and parse_time(90) == 90.0
    with pytest.raises(ValueError):
        parse_time(True)


# ---------------------------------------------------------------- the pipeline


def test_pipeline_sends_coach_lines_to_the_voice_with_their_priority_and_logs_them() -> None:
    game = Game(config({"macro": {"auto_supply": {"mode": "remind"}}}))
    game.add(unit(100, "COMMANDCENTER", is_structure=True, orders=(OrderView(TRAIN_SCV),)))
    game.supply = (15, 15)
    game.tick()
    assert (MSG.reminder("supply_blocked"), False) in game.speaker.lines
    assert 90 in game.speaker.priorities
    logged = [(e["rule"], e["spoken"], e["why"]) for e in game.telemetry.of("coach")]
    assert ("supply_blocked", True, "started") in logged


def test_chat_coach_off_and_on_and_status() -> None:
    game = Game(config({"macro": {"auto_supply": {"mode": "remind"}}}))
    game.add(unit(100, "COMMANDCENTER", is_structure=True, orders=(OrderView(TRAIN_SCV),)))
    game.chat = ["!coach off"]
    game.supply = (15, 15)
    game.tick()
    assert not game.copilot.coach.enabled
    assert game.speaker.lines == [(MSG.switched("coach", False), True)]
    game.chat = ["!status"]
    game.tick()
    assert MSG.switched("coach", False) in game.speaker.lines[-1][0]
    game.chat = ["!coach on"]
    game.loop += 30
    game.tick()
    assert game.copilot.coach.enabled and (MSG.switched("coach", True), True) in game.speaker.lines


def test_build_for_another_race_is_refused() -> None:
    build = BuildOrder("z", "zerg", (BuildStep(0, "SPAWNINGPOOL", "unit", "x", "Pool", 13),))
    from fakes import FakeSink

    from copilot.pipeline import Copilot

    with pytest.raises(ValueError, match="is for zerg"):
        Copilot(CFG, FakeSink(), build=build)


def config(changes: dict[str, Any]) -> Any:
    return with_overrides(CFG, changes)


# ---------------------------------------------------------------- the G3 summary


def test_supply_warning_lead_before_each_block() -> None:
    stats = RunStats()
    stats.emit("coach", loop=1000, rule="supply_soon", spoken=True)
    stats.record_supply(1100, 2, 15)
    stats.record_supply(1000 + 224, 0, 15)  # 10 s after the warning
    stats.record_supply(1300, 5, 23)
    stats.emit("coach", loop=2000, rule="supply_soon", spoken=True)
    stats.record_supply(2010, 0, 23)  # warned only 0.4 s before
    stats.record_supply(2100, 4, 31)
    stats.record_supply(9000, 0, 31)  # no warning within 60 s
    stats.record_supply(9100, 6, 39)
    stats.emit("coach", loop=9500, rule="supply_soon", spoken=True)  # the first warning counts
    stats.emit("coach", loop=9700, rule="supply_soon", spoken=True)
    stats.record_supply(9724, 0, 39)
    summary = stats.summary({"auto_supply_mode": "remind"})
    assert summary["supply_warnings"] == {
        "blocks": 4,
        "warned_ahead": 2,
        "leads_s": [10.0, 0.4, None, 10.0],
    }
    text = format_summary(summary)
    assert (
        "supply warnings: 2 of 4 blocks warned >= 5 s ahead (leads: 10.0 s, 0.4 s, none, 10.0 s)"
        in text
    )
    assert "coach: 4 lines spoken (supply_soon 4), 0 not spoken" in text
    auto = format_summary(stats.summary({"auto_supply_mode": "auto"}))
    assert "supply reminders are off while auto_supply is on auto" in auto
    assert text.isascii()


def test_build_summary_line() -> None:
    summary = RunStats().summary(
        {"build": {"name": "x", "steps": 16, "done": 9, "current": "Starport"}}
    )
    assert "build: 9/16 steps done (next: Starport)" in format_summary(summary)


# ---------------------------------------------------------------- which army to make (G3 game)

ARMY_FACTS = GameFacts(
    creation=FACTS.creation,
    research=FACTS.research,
    costs={
        **FACTS.costs,
        "MARAUDER": (100, 25),
        "SIEGETANK": (150, 125),
        "HELLIONTANK": (100, 0),
        "MEDIVAC": (100, 100),
        "VIKINGFIGHTER": (150, 75),
    },
)


def army_coach(army: dict[str, float] | None = None) -> Coach:
    build = BuildOrder("t", "terran", (), tuple((army or {}).items()))
    return Coach(CFG.coach, MSG, TERRAN, CFG.race, ARMY_FACTS, build if army else None)


def idle_suggestion(
    coach: Coach, units: list[UnitView], minerals: int = 500, gas: int = 500
) -> Any:
    coach.step(snap(units, t=1.0, minerals=minerals, vespene=gas), "auto")
    out = coach.step(snap(units, t=5.0, minerals=minerals, vespene=gas), "auto")
    return [(r.text, r.keys) for r in out if r.rule == "idle_production"]


def test_the_idle_barracks_is_told_which_unit_makes_up_the_army() -> None:
    marines = [unit(10 + i, "MARINE") for i in range(10)]
    with_lab = structure(300, "BARRACKS", addon="TECHLAB")
    army = {"MARINE": 10, "MARAUDER": 3}
    assert idle_suggestion(army_coach(army), [busy_cc(), with_lab, *marines]) == [
        (idle_line("BARRACKS", "MARAUDER"), "D")
    ]
    bare = structure(300, "BARRACKS")  # no tech lab: no marauders
    assert idle_suggestion(army_coach(army), [busy_cc(), bare, *marines]) == [
        (idle_line("BARRACKS", "MARINE"), "A")
    ]
    poor = idle_suggestion(army_coach(army), [busy_cc(), with_lab, *marines], gas=0)
    assert poor == [(idle_line("BARRACKS", "MARINE"), "A")]  # a marauder needs gas


def test_army_counts_sieged_tanks_and_units_in_production() -> None:
    army = {"SIEGETANK": 1, "HELLIONTANK": 1, "HELLION": 1}
    factory = structure(301, "FACTORY", addon="TECHLAB")
    sieged = unit(20, "SIEGETANKSIEGED")
    training = structure(302, "FACTORY", orders=(OrderView(AbilityId.FACTORYTRAIN_HELLION.value),))
    coach = army_coach(army)
    assert coach.army_count("SIEGETANK", snap([sieged])) == 1
    assert coach.army_count("HELLION", snap([training])) == 1
    # no armory, so no hellbat; the tank and the hellion are equally short: the cheaper wins
    assert idle_suggestion(coach, [busy_cc(), factory, sieged, training]) == [
        (idle_line("FACTORY", "HELLION"), "E")
    ]
    armory = structure(303, "ARMORY")
    assert idle_suggestion(army_coach(army), [busy_cc(), factory, sieged, training, armory]) == [
        (idle_line("FACTORY", "HELLIONTANK"), "R")
    ]


def test_without_army_shares_the_first_unit_it_can_make() -> None:
    assert idle_suggestion(army_coach(), [busy_cc(), structure(301, "FACTORY")], gas=0) == [
        (idle_line("FACTORY", "HELLION"), "E")
    ]
    assert idle_suggestion(army_coach(), [busy_cc(), structure(304, "STARPORT")], gas=0) == []


def test_make_line_on_screen_for_a_while() -> None:
    coach = army_coach({"MARINE": 1})
    units = [busy_cc(), structure(300, "BARRACKS")]
    coach.step(snap(units, t=1.0, minerals=500), "auto")
    coach.step(snap(units, t=5.0, minerals=500), "auto")
    assert coach.make_line == "Make: Marine [A] at Barracks"
    # the barracks busy now (gone, it would be building_lost's "Rebuild: Barracks", dev. 304)
    busy = [busy_cc(), structure(300, "BARRACKS", orders=(OrderView(TRAIN_MARINE),))]
    coach.step(snap(busy, t=14.0, minerals=500), "auto")
    assert coach.make_line == "Make: Marine [A] at Barracks"
    coach.step(snap(busy, t=15.5, minerals=500), "auto")
    assert coach.make_line is None


def test_a_reminder_that_keeps_being_ignored_backs_off() -> None:
    coach = make_coach()
    idle = [structure(100, "COMMANDCENTER"), *scvs(12)]
    times = [t / 2 for t in range(2, 400)]  # every 0.5 s for 200 s
    fired_at = [
        t for t in times if "worker_idle" in fired(coach, snap(idle, t=t, minerals=100), "auto")
    ]
    # 3 s idle, then 10, 20, 40, 60, 60 ... apart
    gaps = [round(b - a) for a, b in pairwise(fired_at)]
    assert fired_at[0] == 4.0 and gaps[:5] == [10, 20, 40, 60, 60]
    busy = [busy_cc(), *scvs(12)]
    fired(coach, snap(busy, t=300.0, minerals=100), "auto")  # trained an SCV: cleared
    later = [t / 2 for t in range(602, 700)]
    again = [
        t for t in later if "worker_idle" in fired(coach, snap(idle, t=t, minerals=100), "auto")
    ]
    assert [round(b - a) for a, b in pairwise(again)][:2] == [10, 20]


def test_build_file_army_is_checked(tmp_path: Path) -> None:
    import yaml

    good = {"race": "terran", "steps": [{"supply": 14, "item": "BARRACKS", "say": "x"}]}
    path = tmp_path / "b.yaml"
    for army, message in [({"MARINEE": 1}, "not a UnitTypeId"), ({"MARINE": 0}, "positive")]:
        path.write_text(yaml.safe_dump({**good, "army": army}), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_build(path)
    assert load_build(EXAMPLE).army[0] == ("MARINE", 10.0)


def test_capped_reminders_say_at_most_max_per_min_together() -> None:
    coach = make_coach({"max_per_min": 2, "worker_idle": {"backoff": 1.0}})
    idle = [structure(100, "COMMANDCENTER"), structure(300, "BARRACKS"), *scvs(12)]
    said: list[tuple[float, str]] = []
    for i in range(2, 260):  # 129 s, every 0.5 s
        t = i / 2
        for r in coach.step(snap(idle, t=t, minerals=700), "auto"):
            said.append((t, r.rule))
    capped = [s for s in said if s[1] in CFG.coach.capped]
    for t, _ in capped:  # never more than 2 in any 60 s
        assert sum(1 for u, _ in capped if t - 60 < u <= t) <= 2
    assert coach.held_back > 0
    building = make_coach({"max_per_min": 1}, build=load_build(EXAMPLE))
    lines = [
        r.rule for r in building.step(snap(idle, t=1.0, minerals=700, supply=(15, 23)), "auto")
    ]
    assert "build_next" in lines  # never held back


def test_capped_names_are_checked() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="unknown rules"):
        make_coach({"capped": ["bank_mineral"]})


def test_a_command_center_being_built_does_not_silence_supply_soon() -> None:
    expansion = structure(101, "COMMANDCENTER", progress=0.3)
    assert fired(make_coach(), snap([busy_cc(), expansion], supply=(13, 15))) == ["supply_soon"]


# ---------------------------------------------------------------- the next step in game chat


def chat_game(chat_next: bool = True) -> Game:
    """Only the build steps in the chat: what the voice says goes there too (voice.chat,
    tests/test_voice_chat.py)."""
    game = Game(
        config(
            {
                "coach": {"build": str(EXAMPLE), "chat_next": chat_next},
                "macro": {"auto_supply": {"mode": "remind"}},
                "voice": {"chat": False},
            }
        )
    )
    game.add(unit(100, "COMMANDCENTER", is_structure=True, orders=(OrderView(TRAIN_SCV),)))
    game.supply = (12, 15)
    return game


def test_the_next_step_also_goes_to_game_chat_in_chinese() -> None:
    """Steven, 2026-11-23: the on-screen Next: line is English (SC2 draws no Chinese, S4)."""
    game = chat_game()
    game.tick()
    depot = chat_line(step_line("补给站"), "B S")
    assert game.copilot.drain_chat() == [depot]
    assert game.copilot.drain_chat() == []  # each line once
    assert [e["text"] for e in game.telemetry.of("coach_chat")] == [depot]
    game.chat = [depot]  # our own line comes back in the chat: not a command
    game.tick()
    assert game.telemetry.of("control") == []
    assert game.copilot.drain_chat() == []  # announced once per step


def test_chat_next_off_and_the_coach_off_send_nothing() -> None:
    off = chat_game(chat_next=False)
    off.tick()
    said = (full_text(step_line("补给站"), "B S"), False)
    assert off.copilot.drain_chat() == [] and said in off.speaker.lines
    quiet = chat_game()
    quiet.chat = ["!coach off"]
    quiet.tick()
    assert quiet.copilot.drain_chat() == []


def test_the_bot_sends_the_lines_to_team_chat() -> None:
    import asyncio

    from copilot.bot import CopilotBot

    bot = CopilotBot(CFG)
    sent: list[tuple[str, bool]] = []

    async def chat_send(message: str, team_only: bool = False) -> None:
        sent.append((message, team_only))

    bot.chat_send = chat_send  # type: ignore[method-assign]
    bot.copilot._chat_out = ["下一步：兵营 [B B]"]
    asyncio.run(bot._send_chat())
    assert sent == [(chat_line(step_line("兵营"), "B B"), True)]
    asyncio.run(bot._send_chat())
    assert sent == [(chat_line(step_line("兵营"), "B B"), True)]  # sent once


# ---------------------------------------------------------------- the words, exactly
# The tests above build the lines from the message files; these pin each template once, so a
# change of wording is one edit here (test audit, 2026-11-25).


@pytest.mark.parametrize(
    ("line", "words"),
    [
        (lambda: MSG.reminder("supply_blocked"), "卡人口！"),
        (lambda: MSG.reminder("supply_soon"), "快卡人口了"),
        (lambda: idle_line("BARRACKS", "MARINE"), "兵营空闲：造陆战队"),
        (lambda: MSG.energy_line("ORBITALCOMMAND"), "可以扔矿骡"),
        (lambda: MSG.reminder("bank_minerals"), "晶矿多了，花钱"),
        (lambda: step_line("兵营"), "下一步：兵营"),
        (lambda: step_line("兴奋剂", "build_behind"), "落后了：兴奋剂"),
        (lambda: full_text(step_line("兵营"), "B B"), "下一步：兵营，B B"),
        (lambda: chat_line(step_line("兵营"), "B B"), "下一步：兵营 [B B]"),
        (lambda: MSG.switched("coach", False), "教练关"),
        (lambda: MSG.switched("coach", True), "教练开"),
    ],
)
def test_the_coach_words_exactly(line: Any, words: str) -> None:
    assert line() == words
