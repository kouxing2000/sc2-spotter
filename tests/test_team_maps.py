"""Team maps made in code (copilot/mpq.py, copilot/team_maps.py; Steven, 2026-11-25: 2v2): the
MPQ writer reads back with mpyq, what the map editor writes (sectors) reads back, the teams'
alliances go into the melee script, and `copilot maps make-team` writes
Maps/Teams/Pinned/<map>_<teams>.SC2Map. No SC2 (spike S8 plays it)."""

from __future__ import annotations

import bz2
import random
import re
import struct
import zlib
from collections.abc import Callable
from pathlib import Path

import mpyq
import pytest
from fakes import player_table

from copilot import main as cli
from copilot import mpq, preflight
from copilot.team_maps import (
    ALLY,
    ENEMY,
    TEAMS,
    alliance_lines,
    make_team_map,
    sides,
    team_script,
)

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


# ---------------------------------------------------------------- reading what the editor writes
# The map editor stores files in sectors, each compressed only when that is smaller; mpyq takes a
# full sector stored as it is for a compressed one (the 2026 2v2 maps' JPG screenshots).

SECTOR = 512 << mpq.SECTOR_SHIFT
PHOTO = random.Random(1).randbytes(3 * SECTOR + 700)  # like a JPG: does not compress
TEXT = ("void InitMap () {}\r\n" * 900).encode()  # compresses, several sectors


def sectors(
    how: Callable[[bytes], bytes] | None = None, only: bytes | None = None, flags: int = 0
) -> mpq.Store:
    """Each file in sectors with a checksum table after them, as the editor writes: a sector
    zlib-compressed (or `how`) when that is smaller, else as it is. `only`: `how` and `flags`
    for that file alone."""

    def store(data: bytes) -> tuple[bytes, int]:
        mine = only is None or data == only
        pack = how if how is not None and mine else lambda c: bytes([mpq.ZLIB]) + zlib.compress(c)
        parts = []
        for i in range(0, len(data), SECTOR):
            chunk = data[i : i + SECTOR]
            packed = pack(chunk)
            parts.append(packed if len(packed) < len(chunk) else chunk)
        starts = [4 * (len(parts) + 2)]
        for part in parts:
            starts.append(starts[-1] + len(part))
        crc = b"".join(struct.pack("<I", zlib.adler32(p)) for p in parts)
        starts.append(starts[-1] + len(crc))
        table = struct.pack(f"<{len(starts)}I", *starts)
        kind = mpq.FILE_EXISTS | mpq.FILE_COMPRESS | mpq.FILE_SECTOR_CRC | (flags if mine else 0)
        return table + b"".join(parts) + crc, kind

    return store


def test_sectors_stored_as_they_are_read_back(tmp_path: Path) -> None:
    """A full sector stored as it is, a compressed one, a last short one, a size that is a
    whole number of sectors: the bytes as they went in. mpyq cannot read the photo."""
    files = {"Screenshot-01.jpg": PHOTO, "MapScript.galaxy": TEXT, "Even": PHOTO[: 2 * SECTOR]}
    path = tmp_path / "Edited.SC2Map"
    path.write_bytes(mpq.pack(files, sectors()))
    assert mpq.read_all(path) == files
    with pytest.raises(RuntimeError, match="Unsupported compression"):
        mpyq.MPQArchive(str(path)).read_file("Screenshot-01.jpg")


def test_bzip2_sectors_are_read(tmp_path: Path) -> None:
    path = tmp_path / "Bzip2.SC2Map"
    path.write_bytes(
        mpq.pack({"MapScript.galaxy": TEXT}, sectors(lambda c: b"\x10" + bz2.compress(c)))
    )
    assert mpq.read_all(path) == {"MapScript.galaxy": TEXT}


