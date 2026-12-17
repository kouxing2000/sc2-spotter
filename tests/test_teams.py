"""Team games without SC2 (copilot/teams.py; Steven 2026-11-25: "start 2 v2 is fine"): the
lineup in the config and on the command line, the player list, the map a mode needs, where the
enemies start, allies kept apart in the snapshot, and micro that ignores them."""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config, effect, ling, marine, player_table, snapshot, unit
from pydantic import ValidationError
from sc2.data import Difficulty, Race
from sc2.player import Bot, Computer

from copilot import main as cli
from copilot import mpq, runner, teams
from copilot.micro.registry import build_behaviors
from copilot.races import get_race
from copilot.snapshot import ALLIANCE_ALLY, OpenTerrain, SnapshotBuilder

# ---------------------------------------------------------------- the lineup


def test_specs() -> None:
    assert teams.parse_spec("zerg", None, None) == {"race": "zerg"}
    assert teams.parse_spec("Zerg:Hard", "Easy", "Rush") == {
        "race": "zerg",
        "difficulty": "Hard",
        "ai_build": "Rush",
    }
    assert teams.parse_spec("terran::Air", "Easy", None) == {
        "race": "terran",
        "difficulty": "Easy",
        "ai_build": "Air",
    }
    assert [s["race"] for s in teams.parse_specs("zerg, protoss:Hard")] == ["zerg", "protoss"]
    assert teams.parse_specs(None) == []
    with pytest.raises(teams.TeamError, match="RACE"):
        teams.parse_spec("zerg:Hard:Rush:extra", None, None)


def test_the_config_lineup() -> None:
    one = config()
    assert one.game.mode == "1v1" and one.game.lineup() == ([], [one.game.opponent])
    two = config({"game": {"mode": "2v2", "opponent": {"difficulty": "Hard"}}})
    allies, opponents = two.game.lineup()
    assert [a.race for a in allies] == ["random"] and allies[0].difficulty == "Hard"
    assert [(o.race, o.difficulty) for o in opponents] == [("zerg", "Hard")] * 2
    given = config(
        {
            "game": {
                "mode": "2v2",
                "allies": [{"race": "protoss"}],
                "opponents": [{"race": "terran", "difficulty": "Easy"}, {"race": "zerg"}],
            }
        }
    )
    assert given.game.opponent.race == "terran"  # the first: the coach's matchup
    assert config({"game": {"opponents": [{"race": "protoss"}]}}).game.opponent.race == "protoss"
    assert config({"game": {"mode": "3v3"}}).game.lineup()[1][2].race == "zerg"  # accepted
    alone = config({"game": {"mode": "1v3", "opponent": {"difficulty": "Harder"}}}).game
    assert alone.lineup()[0] == []  # deviation 302: you alone, no ally
    assert [(o.race, o.difficulty) for o in alone.lineup()[1]] == [("zerg", "Harder")] * 3
    assert len(config({"game": {"mode": "1v2"}}).game.lineup()[1]) == 2


def test_alone_the_computers_build_up_first_unless_told() -> None:
    """Steven, 2026-12-15, "默认 Macro": on the command line, 1v2, 1v3 computers with no
    style of their own play Macro (game.team_ai_builds); a style given wins; 1v1 and 2v2 as
    before."""
    assert config().game.team_ai_builds == {
        "1v2": "Macro",
        "1v3": "Macro",
        "2v3": "Macro",
        "2v4": "Macro",
    }
    assert cli._load_unchecked(namespace(vs="zerg")).game.opponent.ai_build == "RandomBuild"
    assert cli._load_unchecked(namespace(mode="2v2")).game.opponents[0].ai_build == "RandomBuild"
    three = cli._load_unchecked(namespace(mode="1v3", vs="zerg:Hard:Power,terran,protoss")).game
    assert [o.ai_build for o in three.opponents] == ["Power", "Macro", "Macro"]
    rush = cli._load_unchecked(namespace(mode="1v3", vs="zerg", ai_build="Rush")).game
    assert [o.ai_build for o in rush.opponents] == ["Rush"] * 3
    plain = cli._load_unchecked(namespace(mode="1v2")).game
    assert [o.ai_build for o in plain.opponents] == ["Macro"] * 2
    with pytest.raises(ValidationError, match="not a team mode"):
        config({"game": {"team_ai_builds": {"1v1": "Macro"}}})
    with pytest.raises(ValidationError, match="unknown ai_build"):
        config({"game": {"team_ai_builds": {"1v3": "Turtle"}}})


