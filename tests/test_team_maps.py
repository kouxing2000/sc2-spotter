"""Team maps made in code (copilot/mpq.py, copilot/team_maps.py; Steven, 2026-11-25: 2v2): the
MPQ writer reads back with mpyq, the teams' alliances go into the melee script, and
`copilot maps make-team` writes Maps/Teams/<map>_<teams>.SC2Map. No SC2 (spike S8 plays it)."""

from __future__ import annotations

from pathlib import Path

import mpyq
import pytest

from copilot import main as cli
from copilot import mpq, preflight
from copilot.team_maps import ALLY, ENEMY, alliance_lines, make_team_map, team_script

MELEE_SCRIPT = "\r\n".join(
    [
        'include "TriggerLibs/NativeLib"',
        "void InitLibs () {",
        "    libNtve_InitLib();",
        "}",
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {",
        "    MeleeInitResources();",
        "    MeleeInitUnits();",
        "    MeleeInitAI();",
        "    MeleeInitOptions();",
        "    return true;",
        "}",
    ]
)


def objects(starts: int) -> bytes:
    points = [
        f'<ObjectPoint Id="{i}" Position="{10 + i},{20 + i},0" Type="StartLoc"/>'
        for i in range(starts)
    ]
    return ("<PlacedObjects>" + "".join(points) + "</PlacedObjects>").encode()


def melee_map(folder: Path, name: str = "Four", starts: int = 4) -> Path:
    path = folder / "Melee" / f"{name}.SC2Map"
    files = {
        "MapScript.galaxy": MELEE_SCRIPT.encode(),
        "Objects": objects(starts),
        "enUS.SC2Data\\LocalizedData\\GameStrings.txt": "地图=Four\r\n".encode(),
        "t3TextureMasks": bytes(200_000),  # compresses
        "Minimap.tga": bytes(range(256)) * 3,  # hardly does: stored as it is
    }
    mpq.write(path, files)
    return path


# ---------------------------------------------------------------- the MPQ writer


def test_the_encryption_table_is_mpyqs() -> None:
    table = mpyq.MPQArchive.encryption_table  # a dict there: index -> value
    assert [table[i] for i in range(0x500)] == mpq.TABLE


def test_an_archive_reads_back_with_mpyq(tmp_path: Path) -> None:
    files = {
        "MapScript.galaxy": b"void InitMap () {}\r\n",
        "enUS.SC2Data\\LocalizedData\\GameStrings.txt": "名字=x\r\n".encode(),
        "big": bytes(100_000),
        "noise": bytes((i * 7919) % 251 for i in range(3000)),
        "empty": b"",
    }
    path = tmp_path / "x.SC2Map"
    mpq.write(path, files)
    archive = mpyq.MPQArchive(str(path))
    assert archive.header["format_version"] == 0 and archive.header["header_size"] == 32
    assert archive.header["archive_size"] == path.stat().st_size
    assert mpq.read_all(path) == files  # every file, its order, the (listfile) left out
    assert archive.read_file("(listfile)") is not None
    assert path.stat().st_size < 10_000  # "big" was compressed
    assert not list(tmp_path.glob("*.part"))


# ---------------------------------------------------------------- the teams


def test_the_alliances_of_each_kind() -> None:
    lines = alliance_lines(((1, 2), (3, 4)))
    assert lines[:2] == [
        f"libNtve_gf_SetAlliance(1, 2, {ALLY});",
        f"libNtve_gf_SetAlliance(3, 4, {ALLY});",
    ]
    assert sorted(lines[2:]) == sorted(
        f"libNtve_gf_SetAlliance({a}, {b}, {ENEMY});" for a in (1, 2) for b in (3, 4)
    )
    three = alliance_lines(((1, 2, 3), (4, 5, 6)))
    assert sum(ALLY in line for line in three) == 6 and sum(ENEMY in line for line in three) == 9


def test_the_script_sets_them_at_map_init() -> None:
    script = team_script(MELEE_SCRIPT, ((1, 2), (3, 4)), "2v2")
    lines = script.split("\r\n")  # the map's own line ends kept
    calls = [i for i, line in enumerate(lines) if "libNtve_gf_SetAlliance" in line]
    first, resources = calls[0], lines.index("    MeleeInitResources();")
    options = lines.index("    MeleeInitOptions();")
    assert len(calls) == 12 and first < resources and calls[6] > options  # before and after
    assert all(lines[i].startswith("    libNtve_gf_SetAlliance(") for i in calls)
    with pytest.raises(ValueError, match="NativeLib"):
        team_script("void InitMap () {}", ((1, 2), (3, 4)), "2v2")
    with pytest.raises(ValueError, match="MeleeInitOptions"):
        team_script(MELEE_SCRIPT.replace("MeleeInitOptions();", ""), ((1, 2), (3, 4)), "2v2")


def test_make_team_map(tmp_path: Path) -> None:
    source = melee_map(tmp_path)
    before = source.read_bytes()
    made = make_team_map(source, "2v2", tmp_path)
    assert made == tmp_path / "Teams" / "Four_2v2.SC2Map"
    assert source.read_bytes() == before  # the original is never changed
    old, new = mpq.read_all(source), mpq.read_all(made)
    assert [n for n in old if old[n] != new[n]] == ["MapScript.galaxy"]
    assert b"libNtve_gf_SetAlliance(1, 2, " in new["MapScript.galaxy"]
    with pytest.raises(ValueError, match="needs 6"):
        make_team_map(source, "3v3", tmp_path)
    with pytest.raises(ValueError, match="one of 2v2"):
        make_team_map(source, "5v5", tmp_path)


def test_copilot_maps_make_team(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    melee_map(tmp_path / "Maps")
    monkeypatch.setattr(preflight, "maps_folder", lambda *a, **k: tmp_path / "Maps")
    assert cli.main(["maps", "make-team", "Four", "2v2"]) == 0
    assert (tmp_path / "Maps" / "Teams" / "Four_2v2.SC2Map").is_file()
    assert "--map Four_2v2" in capsys.readouterr().out
    assert cli.main(["maps", "make-team", "Nowhere", "2v2"]) == cli.EXIT_CONFIG_ERROR
    assert cli.main(["maps", "make-team", "Four", "3v3"]) == cli.EXIT_CONFIG_ERROR
    assert "needs 6" in capsys.readouterr().err


FLAT64 = Path("C:/Program Files (x86)/StarCraft II/Maps/Melee/Flat64.SC2Map")


@pytest.mark.skipif(not FLAT64.is_file(), reason="the Melee map pack is not installed")
def test_the_installed_flat64(tmp_path: Path) -> None:
    """The real map (read only): every file comes back, only the script changes."""
    made = make_team_map(FLAT64, "2v2", tmp_path)
    old, new = mpq.read_all(FLAT64), mpq.read_all(made)
    assert set(old) == set(new) and [n for n in old if old[n] != new[n]] == ["MapScript.galaxy"]