@pytest.mark.parametrize(
    ("how", "flags", "says"),
    [
        (
            lambda c: b"\x08" + zlib.compress(c),
            0,
            "sector 0 is compressed with 0x08 (PKWARE implode)",
        ),
        (lambda c: b"\x12" + zlib.compress(c), 0, "0x12 (LZMA); this reads zlib and bzip2"),
        (lambda c: b"\x22" + zlib.compress(c), 0, "0x22 (zlib + sparse)"),
        (None, mpq.FILE_ENCRYPTED, "MapScript.galaxy is encrypted"),
        (None, mpq.FILE_IMPLODE, "MapScript.galaxy is PKWARE-imploded"),
    ],
)
def test_a_file_this_cannot_read_is_named(
    how: Callable[[bytes], bytes] | None, flags: int, says: str, tmp_path: Path
) -> None:
    """Not a crash (an unknown number must never crash the game): a ValueError naming the map,
    the file and what it is."""
    path = tmp_path / "Odd.SC2Map"
    files = {"Objects": b"<PlacedObjects/>", "MapScript.galaxy": TEXT}
    path.write_bytes(mpq.pack(files, sectors(how, only=TEXT, flags=flags)))
    with pytest.raises(ValueError, match=re.escape(says)) as caught:
        mpq.read_all(path)
    assert str(caught.value).startswith("Odd.SC2Map: ")
    (tmp_path / "Not.SC2Map").write_bytes(b"not an archive")
    with pytest.raises(ValueError, match=re.escape("Not.SC2Map: not an archive this reads")):
        mpq.read_all(tmp_path / "Not.SC2Map")


# ---------------------------------------------------------------- the teams


def test_the_sides_in_words() -> None:
    assert sides(TEAMS["2v2"]) == "players 1 and 2 against 3 and 4"
    assert sides(TEAMS["3v3"]) == "players 1, 2 and 3 against 4, 5 and 6"
    assert sides(TEAMS["1v3"]) == "player 1 alone against 2, 3 and 4"  # deviation 302
    assert sides(TEAMS["1v2"]) == "player 1 alone against 2 and 3"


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
    alone = alliance_lines(((1,), (2, 3, 4)))  # 1v3 (deviation 302): the three allies
    assert sorted(line for line in alone if ALLY in line) == sorted(
        f"libNtve_gf_SetAlliance({a}, {b}, {ALLY});" for a, b in ((2, 3), (2, 4), (3, 4))
    )
    assert sorted(line for line in alone if ENEMY in line) == sorted(
        f"libNtve_gf_SetAlliance(1, {b}, {ENEMY});" for b in (2, 3, 4)
    )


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
    assert made == tmp_path / "Teams" / "Pinned" / "Four_2v2.SC2Map"
    assert source.read_bytes() == before  # the original is never changed
    old, new = mpq.read_all(source), mpq.read_all(made)
    assert [n for n in old if old[n] != new[n]] == ["MapScript.galaxy"]
    assert b"libNtve_gf_SetAlliance(1, 2, " in new["MapScript.galaxy"]
    with pytest.raises(ValueError, match="needs 6"):
        make_team_map(source, "3v3", tmp_path)
    with pytest.raises(ValueError, match="one of 2v2"):
        make_team_map(source, "5v5", tmp_path)
    for kind in ("1v2", "1v3"):  # deviation 302; a 1v2 leaves one of the four starts empty
        alone = mpq.read_all(make_team_map(source, kind, tmp_path))["MapScript.galaxy"]
        assert b"libNtve_gf_SetAlliance(2, 3, " in alone
        assert b"libNtve_gf_SetAlliance(1, 2, " in alone
    assert (tmp_path / "Teams" / "Pinned" / "Four_1v3.SC2Map").is_file()


