"""The money for a build step came after its line (Steven, 2026-11-26: "比如系统提醒你该造兵营了,
但当时还没有足够的钱. 等有了足够的钱的时候, 我们能不能再次提醒用户?"): said once when it is
affordable, after what the copilot holds; build_behind counts from then. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from test_coach_steps import building, coach_for, snap, write_build

from copilot.coach.facts import GameFacts
from copilot.coach.rules import Reminder
from copilot.snapshot import Snapshot

BAY = "  - { supply: 12, item: ENGINEERINGBAY, say: 工程站, label: Engineering Bay }\n"
FACTS = GameFacts(costs={"ENGINEERINGBAY": (125, 0)}, supply={"ENGINEERINGBAY": 0.0})
LINES = ("build_next", "build_afford", "build_behind")


def money(s: Snapshot, minerals: int, vespene: int = 0) -> Snapshot:
    return replace(s, minerals=minerals, vespene=vespene)


def said(coach, s: Snapshot) -> list[Reminder]:  # type: ignore[no-untyped-def]
    return [r for r in coach.step(s, "auto", "auto") if r.rule in LINES]


def hall() -> list:  # type: ignore[type-arg]
    return [building(1, "COMMANDCENTER")]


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
