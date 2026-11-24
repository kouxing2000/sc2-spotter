"""Preflight on fake StarCraft II trees, for the macOS and the Windows layout on any OS.

Each missing piece is reported; a full tree is READY.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from copilot import preflight
from copilot.preflight import MAC, WINDOWS, Layout

both_layouts = pytest.mark.parametrize("layout", [MAC, WINDOWS], ids=["mac", "windows"])


def make_install(
    root: Path, layout: Layout, *, build: int = 95841, binary: bool = True, cwd: bool = True
) -> Path:
    exe = root / "Versions" / f"Base{build}" / layout.binary
    exe.parent.mkdir(parents=True)
    if binary:
        exe.write_text("")
        exe.chmod(0o755)
    if layout.cwd and cwd:
        (root / layout.cwd).mkdir()
    return root


def add_map(root: Path, name: str = "Simple64", subdir: str | None = "Melee") -> Path:
    folder = root / "Maps" / subdir if subdir else root / "Maps"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.SC2Map"
    path.write_bytes(b"MPQ")
    return path


def check_root(root: Path, layout: Layout, home: Path) -> preflight.Report:
    return preflight.run_checks("Simple64", env={"SC2PATH": str(root)}, home=home, layout=layout)


def failed(report: preflight.Report) -> preflight.Check:
    assert not report.ok
    return report.checks[-1]


@pytest.mark.parametrize(("platform", "expected"), [("darwin", MAC), ("win32", WINDOWS)])
def test_layout_follows_the_os(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected: Layout
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert preflight.current_layout() is expected


def test_unsupported_os_is_not_ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    check = failed(preflight.run_checks("Simple64", env={}, home=tmp_path))
    assert check.name == "operating system"


@both_layouts
def test_default_root_when_sc2path_unset(layout: Layout) -> None:
    root, source = preflight.resolve_root({}, layout)
    assert root == layout.default_root
    assert "default" in source


def test_windows_default_matches_burnysc2() -> None:
    from sc2.paths import BASEDIR, BINPATH, CWD, USERPATH

    assert Path(BASEDIR["Windows"]) == WINDOWS.default_root
    assert Path(BINPATH["Windows"]) == WINDOWS.binary
    assert CWD["Windows"] == WINDOWS.cwd
    assert Path(USERPATH["Windows"] or "") == WINDOWS.execute_info


@both_layouts
def test_sc2path_overrides_default(tmp_path: Path, layout: Layout) -> None:
    root, source = preflight.resolve_root({"SC2PATH": str(tmp_path)}, layout)
    assert root == tmp_path
    assert "SC2PATH" in source


def test_unmounted_drive_is_named_on_mac(tmp_path: Path) -> None:
    root = Path("/Volumes/no-such-drive-for-tests/StarCraft II")
    check = failed(check_root(root, MAC, tmp_path))
    assert check.name == "drive mounted"
    assert "'no-such-drive-for-tests' is not mounted" in check.detail


def test_windows_has_no_drive_mount_check(tmp_path: Path) -> None:
    root = Path("/Volumes/no-such-drive-for-tests/StarCraft II")
    check = failed(check_root(root, WINDOWS, tmp_path))
    assert check.name == "StarCraft II folder"


@both_layouts
def test_missing_install_folder(tmp_path: Path, layout: Layout) -> None:
    check = failed(check_root(tmp_path / "StarCraft II", layout, tmp_path))
    assert check.name == "StarCraft II folder"


@both_layouts
def test_incomplete_install_without_versions(tmp_path: Path, layout: Layout) -> None:
    (tmp_path / "StarCraft II").mkdir()
    check = failed(check_root(tmp_path / "StarCraft II", layout, tmp_path))
    assert check.name == "game binary"
    assert "incomplete" in check.detail


@both_layouts
def test_missing_binary_in_latest_build(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout, binary=False)
    check = failed(check_root(root, layout, tmp_path))
    assert check.name == "game binary"
    assert str(layout.binary.name) in check.detail


def test_windows_needs_support64(tmp_path: Path) -> None:
    root = make_install(tmp_path / "StarCraft II", WINDOWS, cwd=False)
    add_map(root)
    check = failed(check_root(root, WINDOWS, tmp_path))
    assert check.name == "game binary"
    assert "Support64" in check.detail


@both_layouts
def test_missing_map_points_at_the_fix(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    (root / "Maps").mkdir()
    check = failed(check_root(root, layout, tmp_path))
    assert check.name == "map Simple64"
    assert "Maps" in check.fix


@both_layouts
@pytest.mark.parametrize("subdir", [None, "Melee"])
def test_complete_install_is_ready(tmp_path: Path, layout: Layout, subdir: str | None) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    map_path = add_map(root, subdir=subdir)
    report = check_root(root, layout, tmp_path)
    assert report.ok, preflight.format_report(report)
    assert report.binary == root / "Versions" / "Base95841" / layout.binary
    assert report.map_path is not None and report.map_path.samefile(map_path)


@both_layouts
def test_map_two_folders_deep_is_not_found(tmp_path: Path, layout: Layout) -> None:
    # burnysc2's maps.get searches Maps/ and its direct subfolders only.
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root, subdir="Packs/Melee")
    check = failed(check_root(root, layout, tmp_path))
    assert check.name == "map Simple64"


def write_execute_info(home: Path, layout: Layout, install: Path) -> None:
    info = home / layout.execute_info
    info.parent.mkdir(parents=True)
    exe = install / "Versions" / "Base1" / layout.binary
    info.write_text(f"executable = {exe}\n")


@both_layouts
def test_battle_net_location_hint(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root)
    other = tmp_path / "Other" / "StarCraft II"
    write_execute_info(tmp_path, layout, other)
    report = check_root(root, layout, tmp_path)
    assert report.ok
    assert any(str(other) in h for h in report.hints)


@both_layouts
def test_no_hint_when_battle_net_agrees(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root)
    write_execute_info(tmp_path, layout, root)
    report = check_root(root, layout, tmp_path)
    assert report.ok
    assert report.hints == []


@both_layouts
def test_non_numeric_base_folder_fails_like_burnysc2_would(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root)
    (root / "Versions" / "Base99000.partial").mkdir()
    check = failed(check_root(root, layout, tmp_path))
    assert check.name == "game binary"
    assert "Base99000.partial" in check.detail
