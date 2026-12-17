"""Old replays and map copies out of runs/ as each game starts (deviation 360; Steven,
2026-12-17: "第二天就可以删掉", "留最近 5 个回放以及对应的地图"), and old test runs whole (deviation
361; "Yes, 7 days"): copilot/telemetry/prune.py, the runner's call before SC2 starts, `copilot
runs prune [--dry-run]` and the `runs` config."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fakes import config, fake_play_games
from pydantic import ValidationError

from copilot import main as cli
from copilot import runner
from copilot.config import with_overrides
from copilot.telemetry import prune as prune_module
from copilot.telemetry.log import MemoryTelemetry
from copilot.telemetry.prune import (
    CITED,
    CITED_GLOB,
    CITED_RANGE,
    CITED_TIME,
    CURRENT,
    LINK,
    NO_DOCS,
    STATE_NAME,
    SUITE,
    SUITE_RUNS_READ,
    Cites,
    at_launch,
    is_person_run,
    prune,
)
from scenarios import changed

NOW = time.time()
DAY = 24 * 3600.0
OLD = NOW - 3 * DAY  # older than the 24 hours and the hour a folder settles in
GAME = ("replay.SC2Replay", "Flat64_2v2.SC2Map")


def stamp(at: float) -> str:
    """A run folder's time (runner.new_run_dir)."""
    return datetime.fromtimestamp(at).strftime("%Y%m%d-%H%M%S")


OLD_T = stamp(OLD)  # a test folder of three days ago
NEW_T = stamp(NOW - 60)  # a minute ago
EVIDENCE = ("events.jsonl", "summary.json", "copilot.log", "config.snapshot.yaml")


def put(folder: Path, names: tuple[str, ...] = GAME + EVIDENCE, at: float = OLD) -> Path:
    """A run folder with these files, all written at `at`."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / name
        if not path.exists():
            path.write_text(name, encoding="utf-8")
        os.utime(path, (at, at))
    return folder


def age(path: Path, at: float = OLD) -> None:
    os.utime(path, (at, at))


def left(root: Path) -> set[str]:
    """Every file under root, as root-relative posix paths (the state file left out)."""
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {STATE_NAME}


def your_games(root: Path, *names: str) -> None:
    for name in names:
        put(root / name)


# ---------------------------------------------------------------- whose game a folder is


def test_your_games_are_the_folders_play_the_sandbox_and_the_drill_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """copilot play and the start window (no prefix, -2 in the same second), the sandbox and
    the banelings drill: interactive launches (runner.new_run_dir); every test's is not."""
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    for prefix in ("", "", "sandbox", "drill-banelings"):
        assert is_person_run(runner.new_run_dir(prefix).name), prefix
    for prefix in ("scenario-banelings", "simtest-terran", "suite-lean", "sandbox-fast", "crash"):
        assert not is_person_run(runner.new_run_dir(prefix).name), prefix
    for name in ("autotest", "spikes", "20261217", "20261217-083840x", "x-20261217-083840"):
        assert not is_person_run(name)


# ---------------------------------------------------------------- your games: the newest 5


def test_your_newest_five_keep_their_replays_the_older_lose_them(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    names = [f"20261210-10000{i}" for i in range(8)]
    your_games(root, *names)
    put(root / "20261216-120000", EVIDENCE)  # an error: no replay, so not counted
    put(root / "sandbox-20261211-090000")
    put(root / "drill-banelings-20261209-090000")
    put(root / "20261210-100007-2")  # a second game in the same second, after the first
    done = prune(root, 5, 24, now=NOW)
    kept = ["sandbox-20261211-090000", "20261210-100007-2", "20261210-100007", *names[5:7][::-1]]
    assert done.kept == kept and done.your_games == 11
    for name in kept:
        assert {f"{name}/{f}" for f in GAME} <= left(root)
    gone = [*names[:5], "drill-banelings-20261209-090000"]
    assert done.games.replays == done.games.maps == 6 and done.tests.replays == 0
    for name in gone:
        assert (root / name).is_dir()  # folders stay, with everything but the two kinds
        assert sorted(p.name for p in (root / name).iterdir()) == sorted(EVIDENCE)
    assert done.line().startswith("removed 6 old replays and 6 map copies (")


def test_freshness_does_not_matter_for_your_games(tmp_path: Path) -> None:
    """The newest 5 by the time in the name, however old; the older go however fresh."""
    root = tmp_path / "runs"
    for i in range(7):
        put(root / f"2026121{i}-080000", at=NOW - 60)  # all written a minute ago
    done = prune(root, 5, 24, now=NOW)
    assert done.kept == [f"2026121{i}-080000" for i in range(6, 1, -1)]
    assert done.games.replays == 2 and done.tests.replays == 0


def test_the_game_starting_counts_and_is_never_touched(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(6)])
    current = put(root / "20261217-090000")  # its files: never there at launch, guarded anyway
    done = prune(root, 5, 24, current=current, now=NOW)
    assert done.kept[0] == "20261217-090000" and len(done.kept) == 5
    assert done.games.replays == 2  # 6 older, 4 kept beside it
    assert {f"20261217-090000/{f}" for f in GAME} <= left(root)
    done = prune(root, 0, 24, current=current, now=NOW)  # 0: only the game starting
    assert done.kept == ["20261217-090000"] and done.games.replays == 4
    assert {f"20261217-090000/{f}" for f in GAME} <= left(root)


