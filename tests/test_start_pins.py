"""Every team game's start locations pinned at launch, drawn at random (deviation 359; Steven,
2026-12-17: "Fresh each launch"): copilot/start_pins.py and the runner's copy in the run folder."""

from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import SLOWDIVE, SLOWDIVE_IDS, eight_files

from copilot import mpq, start_pins
from copilot.map_preview import PLAYER_ROW, player_table
from copilot.start_pins import (
    LAUNCH_LEVEL,
    START_LOC_AT,
    launch,
    pinned,
    read_pins,
    seat,
    starts_by_id,
    tied_sides,
    two_sides,
)

FAR = {(46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5)}
OURS = {(163.5, 37.5), (201.5, 74.5), (184.5, 37.5), (202.5, 52.5)}


def test_a_player_row_takes_a_start_locations_id() -> None:
    """Spike S10ac: the int32 at byte 14 of a player's 23-byte MapInfo row is its start
    location, the ObjectPoint Id of a StartLoc (0: random); nothing else in MapInfo changes."""
    files = eight_files()
    starts = starts_by_id(files["Objects"])
    assert list(starts) == SLOWDIVE_IDS and list(starts.values()) == SLOWDIVE
    info = files["MapInfo"]
    assert read_pins(info) == {}  # as the editor saves it: every one random
    pins = {1: SLOWDIVE_IDS[2], 2: SLOWDIVE_IDS[5], 3: SLOWDIVE_IDS[0]}
    out = pinned(info, pins)
    assert read_pins(out) == pins and len(out) == len(info)
    at, _ = player_table(out) or (0, 0)
    row1 = at + 4 + PLAYER_ROW  # row 0 is Neutral
    assert out[row1] == 1 and out[row1 + START_LOC_AT : row1 + START_LOC_AT + 4] == (
        SLOWDIVE_IDS[2].to_bytes(4, "little")
    )
    changed = [i for i in range(len(info)) if info[i] != out[i]]
    assert changed and all(
        any(r <= i < r + PLAYER_ROW for r in range(at + 4, at + 4 + 10 * PLAYER_ROW, PLAYER_ROW))
        for i in changed
    )
    with pytest.raises(ValueError, match="no row for player 12"):
        pinned(info, {12: SLOWDIVE_IDS[0]})


def test_the_two_sides_of_a_map() -> None:
    """The split into halves whose starts are closest together: Slowdive's two sides of four; a
    square of four corners splits two ways (a tie, drawn), a long rectangle one way."""
    starts = dict(zip(SLOWDIVE_IDS, SLOWDIVE, strict=True))
    ((a, b),) = tied_sides(starts)
    assert {starts[i] for i in a} in (FAR, OURS) and {starts[i] for i in b} in (FAR, OURS)
    square = {1: (0.0, 0.0), 2: (100.0, 0.0), 3: (0.0, 100.0), 4: (100.0, 100.0)}
    assert sorted(sorted(h) for h, _ in tied_sides(square)) == [[1, 2], [1, 3]]
    drawn = {tuple(two_sides(square, random.Random(k))[0]) for k in range(20)}
    assert drawn == {(1, 2), (1, 3)}
    long = {1: (0.0, 0.0), 2: (200.0, 0.0), 3: (0.0, 50.0), 4: (200.0, 50.0)}
    assert tied_sides(long) == [([1, 3], [2, 4])]  # the ends, across the long way
    with pytest.raises(ValueError, match="no two sides"):
        tied_sides({1: (0.0, 0.0)})