@pytest.mark.parametrize(
    ("game", "says"),
    [
        ({"allies": [{"race": "zerg"}]}, "a 1v1 game has none"),
        ({"opponents": [{"race": "zerg"}, {"race": "zerg"}]}, "one in 1v1"),
        ({"mode": "2v2", "opponents": [{"race": "zerg"}]}, "2 in 2v2, not 1"),
        ({"mode": "2v2", "allies": [{"race": "zerg"}] * 2}, "1 in 2v2, not 2"),
        ({"mode": "1v3", "allies": [{"race": "zerg"}]}, "0 in 1v3, not 1"),
        ({"mode": "1v2", "opponents": [{"race": "zerg"}] * 3}, "2 in 1v2, not 3"),
        ({"mode": "5v5"}, "mode"),
    ],
)
def test_a_wrong_lineup_is_a_config_error(game: dict[str, Any], says: str) -> None:
    with pytest.raises(ValidationError, match=says):
        config({"game": game})


def namespace(**kw: Any) -> argparse.Namespace:
    base = dict(
        command="simtest",
        race="terran",
        vs=None,
        mode=None,
        ally=None,
        difficulty=None,
        ai_build=None,
        map=None,
        config=None,
        build=None,
        assist=None,
    )
    return argparse.Namespace(**{**base, **kw})