def test_a_test_starting_keeps_all_five_of_yours(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(6)])
    current = put(root / "scenario-storm-20261217-090000")
    done = prune(root, 5, 24, current=current, now=NOW)
    assert len(done.kept) == 5 and done.games.replays == 1
    assert {f"scenario-storm-20261217-090000/{f}" for f in GAME} <= left(root)  # guarded


def test_a_restarted_games_map_copy_stays_with_it(tmp_path: Path) -> None:
    """!restart on the same map (RequestRestartGame): the new game's folder has its replay but
    no map copy; that is in the first game's folder (summary.json restart.from). Kept with it,
    whatever the first game's place; its replay goes."""
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(6)])
    first = put(root / "20261209-200000", ("replay.SC2Replay", "Slowdive_3v3.SC2Map"))
    pins = {"map_copy": "Slowdive_3v3.SC2Map"}
    second = put(root / "20261209-200500", ("replay.SC2Replay",))
    (second / "summary.json").write_text(
        json.dumps({"start_pins": pins, "restart": {"from": first.name, "method": "api"}}),
        encoding="utf-8",
    )
    third = put(root / "20261216-200900", ("replay.SC2Replay",))
    (third / "summary.json").write_text(
        json.dumps({"start_pins": pins, "restart": {"from": second.name, "method": "api"}}),
        encoding="utf-8",
    )
    done = prune(root, 1, 24, now=NOW)
    assert done.kept == ["20261216-200900"]
    assert (first / "Slowdive_3v3.SC2Map").is_file()  # two folders back
    assert not (first / "replay.SC2Replay").exists() and not (second / "replay.SC2Replay").exists()
    assert (third / "replay.SC2Replay").is_file()
    assert done.games.maps == 6 and done.games.replays == 8


# ---------------------------------------------------------------- the rest: after 24 hours


