"""3v3 (Steven, 2026-12-17, "Both 3v3s first"; deviation 357): you, the copilot's teammate and a
Computer ally, or you and two Computer allies, against three Computers on Slowdive. Since
deviation 359 each launch pins every player's start (copilot/start_pins.py): the team maps keep
the source's start locations and move nobody."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import MELEE_SCRIPT, StartBot, config, eight_files, namespace
from pydantic import ValidationError
from sc2.position import Point2

from copilot import main as cli
from copilot import mpq, teams
from copilot.config import WITH_TEAMMATE
from copilot.team_maps import (
    OLD_PLACEMENT,
    TEAMS,
    WORKERS_SCRIPT,
    make_team_map,
    team_script,
)

MATE = {"race": "terran", "controller": "teammate"}


def test_3v3_with_the_teammate_or_with_two_computer_allies() -> None:
    assert "3v3" in WITH_TEAMMATE
    mixed = config({"game": {"mode": "3v3", "allies": [MATE, {"race": "zerg"}]}}).game
    assert mixed.has_teammate and [a.controller for a in mixed.allies] == ["teammate", "computer"]
    plain = config({"game": {"mode": "3v3"}}).game
    assert not plain.has_teammate and len(plain.allies) == 2 and len(plain.opponents) == 3
    for allies in ([{"race": "zerg"}, MATE], [MATE, MATE]):  # the teammate first, and one
        with pytest.raises(ValidationError, match="one teammate, the first ally"):
            config({"game": {"mode": "3v3", "allies": allies}})
    with pytest.raises(ValidationError, match="protoss or terran"):
        config({"game": {"mode": "3v3", "allies": [{**MATE, "race": "zerg"}, {}]}})


def test_the_command_line_3v3() -> None:
    game = cli._load_unchecked(namespace(mode="3v3", teammate=True, race="protoss")).game
    assert [(a.race, a.controller) for a in game.allies] == [
        ("terran", "teammate"),  # the defender, as in 2v3 and 2v4
        ("random", "computer"),
    ]
    assert game.map == "Slowdive_3v3_teammate" and len(game.opponents) == 3
    named = cli._load_unchecked(namespace(mode="3v3", teammate=True, ally="protoss,zerg")).game
    assert [(a.race, a.controller) for a in named.allies] == [
        ("protoss", "teammate"),
        ("zerg", "computer"),
    ]
    one = cli._load_unchecked(namespace(mode="3v3", teammate=True, ally="protoss")).game
    assert [a.race for a in one.allies] == ["protoss", "random"]  # --ally names the teammate
    plain = cli._load_unchecked(namespace(mode="3v3", ally="zerg")).game
    assert not plain.has_teammate and plain.map == "Slowdive_3v3"
    assert [a.race for a in plain.allies] == ["zerg", "zerg"]
    assert teams.teammate_map("Slowdive_3v3") == "Slowdive_3v3_teammate"
    assert teams.teammate_map("Slowdive_2v4") == "Slowdive_2v4"


# ---------------------------------------------------------------- the maps


def test_the_3v3_maps_keep_the_start_locations_and_move_nobody(tmp_path: Path) -> None:
    """Both 3v3 maps: the alliances (and the teammate's AI off, its workers left alone too), the
    source's start locations as they are; the launch pins everyone (deviation 359)."""
    assert TEAMS["3v3"] == ((1, 2, 3), (4, 5, 6))
    source = tmp_path / "Ladder" / "Slowdive.SC2Map"
    mpq.write(source, eight_files())
    made = make_team_map(source, "3v3", tmp_path, teammate=True)
    assert made == tmp_path / "Teams" / "Pinned" / "Slowdive_3v3_teammate.SC2Map"
    files = mpq.read_all(made)
    script = files["MapScript.galaxy"].decode("utf-8")
    assert WORKERS_SCRIPT in script and not any(old in script for old in OLD_PLACEMENT)
    assert files["Objects"] == eight_files()["Objects"]
    assert files["MapInfo"] == eight_files()["MapInfo"]  # no start pinned in the made map
    kind, _, mate, current = teams.read_team_map_full(made)
    assert kind == "3v3" and mate and current
    assert teams.map_problem("3v3", made.stem, made, teammate=True) is None
    problem = teams.map_problem("3v3", made.stem, made)
    assert problem is not None and "is a teammate map" in problem
    plain = make_team_map(source, "3v3", tmp_path)
    assert plain.stem == "Slowdive_3v3"
    script = mpq.read_all(plain)["MapScript.galaxy"].decode("utf-8")
    assert "AIStart(2" not in script  # the Computer allies' own AI
    kind, _, mate, current = teams.read_team_map_full(plain)
    assert kind == "3v3" and not mate and current
    assert teams.map_problem("3v3", plain.stem, plain) is None
    problem = teams.map_problem("3v3", plain.stem, plain, teammate=True)
    assert problem is not None and "teammate map" in problem


def test_a_map_that_moves_players_is_made_again(tmp_path: Path) -> None:
    """A team map made before deviation 359 moves us after MeleeInitUnits, or has its start
    locations all on the far side: it would fight the pins, so play refuses it and names the
    command that makes it again."""
    alone = team_script(MELEE_SCRIPT, TEAMS["3v3"], "3v3")
    for i, old in enumerate(OLD_PLACEMENT):
        path = tmp_path / "Teams" / "Pinned" / f"Old{i}_3v3.SC2Map"
        mpq.write(path, {"MapScript.galaxy": (alone + "\n" + old).encode()})
        assert not teams.read_team_map_full(path)[3]
        problem = teams.map_problem("3v3", path.stem, path)
        assert problem is not None and f"`copilot maps make-team Old{i} 3v3`" in problem
    mate = team_script(MELEE_SCRIPT, TEAMS["3v3"], "3v3", True)
    path = tmp_path / "Teams" / "Pinned" / "Mate_3v3_teammate.SC2Map"  # its workers taken by its AI
    mpq.write(path, {"MapScript.galaxy": mate.replace(WORKERS_SCRIPT, "").encode()})
    problem = teams.map_problem("3v3", path.stem, path, teammate=True)
    assert problem is not None and "`copilot maps make-team Mate 3v3 --teammate`" in problem


def test_4v4_waits() -> None:
    problem = teams.map_problem("4v4", "Slowdive_4v4", None)
    assert problem is not None and "not played yet" in problem


# ---------------------------------------------------------------- the enemies' starts


def test_only_the_enemies_pinned_starts_are_kept() -> None:
    """A pinned game: SC2 lists every other player's start, our allies' too (S10ac); only the
    enemies' are kept, so the enemy main, the plan's targets and scouting aim across the map."""
    ours, mate, ally = (163.5, 37.5), (184.5, 37.5), (201.5, 74.5)
    enemies = [(46.5, 173.5), (84.5, 210.5), (63.5, 210.5)]
    bot: Any = StartBot(ours, [mate, ally, *enemies])
    assert teams.keep_enemy_starts(bot, enemies)
    assert [(p.x, p.y) for p in bot.game_info.start_locations] == enemies
    assert not teams.keep_enemy_starts(bot, enemies)  # as it was: nothing dropped
    bot.enemy_start_locations = bot.game_info.start_locations
    assert teams.enemy_main_start(bot) == Point2((46.5, 173.5))
    missing: Any = StartBot(ours, [mate, *enemies[:2]])  # SC2 left one out: the pin counts
    assert teams.keep_enemy_starts(missing, enemies)
    assert len(missing.game_info.start_locations) == 3
    assert mate not in [(p.x, p.y) for p in missing.game_info.start_locations]
