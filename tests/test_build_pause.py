"""build_pause: never switch the build by itself; when the player is far off it, stop the
build's prompts, with one short line at most naming the command to switch to a build. The
case, a 3v3 game: carrierturtle picked, a robotics facility at 4:58, a twilight council at
5:15 and blink at 5:52 instead; the build stuck at its Stargate from 4:43 to the end
and "晶矿多了, 先造星门" came 13 times. When you clearly go another way the build's prompts stop
for the rest of the game, one short line names the command of the closest build, and !build
resumes them (copilot/coach/rules_pause.py). No SC2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, building, coach_for, coach_snap, config, unit, worker

from copilot.coach import rules_pause, upgrades
from copilot.coach.build_tracker import load_build
from copilot.coach.facts import GameFacts
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, Reminder

STUCK_AT = 283.0  # the Stargate was the current step from 4:43 (the second cannon skipped)
SUPPLY = 52  # the player's supply about then (50-52)
CANNONS = (6, 8)  # carrierturtle's two cannon steps: skipped by build_skip before 4:43
# the rules whose lines name a build step (and bank_minerals' "先造星门", which has steps)
STEP_RULES = ("build_next", "build_behind", "build_afford", "build_prereq", "build_skip")


def carrierturtle() -> Any:
    return load_build("builds/protoss/carrierturtle.yaml")


def library_build(key: str) -> Any:
    build = load_library().find(key, "protoss")
    assert build is not None
    return build


def opening() -> list[Any]:
    """What the player had at 4:43 (the player's commands in the game's events): two nexuses,
    three pylons, three gateways, four gases, a forge, a cybernetics core, four stalkers, probes."""
    names = ["NEXUS", "PYLON", "PYLON", "PYLON", "GATEWAY", "WARPGATE", "WARPGATE"]
    names += ["ASSIMILATOR"] * 4 + ["FORGE", "CYBERNETICSCORE"]
    own = [building(1, "NEXUS"), *(building(10 + i, n) for i, n in enumerate(names))]
    own += [unit(40 + i, "STALKER") for i in range(4)]
    return own + [worker(60 + i, "PROBE") for i in range(12)]


def the_game(t: float) -> list[Any]:
    """The player's units at `t`: the robotics facility from 4:58, the twilight council from
    5:15."""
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


def build_prompts(lines: list[tuple[float, Reminder]]) -> list[tuple[float, Reminder]]:
    """Lines that name a build step: the build rules', and any line about a step (bank_minerals'
    "先造星门" is)."""
    return [(t, r) for t, r in lines if r.rule in STEP_RULES or r.steps]


def paused_game() -> tuple[Coach, list[tuple[float, Reminder]]]:
    """The 3v3 up to a second after the pause (5:44)."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    return coach, play(coach, the_game, STUCK_AT, STUCK_AT + 61.0)


# ---------------------------------------------------------------- the game


def test_the_3v3_pauses_the_build_once_the_stargate_is_stuck_a_minute() -> None:
    """carrierturtle stuck at the Stargate from 4:43 (behind: due, doable, paid for), a robotics
    facility and a twilight council off the build: at 5:43 the build's prompts stop, said once, as
    short as it gets, with the command of a blink build (3gateblink: its tech is most like the
    player's). The build is not changed, and no line names a step of it again: not the Stargate, not
    anything else, for the two minutes after."""
    coach, lines = paused_game()
    lines += play(coach, the_game, STUCK_AT + 61.0, STUCK_AT + 180.0)
    (pause,) = said(lines, "build_pause")
    t, line = pause
    assert STUCK_AT + 60.0 <= t <= STUCK_AT + 61.0  # 5:43
    assert line.text == "换打法了，不再提示开局；要换打 !build 3gateblink"
    assert line.text == load_messages(race="protoss").reminder("build_pause").format(
        key="3gateblink"
    )
    assert any(s.item == "BLINKTECH" for s in library_build("3gateblink").steps)
    # no build switched: the carrier build is the build, its prompts paused
    assert coach.build is not None and coach.build.key == "carrierturtle"
    assert coach.build_paused and coach.tracker is None and coach.status is None
    assert coach.held is not None and coach.held.order.key == "carrierturtle"
    # before it the Stargate was said (behind, then bank_minerals' "先造星门"); after it nothing
    # names a step: not the Stargate, no build rule, no line about a step
    assert any("星门" in r.text for when, r in lines if when < t)
    assert build_prompts([(when, r) for when, r in lines if when < t])
    assert not any("星门" in r.text for when, r in lines if when >= t)
    assert not build_prompts([(when, r) for when, r in lines if when >= t])
    # on screen, ASCII (S4): the player's way and the command; the build's line says it is paused
    assert coach.next_line == "Build paused  !build 3gateblink"


