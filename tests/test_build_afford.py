"""The money for a build step came after its line (Steven, 2026-11-26: "比如系统提醒你该造兵营了,
但当时还没有足够的钱. 等有了足够的钱的时候, 我们能不能再次提醒用户?"): said once when it is
affordable, after what the copilot holds; build_behind counts from then. Every race ("钱够了再
提醒 这个是所有种族通用的"): who makes it must be there (a worker, a larva), a Protoss building
needs power, a warp-gate unit a warp gate off its cooldown and a power field. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from test_coach_steps import building, coach_for, snap, write_build

from copilot.coach.facts import GameFacts
from copilot.coach.rules import Reminder
from copilot.races.protoss_coach import ProtossCoach
from copilot.snapshot import Snapshot, UnitView

BAY = "  - { supply: 12, item: ENGINEERINGBAY, say: 工程站, label: Engineering Bay }\n"
FACTS = GameFacts(costs={"ENGINEERINGBAY": (125, 0)}, supply={"ENGINEERINGBAY": 0.0})
LINES = ("build_next", "build_afford", "build_behind")


def money(s: Snapshot, minerals: int, vespene: int = 0) -> Snapshot:
    return replace(s, minerals=minerals, vespene=vespene)


def said(coach, s: Snapshot) -> list[Reminder]:  # type: ignore[no-untyped-def]
    return [r for r in coach.step(s, "auto", "auto") if r.rule in LINES]


def hall() -> list:  # type: ignore[type-arg]
    return [building(1, "COMMANDCENTER"), worker(90, "SCV")]


def worker(tag: int, name: str) -> UnitView:
    return UnitView(tag=tag, type_name=name, position=(50.0, 50.0))


def run(
    coach, start: float, seconds: float, minerals: int, free: tuple[int, int] | None = None
) -> list[tuple[float, str]]:  # type: ignore[no-untyped-def]
    out = []
    t = start
    while t < start + seconds:
        coach.money_free = free
        out += [(t, r.rule) for r in said(coach, money(snap(hall(), t), minerals))]
        t += 0.5
    return out


def test_short_at_the_line_then_said_once_when_affordable(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    first = said(coach, money(snap(hall(), 1.0), 50))
    assert [r.rule for r in first] == ["build_next"]
    assert run(coach, 1.5, 5.0, 100) == []  # still short: no line
    lines = run(coach, 6.5, 2.0, 130)
    assert [rule for _, rule in lines] == ["build_afford"]
    assert coach.make_line is not None and coach.make_line.startswith(
        "Can afford now: Engineering Bay"
    )
    assert run(coach, 8.5, 5.0, 200) == []  # once a step


def test_the_afford_line_has_the_build_next_words_and_keys(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    said(coach, money(snap(hall(), 1.0), 50))
    (line,) = [
        r
        for r in coach.step(money(snap(hall(), 3.0), 150), "auto", "auto")
        if r.rule == "build_afford"
    ]
    assert line.text == coach.messages.build_line("build_afford", "工程站")
    assert line.keys == coach.hotkeys.get("ENGINEERINGBAY") and line.steps == (0,)


def test_affordable_from_the_start_is_said_twice_at_most_as_before(tmp_path: Path) -> None:
    """Steven 2026-11-23 ("两次就够了"): next and behind; no afford line for a step whose money
    was there when it was said."""
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    lines = run(coach, 1.0, 40.0, 400)
    assert [rule for _, rule in lines] == ["build_next", "build_behind"]


def test_short_at_first_three_lines_and_behind_counts_from_the_money(tmp_path: Path) -> None:
    """next, can afford, behind: behind_s after the money was there, not after the line."""
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    lines = run(coach, 1.0, 20.0, 50)  # 20 s short of money: never behind
    assert [rule for _, rule in lines] == ["build_next"]
    lines = run(coach, 21.0, 30.0, 400)
    assert [rule for _, rule in lines] == ["build_afford", "build_behind"]
    (afford_at, _), (behind_at, _) = lines
    assert behind_at - afford_at >= coach.cfg.build_behind.behind_s


def test_what_the_copilot_holds_is_not_yours_to_spend(tmp_path: Path) -> None:
    """auto_supply holds 100 for a depot: 200 minerals leave 100, short of the bay's 125."""
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    said(coach, money(snap(hall(), 1.0), 50))
    assert run(coach, 1.5, 3.0, 200, free=(100, 0)) == []
    assert [rule for _, rule in run(coach, 4.5, 1.0, 230, free=(130, 0))] == ["build_afford"]


