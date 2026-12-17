"""3v3 (Steven, 2026-12-17, "Both 3v3s first"; deviation 355): you, the copilot's teammate and a
Computer ally, or you and two Computer allies, against three Computers on Slowdive. A Computer
cannot be moved (spikes S10s, S10y), so SC2's checked seeds (team_seeds, spike S10ab) start the
Computer allies on one side and the enemies on the other; the teammate's map moves us and the
teammate next to the Computer ally."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import MELEE_SCRIPT, SLOWDIVE, StartBot, config, eight_files, namespace
from pydantic import ValidationError
from sc2.position import Point2

from copilot import main as cli
from copilot import mpq, teams
from copilot.config import MOVED_MODES, SEEDED_MODES, TEAM_SEEDS, WITH_TEAMMATE
from copilot.team_maps import (
    FAR_STARTS_MARKER,
    PAIR_MARKER,
    PLACE_CALL,
    PLACE_ONE_MARKER,
    TEAMS,
    WORKERS_SCRIPT,
    make_team_map,
    place_funcs,
    team_script,
)

MATE = {"race": "terran", "controller": "teammate"}


def test_3v3_with_the_teammate_or_with_two_computer_allies() -> None:
    assert "3v3" in WITH_TEAMMATE and "3v3" in MOVED_MODES and SEEDED_MODES == ("3v3",)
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


# ---------------------------------------------------------------- checked seeds


def test_a_3v3_takes_a_checked_seed_for_its_map_and_races() -> None:
    """Spike S10ab: the same lineup and seed, the same starts; random races and set ones
    start in other places (S10u), a mix has no list."""
    seeds = {"Slowdive_3v3_teammate": {"random": [1, 6], "set": [13]}}
    game = config(
        {
            "game": {
                "mode": "3v3",
                "map": "Slowdive_3v3_teammate",
                "team_seeds": seeds,
                "allies": [MATE, {"race": "random"}],
                "opponent": {"race": "random"},
            }
        }
    ).game
    assert teams.seed_races(game) == ["random"] * 4  # not the teammate's set race
    assert teams.team_seed(game) in (1, 6) and teams.team_seed(game, 3) == 6
    assert teams.game_starts_risk(game) is None and teams.game_starts_risk(game, 6) is None
    assert teams.game_starts_risk(game, 2) == "unchecked"  # a seed given, not a checked one
    zerg = game.opponents[0].model_copy(update={"race": "zerg"})
    mixed = game.model_copy(update={"opponents": [zerg] * 3})
    assert teams.seed_kind(teams.seed_races(mixed)) is None
    assert teams.team_seed(mixed) is None and teams.game_starts_risk(mixed) == "mixed"
    plain = game.model_copy(update={"map": "Other_3v3"})  # none checked for it
    assert teams.team_seed(plain) is None and teams.game_starts_risk(plain) == "unchecked"
    two = config({"game": {"mode": "2v3"}}).game  # 2v3, 2v4: no seeds needed (deviation 349)
    assert teams.team_seed(two) is None and teams.game_starts_risk(two) is None
    words = teams.starts_warning("mixed", "3v3", "en")
    assert words.startswith("3v3: the computers mix random and set races")
    assert "3v3" in teams.starts_warning("unchecked", "3v3", "zh")


def test_the_default_seeds_cover_both_3v3_maps() -> None:
    game = config({"game": {"mode": "3v3"}}).game
    assert set(game.team_seeds) == set(TEAM_SEEDS) == {"Slowdive_3v3", "Slowdive_3v3_teammate"}
    for kinds in TEAM_SEEDS.values():
        assert kinds["random"] and kinds["set"]  # S10ab found some for each


# ---------------------------------------------------------------- the maps


def test_the_3v3_teammate_map_keeps_us_away_from_the_enemies_only(tmp_path: Path) -> None:
    """Player 3 is our Computer ally: its start is taken, but the free pair is chosen by the
    nearest enemy (players 4-6). 2v3 and 2v4 keep measuring from every Computer (byte for
    byte the script they had)."""
    assert TEAMS["3v3"] == ((1, 2, 3), (4, 5, 6))
    funcs = "\n".join(place_funcs(SLOWDIVE, 4))
    assert "if (p >= 4 && d < safe[i]) {" in funcs and "p = 3;" in funcs
    assert "if (d < 2.0) {" in funcs  # any Computer's start is taken
    old = "\n".join(place_funcs(SLOWDIVE))
    assert "                if (d < safe[i]) {" in old and "p >= " not in old
    source = tmp_path / "Ladder" / "Slowdive.SC2Map"
    mpq.write(source, eight_files())
    made = make_team_map(source, "3v3", tmp_path, teammate=True)
    assert made == tmp_path / "Teams" / "Slowdive_3v3_teammate.SC2Map"
    files = mpq.read_all(made)
    script = files["MapScript.galaxy"].decode("utf-8")
    assert PLACE_CALL in script and WORKERS_SCRIPT in script
    assert "if (p >= 4 && d < safe[i]) {" in script
    assert files["Objects"] == eight_files()["Objects"]  # starts on both sides, as the source
    kind, _, mate, current = teams.read_team_map_full(made)
    assert kind == "3v3" and mate and current
    assert teams.map_problem("3v3", made.stem, made, teammate=True) is None
    assert FAR_STARTS_MARKER not in script and PLACE_ONE_MARKER not in script
    problem = teams.map_problem("3v3", made.stem, made)
    assert problem is not None and "is a teammate map" in problem
    old = tmp_path / "Teams" / "Old_3v3_teammate.SC2Map"  # without the workers script
    moved = team_script(MELEE_SCRIPT, TEAMS["3v3"], "3v3", True, SLOWDIVE)
    mpq.write(old, {"MapScript.galaxy": moved.replace(WORKERS_SCRIPT, "").encode()})
    assert not teams.read_team_map_full(old)[3]


def test_the_3v3_map_with_two_computer_allies_moves_us_alone(tmp_path: Path) -> None:
    """Players 2 and 3 are Computers: their starts are taken and neither is moved; we go to
    the free start farthest from the nearest enemy, our allies' side on a checked seed (S10ab:
    with set races seed 19 starts us among the enemies)."""
    funcs = "\n".join(place_funcs(SLOWDIVE, 4, mate=False))
    assert PLACE_ONE_MARKER in funcs and FAR_STARTS_MARKER not in funcs
    assert "p = 2;" in funcs and "if (p >= 4 && d < safe[i]) {" in funcs
    assert "gf_CopilotMoveGroup(g1, ours, s[bi]);" in funcs
    assert "PlayerStartLocation(2)" not in funcs and "g2" not in funcs  # nobody else moves
    assert funcs.count("{") == funcs.count("}")
    source = tmp_path / "Ladder" / "Slowdive.SC2Map"
    mpq.write(source, eight_files())
    plain = make_team_map(source, "3v3", tmp_path)
    assert plain.stem == "Slowdive_3v3"
    script = mpq.read_all(plain)["MapScript.galaxy"].decode("utf-8")
    assert PLACE_CALL in script and PLACE_ONE_MARKER in script and PAIR_MARKER not in script
    assert "AIStart(2" not in script  # the Computer allies' own AI
    kind, _, mate, current = teams.read_team_map_full(plain)
    assert kind == "3v3" and not mate and current
    assert teams.map_problem("3v3", plain.stem, plain) is None
    problem = teams.map_problem("3v3", plain.stem, plain, teammate=True)
    assert problem is not None and "teammate map" in problem
    unplaced = tmp_path / "Teams" / "Old_3v3.SC2Map"  # made before it moved us
    alone = team_script(MELEE_SCRIPT, TEAMS["3v3"], "3v3")
    mpq.write(unplaced, {"MapScript.galaxy": alone.encode()})
    problem = teams.map_problem("3v3", unplaced.stem, unplaced)
    assert problem is not None and "`copilot maps make-team Old 3v3`" in problem


def test_4v4_waits() -> None:
    problem = teams.map_problem("4v4", "Slowdive_4v4", None)
    assert problem is not None and "not played yet" in problem


# ---------------------------------------------------------------- our side's starts


def test_on_a_checked_seed_our_sides_empty_starts_are_no_enemys() -> None:
    """3v3 on a checked seed: every enemy across the map, so the empty starts on our side (the
    teammate's old one, a free one) are dropped; on another seed only our own."""
    sc2 = [p for p in SLOWDIVE if p != (184.5, 37.5)]  # SC2 put us there; we were moved
    bot: Any = StartBot((163.5, 37.5), sc2)
    assert teams.forget_own_start(bot, whole_side=True)
    assert {(p.x, p.y) for p in bot.game_info.start_locations} == {
        (46.5, 173.5),
        (84.5, 210.5),
        (63.5, 210.5),
        (45.5, 195.5),
    }
    other: Any = StartBot((163.5, 37.5), sc2)
    assert teams.forget_own_start(other)
    assert len(other.game_info.start_locations) == 6


def test_in_3v3_the_enemy_main_is_across_the_map() -> None:
    sc2 = [p for p in SLOWDIVE if p != (184.5, 37.5)]
    bot: Any = StartBot((163.5, 37.5), sc2)
    bot.enemy_start_locations = [Point2(p) for p in sc2 if p != (163.5, 37.5)]
    bot.cfg = config({"game": {"mode": "3v3"}})
    assert teams.enemy_main_start(bot) == Point2((46.5, 173.5))