def test_the_screen_line_names_your_tech_in_ascii() -> None:
    coach, _ = paused_game()
    assert (
        coach.make_line == "Build paused (Robotics Facility, Twilight Council). !build 3gateblink"
    )
    assert coach.make_line.isascii()


def test_the_pause_leaves_an_event_and_the_summary_shows_it() -> None:
    coach, _ = paused_game()
    record = coach.pause_record
    assert record is not None
    assert record["from"] == "carrierturtle" and record["key"] == "3gateblink"
    assert record["tech"] == ["ROBOTICSFACILITY", "TWILIGHTCOUNCIL"]
    assert record["stuck"] == "Stargate" and record["stuck_s"] >= 60.0
    assert record["fit"] == 0.83 and record["fit_before"] == 0.43
    assert record["others"]["sentryblink"] == 0.71
    assert record["clock"] == "5:43"
    assert "Stargate" in record["why"] and "3gateblink fits 0.83" in record["why"]
    summary = coach.build_summary()
    assert summary is not None and summary["key"] == "carrierturtle"
    assert summary["paused"] is True and summary["current"] is None
    pause = summary["pause"]
    assert isinstance(pause, dict)
    assert pause["key"] == "3gateblink" and pause["clock"] == "5:43" and pause["resumed"] is None
    assert summary["switches"] == []


def test_the_pick_in_the_game_and_the_runners_up() -> None:
    """What the player had at 5:43 against every Protoss build: 3gateblink fits 0.83 (the
    robotics facility, the twilight council, the forge and the core it has; only blink the
    player has not),
    sentryblink and robo 0.71, carrierturtle itself 0.43."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    s = coach_snap(the_game(343.0), 343.0, supply=SUPPLY)
    mine = rules_pause.your_tech(coach, s)
    assert mine == {"GATEWAY", "CYBERNETICSCORE", "FORGE", "ROBOTICSFACILITY", "TWILIGHTCOUNCIL"}
    off = mine - rules_pause.build_tech(coach, carrierturtle())
    choice = rules_pause.pick(coach, mine, off)
    assert choice.build is not None and choice.build.key == "3gateblink"
    assert round(choice.fit, 2) == 0.83 and round(choice.current_fit, 2) == 0.43
    assert dict(choice.others)["sentryblink"] == 0.71


def test_no_build_fits_the_shorter_line_still_paused() -> None:
    """Nothing in the pool has the player's tech (a pool of carrier builds only):
    "换打法了, 不再提示开局" alone, the prompts paused all the same; a stargate later brings
    nothing back."""
    coach = coach_for("protoss", carrierturtle())
    coach.suggest_pool = [b for b in load_library().for_race("protoss") if "carrier" in b.key]
    started(coach)
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 70.0)
    ((t, line),) = said(lines, "build_pause")
    assert line.text == "换打法了，不再提示开局"
    assert line.text == load_messages(race="protoss").reminder("build_pause_none")
    assert coach.build_paused and coach.build is not None and coach.build.key == "carrierturtle"
    assert coach.pause_record is not None
    assert coach.pause_record["key"] is None and coach.pause_record["fit"] is None
    assert "no build fits" in coach.pause_record["why"]
    assert coach.make_line == "Build paused (Robotics Facility, Twilight Council)"
    assert coach.next_line == "Build paused"
    # a stargate after all: still paused, no void ray or carrier named
    with_stargate = play(
        coach,
        lambda t: [*the_game(t), building(32, "STARGATE", progress=0.2)],
        STUCK_AT + 70.0,
        STUCK_AT + 120.0,
    )
    assert coach.build_paused
    assert not build_prompts([(w, r) for w, r in lines if w >= t] + with_stargate)


def test_a_build_chosen_in_game_lately_is_kept() -> None:
    """!build carrierturtle at 4:00 (in game): no pause for chosen_hold_s (5 minutes). The
    summary lists the !build."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    coach.set_build(carrierturtle(), chosen_at=240.0)
    coach.tracker.skip(list(CANNONS), 240.0)  # type: ignore[union-attr]
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_pause")
    assert not coach.build_paused and coach.tracker is not None
    assert any("星门" in r.text for _, r in lines)  # the build the player chose is said
    summary = coach.build_summary()
    assert summary is not None and summary["pause"] is None and summary["paused"] is False
    assert summary["switches"] == [
        {"time": 240.0, "clock": "4:00", "from": "carrierturtle", "to": "carrierturtle"}
    ]