def test_started_already_nothing_to_say(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    said(coach, money(snap(hall(), 1.0), 50))
    started = [*hall(), building(2, "ENGINEERINGBAY", progress=0.1)]
    lines = [r.rule for r in coach.step(money(snap(started, 3.0), 300), "auto", "auto")]
    assert "build_afford" not in lines


def test_supply_and_the_buildings_it_needs_count_too(tmp_path: Path) -> None:
    """A marine needs a finished barracks and 1 supply: its money alone is not enough."""
    marine = "  - { supply: 12, item: MARINE, say: 陆战队员, label: Marine }\n"
    facts = GameFacts(costs={"MARINE": (50, 0)}, supply={"MARINE": 1.0})
    coach = coach_for("terran", write_build(tmp_path, "terran", marine), facts=facts)
    said(coach, money(snap(hall(), 1.0), 20))
    assert run(coach, 1.5, 2.0, 200) == []  # no barracks
    rax = [*hall(), building(3, "BARRACKS")]
    full = replace(money(snap(rax, 4.0), 200), supply_used=15, supply_cap=15)
    assert [r.rule for r in coach.step(full, "auto", "auto") if r.rule == "build_afford"] == []
    room = replace(full, time=5.0, loop=112, supply_cap=23)
    assert [r.rule for r in coach.step(room, "auto", "auto") if r.rule == "build_afford"] == [
        "build_afford"
    ]


# ------------------------------------------------------------ every race (Coach.can_make)


def afford_lines(coach, own: list, t: float, minerals: int, **kw) -> list[str]:  # type: ignore[no-untyped-def, type-arg]
    s = replace(money(snap(own, t), minerals), **kw)
    return [r.rule for r in coach.step(s, "auto", "auto") if r.rule == "build_afford"]


def test_terran_a_building_needs_an_scv(tmp_path: Path) -> None:
    coach = coach_for("terran", write_build(tmp_path, "terran", BAY), facts=FACTS)
    said(coach, money(snap(hall(), 1.0), 50))
    no_scv = [building(1, "COMMANDCENTER")]
    assert afford_lines(coach, no_scv, 2.0, 300) == []
    assert afford_lines(coach, hall(), 2.5, 300) == ["build_afford"]


ZERG = [building(1, "HATCHERY"), worker(90, "DRONE")]


def test_zerg_a_larva_unit_needs_a_larva(tmp_path: Path) -> None:
    drone = "  - { supply: 12, item: DRONE, say: 工蜂, label: Drone }\n"
    facts = GameFacts(costs={"DRONE": (50, 0)}, supply={"DRONE": 1.0})
    coach = coach_for("zerg", write_build(tmp_path, "zerg", drone), facts=facts)
    said(coach, money(snap(ZERG, 1.0), 20))
    room = {"supply_used": 12, "supply_cap": 14}
    assert afford_lines(coach, ZERG, 2.0, 200, **room) == []  # no larva: cannot start it
    larva = [*ZERG, worker(91, "LARVA")]
    assert afford_lines(coach, larva, 2.5, 200, **room) == ["build_afford"]


def test_zerg_a_building_needs_a_drone(tmp_path: Path) -> None:
    evo = "  - { supply: 12, item: EVOLUTIONCHAMBER, say: 进化腔, label: Evolution Chamber }\n"
    facts = GameFacts(costs={"EVOLUTIONCHAMBER": (75, 0)}, supply={"EVOLUTIONCHAMBER": 0.0})
    coach = coach_for("zerg", write_build(tmp_path, "zerg", evo), facts=facts)
    said(coach, money(snap(ZERG, 1.0), 20))
    assert afford_lines(coach, [building(1, "HATCHERY")], 2.0, 200) == []  # no drone
    assert afford_lines(coach, ZERG, 2.5, 200) == ["build_afford"]


TOSS = [building(1, "NEXUS"), worker(90, "PROBE")]
FORGE = "  - { supply: 12, item: FORGE, say: 锻炉, label: Forge }\n"
FORGE_FACTS = GameFacts(costs={"FORGE": (150, 0)}, supply={"FORGE": 0.0})


def toss(tmp_path: Path, step: str, facts: GameFacts) -> ProtossCoach:
    """The Protoss coach, as the game builds it: power and warp gates are its _race_can_make."""
    coach = coach_for(
        "protoss", write_build(tmp_path, "protoss", step), facts=facts, cls=ProtossCoach
    )
    assert isinstance(coach, ProtossCoach)
    return coach


def test_protoss_a_building_needs_a_finished_pylon(tmp_path: Path) -> None:
    coach = toss(tmp_path, FORGE, FORGE_FACTS)
    said(coach, money(snap(TOSS, 1.0), 50))
    assert afford_lines(coach, TOSS, 2.0, 300) == []  # no power anywhere
    building_pylon = [*TOSS, building(2, "PYLON", progress=0.5)]
    assert afford_lines(coach, building_pylon, 2.5, 300) == []
    powered = [*TOSS, building(2, "PYLON")]
    assert afford_lines(coach, powered, 3.0, 300) == ["build_afford"]


def test_protoss_a_nexus_needs_no_power(tmp_path: Path) -> None:
    nexus = "  - { supply: 12, item: NEXUS, say: 开分矿, label: Nexus }\n"
    facts = GameFacts(costs={"NEXUS": (400, 0)}, supply={"NEXUS": 0.0})
    coach = toss(tmp_path, nexus, facts)
    said(coach, money(snap(TOSS, 1.0), 50))
    assert afford_lines(coach, TOSS, 2.0, 500) == ["build_afford"]


STALKER = "  - { supply: 12, item: STALKER, say: 追猎者, label: Stalker }\n"
STALKER_FACTS = GameFacts(costs={"STALKER": (125, 50)}, supply={"STALKER": 2.0})
WARPED = [
    *TOSS,
    building(2, "PYLON"),
    building(3, "CYBERNETICSCORE"),
    building(4, "WARPGATE"),
]
ROOM = {"supply_used": 12, "supply_cap": 23, "vespene": 100}


def gates_at(coach: ProtossCoach, t: float, gates: list[int], warping: tuple = ()) -> None:  # type: ignore[type-arg]
    """What ProtossCoach.bot_query reads each step: the powered warp gates, the units warping
    in (a warp-in shows as its unit, warping)."""
    coach.warps.observe(round(t * 22.4), gates, warping)


def test_protoss_a_warp_gate_must_be_off_its_cooldown(tmp_path: Path) -> None:
    """The cooldown is the WarpTracker's, from protoss.yaml's warpgate_cooldowns (the one
    table; the shared coach counted warp-in commands by its own before, 2026-11-27)."""
    coach = toss(tmp_path, STALKER, STALKER_FACTS)
    gates_at(coach, 1.0, [4])
    said(coach, replace(money(snap(WARPED, 1.0), 50), **ROOM))
    gates_at(coach, 2.0, [4], ((50, "ZEALOT"),))  # the human warped a zealot in at 2.0
    cooldown = coach.settings.warpgate_cooldowns["ZEALOT"]  # type: ignore[attr-defined]
    for t, said_then in (
        (2.5, []),
        (2.0 + cooldown - 0.5, []),
        (2.0 + cooldown + 0.5, ["build_afford"]),
    ):
        gates_at(coach, t, [4])
        assert afford_lines(coach, WARPED, t, 300, **ROOM) == said_then, t


def test_protoss_a_warp_in_needs_a_powered_warp_gate_but_a_gateway_does_not(tmp_path: Path) -> None:
    coach = toss(tmp_path, STALKER, STALKER_FACTS)
    unpowered = [u for u in WARPED if u.type_name != "PYLON"]
    said(coach, replace(money(snap(unpowered, 1.0), 50), **ROOM))
    gates_at(coach, 2.0, [])  # its pylon died: the game says the gate has no power
    assert afford_lines(coach, unpowered, 2.0, 300, **ROOM) == []  # nowhere to warp in
    prism = [*unpowered, worker(5, "WARPPRISMPHASING")]
    gates_at(coach, 2.5, [4])  # a phasing warp prism powers it
    assert afford_lines(coach, prism, 2.5, 300, **ROOM) == ["build_afford"]
    other = toss(tmp_path, STALKER, STALKER_FACTS)
    gateway = [*TOSS, building(3, "CYBERNETICSCORE"), building(6, "GATEWAY")]
    said(other, replace(money(snap(gateway, 1.0), 50), **ROOM))
    assert afford_lines(other, gateway, 2.0, 300, **ROOM) == ["build_afford"]  # trains there