def test_the_rest_go_after_24_hours_at_any_depth(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    put(root / f"scenario-storm-{OLD_T}")
    put(root / f"simtest-terran-{OLD_T}", ("x.sc2replay", "events.jsonl"))  # any case
    put(root / "autotest" / f"{OLD_T}" / f"game1-{OLD_T}")
    put(root / "spikes" / "s10ad-launch-20261201" / "made" / "Teams", ("Slowdive_2v4.SC2Map",))
    put(root / f"scenario-fresh-{NEW_T}", at=NOW - 23 * 3600)  # 23 hours: stays
    put(root / f"suite-lean-{OLD_T}", ("replay.SC2Replay.txt", "a.SC2Map.json", "b.log"))
    (root / "loose.SC2Replay").write_text("x", encoding="utf-8")
    age(root / "loose.SC2Replay")
    done = prune(root, 5, 24, now=NOW)
    assert done.tests.replays == 4 and done.tests.maps == 3 and done.games.replays == 0
    files = left(root)
    game_files = {f for f in files if f.lower().endswith((".sc2replay", ".sc2map"))}
    assert game_files == {f"scenario-fresh-{NEW_T}/{f}" for f in GAME}
    for kept in ("replay.SC2Replay.txt", "a.SC2Map.json", "b.log"):
        assert f"suite-lean-{OLD_T}/{kept}" in files
    assert (root / "spikes" / "s10ad-launch-20261201" / "made" / "Teams").is_dir()


def test_the_hours_never_go_under_one(tmp_path: Path) -> None:
    """Other sessions' tests run at the same time: nothing under an hour old goes."""
    root = tmp_path / "runs"
    put(root / f"scenario-a-{NEW_T}", at=NOW - 1800)
    put(root / "scenario-b-20261217-090000", at=NOW - 7200)
    done = prune(root, 5, 0.1, now=NOW)
    assert done.tests.replays == 1
    assert (root / f"scenario-a-{NEW_T}" / "replay.SC2Replay").is_file()


def test_a_nested_test_starting_is_never_touched(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    current = put(root / "autotest" / "20261217-090000" / "game1-20261217-090000")
    other = put(root / "autotest" / "20261217-090000" / "game2-20261217-090100")
    done = prune(root, 5, 24, current=current, now=NOW)
    assert (current / "replay.SC2Replay").is_file() and not (other / "replay.SC2Replay").exists()
    assert done.tests.replays == 1


def test_a_dry_run_deletes_and_writes_nothing(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(7)])
    put(root / f"scenario-storm-{OLD_T}")
    put(root / f"scenario-empty-{OLD_T}", EVIDENCE)
    age(root / f"scenario-empty-{OLD_T}")
    before = left(root)
    dry = prune(root, 5, 24, now=NOW, dry_run=True)
    assert left(root) == before and not (root / STATE_NAME).exists()
    assert dry.line().startswith("would remove 3 old replays and 3 map copies (")
    real = prune(root, 5, 24, now=NOW)
    assert (real.games, real.tests, real.kept) == (dry.games, dry.tests, dry.kept)


# ---------------------------------------------------------------- what it never does


def test_only_a_folder_named_runs(tmp_path: Path) -> None:
    put(tmp_path / "Maps" / "x")
    with pytest.raises(ValueError, match="only a folder named 'runs'"):
        prune(tmp_path / "Maps", 5, 24, now=NOW)
    assert (tmp_path / "Maps" / "x" / "replay.SC2Replay").is_file()
    assert prune(tmp_path / "runs", 5, 24, now=NOW).removed is False  # none there: nothing


def test_a_link_out_of_runs_is_not_followed(tmp_path: Path) -> None:
    outside = put(tmp_path / "StarCraft II" / "Maps" / "Teams")
    root = tmp_path / "runs"
    root.mkdir()
    link = root / f"scenario-linked-{OLD_T}"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"no link here: {e}")
    done = prune(root, 5, 24, now=NOW)
    assert not done.removed and (outside / "Flat64_2v2.SC2Map").is_file()


