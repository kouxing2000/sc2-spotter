"""1v3 on the 6- and 8-player maps (Steven, 2026-12-17: why not 6- or 8-player maps for 1v3 too;
deviation 358): every start location across, the map moves you alone to our side."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from fakes import MELEE_SCRIPT, SLOWDIVE, eight_files

from copilot import mpq
from copilot.config import FAR_ALONE
from copilot.map_preview import start_points
from copilot.team_maps import (
    FAR_EXTRA_STARTS,
    FAR_STARTS_MARKER,
    PAIR_MARKER,
    PLACE_CALL,
    PLACE_ONE_MARKER,
    TEAMS,
    far_alone_sides,
    make_team_map,
    team_script,
)
from copilot.teams import map_problem, read_team_map_full

FAR_MAINS = [(46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5)]
OUR_MAINS = [(163.5, 37.5), (201.5, 74.5), (184.5, 37.5), (202.5, 52.5)]


def source(folder: Path, name: str = "Slowdive") -> Path:
    path = folder / "Ladder2026-4v4" / f"{name}.SC2Map"
    mpq.write(path, eight_files())
    return path


def test_a_1v3_from_eight_starts_has_every_computer_across(tmp_path: Path) -> None:
    """Slowdive_1v3: the far side's four start locations only (four players: none added), and
    the script moves player 1 alone to our side's start farthest from the Computers (players 2
    to 4 the enemies), as a 2v3 is made; current, so it plays."""
    assert FAR_ALONE == ("1v3",)
    made = make_team_map(source(tmp_path), "1v3", tmp_path)
    assert made.name == "Slowdive_1v3.SC2Map"
    files = mpq.read_all(made)
    assert start_points(files["Objects"]) == FAR_MAINS
    script = files["MapScript.galaxy"].decode()
    assert FAR_STARTS_MARKER in script and PLACE_ONE_MARKER in script and PLACE_CALL in script
    assert PAIR_MARKER not in script and "AIStart(" not in script  # no teammate
    assert "if (p >= 2 && d < safe[i]) {" in script  # every other player an enemy
    for x, y in SLOWDIVE:  # the script still knows our side's mains, to move us there
        assert f"Point({x:.1f}, {y:.1f})" in script
    kind, _, mate, current = read_team_map_full(made)
    assert (kind, mate, current) == ("1v3", False, True)
    assert map_problem("1v3", made.stem, made) is None


def test_a_1v3_made_before_or_from_an_unmeasured_map_is_refused(tmp_path: Path) -> None:
    """A 1v3 from eight start locations without the far side (made before deviation 358):
    a computer may start next to you, so play refuses it with the command that makes it
    again. A map with no far-side starts measured (FAR_EXTRA_STARTS): make-team refuses."""
    old = tmp_path / "Teams" / "Slowdive_1v3.SC2Map"
    files = eight_files()
    files["MapScript.galaxy"] = team_script(MELEE_SCRIPT, TEAMS["1v3"], "1v3").encode()
    mpq.write(old, files)
    problem = str(map_problem("1v3", old.stem, old))
    assert "made before deviation 358" in problem
    assert problem.endswith("`copilot maps make-team Slowdive 1v3`")
    with pytest.raises(ValueError, match="ConcordLE: no far-side start locations"):
        make_team_map(source(tmp_path, "ConcordLE"), "1v3", tmp_path)


def test_a_1v3_on_four_starts_is_as_before(tmp_path: Path) -> None:
    """Four start locations (FearandFaithLE...): nobody moved, no start location dropped."""
    files = eight_files()
    keep = b"".join(
        line + b"\n"
        for line in files["Objects"].split(b"\n")
        if b"StartLoc" not in line or any(f'"{x:g},{y:g},0"'.encode() in line for x, y in OUR_MAINS)
    )
    assert len(start_points(keep)) == 4
    assert far_alone_sides(start_points(keep), "Slowdive", 4) is None
    script = team_script(MELEE_SCRIPT, TEAMS["1v3"], "1v3")
    assert PLACE_CALL not in script and FAR_STARTS_MARKER not in script


def test_our_side_and_the_computers_starts() -> None:
    """far_alone_sides: our side's start locations (where the map moves you) and the
    Computers' (the far side's, and on six one more at a far natural: FAR_EXTRA_STARTS)."""
    sides = far_alone_sides(SLOWDIVE, "Slowdive", 4)
    assert sides is not None
    ours, theirs = sides
    assert sorted(ours) == sorted(OUR_MAINS) and sorted(theirs) == sorted(FAR_MAINS)
    six = [*OUR_MAINS[:3], *FAR_MAINS[:3]]
    sides = far_alone_sides(six, "Slowdive", 4)
    assert sides is not None and sides[1] == [*FAR_MAINS[:3], FAR_EXTRA_STARTS["Slowdive"][0]]
    assert far_alone_sides(SLOWDIVE, "ConcordLE", 4) is None  # none measured
    for name in ("Riptide", "Voracity"):  # deviation 358: a far natural, 22-26 off its main
        assert len(FAR_EXTRA_STARTS[name]) == 2
    assert min(math.dist(FAR_EXTRA_STARTS["Voracity"][0], m) for m in [(158.5, 131.5)]) < 26.0
