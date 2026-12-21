"""Preflight on fake StarCraft II trees, for the macOS and the Windows layout on any OS.

Each missing piece is reported; a full tree is READY.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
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


def at(layout: Layout, default_root: Path) -> Layout:
    """`layout` with its default folder in the test's tmp_path (never this machine's)."""
    return replace(layout, default_root=default_root)


@both_layouts
def test_default_root_when_sc2path_unset(tmp_path: Path, layout: Layout) -> None:
    here = at(layout, make_install(tmp_path / "StarCraft II", layout))
    root, source = preflight.resolve_root({}, here, home=tmp_path)
    assert root == here.default_root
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
    assert "SC2PATH" in check.detail and "remove SC2PATH" in check.fix  # it names a wrong folder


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


def write_execute_info(home: Path, layout: Layout, install: Path) -> Path:
    return write_info(home / layout.execute_info, layout, install)


def write_info(info: Path, layout: Layout, install: Path) -> Path:
    """Battle.net's ExecuteInfo.txt as it writes it: the latest build's binary under `install`."""
    info.parent.mkdir(parents=True, exist_ok=True)
    exe = install / "Versions" / "Base1" / layout.binary
    info.write_text(f"executable = {exe}\n", encoding="utf-8")
    return info


@both_layouts
def test_battle_net_location_hint(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root)
    other = make_install(tmp_path / "Other" / "StarCraft II", layout)
    write_execute_info(tmp_path, layout, other)
    report = check_root(root, layout, tmp_path)
    assert report.ok
    assert any(str(other) in h for h in report.hints)
    if layout is WINDOWS:  # a PowerShell command, not bash's VAR=value
        assert f'setx SC2PATH "{other}"' in report.hints[0]


@both_layouts
def test_no_hint_for_a_folder_battle_net_named_that_is_gone(tmp_path: Path, layout: Layout) -> None:
    root = make_install(tmp_path / "StarCraft II", layout)
    add_map(root)
    write_execute_info(tmp_path, layout, tmp_path / "Uninstalled" / "StarCraft II")
    assert check_root(root, layout, tmp_path).hints == []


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


# ---------------------------------------------------------------- where StarCraft II is


def test_battle_net_record_in_the_real_documents_folder_is_found(tmp_path: Path) -> None:
    """Installed on D: (here: tmp_path/D), Documents on OneDrive: no SC2PATH, nothing in the
    default folder, Battle.net's ExecuteInfo.txt in the real Documents folder names it. The
    report, the Maps folder and the root agree."""
    layout = at(WINDOWS, tmp_path / "Program Files (x86)" / "StarCraft II")
    home, onedrive = tmp_path / "home", tmp_path / "OneDrive" / "Documents"
    install = make_install(tmp_path / "D" / "Games" / "StarCraft II", WINDOWS)
    add_map(install)
    write_info(onedrive / "StarCraft II" / "ExecuteInfo.txt", WINDOWS, install)
    root, source = preflight.resolve_root({}, layout, home, onedrive)
    assert (root, source) == (install, preflight.FROM_BATTLE_NET)
    report = preflight.run_checks("Simple64", {}, home, layout, onedrive)
    assert report.ok, preflight.format_report(report)
    assert report.root == install and report.hints == []
    assert "Battle.net's record" in preflight.format_report(report).splitlines()[0]
    assert preflight.maps_folder({}, layout, home, onedrive) == install / "Maps"
    # without the real Documents folder the record is not seen: not found
    assert preflight.resolve_root({}, layout, home)[1] == preflight.NOT_FOUND


def test_battle_net_record_under_the_home_documents_folder_is_the_fallback(tmp_path: Path) -> None:
    layout = at(WINDOWS, tmp_path / "Program Files (x86)" / "StarCraft II")
    home, documents = tmp_path / "home", tmp_path / "Documents elsewhere"
    install = make_install(tmp_path / "D" / "StarCraft II", WINDOWS)
    write_execute_info(home, WINDOWS, install)  # home/Documents/StarCraft II/ExecuteInfo.txt
    assert preflight.resolve_root({}, layout, home, documents) == (
        install,
        preflight.FROM_BATTLE_NET,
    )
    # the real Documents folder's record comes first
    first = make_install(tmp_path / "E" / "StarCraft II", WINDOWS)
    write_info(documents / "StarCraft II" / "ExecuteInfo.txt", WINDOWS, first)
    assert preflight.resolve_root({}, layout, home, documents)[0] == first


def test_the_order_sc2path_then_default_then_battle_net(tmp_path: Path) -> None:
    default = make_install(tmp_path / "C" / "StarCraft II", WINDOWS)
    layout = at(WINDOWS, default)
    elsewhere = make_install(tmp_path / "D" / "StarCraft II", WINDOWS)
    write_execute_info(tmp_path, WINDOWS, elsewhere)
    chosen = tmp_path / "chosen"
    assert preflight.resolve_root({"SC2PATH": str(chosen)}, layout, tmp_path) == (
        chosen,
        preflight.FROM_SC2PATH,
    )
    assert preflight.resolve_root({"SC2PATH": "  "}, layout, tmp_path)[0] == default  # blank
    assert preflight.resolve_root({}, layout, tmp_path)[0] == default
    default.rename(tmp_path / "moved away")
    assert preflight.resolve_root({}, layout, tmp_path)[0] == elsewhere


def test_a_battle_net_record_of_a_folder_that_is_gone_is_not_found(tmp_path: Path) -> None:
    layout = at(WINDOWS, tmp_path / "Program Files (x86)" / "StarCraft II")
    write_execute_info(tmp_path, WINDOWS, tmp_path / "Uninstalled" / "StarCraft II")
    root, source = preflight.resolve_root({}, layout, tmp_path)
    assert (root, source) == (layout.default_root, preflight.NOT_FOUND)


def test_not_found_says_how_to_point_to_an_install_before_installing(tmp_path: Path) -> None:
    """A player with the game on D: is told how to point to it (PowerShell's setx, a new
    window), and only after that how to install it: never to reinstall a game they have."""
    layout = at(WINDOWS, tmp_path / "Program Files (x86)" / "StarCraft II")
    report = preflight.run_checks("Simple64", {}, tmp_path, layout)
    check = failed(report)
    assert check.name == "StarCraft II folder" and "was not found" in check.detail
    assert 'setx SC2PATH "D:\\Games\\StarCraft II"' in check.fix
    assert "open a new PowerShell window" in check.fix and "start it once" in check.fix
    assert check.fix.index("setx") < check.fix.index("Not installed yet")
    assert "install StarCraft II with the Battle.net app" not in check.fix.split("Not installed")[0]
    text = preflight.format_report(report)
    assert text.splitlines()[0] == "StarCraft II preflight: StarCraft II not found"
    assert "SC2PATH=" not in text.splitlines()[0]


def test_require_exports_the_root_it_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """burnysc2 resolves the folder again by itself unless SC2PATH says it: require sets it to
    the folder the checks found, Battle.net's record here."""
    layout = at(WINDOWS, tmp_path / "Program Files (x86)" / "StarCraft II")
    install = make_install(tmp_path / "D" / "StarCraft II", WINDOWS)
    add_map(install)
    documents = tmp_path / "Documents"
    write_info(documents / "StarCraft II" / "ExecuteInfo.txt", WINDOWS, install)
    monkeypatch.delenv("SC2PATH", raising=False)
    monkeypatch.setattr(preflight, "current_layout", lambda: layout)
    monkeypatch.setattr(preflight.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(preflight, "real_documents", lambda: documents)
    monkeypatch.setattr(
        preflight, "ids_check", lambda path, build: preflight.Check("ids", True, "")
    )
    report = preflight.require("Simple64")
    assert report.root == install and os.environ["SC2PATH"] == str(install)
    assert preflight.maps_folder() == install / "Maps"  # the start window's maps: the same


def test_installed_at_tells_an_install_from_an_empty_folder(tmp_path: Path) -> None:
    assert not preflight.installed_at(tmp_path)
    assert preflight.installed_at(make_install(tmp_path / "StarCraft II", WINDOWS))


def test_the_developer_details_only_with_verbose() -> None:
    check = preflight.Check("ids", False, "2 ids changed", "update", dev="an overlay in ids.py")
    report = preflight.Report(Path("."), "test", [check])
    assert "dev:" not in preflight.format_report(report)
    assert "fix: update" in preflight.format_report(report)
    assert "dev: an overlay in ids.py" in preflight.format_report(report, verbose=True)
    tip = preflight.Check("ids", True, "newer", "if a game goes wrong", "warn")
    assert "tip: if a game goes wrong" in preflight.format_report(
        preflight.Report(Path("."), "t", [tip])
    )