def test_our_side_together_and_every_enemy_across() -> None:
    """seat: players 1 to `ours` on one side (which side drawn), the enemies on the other; the
    same seed, the same seats; a 1v3 on four start locations puts the third enemy on ours."""
    starts = dict(zip(SLOWDIVE_IDS, SLOWDIVE, strict=True))
    sides = set()
    for seed in range(12):
        pins, side = seat(starts, 2, 4, seed)
        assert list(pins) == [1, 2, 3, 4, 5, 6] and len(set(pins.values())) == 6
        ours = {starts[pins[p]] for p in (1, 2)}
        theirs = {starts[pins[p]] for p in (3, 4, 5, 6)}
        mine = OURS if ours <= OURS else FAR
        assert ours <= mine and theirs == (FAR if mine is OURS else OURS)
        assert {starts[i] for i in side} == mine
        sides.add(frozenset(mine))
        assert seat(starts, 2, 4, seed) == (pins, side)  # repeatable
    assert len(sides) == 2  # either side may be ours
    four = {1: (0.0, 0.0), 2: (0.0, 40.0), 3: (200.0, 0.0), 4: (200.0, 40.0)}
    pins, side = seat(four, 1, 3, 5)
    assert pins[1] in side and sum(pins[p] in side for p in (2, 3, 4)) == 1
    with pytest.raises(ValueError, match="3v3 needs 6 start locations, the map has 4"):
        seat(four, 3, 3, 1)
    with pytest.raises(ValueError, match="3 on our side: a side has 2"):
        seat(four, 3, 1, 1)


def test_the_launch_copy_in_the_run_folder(tmp_path: Path) -> None:
    """launch: the team map with the pins drawn, in the run folder under its name (the game
    is made from it; its replay opens while it is there: spike S10ad), zlib level 1 (0.3 s for
    a 4 MB map, not 1.8 s); the record summary.json keeps."""
    team = tmp_path / "Maps" / "Teams" / "Pinned" / "Slowdive_2v4.SC2Map"
    mpq.write(team, eight_files())
    run = tmp_path / "runs" / "one"
    run.mkdir(parents=True)
    pins = launch(team, 2, 4, run, seed=7)
    assert pins.copy == run / "Slowdive_2v4.SC2Map" and pins.copy.is_file()
    files = mpq.read_all(pins.copy)
    assert files["Objects"] == eight_files()["Objects"]
    starts = starts_by_id(files["Objects"])
    got = read_pins(files["MapInfo"])
    assert {p: starts[i] for p, i in got.items()} == pins.players
    assert pins.ours == 2 and pins.starts == 8 and set(pins.side) in (FAR, OURS)
    assert set(pins.enemies()) == (FAR if set(pins.side) == OURS else OURS)
    record = pins.record()
    assert record["seed"] == 7 and record["map_copy"] == "Slowdive_2v4.SC2Map"
    assert set(record["players"]) == {"1", "2", "3", "4", "5", "6"} and record["seconds"] >= 0
    assert launch(team, 2, 4, tmp_path, seed=7).players == pins.players
    assert LAUNCH_LEVEL == 1 and start_pins.new_seed() >= 1


def test_the_runner_makes_a_team_game_from_the_pinned_copy(tmp_path: Path) -> None:
    """Session._pin: the game's seed (a fresh one when none is given; a new game after !restart
    the next), the copy in the run folder, the pins to the bot, its events and the console."""
    from copilot.runner import Session

    team = tmp_path / "Teams" / "Pinned" / "Slowdive_3v3.SC2Map"
    mpq.write(team, eight_files())
    emitted: list[tuple[str, dict[str, Any]]] = []
    bot = SimpleNamespace(start_pins=None)
    telemetry = SimpleNamespace(emit=lambda kind, **kw: emitted.append((kind, kw)))
    session: Any = Session.__new__(Session)
    session.cfg = SimpleNamespace(game=SimpleNamespace(mode="3v3"))
    session.request = SimpleNamespace(random_seed=4)
    session.restarts = 0
    session.game = SimpleNamespace(run_dir=tmp_path, bot=bot, telemetry=telemetry)
    copy = session._pin(team)
    assert copy == tmp_path / "Slowdive_3v3.SC2Map" and bot.start_pins is session.pins
    assert session.pins.seed == 4 and session.pins.ours == 3 and len(session.pins.players) == 6
    assert emitted[0][0] == "start_pins" and emitted[0][1]["seed"] == 4
    session.restarts = 2
    session._pin(team)
    assert session.pins.seed == 6  # a new game on the same SC2: the next seeds


