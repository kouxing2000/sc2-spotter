"""`copilot play` and `copilot scenario` stop at preflight without SC2: exit 3, no run folder."""

from __future__ import annotations

from pathlib import Path

import pytest

from copilot import main as cli
from copilot import runner
from copilot.preflight import EXIT_PREFLIGHT_FAILED


@pytest.mark.parametrize(
    "argv",
    [
        ["play"],
        ["play", "--vs", "protoss", "--difficulty", "Hard"],
        ["scenario", "banelings"],
        ["scenario", "banelings", "--compare"],
    ],
)
def test_fails_fast_without_sc2(
    argv: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SC2PATH", str(tmp_path / "no StarCraft II here"))
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == EXIT_PREFLIGHT_FAILED
    assert "NOT READY" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


# Every way a command can be wrong, in one table: a config error (exit 2) before preflight,
# SC2 never started and no run folder (test audit, 2026-11-25). `zerg`: Zerg is made a race
# without a PROFILE for that case (as it was before its session).
BAD_COMMANDS = [
    (["play", "--difficulty", "Impossible"], "Impossible", False),
    (["play", "--ai-build", "Cheese"], "unknown ai_build 'Cheese'", False),
    (["play", "--build", "nope"], "no terran build with key 'nope'", False),
    (["play", "--build", "{zerg_build}"], "is for zerg", False),
    (["play", "--build", "{missing}"], "missing.yaml", False),
    (["play", "--race", "random", "--build", "3rax"], "is one race's", False),
    (["play", "--race", "random", "--build", "builds/terran/211.yaml"], "is one race's", False),
    (["play", "--race", "zerg"], "zerg is not supported yet", True),
    (["play", "--race", "random"], "zerg is not supported yet", True),  # SC2 could give zerg
    (["autotest", "--race", "zerg"], "zerg is not supported yet", True),
    (["play", "--assist", "auto_gas=maybe"], "auto_gas takes off | remind | auto", False),
    # auto_group's numbers (2026-11-29): 9 is the copilot's, and no two share a group
    (["play", "--assist", "army_group=9"], "army_group takes 0-8", False),
    (["play", "--assist", "army_group=4"], "army_group and buildings_group would both", False),
    (["play", "--assist", "exclude_group=2"], "army_group and exclude_group would both", False),
]


@pytest.mark.parametrize(
    ("argv", "says", "zerg"), BAD_COMMANDS, ids=[" ".join(a) for a, _, _ in BAD_COMMANDS]
)
def test_a_bad_command_stops_before_sc2(
    argv: list[str],
    says: str,
    zerg: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import copilot.autotest as autotest
    import copilot.races.zerg as zerg_race

    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    started: list[object] = []
    monkeypatch.setattr(runner, "run_copilot_game", lambda *a, **k: started.append(a))
    monkeypatch.setattr(autotest, "run_autotest", lambda *a, **k: started.append(a))
    if zerg:
        monkeypatch.setattr(zerg_race, "PROFILE", None)
    zerg_build = tmp_path / "zerg.yaml"
    zerg_build.write_text(
        "race: zerg\nsteps:\n  - { supply: 13, item: OVERLORD, say: x }\n", encoding="utf-8"
    )
    files = {"zerg_build": zerg_build, "missing": tmp_path / "missing.yaml"}
    with pytest.raises(SystemExit) as exc:
        cli.main([a.format(**files) for a in argv])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR
    captured = capsys.readouterr()
    assert "config error" in captured.err and says in captured.err
    assert "preflight" not in captured.out
    assert not started and not (tmp_path / "runs").exists()


def test_scenario_options(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_run(
        cfg: object, *, compare: bool, trials: int, gap: float | None, drill: bool, **_: object
    ) -> int:
        seen.clear()
        seen.update(compare=compare, trials=trials, gap=gap, drill=drill)
        return 0

    import scenarios.banelings as banelings

    monkeypatch.setattr(banelings, "run", fake_run)
    assert cli.main(["scenario", "banelings", "--compare"]) == 0
    assert seen == {"compare": True, "trials": 5, "gap": None, "drill": False}
    assert cli.main(["scenario", "banelings"]) == 0
    assert seen == {"compare": False, "trials": 1, "gap": None, "drill": False}
    assert cli.main(["scenario", "banelings", "--compare", "--gap", "4"]) == 0
    assert seen["gap"] == 4.0
    assert cli.main(["scenario", "banelings", "--drill"]) == 0
    assert seen["drill"] is True and seen["trials"] == cli.DRILL_WAVES
    assert cli.main(["scenario", "banelings", "--drill", "--trials", "1"]) == 0
    assert seen["trials"] == 1
    assert cli.main(["scenario", "banelings", "--drill", "--compare"]) == cli.EXIT_CONFIG_ERROR


def test_play_build_reaches_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_game(cfg: object, **kw: object) -> object:
        seen["build"] = cfg.coach.build  # type: ignore[attr-defined]
        return type("Outcome", (), {"error": None})()

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(["play", "--build", "builds/terran/211.yaml"]) == 0
    assert str(seen["build"]).replace("\\", "/").endswith("builds/terran/211.yaml")
