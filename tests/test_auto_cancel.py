"""auto_cancel (copilot/macro/auto_cancel.py, deviation 150): a building under construction or a
cocoon about to be destroyed before it is done is cancelled, when that keeps min_value. What SC2
gives back was measured first (scenario cancel_refunds): 75% of a building and a Zerg drone; a
cocoon's unit; research, units in training and building morphs are refunded when the building
dies, so they are never cancelled.

The fake game has no game data: each test gives the behavior the build times and costs its
bot_query would read.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import Game, config, unit
from sc2.ids.ability_id import AbilityId

from copilot.macro.auto_cancel import CANCEL_BUILDING, AutoCancel
from copilot.snapshot import UnitView

DEPOT = 50


def depot(progress: float = 0.5, hp: float = 400.0, **kw: Any) -> UnitView:
    return unit(
        DEPOT, "SUPPLYDEPOT", (60.0, 50.0), is_structure=True, build_progress=progress,
        health_max=400.0, health_percentage=hp / 400.0, **kw,
    )  # fmt: skip


def game_with(
    *units: UnitView, race: str = "terran", changes: dict[str, Any] | None = None
) -> Game:
    game = Game(config({"game": {"race": race}, **(changes or {})}))
    game.add(*units)
    cancel = canceller(game)
    cancel.build_s.update(
        {"SUPPLYDEPOT": 21.4, "SPAWNINGPOOL": 46.4, "RAVAGER": 12.1, "BANELING": 14.3}
    )
    cancel.costs.update({"SUPPLYDEPOT": (100, 0), "SPAWNINGPOOL": (200, 0), "ROACH": (75, 25),
                         "ZERGLING": (25, 0)})  # fmt: skip
    return game


def canceller(game: Game) -> AutoCancel:
    behavior = game.copilot.behaviors["auto_cancel"]
    assert isinstance(behavior, AutoCancel)
    return behavior


def cancels(sent: list[tuple[int, Any]]) -> list[tuple[int, int]]:
    return [(t, c.ability_id) for t, c in sent if c.target_tag is None and c.target_point is None
            and c.ability_id in (CANCEL_BUILDING, 3659, 2331)]  # fmt: skip


def hit(game: Game, tag: int, per_tick: float, ticks: int) -> list[tuple[int, int]]:
    """`per_tick` hit points off the unit each step; the cancels sent."""
    out: list[tuple[int, int]] = []
    for _ in range(ticks):
        u = game.own[tag]
        hp = max(1.0, u.health_percentage * u.health_max - per_tick)
        game.own[tag] = replace(u, health_percentage=hp / u.health_max)
        out += cancels(game.tick()[1])
    return out


def test_a_building_about_to_die_is_cancelled() -> None:
    """400 hp, 60 a step (about 670 a second): gone in well under 1.5 s, half built (10 s left)."""
    game = game_with(depot())
    sent = hit(game, DEPOT, 60.0, 6)
    assert sent == [(DEPOT, CANCEL_BUILDING)]  # once
    report = canceller(game).report()
    assert report["cancels"] == {"building": 1, "cocoon": 0}
    assert report["saved"] == 75  # 75% of 100 (a Terran SCV is not given back)
    assert "1 buildings under construction" in report["line"]


def test_no_cancel_without_a_reason() -> None:
    slow = game_with(depot())
    assert hit(slow, DEPOT, 2.0, 30) == []  # 2 a step: minutes to die
    done_first = game_with(depot(progress=0.99))
    assert hit(done_first, DEPOT, 40.0, 6) == []  # 0.2 s of building left: it finishes first
    cheap = game_with(depot())
    canceller(cheap).costs["SUPPLYDEPOT"] = (25, 0)  # 19 back: under min_value 50
    assert hit(cheap, DEPOT, 60.0, 6) == []
    unknown = Game(config({"game": {"race": "terran"}}))
    unknown.add(depot())  # no game data yet: nothing to weigh
    assert hit(unknown, DEPOT, 60.0, 6) == []


def test_one_you_commanded_is_yours() -> None:
    game = game_with(depot())
    game.human_command(AbilityId.CANCEL_BUILDINPROGRESS.value, [DEPOT])
    assert hit(game, DEPOT, 60.0, 6) == []  # within human_hold_s (5 s)


def test_a_cocoon_with_a_unit_worth_it() -> None:
    """Zerg: a ravager cocoon gives its roach back (100); a baneling cocoon only a zergling
    (25, under min_value: left alone). Their measured cancels: 2331 and 3659."""
    cocoon = unit(70, "RAVAGERCOCOON", (60.0, 50.0), health_max=100.0, health_percentage=1.0)
    game = game_with(cocoon, race="zerg")
    assert hit(game, 70, 20.0, 6) == [(70, 2331)]
    assert canceller(game).report()["cancels"] == {"building": 0, "cocoon": 1}
    ling = unit(71, "BANELINGCOCOON", (60.0, 50.0), health_max=50.0, health_percentage=1.0)
    small = game_with(ling, race="zerg")
    assert hit(small, 71, 10.0, 6) == []
    off = game_with(cocoon, race="zerg", changes={"macro": {"auto_cancel": {"cocoons": False}}})
    assert hit(off, 70, 20.0, 6) == []


def test_a_burst_that_just_began_counts_at_its_own_rate() -> None:
    """Full for 3 s, then 160 off a 400 depot in two steps (0.18 s): over the whole 1.5 s window
    that read as 107 a second (2.25 s left: not cancelled; lean 2026-11-26 lost a ravager cocoon
    so); over its last third (0.5 s) it is 330 a second, 0.7 s left: cancelled."""
    game = game_with(depot())
    assert hit(game, DEPOT, 0.0, 34) == []  # 3 s untouched
    assert hit(game, DEPOT, 80.0, 2) == [(DEPOT, CANCEL_BUILDING)]


def test_one_hit_on_a_unit_just_seen_is_no_burst() -> None:
    """A cocoon seen for one step and hit once (11 off 100): each rate is over at least its
    span (0.5 s: 22 a second, 4 s left), not over one step (123 a second, 0.7 s)."""
    cocoon = unit(70, "RAVAGERCOCOON", (60.0, 50.0), health_max=100.0, health_percentage=1.0)
    game = game_with(cocoon, race="zerg")
    assert hit(game, 70, 0.0, 1) == []
    assert hit(game, 70, 11.0, 1) == []


def test_a_cocoon_is_cancelled_earlier_than_a_building() -> None:
    """cocoon_death_s (3 s) for a cocoon: its unit comes out with what the cocoon has left.
    About 2.5-3 s left all the way: the cocoon is cancelled, a building is not (death_s 1.5)."""
    cocoon = unit(70, "RAVAGERCOCOON", (60.0, 50.0), health_max=100.0, health_percentage=1.0)
    game = game_with(cocoon, race="zerg")
    assert hit(game, 70, 2.5, 12) == [(70, 2331)]
    building = game_with(depot())
    assert hit(building, DEPOT, 10.0, 12) == []
    late = {"macro": {"auto_cancel": {"cocoon_death_s": 1.5}}}
    as_before = game_with(cocoon, race="zerg", changes=late)
    assert hit(as_before, 70, 2.5, 12) == []


def test_a_zerg_building_gives_its_drone_back() -> None:
    pool = unit(
        80, "SPAWNINGPOOL", (60.0, 50.0), is_structure=True, build_progress=0.3,
        health_max=1000.0, health_percentage=0.5,
    )  # fmt: skip
    game = game_with(pool, race="zerg")
    assert hit(game, 80, 100.0, 6) == [(80, CANCEL_BUILDING)]
    assert canceller(game).report()["saved"] == 200  # 75% of 200, and the drone (50)


def test_a_building_gaining_hit_points_as_it_builds_is_not_dying() -> None:
    """Under construction its hit points grow with its progress: not damage."""
    game = game_with(depot(progress=0.2, hp=80.0))
    for i in range(30):
        u = game.own[DEPOT]
        p = 0.2 + 0.01 * (i + 1)
        game.own[DEPOT] = replace(u, build_progress=p, health_percentage=p)
        assert cancels(game.tick()[1]) == []


def test_remind_says_it_once_a_cooldown_and_cancels_nothing() -> None:
    game = game_with(depot(), changes={"macro": {"auto_cancel": {"mode": "remind"}}})
    assert hit(game, DEPOT, 60.0, 6) == []
    spoken = [text for text, _ in game.speaker.lines]
    assert spoken.count("快取消！") == 1
    assert game.copilot.coach.make_line == "Cancel now: Supplydepot"
    assert canceller(game).report()["lines"] == 1