def test_the_scenario_checks_each_player_on_its_pin(tmp_path: Path) -> None:
    """scenarios/pinned_starts.check: halls on the pins, our side together, the enemies across
    (a 1v3 on four start locations: one on ours), the copilot's enemy starts and main, every
    other player playing, the copy fast and kept beside the replay."""
    import json

    from scenarios import pinned_starts as S

    (tmp_path / "summary.json").write_text(json.dumps({"result": "Tie"}), encoding="utf-8")
    (tmp_path / "replay.SC2Replay").write_bytes(b"")
    (tmp_path / "Four_1v3.SC2Map").write_bytes(b"")
    ours, near = (10.0, 10.0), (10.0, 50.0)  # our side; the other: (200, 10), (200, 50)
    hooks = S.Watch()
    hooks.pins = {
        "players": {"1": ours, "2": (200.0, 10.0), "3": (200.0, 50.0), "4": near},
        "our_side": [ours, near],
        "ours": 1,
        "starts": 4,
        "map_copy": "Four_1v3.SC2Map",
        "seconds": 0.3,
    }
    hooks.halls = {1: (10.5, 10.0), 2: (200.0, 10.0), 3: (200.0, 50.5), 4: (10.0, 50.0)}
    hooks.end = {
        "halls": {"2": 1, "3": 1, "4": 1},
        "workers": {"2": 16, "3": 17, "4": 13},
        "enemy_main": near,
        "enemy_starts": [(200.0, 10.0), (200.0, 50.0), near],
    }
    checks = S.check(hooks, tmp_path, "Four_1v3")
    assert S.judge(checks) == "PASS", checks
    hooks.halls[3] = (150.0, 50.0)  # off its pin
    hooks.end["workers"]["4"] = 12
    hooks.end["enemy_starts"] = [(200.0, 10.0), (200.0, 50.0)]  # one enemy start lost
    failed = S.judge(S.check(hooks, tmp_path, "Four_1v3"))
    assert failed == "FAIL: pinned, enemy_starts, all_play"
    hooks.pins["starts"] = 6  # room for all three across: none on our side
    assert "sides" in S.judge(S.check(hooks, tmp_path, "Four_1v3"))


def test_the_team_maps_live_where_the_earlier_copilot_does_not_look(tmp_path: Path) -> None:
    """Maps/Teams/Pinned: this copilot lists and plays its team maps there and skips the
    earlier copilot's right in Maps/Teams (their scripts move players), which stay as they are
    for it; that copilot and burnysc2's maps.get look two folders deep only, so not in Pinned."""
    from copilot.launcher import installed_maps, team_mode
    from copilot.preflight import TEAM_MAPS, find_map, is_team_map_file, map_files, team_map_file
    from copilot.team_maps import make_team_map

    maps = tmp_path / "Maps"
    for rel in ("Melee/Simple64", "Teams/Slowdive_2v3", "Teams/Pinned/Slowdive_2v3"):
        (maps / f"{rel}.SC2Map").parent.mkdir(parents=True, exist_ok=True)
        (maps / f"{rel}.SC2Map").write_bytes(b"")
    files = list(map_files(maps))
    assert files == [maps / "Melee" / "Simple64.SC2Map", maps / TEAM_MAPS / "Slowdive_2v3.SC2Map"]
    assert find_map(maps, "Slowdive_2v3") == maps / "Teams" / "Pinned" / "Slowdive_2v3.SC2Map"
    assert is_team_map_file(files[1]) and not is_team_map_file(files[0])
    entries = {e.name: e for e in installed_maps(maps)}
    assert entries["Slowdive_2v3"].folder == "Teams/Pinned"
    assert team_mode(entries["Slowdive_2v3"]) == "2v3"
    assert team_map_file("Slowdive_2v3", maps) == files[1]
    with pytest.raises(FileNotFoundError, match="no team map Slowdive_2v4 in Maps/Teams/Pinned"):
        team_map_file("Slowdive_2v4", maps)
    two_deep = [p for d in maps.iterdir() if d.is_dir() for p in d.iterdir() if p.is_file()]
    assert maps / "Teams" / "Pinned" / "Slowdive_2v3.SC2Map" not in two_deep  # maps.get's view
    source = maps / "Ladder" / "Slowdive.SC2Map"
    mpq.write(source, eight_files())
    assert make_team_map(source, "2v4", maps).parent == maps / "Teams" / "Pinned"