def test_a_file_that_cannot_go_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Open (PermissionError on Windows): counted, left; already gone: nothing said."""
    root = tmp_path / "runs"
    put(root / f"scenario-a-{OLD_T}")
    put(root / f"scenario-b-{OLD_T}")
    real_remove = os.remove

    def remove(path: Any) -> None:
        if "scenario-a" in str(path):
            raise PermissionError(13, "in use", str(path))
        if "Flat64" in str(path):
            real_remove(path)
            raise FileNotFoundError(2, "gone", str(path))
        real_remove(path)

    monkeypatch.setattr(prune_module.os, "remove", remove)
    done = prune(root, 5, 24, now=NOW)
    assert done.failed == 2 and done.tests.replays == 1 and done.tests.maps == 0
    assert done.line().endswith("; 2 could not be deleted")
    assert (root / f"scenario-a-{OLD_T}" / "replay.SC2Replay").is_file()


# ---------------------------------------------------------------- the run folders done


def test_a_run_folder_done_is_not_opened_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """runs/ had 6,400 folders, 0.65 s to open them all: a folder whose name has a time more
    than a day ago and that has nothing left under it is done, not opened again at a game's
    start; `copilot runs prune` (full) opens it."""
    root = tmp_path / "runs"
    quiet = put(root / f"scenario-quiet-{OLD_T}", EVIDENCE)
    cleared = put(root / f"scenario-old-{OLD_T}")  # its old files go now: done at once
    hour = put(root / f"scenario-hour-{stamp(NOW - 3600)}", EVIDENCE)  # under a day: opened
    fresh = put(root / f"scenario-fresh-{OLD_T}-2", at=NOW - 60)  # a fresh replay stays in it
    nested = put(root / "autotest" / OLD_T / f"game1-{OLD_T}", EVIDENCE)
    put(root / "scratch", EVIDENCE)  # no time in its name: always opened
    prune(root, 5, 24, now=NOW)
    done = json.loads((root / STATE_NAME).read_text(encoding="utf-8"))["done"]
    autotest = os.path.join("autotest", OLD_T)
    assert set(done) == {quiet.name, cleared.name, autotest, os.path.join(autotest, nested.name)}

    opened: list[str] = []
    real_scandir = os.scandir

    def scandir(path: Any) -> Any:
        opened.append(Path(path).name)
        return real_scandir(path)

    monkeypatch.setattr(prune_module.os, "scandir", scandir)
    again = prune(root, 5, 24, now=NOW)
    assert sorted(opened) == sorted(["runs", "autotest", "scratch", hour.name, fresh.name])
    assert again.opened == 5
    done = json.loads((root / STATE_NAME).read_text(encoding="utf-8"))["done"]
    assert set(done) == {quiet.name, cleared.name, autotest}  # the inner one: under a done one
    put(quiet, ("replay.SC2Replay",))  # copied into a done folder later: passed over
    assert prune(root, 5, 24, now=NOW).tests.replays == 0
    assert prune(root, 5, 24, now=NOW, full=True).tests.replays == 1


def test_a_folder_whose_file_stayed_is_opened_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "runs"
    put(root / f"scenario-a-{OLD_T}" / "sub")
    put(root / f"scenario-b-{OLD_T}")
    real_remove = os.remove

    def remove(path: Any) -> None:
        if "scenario-a" in str(path):
            raise PermissionError(13, "in use", str(path))
        real_remove(path)

    monkeypatch.setattr(prune_module.os, "remove", remove)
    prune(root, 5, 24, now=NOW)
    done = json.loads((root / STATE_NAME).read_text(encoding="utf-8"))["done"]
    assert set(done) == {f"scenario-b-{OLD_T}"}


# ---------------------------------------------------------------- at launch, the CLI, config


def test_at_launch_says_one_line_and_records_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "runs"
    put(root / f"scenario-a-{OLD_T}")
    current = put(root / f"scenario-b-{NEW_T}", EVIDENCE, at=NOW)
    telemetry = MemoryTelemetry()
    off = config({"runs": {"prune": False}}).runs
    assert at_launch(off, root, current, telemetry) is None
    assert (root / f"scenario-a-{OLD_T}" / "replay.SC2Replay").is_file()
    done = at_launch(config().runs, root, current, telemetry)
    assert done is not None and done.removed
    out = capsys.readouterr().out
    assert out.startswith("[copilot] removed 1 old replays and 1 map copies (0.0 MB)")
    assert out.isascii()
    (event,) = telemetry.of("runs_pruned")
    assert event["replays"] == 1 and event["maps"] == 1 and event["failed"] == 0
    assert at_launch(config().runs, root, current, telemetry) is not None
    assert capsys.readouterr().out == "" and len(telemetry.of("runs_pruned")) == 1  # nothing new
    assert at_launch(config().runs, tmp_path, current, telemetry) is None  # not runs/: nothing


def test_at_launch_never_stops_the_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("disk gone")

    monkeypatch.setattr(prune_module, "prune", broken)
    assert at_launch(config().runs, tmp_path / "runs", tmp_path, MemoryTelemetry()) is None
    assert capsys.readouterr().out == (
        "[copilot] old replays not cleaned up: RuntimeError: disk gone\n"
    )


def test_the_runner_prunes_before_sc2_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(6)])
    put(root / f"scenario-old-{OLD_T}")
    seen: list[set[str]] = []

    def fake_run_game(*_: Any, **__: Any) -> None:
        seen.append(left(root))  # SC2 "starts": the old ones already gone

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", root)
    fake_play_games(monkeypatch, fake_run_game)
    monkeypatch.setattr("sc2.maps.get", lambda name: name)
    outcome = runner.run_copilot_game(
        config(), realtime=False, run_prefix="scenario-x", print_summary=False
    )
    assert not any(f.endswith(GAME) for f in seen[0] if "20261210-100000" in f or "old" in f)
    assert all(f"20261210-10000{i}/replay.SC2Replay" in seen[0] for i in range(1, 6))
    assert "[copilot] removed 2 old replays and 2 map copies" in capsys.readouterr().out
    events = (outcome.run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    (pruned,) = [json.loads(e) for e in events if '"runs_pruned"' in e]
    assert pruned["replays"] == 2 and len(pruned["kept"]) == 5


def test_copilot_runs_prune(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "runs"
    your_games(root, *[f"20261210-10000{i}" for i in range(6)])
    put(root / f"scenario-old-{OLD_T}")
    monkeypatch.setattr(runner, "RUNS_DIR", root)
    before = left(root)
    assert cli.main(["runs", "prune", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert left(root) == before
    assert out.startswith("[copilot] would remove 2 old replays and 2 map copies (0.0 MB) in ")
    assert "the newest 5 kept: 20261210-100005, 20261210-100004," in out
    assert cli.main(["runs", "prune"]) == 0
    assert capsys.readouterr().out.startswith("[copilot] removed 2 old replays")
    assert len(left(root)) == len(before) - 4
    assert cli.main(["runs", "--dry-run"]) == 2  # not without prune


def test_the_runs_config() -> None:
    runs = config().runs
    assert (runs.prune, runs.keep_replays, runs.test_replay_hours) == (True, 5, 24.0)
    with pytest.raises(ValidationError):
        with_overrides(config(), {"runs": {"keep_replays": -1}})
    with pytest.raises(ValidationError):
        with_overrides(config(), {"runs": {"test_replay_hours": 0.5}})


# ---------------------------------------------------------------- test runs whole (deviation 361)
# Steven, 2026-12-17: "why we keep so many runs"; "Yes, 7 days" to "Delete test runs older than
# 7 days, keeping the ones the docs cite?"

DAY9 = stamp(NOW - 9 * DAY)[:8]  # a day more than a week ago, whatever the time now
OLD_RUN = f"{DAY9}-100000"  # a time on it
WEEK_T = stamp(NOW - 3 * DAY)  # under the 7 days


def docs(checkout: Path, text: str = "", name: str = "progress.md") -> Path:
    """The checkout's docs/ (without one, nothing goes whole)."""
    path = checkout / "docs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def week(root: Path, **kwargs: Any) -> Any:
    return prune(root, 5, 24, days=7, now=NOW, **kwargs)