def test_the_map_needs_a_player_slot_for_everyone(tmp_path: Path) -> None:
    """OldSunTempleLE (2026-11-27): a 1v1 map with 4 start locations has player slots 1 and 2
    only; made into a 2v2, players 3 and 4 got nothing and the game was won at 0.0 s."""
    source = melee_map(tmp_path)
    files = mpq.read_all(source)
    mpq.write(source, {**files, "MapInfo": player_table(1, 2)})
    with pytest.raises(ValueError) as caught:
        make_team_map(source, "2v2", tmp_path)
    assert str(caught.value) == (
        "Four has player slots for players 1, 2 only (a map for 2, whatever its start"
        " locations); 2v2 needs players 3, 4 too"
    )
    assert not (tmp_path / "Teams" / "Pinned" / "Four_2v2.SC2Map").exists()
    mpq.write(source, {**files, "MapInfo": player_table(1, 2, 3, 4)})
    assert make_team_map(source, "2v2", tmp_path).is_file()


def test_copilot_maps_make_team(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    melee_map(tmp_path / "Maps")
    monkeypatch.setattr(preflight, "maps_folder", lambda *a, **k: tmp_path / "Maps")
    assert cli.main(["maps", "make-team", "Four", "2v2"]) == 0
    assert (tmp_path / "Maps" / "Teams" / "Pinned" / "Four_2v2.SC2Map").is_file()
    assert "--map Four_2v2" in capsys.readouterr().out
    assert cli.main(["maps", "make-team", "Nowhere", "2v2"]) == cli.EXIT_CONFIG_ERROR
    assert cli.main(["maps", "make-team", "Four", "3v3"]) == cli.EXIT_CONFIG_ERROR
    assert "needs 6" in capsys.readouterr().err


def editor_map(folder: Path, name: str, store: mpq.Store) -> Path:
    """A melee map as the editor writes it (in sectors), with a screenshot."""
    path = folder / "Ladder" / f"{name}.SC2Map"
    path.parent.mkdir(parents=True, exist_ok=True)
    files = {"MapScript.galaxy": MELEE_SCRIPT.encode(), "Objects": objects(4), "Shot.jpg": PHOTO}
    path.write_bytes(mpq.pack(files, store))
    return path


def test_make_team_from_a_map_the_editor_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Yellowjacket, FieldsofDeathCE, UndercurrentLE (2026-11-27): their screenshots' full
    sectors stored as they are. The made map has the screenshot as it was; a map with a file
    this cannot read is refused with the file named, no crash."""
    maps = tmp_path / "Maps"
    editor_map(maps, "Jacket", sectors())
    monkeypatch.setattr(preflight, "maps_folder", lambda *a, **k: maps)
    assert cli.main(["maps", "make-team", "Jacket", "2v2"]) == 0
    made = mpq.read_all(maps / "Teams" / "Pinned" / "Jacket_2v2.SC2Map")
    assert made["Shot.jpg"] == PHOTO and b"SetAlliance" in made["MapScript.galaxy"]
    # the script compressed some other way (a photo would be stored as it is: it does not shrink)
    odd = sectors(lambda c: b"\x12" + zlib.compress(c), only=MELEE_SCRIPT.encode())
    editor_map(maps, "Odd", odd)
    capsys.readouterr()
    assert cli.main(["maps", "make-team", "Odd", "2v2"]) == cli.EXIT_CONFIG_ERROR
    err = capsys.readouterr().err
    says = "Odd.SC2Map: MapScript.galaxy sector 0 is compressed with 0x12 (LZMA)"
    assert f"could not make it: {says}" in err
    assert not (maps / "Teams" / "Pinned" / "Odd_2v2.SC2Map").exists()


FLAT64 = Path("C:/Program Files (x86)/StarCraft II/Maps/Melee/Flat64.SC2Map")


@pytest.mark.skipif(not FLAT64.is_file(), reason="the Melee map pack is not installed")
def test_the_installed_flat64(tmp_path: Path) -> None:
    """The real map (read only): every file comes back, only the script changes."""
    made = make_team_map(FLAT64, "2v2", tmp_path)
    old, new = mpq.read_all(FLAT64), mpq.read_all(made)
    assert set(old) == set(new) and [n for n in old if old[n] != new[n]] == ["MapScript.galaxy"]
