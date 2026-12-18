"""build_switch (Steven, 2026-12-17, a 3v3, runs/20261217-210744: carrierturtle picked, a robotics
facility at 4:58, a twilight council at 5:15 and blink at 5:52 instead; the build stuck at its
Stargate from 4:43 to the end and "晶矿多了, 先造星门" came 14 times. "其实他是用的航母战术, 但是
我还是用了闪烁"). When you clearly go another way the coach changes to the closest build of the
library and says so once (copilot/coach/rules_switch.py, deviation 365). No SC2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from fakes import building, coach_for, coach_snap, unit, worker

from copilot.coach import rules_switch
from copilot.coach.build_tracker import load_build
from copilot.coach.facts import GameFacts
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, Reminder

STUCK_AT = 283.0  # the Stargate was the current step from 4:43 (the second cannon skipped)
SUPPLY = 52  # his supply about then (50-52)
CANNONS = (6, 8)  # carrierturtle's two cannon steps: skipped by build_skip before 4:43


def carrierturtle() -> Any:
    return load_build("builds/protoss/carrierturtle.yaml")


def opening() -> list[Any]:
    """What he had at 4:43 (his commands in the game's events): two nexuses, three pylons, three
    gateways, four gases, a forge, a cybernetics core, four stalkers, probes."""
    names = ["NEXUS", "PYLON", "PYLON", "PYLON", "GATEWAY", "WARPGATE", "WARPGATE"]
    names += ["ASSIMILATOR"] * 4 + ["FORGE", "CYBERNETICSCORE"]
    own = [building(1, "NEXUS"), *(building(10 + i, n) for i, n in enumerate(names))]
    own += [unit(40 + i, "STALKER") for i in range(4)]
    return own + [worker(60 + i, "PROBE") for i in range(12)]


def the_game(t: float) -> list[Any]:
    """His units at `t`: the robotics facility from 4:58, the twilight council from 5:15."""
    own = opening()
    if t >= 298.0:
        own.append(building(30, "ROBOTICSFACILITY", progress=min(1.0, (t - 298.0) / 46.0)))
    if t >= 315.0:
        own.append(building(31, "TWILIGHTCOUNCIL", progress=min(1.0, (t - 315.0) / 36.0)))
    return own


def started(coach: Coach, skipped: tuple[int, ...] = CANNONS) -> None:
    """The game's first snapshot (a nexus, 12 probes: what the game started with), and the
    steps build_skip left behind before the stuck step."""
    first = [building(1, "NEXUS"), *(worker(60 + i, "PROBE") for i in range(12))]
    coach.step(coach_snap(first, 0.0), "auto", "auto")
    assert coach.tracker is not None
    coach.tracker.skip(list(skipped), 1.0)


def play(
    coach: Coach,
    own: Callable[[float], list[Any]],
    start: float,
    end: float,
    supply: float = SUPPLY,
    upgrades: tuple[str, ...] = ("WARPGATERESEARCH",),
) -> list[tuple[float, Reminder]]:
    """The coach every 0.5 s from `start` to `end`, money banked; what it said."""
    out = []
    t = start
    while t < end:
        s = replace(
            coach_snap(own(t), t, supply=supply, upgrades=upgrades), minerals=800, vespene=300
        )
        out += [(t, r) for r in coach.step(s, "auto", "auto")]
        t += 0.5
    return out


def said(lines: list[tuple[float, Reminder]], rule: str) -> list[tuple[float, Reminder]]:
    return [(t, r) for t, r in lines if r.rule == rule]


def blink_build(key: str) -> bool:
    build = load_library().find(key, "protoss")
    return build is not None and any(s.item == "BLINKTECH" for s in build.steps)


# ---------------------------------------------------------------- the game


def test_the_3v3_switches_to_a_blink_build_once_the_stargate_is_stuck_a_minute() -> None:
    """carrierturtle stuck at the Stargate from 4:43 (behind: due, doable, paid for), a robotics
    facility and a twilight council off the build: at 5:43 the coach changes to 3gateblink (a
    blink build: its tech is most like his), says so once with !build carrierturtle to go
    back, and never names the Stargate again. 3gateblink's adepts and warp prism, due and not
    made, are skipped silently: its next step is blink."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 61.0)
    assert coach.make_line is not None and coach.make_line.isascii()  # on screen: ASCII only
    assert coach.make_line.startswith("Build: carrierturtle -> 3gateblink (you went ")
    lines += play(coach, the_game, STUCK_AT + 61.0, STUCK_AT + 80.0)
    switches = said(lines, "build_switch")
    assert len(switches) == 1
    t, line = switches[0]
    assert STUCK_AT + 60.0 <= t <= STUCK_AT + 61.0  # 5:43
    assert coach.tracker is not None and coach.tracker.order.key == "3gateblink"
    assert blink_build(coach.tracker.order.key)
    words = load_messages(race="protoss")
    new = load_library().find("3gateblink", "protoss")
    assert new is not None
    expected = words.reminder("build_switch").format(
        tech="机械台、暮光议会", name=new.name, key="carrierturtle"
    )
    assert line.text == expected
    assert "!build carrierturtle" in line.text
    # before it the Stargate was said; after it, never
    assert any("星门" in r.text for _, r in lines if _ < t)
    assert not any("星门" in r.text for when, r in lines if when >= t)
    # the new build's next step: blink (adepts, the warp prism passed; warp gate done)
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "BLINKTECH"
    skipped = {coach.tracker.order.steps[i].item for i in coach.tracker.skipped}
    assert skipped == {"ADEPT", "WARPPRISM"}


def test_the_switch_leaves_an_event_and_the_summary_shows_it() -> None:
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    play(coach, the_game, STUCK_AT, STUCK_AT + 62.0)
    record = coach.switch_record
    assert record is not None
    assert record["from"] == "carrierturtle" and record["to"] == "3gateblink"
    assert record["key"] == "3gateblink" and record["auto"] is True
    assert record["tech"] == ["ROBOTICSFACILITY", "TWILIGHTCOUNCIL"]
    assert record["stuck"] == "Stargate" and record["stuck_s"] >= 60.0
    assert record["fit"] > record["fit_before"]
    assert "Stargate" in record["why"] and "3gateblink" in record["why"]
    summary = coach.build_summary()
    assert summary is not None and summary["key"] == "3gateblink"
    (switch,) = summary["switches"]  # type: ignore[misc]
    assert switch["by"] == "auto" and switch["from"] == "carrierturtle"
    assert switch["to"] == "3gateblink" and switch["clock"] == "5:43"


def test_the_pick_in_the_game_and_the_runners_up() -> None:
    """What he had at 5:43 against every Protoss build: 3gateblink fits 0.83 (the robotics
    facility, the twilight council, the forge and the core it has; only blink he has not),
    sentryblink and robo 0.71, carrierturtle itself 0.43."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    s = coach_snap(the_game(343.0), 343.0, supply=SUPPLY)
    mine = rules_switch.his_tech(coach, s)
    assert mine == {"GATEWAY", "CYBERNETICSCORE", "FORGE", "ROBOTICSFACILITY", "TWILIGHTCOUNCIL"}
    off = mine - rules_switch.build_tech(coach, carrierturtle())
    choice = rules_switch.pick(coach, mine, off)
    assert choice.build is not None and choice.build.key == "3gateblink"
    assert round(choice.fit, 2) == 0.83 and round(choice.current_fit, 2) == 0.43
    assert dict(choice.others)["sentryblink"] == 0.71


def test_once_a_game() -> None:
    """After the switch the new build may stall too: no second switch (max_switches 1)."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    play(coach, the_game, STUCK_AT, STUCK_AT + 62.0)
    assert coach.auto_switches == 1
    coach.set_build(carrierturtle())  # as if something set it back (not !build: no hold)
    started_at = STUCK_AT + 70.0
    coach.tracker.skip(list(CANNONS), started_at)  # type: ignore[union-attr]
    lines = play(coach, the_game, started_at, started_at + 70.0)
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    # the stuck Stargate is only left out now (no build fits: none may be picked)
    (line,) = [r for _, r in said(lines, "build_switch")]
    assert "没有合适的开局" in line.text and "星门" in line.text
    assert coach.auto_switches == 1
    assert coach.switch_record is not None and coach.switch_record["to"] is None
    assert "1 build change(s) made already" in coach.switch_record["why"]


# ---------------------------------------------------------------- no switch


def test_a_slow_stargate_with_no_tech_off_the_build_is_not_a_switch() -> None:
    """The Stargate stuck two minutes with only the build's own tech (gateways, the core, the
    forge): the coach keeps the build (build_behind and bank_minerals say the Stargate)."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    lines = play(coach, lambda t: opening(), STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_switch")
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "STARGATE"
    assert coach.switch_record is None and coach.switches == []


def test_one_building_off_the_build_is_not_a_switch() -> None:
    """A robotics facility alone (an observer against dark templar, say): one kind, below
    min_tech 2. Still the carrier build."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)

    def robo(t: float) -> list[Any]:
        return [*opening(), building(30, "ROBOTICSFACILITY")]

    lines = play(coach, robo, STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_switch")
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"


def test_a_late_cybernetics_core_is_a_slow_start() -> None:
    """The core itself stuck (a step build_skip keeps) with a second forge... nothing beyond
    the core can be there without it: no switch."""
    coach = coach_for("protoss", carrierturtle())
    started(coach, skipped=())
    early = [building(1, "NEXUS"), building(10, "PYLON"), building(11, "GATEWAY")]
    early += [building(12, "ASSIMILATOR"), building(13, "NEXUS"), building(14, "FORGE")]
    early += [worker(60 + i, "PROBE") for i in range(12)]
    lines = play(coach, lambda t: early, 120.0, 260.0, supply=24, upgrades=())
    assert not said(lines, "build_switch")
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "CYBERNETICSCORE"


def test_a_build_chosen_in_game_lately_is_kept() -> None:
    """!build carrierturtle at 4:00 (in game): no switch away from it for chosen_hold_s
    (5 minutes), not even the step left out."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    coach.set_build(carrierturtle(), chosen_at=240.0)
    coach.tracker.skip(list(CANNONS), 240.0)  # type: ignore[union-attr]
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_switch")
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    summary = coach.build_summary()
    assert summary is not None
    assert summary["switches"] == [
        {
            "time": 240.0,
            "clock": "4:00",
            "by": "chat",
            "from": "carrierturtle",
            "to": "carrierturtle",
        }
    ]


def test_switched_off_in_the_config() -> None:
    coach = coach_for("protoss", carrierturtle(), {"build_switch": {"enabled": False}})
    started(coach)
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_switch")
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "STARGATE"


def test_no_build_fits_the_step_is_left_out() -> None:
    """Nothing in the pool has his tech (a pool of carrier builds only): the Stargate and what
    needs it are left out once, said, and come back once a stargate is there."""
    coach = coach_for("protoss", carrierturtle())
    library = load_library()
    coach.switch_pool = [b for b in library.for_race("protoss") if "carrier" in b.key]
    started(coach)
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 70.0)
    (line,) = [r for _, r in said(lines, "build_switch")]
    words = load_messages(race="protoss")
    assert line.text == words.reminder("build_switch_none").format(
        tech="机械台、暮光议会", name="星门"
    )
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    assert 9 in coach.tracker.skipped  # the Stargate
    assert coach.switch_record is not None and coach.switch_record["to"] is None
    assert "Stargate" in coach.switch_record["left_out"]
    assert coach.make_line is not None and coach.make_line.startswith("Left out: Stargate")
    assert coach.auto_switches == 0
    # a stargate after all: the void rays and carriers are in the build again
    play(coach, lambda t: [*the_game(t), building(32, "STARGATE", progress=0.2)], 360.0, 362.0)
    assert not coach.tracker.skipped_for


def test_one_v_one_against_a_known_race_picks_only_builds_meant_for_it() -> None:
    """The pipeline's pool: 1v1 against zerg, only builds meant for zerg (the start window's
    list). Against zerg no blink build has a robotics facility too, so the Stargate is left
    out."""
    from fakes import config

    from copilot.pipeline import Copilot

    cfg = config(
        {
            "game": {"race": "protoss", "mode": "1v1", "opponent": {"race": "zerg"}},
            "coach": {"build": "carrierturtle"},
        }
    )
    copilot = Copilot(cfg, sink=_NoSink())
    pool = copilot.coach.switch_pool
    assert pool is not None and pool and all("zerg" in b.vs for b in pool)
    assert copilot.coach.switch_meant == {"zerg"}
    team = config({"game": {"race": "protoss", "mode": "3v3"}})
    assert len(Copilot(team, sink=_NoSink()).coach.switch_pool or []) == len(
        load_library().for_race("protoss")
    )


class _NoSink:
    def send(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover
        pass


# ---------------------------------------------------------------- other races


@pytest.mark.parametrize(
    ("race", "key", "stuck", "first", "own", "went"),
    [
        # Terran: fast battlecruisers stuck at the starport (none), bio instead: a tech lab on a
        # barracks, stim, an engineering bay
        (
            "terran",
            "fastbc",
            "STARPORT",
            ["COMMANDCENTER"],
            [
                "COMMANDCENTER",
                "COMMANDCENTER",
                "SUPPLYDEPOT",
                "BARRACKS",
                "REFINERY",
                "REFINERY",
                "FACTORY",
                "BARRACKSREACTOR",
                "FACTORYREACTOR",
                "BARRACKS",
                "BARRACKSTECHLAB",
                "ENGINEERINGBAY",
                "ORBITALCOMMAND",
            ],
            ("STIMPACK", "SHIELDWALL"),
        ),
        # Zerg: mutas stuck at the spire (none), roaches instead: a roach warren, glial
        (
            "zerg",
            "zvtmuta",
            "SPIRE",
            ["HATCHERY"],
            [
                "HATCHERY",
                "HATCHERY",
                "SPAWNINGPOOL",
                "EXTRACTOR",
                "EXTRACTOR",
                "LAIR",
                "BANELINGNEST",
                "EVOLUTIONCHAMBER",
                "ROACHWARREN",
            ],
            ("GLIALRECONSTITUTION", "ZERGLINGMOVEMENTSPEED"),
        ),
    ],
)
def test_other_races_switch_too(
    race: str, key: str, stuck: str, first: list[str], own: list[str], went: tuple[str, ...]
) -> None:
    build = load_build(f"builds/{race}/{key}.yaml")
    coach = coach_for(race, build)
    hall = [building(1, first[0]), *(worker(60 + i, coach.race.worker) for i in range(12))]  # type: ignore[union-attr]
    coach.step(coach_snap(hall, 0.0), "auto", "auto")
    units = [*hall, *(building(10 + i, n) for i, n in enumerate(own[1:]))]
    tracker = coach.tracker
    assert tracker is not None
    index = next(s.index for s in build.steps if s.item == stuck)
    # the steps before the stuck one, done or passed (build_skip's), as in a real game
    s0 = coach_snap(units, 200.0, supply=60, upgrades=went)
    tracker.update(s0)
    tracker.skip([s.index for s in build.steps[:index] if s.index not in tracker.done], 200.0)
    lines = play(coach, lambda t: units, 200.0, 300.0, supply=60, upgrades=went)
    (_, line) = said(lines, "build_switch")[0]
    assert tracker.order.key == key  # the old tracker
    assert coach.tracker is not None and coach.tracker.order.key != key
    new = coach.tracker.order
    assert set(went) <= {s.item for s in new.steps}, new.key  # bio, roaches: what he went
    assert "!build " + key in line.text
    record = coach.switch_record
    assert record is not None and set(record["tech"]) <= rules_switch.build_tech(coach, new)
    assert record["fit"] > record["fit_before"]


# ---------------------------------------------------------------- the parts


def test_tech_buildings_are_the_tech_not_the_economy() -> None:
    """From burnysc2's tables: what researches or is needed; no town hall, supply, gas or
    static defense (rule 3: the names are the installed burnysc2's)."""
    tech = rules_switch.tech_buildings()
    for name in ("TWILIGHTCOUNCIL", "ROBOTICSFACILITY", "STARGATE", "FLEETBEACON", "GATEWAY"):
        assert name in tech
    for name in ("FACTORYTECHLAB", "ARMORY", "FUSIONCORE", "BARRACKS", "ROACHWARREN", "SPIRE"):
        assert name in tech
    for name in ("NEXUS", "PYLON", "ASSIMILATOR", "PHOTONCANNON", "SHIELDBATTERY", "BUNKER"):
        assert name not in tech
    for name in ("SUPPLYDEPOT", "REFINERY", "HATCHERY", "LAIR", "OVERLORD", "SPINECRAWLER"):
        assert name not in tech
    for name in ("BARRACKSREACTOR", "MISSILETURRET", "SENSORTOWER", "PROBE", "LARVA"):
        assert name not in tech


def test_a_builds_tech_counts_what_its_steps_need() -> None:
    """3gateblink: blink needs a twilight council; the warp prism a robotics facility; warp
    gate research and the gateways' kind (a warp gate is a gateway) are no extra kinds."""
    coach = coach_for("protoss", carrierturtle())
    build = load_library().find("3gateblink", "protoss")
    assert build is not None
    assert rules_switch.build_tech(coach, build) == {
        "GATEWAY",
        "CYBERNETICSCORE",
        "TWILIGHTCOUNCIL",
        "BLINKTECH",
        "ROBOTICSFACILITY",
        "FORGE",
    }
    assert rules_switch.build_tech(coach, carrierturtle()) == {
        "GATEWAY",
        "CYBERNETICSCORE",
        "FORGE",
        "STARGATE",
        "FLEETBEACON",
    }


def test_research_being_researched_is_his_tech() -> None:
    facts = GameFacts(research={"BLINKTECH": 1593})
    coach = coach_for("protoss", carrierturtle(), facts=facts)
    started(coach)
    from fakes import order

    twilight = unit(31, "TWILIGHTCOUNCIL", is_structure=True, orders=[order(1593)])
    s = coach_snap([*opening(), twilight], 360.0)
    assert {"TWILIGHTCOUNCIL", "BLINKTECH"} <= rules_switch.his_tech(coach, s)


def test_the_printed_summary_shows_the_change() -> None:
    from copilot.telemetry.summary import _coach_lines

    switch = {"clock": "5:43", "by": "auto", "from": "carrierturtle", "to": "3gateblink"}
    switch["tech"] = ["ROBOTICSFACILITY", "TWILIGHTCOUNCIL"]  # type: ignore[assignment]
    chat = {"clock": "7:00", "by": "chat", "from": "3gateblink", "to": "carrierturtle"}
    build = {"done": 12, "steps": 41, "current": "Blink", "switches": [switch, chat]}
    assert _coach_lines({"build": build})[1:] == [
        "    build changed at 5:43: carrierturtle -> 3gateblink "
        "(you went ROBOTICSFACILITY, TWILIGHTCOUNCIL)",
        "    build changed at 7:00: 3gateblink -> carrierturtle (!build)",
    ]