def test_switched_off_in_the_config() -> None:
    """Off: as without build_pause, "晶矿多了, 先造星门" goes on (5:43 and 6:43 here)."""
    coach = coach_for("protoss", carrierturtle(), {"build_pause": {"enabled": False}})
    started(coach)
    lines = play(coach, the_game, STUCK_AT, STUCK_AT + 125.0)
    assert not said(lines, "build_pause")
    assert not coach.build_paused and coach.pause is None and coach.pause_record is None
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "STARGATE"
    late = [r.text for when, r in said(lines, "bank_minerals") if when > STUCK_AT + 60.0]
    assert late == ["晶矿多了，先造星门", "晶矿多了，先造星门"]


# ---------------------------------------------------------------- while paused


def test_while_paused_the_coach_goes_on_as_with_no_build() -> None:
    """The army mix is coach.army again (no carriers to go by: upgrade_next's chains are the
    army the player has, stalkers); the build's plan and scout timings stay; money banked gets the
    words that name no step; a build line still waiting in the voice queue is dropped."""
    coach, _ = paused_game()
    assert coach.army == dict(coach.cfg.army)
    assert coach.plan is not None and coach.plan.phases  # carrierturtle's plan, kept
    assert coach.scout is not None and coach.scout.steps  # its scout timings, kept
    s = coach_snap(the_game(400.0), 400.0, supply=SUPPLY)
    mix = upgrades.army_mix(coach, s)
    assert mix == {"STALKER": 4.0, "PROBE": 12.0}  # what the player has, not CARRIER 8, VOIDRAY 2
    later = play(coach, the_game, STUCK_AT + 61.0, STUCK_AT + 240.0)
    banked = [r.text for _, r in said(later, "bank_minerals")]
    assert banked and all("星门" not in text for text in banked)
    waiting = Reminder("bank_minerals", "晶矿多了，先造星门", 50, steps=(9,))
    assert not coach.still_true(waiting)
    assert coach.still_true(Reminder("scout", "很久没看对面了", 50))


def test_while_paused_no_build_step_reaches_the_behaviors() -> None:
    """The pipeline's build step (auto_step makes it, auto_worker saves for it): none while the
    prompts are paused, and auto_chrono's key path is the plan's alone (carriers for its next
    phase; the void rays only the build has, gone); a !build in chat ends the pause (the same
    handler as ever), with a `resumed` mark on its event, and the build's step is there again."""
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": "carrierturtle"}}))
    game.add(building(1, "NEXUS"), *(worker(60 + i, "PROBE") for i in range(12)))
    game.supply = (12, 15)
    game.tick()
    copilot = game.copilot
    snap = copilot.last_snapshot
    assert snap is not None
    assert copilot._build_step() is not None
    assert copilot._key_path(snap)["VOIDRAY"] == "build"
    copilot.coach.pause_build({"from": "carrierturtle", "key": "3gateblink"}, "Build paused")
    game.tick()
    assert copilot.coach.build_paused and copilot._build_step() is None
    assert copilot._key_path(snap) == {"CARRIER": "plan"}
    game.chat = ["!build 3gateblink"]
    game.tick()
    game.chat = []
    game.tick()
    assert not copilot.coach.build_paused
    assert copilot.coach.build is not None and copilot.coach.build.key == "3gateblink"
    event = game.telemetry.of("build_switch")[-1]
    assert event["key"] == "3gateblink" and event["resumed"] is True
    assert copilot._build_step() is not None
    pause = copilot.coach.pause
    assert pause is not None and pause["resumed"]["to"] == "3gateblink"


# ---------------------------------------------------------------- resume