def test_old_test_runs_go_whole_the_rest_stay(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    docs(tmp_path)
    old = [
        put(root / f"scenario-storm-{OLD_RUN}" / "sub"),
        put(root / f"simtest-terran-{DAY9}-110000-2"),
        put(root / f"suite-lean-{DAY9}-120000", ("table.txt",)),  # no summary.json
        put(root / f"integrate-{DAY9}-130000", ("merge.log",)),
        put(root / "spikes" / f"s9-{DAY9}-140000"),
    ]
    stay = [
        put(root / f"scenario-storm-{WEEK_T}", EVIDENCE),  # 3 days: under the week
        put(root / OLD_RUN, EVIDENCE),  # your games: never whole
        put(root / f"sandbox-{OLD_RUN}", EVIDENCE),
        put(root / f"drill-banelings-{OLD_RUN}", EVIDENCE),
        put(root / "map-survey", ("Flat64.json",)),  # no time in the name
        put(root / "autotest" / OLD_RUN / f"game1-{OLD_RUN}", EVIDENCE),  # not directly in runs/
        put(root / "spikes" / "s10ad-launch-20261201" / "made", ("x.txt",)),  # no full time
        put(root / f"suite-value-{DAY9}-merged", EVIDENCE),
    ]
    (root / "spikes" / f"seedcheck-{OLD_RUN}.json").write_text("{}", encoding="utf-8")
    (root / f"crash-{OLD_RUN}.log").write_text("x", encoding="utf-8")
    done = week(root)
    assert [p for p in old if p.exists()] == []
    assert not (root / f"scenario-storm-{OLD_RUN}").exists()
    assert all(p.is_dir() for p in stay)
    assert (root / "spikes" / f"seedcheck-{OLD_RUN}.json").is_file()
    assert (root / f"crash-{OLD_RUN}.log").is_file()
    folders = done.folders
    assert (folders.removed, folders.failed, folders.left, folders.kept) == (5, 0, 0, {})
    assert folders.recent == 1 and folders.size > 0 and folders.days == 7
    assert done.line().startswith("removed 0 old replays and 0 map copies (0.0 MB), and 5 test ")
    assert " runs older than 7 days (0.0 MB)" in done.line() and done.line().isascii()
    record = done.record()
    assert (record["folders"], record["folders_failed"], record["folders_left"]) == (5, 0, 0)
    assert prune(root, 5, 24, now=NOW).folders.removed == 0  # days 0 (the default): off


def test_the_runs_the_docs_cite_stay(tmp_path: Path) -> None:
    """A full time, a time alone, a range, a name with * or …; in docs/ at any depth (.md, a
    spike's .py), a top-level .md and config/*.yaml. `scenario-*` names a kind: keeps nothing."""
    root = tmp_path / "runs"
    day = DAY9
    docs(
        tmp_path,
        f"evidence `runs/scenario-air_focus-{day}-092917`; the same (`-093227`) and `111510`.\n"
        f"`runs/scenario-restart-{day}-125406` … `125434`\n"
        f"`runs/spikes/s10b-control-{day}-192257` 到 `-192924`\n"
        f"`runs/scenario-together-p-air-{day}-1009*` 到 `-1015*`\n"
        f"`runs\\spikes\\r1-restart-*`; `runs/simtest-protoss-{day}-…`\n"
        "**bold** and **scenario**: not cites\n",
    )
    docs(tmp_path, f'"""Run on runs/spikes/s11a-x-{day}-150000."""', "spikes-2v2/s11a.py")
    (tmp_path / "README.md").write_text(f"`simtest-zerg-{day}-160000`", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "default.yaml").write_text(
        f"# runs/suite-nightly-{day}-170000\n", encoding="utf-8"
    )
    cited = {
        f"scenario-air_focus-{day}-092917": CITED,
        f"scenario-air_focus-{day}-092917-2": CITED,
        f"simtest-zerg-{day}-160000": CITED,
        f"suite-nightly-{day}-170000": CITED,
        f"spikes/s11a-x-{day}-150000": CITED,
        f"scenario-air_focus-{day}-093227": CITED_TIME,
        f"scenario-banelings-{day}-111510": CITED_TIME,
        f"scenario-restart-{day}-125425": CITED_RANGE,
        f"spikes/s10b-control-{day}-192456": CITED_RANGE,
        f"scenario-together-p-air-{day}-101230": CITED_RANGE,
        f"spikes/r1-restart-api-{day}-112436": CITED_GLOB,
        f"simtest-protoss-{day}-080000": CITED_GLOB,
    }
    gone = [
        f"scenario-restart-{day}-125435",  # one second after the range
        f"scenario-together-p-air-{day}-101600",
        f"scenario-air_focus-{day}-092918",
        f"simtest-protoss-{stamp(NOW - 10 * DAY)}",  # another day
        f"bold-{day}-100000",
    ]
    for name in [*cited, *gone]:
        put(root / name, EVIDENCE)
    done = week(root)
    assert {n for n in cited if not (root / n).is_dir()} == set()
    assert {n for n in gone if (root / n).exists()} == set()
    kept = done.folders.kept
    assert kept == {
        CITED: 5,
        CITED_TIME: 2,
        CITED_RANGE: 3,
        CITED_GLOB: 2,
    }
    assert done.folders.removed == len(gone) and done.folders.sources == 4


def test_a_cite_with_a_star_that_names_a_kind_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`runs/scenario-*` or `simtest-terran-*` describe the folders, not evidence: more than
    GLOB_CAP folders and no day in it. One with a day keeps however many it names."""
    monkeypatch.setattr(prune_module, "GLOB_CAP", 3)
    root = tmp_path / "runs"
    docs(tmp_path, f"`runs/scenario-*/scenario.json`; `runs/simtest-terran-{DAY9}-*`")
    for i in range(4):
        put(root / f"scenario-storm-{DAY9}-10000{i}", EVIDENCE)
        put(root / f"simtest-terran-{DAY9}-10000{i}", EVIDENCE)
    done = week(root)
    assert done.folders.broad == ["scenario-"]
    assert done.folders.kept == {CITED_GLOB: 4} and done.folders.removed == 4
    assert all((root / f"simtest-terran-{DAY9}-10000{i}").is_dir() for i in range(4))


def test_read_cites_finds_each_kind() -> None:
    cites = Cites()
    cites.read(
        "a `runs/20261216-134841`, `x-20261201-010203-2`；（-114053）、`112337` 和 "
        "`20261216-125406` … `125434`, `s10b-20261213-192257` 到 `-192924`, "
        "`p-air-20261216-1009*` 到 `-1015*`, `r1-restart-*`, `simtest-protoss-20261215-…`, "
        "not 1234567, not 20261216-1234567, not 999999 (no such time), **bold** **x**".encode()
    )
    assert cites.stamps == {
        "20261216-134841",
        "20261201-010203",
        "20261216-125406",
        "20261213-192257",
    }
    assert cites.times == {"114053", "112337", "125434", "192924"}
    assert cites.ranges == {
        ("20261216-125406", "20261216-125434"),
        ("20261213-192257", "20261213-192924"),
        ("20261216-100900", "20261216-101599"),
    }
    assert cites.prefixes == {"p-air-20261216-1009", "r1-restart-", "simtest-protoss-20261215-"}


def test_no_docs_beside_runs_nothing_goes_whole(tmp_path: Path) -> None:
    """runs/ somewhere without the checkout's docs/: no cites to keep by, so nothing."""
    root = tmp_path / "runs"
    put(root / f"scenario-storm-{OLD_RUN}")
    done = week(root)
    assert (root / f"scenario-storm-{OLD_RUN}").is_dir()
    assert done.folders.kept == {NO_DOCS: 1} and done.folders.removed == 0


def test_the_suite_runs_whose_wall_times_the_suite_reads_stay(tmp_path: Path) -> None:
    """scenarios/changed.py load_walls reads the newest HISTORY suite runs with a summary.json
    (each item's wall time, to even the streams): kept whatever their age."""
    assert SUITE_RUNS_READ == changed.HISTORY
    root = tmp_path / "runs"
    docs(tmp_path)
    names = [f"suite-lean-{stamp(NOW - (9 + i / 10) * DAY)}" for i in range(SUITE_RUNS_READ + 3)]
    for name in names:
        put(root / name, ("summary.json",))
    put(root / f"suite-lean-{stamp(NOW - 8 * DAY)}", ("table.txt",))  # no summary: not read
    done = week(root)
    assert done.folders.kept == {SUITE: SUITE_RUNS_READ} and done.folders.removed == 4
    assert {p.name for p in root.iterdir() if p.is_dir()} == set(names[:SUITE_RUNS_READ])


def test_never_the_game_starting_nor_a_link(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    docs(tmp_path)
    holder = put(root / f"autotest-{OLD_RUN}")  # the game starting is in it
    current = put(holder / "game1")
    outside = put(tmp_path / "StarCraft II" / "Maps" / "Teams")
    linked = put(root / f"scenario-linked-{OLD_RUN}", EVIDENCE)
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(linked / "maps"))
            _winapi.CreateJunction(str(outside), str(root / f"scenario-junction-{OLD_RUN}"))
        else:
            (linked / "maps").symlink_to(outside, target_is_directory=True)
            (root / f"scenario-junction-{OLD_RUN}").symlink_to(outside, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"no link here: {e}")
    done = week(root, current=current)
    assert (current / "replay.SC2Replay").is_file()
    assert (outside / "Flat64_2v2.SC2Map").is_file() and (linked / "maps").exists()
    assert (root / f"scenario-junction-{OLD_RUN}").exists()
    assert done.folders.kept == {CURRENT: 1, LINK: 2} and done.folders.removed == 0


def test_a_run_that_fails_part_way_is_counted_and_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "runs"
    docs(tmp_path)
    put(root / f"scenario-a-{OLD_RUN}")
    put(root / f"scenario-b-{OLD_RUN}")
    real_remove = os.remove

    def remove(path: Any) -> None:
        if "scenario-a" in str(path) and str(path).endswith("summary.json"):
            raise PermissionError(13, "in use", str(path))
        real_remove(path)

    monkeypatch.setattr(prune_module.os, "remove", remove)
    done = week(root)
    assert (done.folders.removed, done.folders.failed) == (1, 1)
    assert (root / f"scenario-a-{OLD_RUN}" / "summary.json").is_file()
    assert not (root / f"scenario-b-{OLD_RUN}").exists()
    assert done.line().endswith("; 1 could not be deleted") and done.failures == 1
    monkeypatch.setattr(prune_module.os, "remove", real_remove)
    assert week(root).folders.removed == 1 and not (root / f"scenario-a-{OLD_RUN}").exists()


def test_the_days_never_go_under_two(tmp_path: Path) -> None:
    """Other sessions' tests run at the same time: a run under 2 days old never goes whole."""
    root = tmp_path / "runs"
    docs(tmp_path)
    put(root / f"scenario-a-{stamp(NOW - 1.5 * DAY)}", EVIDENCE)
    put(root / f"scenario-b-{stamp(NOW - 2.5 * DAY)}", EVIDENCE)
    done = prune(root, 5, 24, days=0.5, now=NOW)
    assert done.folders.days == 2 and done.folders.removed == 1
    assert (root / f"scenario-a-{stamp(NOW - 1.5 * DAY)}").is_dir()


def test_a_dry_run_counts_the_runs_and_not_their_replays_again(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    docs(tmp_path)
    put(root / f"scenario-a-{OLD_RUN}")  # goes whole: its replay not counted as one of the rest
    put(root / f"scenario-b-{WEEK_T}")  # its replay goes (over 24 hours), the folder stays
    before = left(root)
    dry = week(root, dry_run=True)
    assert left(root) == before and not (root / STATE_NAME).exists()
    assert (dry.folders.removed, dry.tests.replays) == (1, 1)
    assert dry.line().startswith("would remove 1 old replays and 1 map copies (0.0 MB), and 1 ")
    real = week(root)
    assert (real.folders.removed, real.folders.size, real.tests) == (
        dry.folders.removed,
        dry.folders.size,
        dry.tests,
    )
    assert left(root) == {f"scenario-b-{WEEK_T}/{f}" for f in EVIDENCE}


def test_a_games_start_stops_after_its_time_the_oldest_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """LAUNCH_BUDGET_S: the folders not reached wait for the next start; the oldest go first."""
    root = tmp_path / "runs"
    docs(tmp_path)
    names = [f"scenario-a-{DAY9}-10000{i}" for i in range(6)]
    for name in reversed(names):
        put(root / name, EVIDENCE)
    clock = [0.0]

    def tick() -> float:  # each look at the clock: a tenth of a second later
        clock[0] += 0.1
        return clock[0]

    monkeypatch.setattr(prune_module.time, "perf_counter", tick)
    monkeypatch.setattr(prune_module, "LAUNCH_BUDGET_S", 0.35)
    telemetry = MemoryTelemetry()
    current = put(root / f"scenario-now-{NEW_T}", EVIDENCE, at=NOW)
    done = at_launch(config().runs, root, current, telemetry)
    assert done is not None and 0 < done.folders.removed < 6
    removed = done.folders.removed
    assert sorted(p.name for p in root.iterdir() if p.name in names) == names[removed:]
    out = capsys.readouterr().out
    assert f", and {removed} test runs older than 7 days (0.0 MB)" in out
    assert f"; {6 - removed} more old test runs at the next start" in out
    (event,) = telemetry.of("runs_pruned")
    assert (event["folders"], event["folders_left"]) == (removed, 6 - removed)
    monkeypatch.setattr(prune_module, "LAUNCH_BUDGET_S", 100.0)
    again = at_launch(config().runs, root, current, telemetry)
    assert again is not None and again.folders.removed == 6 - removed


def test_copilot_runs_prune_says_why_old_runs_stay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "runs"
    docs(tmp_path, f"`runs/scenario-a-{OLD_RUN}`, `-110000`, `runs/scenario-*`")
    put(root / f"scenario-a-{OLD_RUN}", EVIDENCE)
    put(root / f"scenario-b-{DAY9}-110000", EVIDENCE)
    put(root / f"scenario-c-{DAY9}-120000", EVIDENCE)
    put(root / f"scenario-d-{WEEK_T}", EVIDENCE)
    monkeypatch.setattr(runner, "RUNS_DIR", root)
    monkeypatch.setattr(prune_module, "GLOB_CAP", 2)
    assert cli.main(["runs", "prune", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert ", and 1 test runs older than 7 days (0.0 MB) in " in out
    assert "not your games): 1 under 7 days, kept; 3 older" in out
    assert "older than 7 days: 1 would go (0.0 MB); kept: cited by full time 1, " in out
    assert "cited by time alone 1" in out
    assert "cites read from 1 files in docs\\, *.md and config\\; naming a kind, not runs: " in out
    assert out.isascii() and (root / f"scenario-c-{DAY9}-120000").is_dir()
    assert cli.main(["runs", "prune"]) == 0
    assert "and 1 test runs older than 7 days" in capsys.readouterr().out
    assert not (root / f"scenario-c-{DAY9}-120000").exists()


def test_the_test_run_days_config() -> None:
    assert config().runs.test_run_days == 7
    for days in (0, 2, 30):
        runs = with_overrides(config(), {"runs": {"test_run_days": days}}).runs
        assert runs.test_run_days == days
    for days in (1, 1.9, -1):
        with pytest.raises(ValidationError):
            with_overrides(config(), {"runs": {"test_run_days": days}})
