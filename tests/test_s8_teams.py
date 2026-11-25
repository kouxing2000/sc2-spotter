"""S8 (teams) without SC2: the trials, how they are judged, and the lineup."""

from __future__ import annotations

import pytest
from sc2.data import Race
from sc2.player import Bot, Computer

from spikes import s8_teams as s8

LABELS = {1: "us", 2: "ally", 3: "enemy", 4: "enemy"}


def test_the_trials_and_their_order() -> None:
    early = s8.trials(1, [2, 3, 4])
    names = [p.name() for p in early]
    assert names[:3] == [
        "early 2 MARINE - 3 MARINE",
        "early 2 MARINE - 4 MARINE",
        "early 3 MARINE - 4 MARINE",
    ]
    assert names[3] == "early 2 SCV - 3 MARINE"  # does a Computer's marine shoot a worker
    assert names[4:7] == [f"early 1 SCV - {c} MARINE" for c in (2, 3, 4)]
    assert names[7:] == [f"early 1 MARINE - {c} MARINE" for c in (2, 3, 4)]
    late = s8.trials(1, [2, 3, 4], "late")
    assert [p.name() for p in late] == [f"late 1 SCV - {c} MARINE" for c in (2, 3, 4)]


def ran(pair: s8.Pair, attacked: list[int]) -> s8.Pair:
    pair.attacked = attacked
    pair.hostile = bool(attacked)
    return pair


def test_a_hit_is_evidence_and_a_miss_counts_only_late() -> None:
    early = [ran(p, []) for p in s8.trials(1, [2, 3, 4])]  # nobody fired: proves nothing
    late = [ran(p, [1]) if p.b != 2 else ran(p, []) for p in s8.trials(1, [2, 3, 4], "late")]
    assert s8.judge_trials(early + late, LABELS, 1) == []  # teams: the ally left our SCV alone

    ffa = [ran(p, [1]) for p in s8.trials(1, [2, 3, 4], "late")]  # the ally shot our SCV too
    own_side = "late 1 SCV - 2 MARINE: 2 attacked 1, on its own side"
    assert s8.judge_trials(ffa, LABELS, 1) == [own_side]

    shy = [ran(p, []) for p in s8.trials(1, [2, 3, 4], "late")]
    assert s8.judge_trials(shy, LABELS, 1) == [
        "player 3 (enemy) did not attack our SCV late",
        "player 4 (enemy) did not attack our SCV late",
    ]
    enemies_fought = ran(s8.Pair(3, 4, {3: "MARINE", 4: "MARINE"}), [3])
    assert s8.judge_trials([enemies_fought], LABELS, 1) == [
        "early 3 MARINE - 4 MARINE: 4 attacked 3, on its own side"
    ]
    not_run = s8.Pair(1, 2, {1: "SCV", 2: "MARINE"}, "late")
    assert "not run" in s8.judge_trials([not_run], LABELS, 1)[0]


def test_the_lineup_follows_the_order() -> None:
    bot = s8.S8Teams(["us", "enemy", "ally", "enemy"])
    players = s8.lineup(bot.order, bot)
    assert isinstance(players[0], Bot) and all(isinstance(p, Computer) for p in players[1:])
    assert [p.race for p in players] == [Race.Terran, Race.Zerg, Race.Protoss, Race.Terran]
    assert s8.races(["us", "ally", "enemy", "enemy"]) == [
        Race.Terran,
        Race.Protoss,
        Race.Zerg,
        Race.Terran,
    ]


def test_player_ids_are_checked_against_the_lineup() -> None:
    bot = s8.S8Teams(["us", "ally", "enemy", "enemy"], ["Terran", "Protoss", "Zerg", "Terran"])
    bot.players = [
        {"player_id": 1, "type": "Participant", "race_requested": "Terran"},
        {"player_id": 2, "type": "Computer", "race_requested": "Protoss"},
        {"player_id": 3, "type": "Computer", "race_requested": "Zerg"},
        {"player_id": 4, "type": "Computer", "race_requested": "Terran"},
    ]
    assert bot.ids_in_list_order()
    bot.players[1]["race_requested"] = "Zerg"
    assert not bot.ids_in_list_order()


@pytest.mark.parametrize("order", ["ally,us,enemy,enemy", "us,ally,enemy", "us,ally,ally,enemy"])
def test_an_order_without_us_first_stops_before_sc2(
    order: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert s8.main(["--order", order]) == 2  # burnysc2: the first player is a Human or a Bot
    assert "us first" in capsys.readouterr().err