def test_build_typed_while_paused_resumes_with_catch_up() -> None:
    """!build 3gateblink at 6:00, the command the line named (Coach.set_build with chosen_at,
    as the chat handler calls it): its prompts start; its adepts and warp prism, due and not
    made, are skipped silently (catch_up), so the next step is blink, and it is said."""
    coach, _ = paused_game()
    coach.set_build(library_build("3gateblink"), chosen_at=360.0)
    assert not coach.build_paused and coach.build is not None
    after = play(coach, the_game, 360.0, 400.0)
    assert coach.tracker is not None and coach.tracker.order.key == "3gateblink"
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "BLINKTECH"
    skipped = {coach.tracker.order.steps[i].item for i in coach.tracker.skipped}
    assert skipped == {"ADEPT", "WARPPRISM"}
    # prompts again: "下一步: 闪烁" at once, then behind, then bank_minerals' "先升闪烁"
    assert [r.rule for _, r in build_prompts(after)][:2] == ["build_next", "build_behind"]
    assert all("闪烁" in r.text for _, r in build_prompts(after))
    assert coach.next_line is not None and coach.next_line.startswith("Next: Blink")
    assert not said(after, "build_pause")
    summary = coach.build_summary()
    assert summary is not None and summary["key"] == "3gateblink" and summary["paused"] is False
    pause = summary["pause"]
    assert isinstance(pause, dict)
    assert pause["resumed"] == {
        "time": 360.0,
        "clock": "6:00",
        "to": "3gateblink",
        "caught_up": ["Adept", "Adept", "Warp Prism"],
    }
    assert summary["switches"] == [
        {
            "time": 360.0,
            "clock": "6:00",
            "from": "carrierturtle",
            "to": "3gateblink",
            "resumed": True,
        }
    ]