def test_the_command_line_lineup() -> None:
    cfg = cli._load_unchecked(
        namespace(mode="2v2", ally="protoss", vs="zerg:Hard:Rush,terran", difficulty="Easy")
    )
    g = cfg.game
    assert g.mode == "2v2" and g.map == "Flat64_2v2"  # game.team_maps: no --map given
    assert [(a.race, a.difficulty) for a in g.allies] == [("protoss", "Easy")]
    assert [(o.race, o.difficulty, o.ai_build) for o in g.opponents] == [
        ("zerg", "Hard", "Rush"),
        ("terran", "Easy", "RandomBuild"),
    ]
    both = cli._load_unchecked(namespace(mode="2v2", vs="protoss")).game
    assert [o.race for o in both.opponents] == ["protoss", "protoss"]  # one spec: both
    one = cli._load_unchecked(namespace(vs="protoss", difficulty="Hard")).game  # 1v1 as before
    assert one.mode == "1v1" and (one.opponent.race, one.opponent.difficulty) == ("protoss", "Hard")
    spec = cli._load_unchecked(namespace(vs="terran:Hard:Air")).game
    assert (spec.opponent.difficulty, spec.opponent.ai_build) == ("Hard", "Air")
    three = cli._load_unchecked(namespace(mode="1v3", vs="zerg:Harder:Power,terran,protoss")).game
    assert three.mode == "1v3" and three.map == "FearandFaithLE_1v3" and three.allies == []
    assert [(o.race, o.difficulty) for o in three.opponents] == [
        ("zerg", "Harder"),
        ("terran", "Medium"),
        ("protoss", "Medium"),
    ]
    assert [
        o.race for o in cli._load_unchecked(namespace(mode="1v2", vs="zerg")).game.opponents
    ] == [
        "zerg",
        "zerg",
    ]


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["play", "--ally", "zerg"], "only in a team game"),
        (["play", "--vs", "zerg,terran"], "one opponent in 1v1"),
        (["simtest", "--mode", "2v2", "--vs", "zerg,terran,protoss"], "2 opponents in 2v2"),
        (["simtest", "--mode", "2v2", "--ally", "zerg,zerg"], "1 in 2v2, not 2"),
        (["play", "--mode", "2v2", "--vs", "zerg:Impossible"], "Impossible"),
        (["play", "--mode", "1v3", "--ally", "zerg"], "--ally: none in 1v3"),
        (["simtest", "--mode", "1v2", "--vs", "zerg,terran,protoss"], "2 opponents in 1v2"),
    ],
)
def test_a_bad_team_command_stops_before_sc2(
    argv: list[str], says: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == cli.EXIT_CONFIG_ERROR
    assert says in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_the_player_list_is_us_the_ally_then_the_opponents() -> None:
    cfg = config(
        {
            "game": {
                "mode": "2v2",
                "allies": [{"race": "protoss"}],
                "opponents": [{"race": "zerg", "difficulty": "Hard"}, {"race": "terran"}],
            }
        }
    )
    players = teams.player_list(cfg.game, None)
    assert isinstance(players[0], Bot) and all(isinstance(p, Computer) for p in players[1:])
    assert [p.race for p in players] == [Race.Terran, Race.Protoss, Race.Zerg, Race.Terran]
    assert players[2].difficulty == Difficulty.Hard
    assert len(teams.player_list(config().game, None)) == 2  # 1v1
    alone = config({"game": {"mode": "1v3", "opponents": [{"race": "terran"}] * 3}}).game
    three = teams.player_list(alone, None)  # deviation 302: us, then the three
    assert isinstance(three[0], Bot) and [p.race for p in three[1:]] == [Race.Terran] * 3


def test_the_lineup_record_and_line() -> None:
    cfg = config({"game": {"mode": "2v2", "allies": [{"race": "protoss"}]}})
    record = teams.lineup_record(cfg.game)
    assert record["mode"] == "2v2" and [a["race"] for a in record["allies"]] == ["protoss"]
    assert len(record["opponents"]) == 2
    assert teams.describe(cfg.game) == "2v2 with protoss Medium vs zerg Medium, zerg Medium"
    alone = config({"game": {"mode": "1v2"}}).game
    assert teams.describe(alone) == "1v2 vs zerg Medium, zerg Medium"
    assert teams.lineup_record(alone)["allies"] == []


def test_the_run_index_records_the_lineup(tmp_path: Path) -> None:
    from copilot.telemetry.runs import index_record

    cfg = config({"game": {"mode": "2v2", "allies": [{"race": "protoss"}]}})
    record = index_record({"result": "Victory"}, cfg, tmp_path, ["simtest"], {})
    assert record["mode"] == "2v2" and record["allies"][0]["race"] == "protoss"
    assert [o["race"] for o in record["opponents"]] == ["zerg", "zerg"]
    one = index_record({}, config(), tmp_path, ["play"], {})
    assert one["mode"] == "1v1" and "allies" not in one


# ---------------------------------------------------------------- the map


def team_map(folder: Path, name: str, kind: str | None) -> Path:
    marker = f"// Teams {kind} (copilot.team_maps): allies within a team\n" if kind else ""
    path = folder / name
    mpq.write(path, {"MapScript.galaxy": (marker + "void InitMap () {}\n").encode()})
    return path


def test_the_map_a_mode_needs(tmp_path: Path) -> None:
    melee = team_map(tmp_path / "Melee", "Simple64.SC2Map", None)
    two = team_map(tmp_path / teams.TEAM_FOLDER, "Flat64_2v2.SC2Map", "2v2")
    plain = team_map(tmp_path / teams.TEAM_FOLDER, "Flat64.SC2Map", None)
    assert teams.read_kind(two) == "2v2"
    assert teams.map_problem("2v2", "Flat64_2v2", two) is None
    assert teams.map_problem("1v1", "Simple64", melee) is None
    assert "free-for-all" in str(teams.map_problem("2v2", "Simple64", melee))
    assert "a melee map" in str(teams.map_problem("2v2", "Flat64", plain))
    assert "makes player 2, the opponent, our ally" in str(teams.map_problem("1v1", "x", two))
    assert "is a 2v2 team map" in str(teams.map_problem("3v3", "Flat64_2v2", two))
    assert "not played yet" in str(teams.map_problem("4v4", "x", None))  # deviation 357


def test_a_team_map_without_slots_for_everyone_is_refused_before_sc2(tmp_path: Path) -> None:
    """OldSunTempleLE_2v2 was made before make-team read the slots: play and autotest refuse
    it with the reason, instead of a game won at 0.0 s."""
    path = team_map(tmp_path / teams.TEAM_FOLDER, "OldSunTempleLE_2v2.SC2Map", "2v2")
    script = mpq.read_all(path)["MapScript.galaxy"]
    mpq.write(path, {"MapScript.galaxy": script, "MapInfo": player_table(1, 2)})
    problem = str(teams.map_problem("2v2", "OldSunTempleLE_2v2", path))
    assert problem.startswith("OldSunTempleLE_2v2 has player slots for players 1, 2 only")
    assert problem.endswith("needs players 3, 4 too: make it from a map made for 4 players")
    mpq.write(path, {"MapScript.galaxy": script, "MapInfo": player_table(1, 2, 3, 4)})
    assert teams.map_problem("2v2", "OldSunTempleLE_2v2", path) is None


def test_the_runner_refuses_before_sc2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def no_preflight(name: str) -> None:
        raise AssertionError("4v4 is refused before the preflight")

    monkeypatch.setattr(runner, "require", no_preflight)
    with pytest.raises(SystemExit) as exc:
        runner.run_copilot_game(config({"game": {"mode": "4v4"}}), realtime=False)
    assert exc.value.code == runner.EXIT_CONFIG_ERROR
    melee = team_map(tmp_path / "Melee", "Simple64.SC2Map", None)
    monkeypatch.setattr(runner, "require", lambda name: SimpleNamespace(map_path=melee))
    with pytest.raises(SystemExit):
        runner.run_copilot_game(
            config({"game": {"mode": "2v2", "map": "Simple64"}}), realtime=False
        )


# ---------------------------------------------------------------- where the enemies start


def test_enemy_starts_leave_out_the_allies() -> None:
    starts = [(24.5, 61.5), (63.5, 61.5), (63.5, 22.5)]
    ally_hall = [(25.0, 61.0)]
    assert teams.enemy_start_points(starts, ally_hall) == [(63.5, 61.5), (63.5, 22.5)]
    assert teams.enemy_start_points(starts, []) == starts  # before the ally's hall is seen
    assert teams.enemy_start_points([(63.5, 61.5)], []) == [(63.5, 61.5)]  # 1v1


def test_nearest_enemy_start_on_a_bot() -> None:
    from sc2.position import Point2

    hall = SimpleNamespace(
        alliance=ALLIANCE_ALLY,
        is_structure=True,
        type_id=SimpleNamespace(name="NEXUS"),
        position=Point2((24.5, 61.5)),
    )
    bot: Any = SimpleNamespace(
        enemy_start_locations=[Point2((24.5, 61.5)), Point2((63.5, 61.5)), Point2((63.5, 22.5))],
        all_units=[hall],
    )
    assert teams.enemy_starts(bot) == [Point2((63.5, 61.5)), Point2((63.5, 22.5))]
    assert teams.nearest_enemy_start(bot, (60.0, 20.0)) == Point2((63.5, 22.5))
    bot.enemy_start_locations = []
    assert teams.nearest_enemy_start(bot, (60.0, 20.0)) is None


# ---------------------------------------------------------------- allies in the copilot


def raw_unit(tag: int, alliance: int, x: float) -> Any:
    from sc2.position import Point2

    return SimpleNamespace(
        tag=tag,
        alliance=alliance,
        type_id=SimpleNamespace(name="MARINE"),
        position=Point2((x, 50.0)),
        position3d=SimpleNamespace(x=x, y=50.0, z=10.0),
        radius=0.375,
        health_percentage=1.0,
        is_structure=False,
        is_flying=False,
        is_burrowed=False,
        facing=0.0,
        can_attack_ground=True,
        ground_range=5.0,
        shield=0.0,
        build_progress=1.0,
        is_mechanical=False,
        health_max=45.0,
        weapon_cooldown=0.0,
        movement_speed=3.15,
    )


def test_the_snapshot_keeps_allies_apart() -> None:
    from tests.test_snapshot import fake_bot

    ally, foe = raw_unit(700, ALLIANCE_ALLY, 52.0), raw_unit(800, 4, 58.0)
    bot = fake_bot([], [foe])
    bot.all_units = [ally, foe]
    snap = SnapshotBuilder().take(bot, 3, OpenTerrain())
    assert [a.tag for a in snap.allies] == [700]
    assert [e.tag for e in snap.enemies] == [800]
    assert 700 not in snap.own and 700 in snap.positions  # a command may still target it


def test_micro_ignores_allies_as_threats_and_targets() -> None:
    """The same units next to ours: as enemies some micro behavior asks for a lease; as allies
    (and an ally's storm) none does."""
    cfg = config()
    behaviors = build_behaviors(cfg, get_race("terran"))
    micro = [b for b in behaviors.values() if not getattr(b, "macro", False)]
    ours = [marine(i, (50.0 + i * 0.3, 50.0), hp=0.2 if i == 1 else 1.0) for i in range(1, 7)]
    others = [
        unit(900, "BANELING", (52.5, 50.0), radius=0.375, ground_range=0.25, health_max=30.0),
        *(ling(901 + i, (54.0, 50.0 + i * 0.5)) for i in range(4)),
    ]
    storm = (50.5, 50.0)

    def requests(**kw: Any) -> list[str]:
        snap = snapshot(ours, time=60.0, **kw)
        return sorted({b.id for b in micro if b.find_triggers(snap)})

    as_enemies = requests(enemies=others, effects=[effect("PSISTORMPERSISTENT", storm)])
    assert as_enemies  # the test means something
    as_allies = requests(allies=others, effects=[effect("PSISTORMPERSISTENT", storm, enemy=False)])
    assert as_allies == []
