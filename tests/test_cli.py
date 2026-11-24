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


def test_bad_cli_value_is_rejected_before_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--difficulty", "Impossible"])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR
    captured = capsys.readouterr()
    assert "config error" in captured.err and "Impossible" in captured.err
    assert "preflight" not in captured.out
    assert not (tmp_path / "runs").exists()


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
    # 3 each: the 6 games fit the 3-minute limit (Steven, 2026-11-23)
    assert seen == {"compare": True, "trials": 3, "gap": None, "drill": False}
    assert cli.main(["scenario", "banelings"]) == 0
    assert seen == {"compare": False, "trials": 1, "gap": None, "drill": False}
    assert cli.main(["scenario", "banelings", "--compare", "--gap", "4"]) == 0
    assert seen["gap"] == 4.0
    assert cli.main(["scenario", "banelings", "--drill"]) == 0
    assert seen["drill"] is True and seen["trials"] == cli.DRILL_WAVES
    assert cli.main(["scenario", "banelings", "--drill", "--trials", "1"]) == 0
    assert seen["trials"] == 1
    assert cli.main(["scenario", "banelings", "--drill", "--compare"]) == cli.EXIT_CONFIG_ERROR


def test_play_build_is_checked_before_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    zerg = tmp_path / "zerg.yaml"
    zerg.write_text(
        "race: zerg\nsteps:\n  - { supply: 13, item: OVERLORD, say: x }\n", encoding="utf-8"
    )
    for build, problem in [(zerg, "is for zerg"), (tmp_path / "missing.yaml", "missing.yaml")]:
        with pytest.raises(SystemExit) as exc:
            cli.main(["play", "--build", str(build)])
        assert exc.value.code == cli.EXIT_CONFIG_ERROR
        assert problem in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_play_build_reaches_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_game(cfg: object, **kw: object) -> object:
        seen["build"] = cfg.coach.build  # type: ignore[attr-defined]
        return type("Outcome", (), {"error": None})()

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(["play", "--build", "builds/terran/211.yaml"]) == 0
    assert str(seen["build"]).replace("\\", "/").endswith("builds/terran/211.yaml")
