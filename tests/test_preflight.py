"""Preflight on fake StarCraft II trees: each missing piece is reported; a full tree is READY."""

from __future__ import annotations

from pathlib import Path

import pytest

from copilot import preflight


def make_install(root: Path, *, build: int = 95841, binary: bool = True) -> Path:
    exe = root / "Versions" / f"Base{build}" / "SC2.app" / "Contents" / "MacOS" / "SC2"
    exe.parent.mkdir(parents=True)
    if binary:
        exe.write_text("")
        exe.chmod(0o755)
    return root


def add_map(root: Path, name: str = "Simple64", subdir: str | None = "Melee") -> Path:
    folder = root / "Maps" / subdir if subdir else root / "Maps"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.SC2Map"
    path.write_bytes(b"MPQ")
    return path


def failed(report: preflight.Report) -> preflight.Check:
    assert not report.ok
    return report.checks[-1]


def test_default_root_when_sc2path_unset() -> None:
    root, source = preflight.resolve_root({})
    assert root == preflight.DEFAULT_SC2PATH
    assert "default" in source


def test_sc2path_overrides_default(tmp_path: Path) -> None:
    root, source = preflight.resolve_root({"SC2PATH": str(tmp_path)})
    assert root == tmp_path
    assert "SC2PATH" in source


def test_unmounted_drive_is_named(tmp_path: Path) -> None:
    env = {"SC2PATH": "/Volumes/no-such-drive-for-tests/StarCraft II"}
    check = failed(preflight.run_checks("Simple64", env=env, home=tmp_path))
    assert check.name == "drive mounted"
    assert "'no-such-drive-for-tests' is not mounted" in check.detail


def test_missing_install_folder(tmp_path: Path) -> None:
    env = {"SC2PATH": str(tmp_path / "StarCraft II")}
    check = failed(preflight.run_checks("Simple64", env=env, home=tmp_path))
    assert check.name == "StarCraft II folder"


def test_incomplete_install_without_versions(tmp_path: Path) -> None:
    (tmp_path / "StarCraft II").mkdir()
    env = {"SC2PATH": str(tmp_path / "StarCraft II")}
    check = failed(preflight.run_checks("Simple64", env=env, home=tmp_path))
    assert check.name == "game binary"
    assert "incomplete" in check.detail


def test_missing_binary_in_latest_build(tmp_path: Path) -> None:
    root = make_install(tmp_path / "StarCraft II", binary=False)
    check = failed(preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path))
    assert check.name == "game binary"


def test_missing_map_points_at_the_fix(tmp_path: Path) -> None:
    root = make_install(tmp_path / "StarCraft II")
    (root / "Maps").mkdir()
    check = failed(preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path))
    assert check.name == "map Simple64"
    assert "Maps" in check.fix


@pytest.mark.parametrize("subdir", [None, "Melee"])
def test_complete_install_is_ready(tmp_path: Path, subdir: str | None) -> None:
    root = make_install(tmp_path / "StarCraft II")
    map_path = add_map(root, subdir=subdir)
    report = preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path)
    assert report.ok, preflight.format_report(report)
    assert report.map_path is not None and report.map_path.samefile(map_path)


def test_map_two_folders_deep_is_not_found(tmp_path: Path) -> None:
    # burnysc2's maps.get searches Maps/ and its direct subfolders only.
    root = make_install(tmp_path / "StarCraft II")
    add_map(root, subdir="Packs/Melee")
    check = failed(preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path))
    assert check.name == "map Simple64"


def test_battle_net_location_hint(tmp_path: Path) -> None:
    root = make_install(tmp_path / "StarCraft II")
    add_map(root)
    info = tmp_path / preflight.EXECUTE_INFO
    info.parent.mkdir(parents=True)
    info.write_text("executable = /Volumes/Other/StarCraft II/Versions/Base1/SC2.app\n")
    report = preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path)
    assert report.ok
    assert any("/Volumes/Other/StarCraft II" in h for h in report.hints)


def test_non_numeric_base_folder_fails_like_burnysc2_would(tmp_path: Path) -> None:
    root = make_install(tmp_path / "StarCraft II")
    add_map(root)
    (root / "Versions" / "Base99000.partial").mkdir()
    check = failed(preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=tmp_path))
    assert check.name == "game binary"
    assert "Base99000.partial" in check.detail