def test_a_plain_build_outside_a_pause_does_not_catch_up() -> None:
    """!build 3gateblink with no pause (at 5:00, the stargate not stuck a minute yet): as
    before, every step not done is the build's, the adept first."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    play(coach, the_game, STUCK_AT, 300.0)
    coach.set_build(library_build("3gateblink"), chosen_at=300.0)
    play(coach, the_game, 300.0, 302.0)
    assert coach.tracker is not None and not coach.tracker.skipped
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item != "BLINKTECH"


def test_once_a_game() -> None:
    """Back to carrierturtle with !build after the pause: its Stargate is said again (the
    player's choice), and never paused again, not even past chosen_hold_s."""
    coach, _ = paused_game()
    coach.set_build(carrierturtle(), chosen_at=360.0)
    coach.tracker.skip(list(CANNONS), 360.0)  # type: ignore[union-attr]
    lines = play(coach, the_game, 360.0, 360.0 + 360.0)
    assert not said(lines, "build_pause")
    assert not coach.build_paused
    assert coach.tracker is not None and coach.tracker.order.key == "carrierturtle"
    assert any("星门" in r.text for _, r in lines)


def test_build_off_while_paused_follows_none() -> None:
    coach, _ = paused_game()
    coach.set_build(None, chosen_at=360.0)
    assert not coach.build_paused and coach.build is None and coach.tracker is None
    assert coach.pause is not None and coach.pause["resumed"]["to"] is None
    assert coach.build_summary() is None


# ---------------------------------------------------------------- no pause


def test_a_slow_stargate_with_no_tech_off_the_build_is_not_a_switch() -> None:
    """The Stargate stuck two minutes with only the build's own tech (gateways, the core, the
    forge): the coach keeps prompting it (build_behind and bank_minerals say the Stargate)."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)
    lines = play(coach, lambda t: opening(), STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_pause")
    assert not coach.build_paused and coach.tracker is not None
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "STARGATE"
    assert coach.pause is None


def test_one_building_off_the_build_is_not_a_switch() -> None:
    """A robotics facility alone (an observer against dark templar, say): one kind, below
    min_tech 2. Still the carrier build, prompted."""
    coach = coach_for("protoss", carrierturtle())
    started(coach)

    def robo(t: float) -> list[Any]:
        return [*opening(), building(30, "ROBOTICSFACILITY")]

    lines = play(coach, robo, STUCK_AT, STUCK_AT + 120.0)
    assert not said(lines, "build_pause")
    assert not coach.build_paused


def test_a_late_cybernetics_core_is_a_slow_start() -> None:
    """The core itself stuck (a step build_skip keeps) with a second forge... nothing beyond
    the core can be there without it: no pause."""
    coach = coach_for("protoss", carrierturtle())
    started(coach, skipped=())
    early = [building(1, "NEXUS"), building(10, "PYLON"), building(11, "GATEWAY")]
    early += [building(12, "ASSIMILATOR"), building(13, "NEXUS"), building(14, "FORGE")]
    early += [worker(60 + i, "PROBE") for i in range(12)]
    lines = play(coach, lambda t: early, 120.0, 260.0, supply=24, upgrades=())
    assert not said(lines, "build_pause")
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "CYBERNETICSCORE"


def test_one_v_one_against_a_known_race_names_only_builds_meant_for_it() -> None:
    """The pipeline's pool: 1v1 against zerg, only builds meant for zerg (the start window's
    list); 3v3, all of the race's."""
    from copilot.pipeline import Copilot

    cfg = config(
        {
            "game": {"race": "protoss", "mode": "1v1", "opponent": {"race": "zerg"}},
            "coach": {"build": "carrierturtle"},
        }
    )
    copilot = Copilot(cfg, sink=_NoSink())
    pool = copilot.coach.suggest_pool
    assert pool is not None and pool and all("zerg" in b.vs for b in pool)
    assert copilot.coach.suggest_meant == {"zerg"}
    team = config({"game": {"race": "protoss", "mode": "3v3"}})
    assert len(Copilot(team, sink=_NoSink()).coach.suggest_pool or []) == len(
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
def test_other_races_pause_too(
    race: str, key: str, stuck: str, first: list[str], own: list[str], went: tuple[str, ...]
) -> None:
    """The build stays, its prompts pause, and the line names a build of the way the player went."""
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
    ((t, line),) = said(lines, "build_pause")
    record = coach.pause_record
    assert record is not None and record["from"] == key and record["key"] is not None
    named = load_library().find(record["key"], race)
    assert named is not None and set(went) <= {s.item for s in named.steps}, named.key
    assert line.text == load_messages(race=race).reminder("build_pause").format(key=named.key)
    assert coach.build is not None and coach.build.key == key  # not changed
    assert coach.build_paused and coach.held is tracker
    assert set(record["tech"]) <= rules_pause.build_tech(coach, named)
    assert record["fit"] > record["fit_before"]
    assert not build_prompts([(w, r) for w, r in lines if w >= t])


# ---------------------------------------------------------------- the parts


def test_tech_buildings_are_the_tech_not_the_economy() -> None:
    """From burnysc2's tables: what researches or is needed; no town hall, supply, gas or
    static defense (rule 3: the names are the installed burnysc2's)."""
    tech = rules_pause.tech_buildings()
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
    assert rules_pause.build_tech(coach, library_build("3gateblink")) == {
        "GATEWAY",
        "CYBERNETICSCORE",
        "TWILIGHTCOUNCIL",
        "BLINKTECH",
        "ROBOTICSFACILITY",
        "FORGE",
    }
    assert rules_pause.build_tech(coach, carrierturtle()) == {
        "GATEWAY",
        "CYBERNETICSCORE",
        "FORGE",
        "STARGATE",
        "FLEETBEACON",
    }


def test_research_being_researched_is_your_tech() -> None:
    facts = GameFacts(research={"BLINKTECH": 1593})
    coach = coach_for("protoss", carrierturtle(), facts=facts)
    started(coach)
    from fakes import order

    twilight = unit(31, "TWILIGHTCOUNCIL", is_structure=True, orders=[order(1593)])
    s = coach_snap([*opening(), twilight], 360.0)
    assert {"TWILIGHTCOUNCIL", "BLINKTECH"} <= rules_pause.your_tech(coach, s)


def test_the_printed_summary_mentions_the_pause() -> None:
    from copilot.telemetry.summary import _coach_lines

    pause = {
        "clock": "5:43",
        "stuck": "Stargate",
        "tech": ["ROBOTICSFACILITY", "TWILIGHTCOUNCIL"],
        "key": "3gateblink",
        "resumed": None,
    }
    build = {"done": 10, "steps": 41, "current": None, "paused": True, "pause": pause}
    assert _coach_lines({"build": build})[1:] == [
        "    build paused at 5:43: Stargate stuck, you went ROBOTICSFACILITY, TWILIGHTCOUNCIL; "
        "!build 3gateblink named"
    ]
    assert _coach_lines({"build": build})[0] == "  build: 10/41 steps done (paused)"
    resumed = {**pause, "resumed": {"clock": "6:00", "to": "3gateblink"}, "key": None}
    chat = {"clock": "6:00", "from": "carrierturtle", "to": "3gateblink", "resumed": True}
    build = {"done": 12, "steps": 30, "current": "Blink", "pause": resumed, "switches": [chat]}
    assert _coach_lines({"build": build}) == [
        "  build: 12/30 steps done (next: Blink)",
        "    build paused at 5:43: Stargate stuck, you went ROBOTICSFACILITY, TWILIGHTCOUNCIL; "
        "no build named; resumed at 6:00",
        "    build changed at 6:00: carrierturtle -> 3gateblink (!build)",
    ]
