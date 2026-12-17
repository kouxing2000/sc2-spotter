"""Maps for you alone against several (copilot/map_terrain.py; Steven, 2026-12-15: a choke to
hold, rocks in the way, or an island; deviation 315): measured on small maps drawn here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fakes import building, coach_for, worker, write_build
from fakes import coach_snap as coach_snap

from copilot.launcher import MapEntry, maps_for_mode
from copilot.map_terrain import (
    INF,
    Rules,
    Table,
    Terrain,
    base_name,
    clearance,
    far_row,
    measure,
    measure_far,
    open_for_alone,
    rank,
    read_table,
    row,
    save,
    verdict,
    width,
)

W, H = 60, 40


def walk(*boxes: tuple[int, int, int, int]) -> np.ndarray:
    """Walkable cells: each box x0, y0, x1, y1 (inclusive)."""
    grid = np.zeros((H, W), dtype=bool)
    for x0, y0, x1, y1 in boxes:
        grid[y0 : y1 + 1, x0 : x1 + 1] = True
    return grid


MAIN = (2, 2, 14, 13)
RAMP = (6, 14, 8, 17)  # 3 cells wide
NATURAL = (2, 18, 20, 34)
CHOKE = (21, 24, 39, 26)  # the natural's way out: 3 cells wide
FAR = (40, 2, 58, 38)  # the other side, open
STARTS = ((8.5, 8.5), (50.5, 8.5), (50.5, 32.5))
EXPANSIONS = ((8.5, 8.5), (10.5, 27.5), (50.5, 8.5), (50.5, 32.5), (48.5, 20.5))


def terrain(pathable: np.ndarray, rocks: tuple[tuple[float, float, float], ...] = ()) -> Terrain:
    return Terrain(
        "Drawn", pathable, pathable.copy(), np.zeros((H, W), np.uint8), STARTS, EXPANSIONS, rocks
    )


def test_a_ways_width_is_its_free_cells() -> None:
    corridor = walk((0, 10, 59, 12))  # 3 free cells across
    c = clearance(corridor)
    assert width(float(c[11, 30])) == pytest.approx(3.0)
    assert c[0, 0] == 0.0


def test_a_natural_behind_a_choke_and_a_main_behind_its_ramp() -> None:
    report = measure(terrain(walk(MAIN, RAMP, NATURAL, CHOKE, FAR)))
    ours = report.starts[0]
    assert ours.natural == (10.5, 27.5)  # by ground, not the main's own
    assert ours.nat_width() == pytest.approx(3.0)  # the choke, whichever start it heads to
    assert {e.at[1] for e in ours.nat_exits if e.at} <= {24, 25, 26}
    assert ours.main_width() == pytest.approx(3.0)  # the ramp
    assert not ours.island() and ours.near() < INF
    assert not ours.rocks_block(0.1)


def test_an_island_has_no_way_to_anyone() -> None:
    report = measure(terrain(walk(MAIN, RAMP, NATURAL, FAR)))  # no choke: cut off
    assert report.starts[0].island()
    assert not report.starts[1].island()  # the two over there reach each other


def test_rocks_on_a_shortcut_block_a_way() -> None:
    """A way east from the main, rocks on it: the ground way is longer with them."""
    shortcut = (15, 6, 39, 8)
    rock_cells = walk((25, 5, 27, 9)) & walk(shortcut)
    pathable = walk(MAIN, RAMP, NATURAL, CHOKE, FAR, shortcut) & ~rock_cells
    report = measure(terrain(pathable, rocks=((26.0, 7.0, 1.6),)))
    ours = report.starts[0]
    assert ours.rocks_block(0.1)
    toward = next(e for e in ours.main_exits if e.toward == 1)
    assert toward.open_ground < toward.ground * 0.9


def test_the_verdict_and_the_table() -> None:
    """The worst start of ours decides: the two over there are 24 apart and open."""
    choked = measure(terrain(walk(MAIN, RAMP, NATURAL, CHOKE, FAR)))
    assert verdict(choked, Rules()) == ([], "a computer 24 away by ground")
    assert verdict(choked, Rules(near_min=10.0)) == ([], "open")  # their natural: 13 wide
    assert verdict(choked, Rules(near_min=10.0, choke_max=13.5)) == (["choke"], "")
    apart = walk(MAIN, RAMP, NATURAL, (42, 2, 58, 14), (42, 26, 58, 38))  # three islands
    assert verdict(measure(terrain(apart)), Rules()) == (["island"], "")
    line = row(choked, Rules(near_min=10.0, choke_max=13.5))
    assert line["fits"] == ["choke"] and len(line["chokes"]) == 3 and line["near"] == 24.0
    two = row(choked, Rules(), hosts=())
    assert two["fits"] == [] and two["not"] == "player slots for 2 only"


def test_rank_puts_the_farthest_computer_first() -> None:
    rows = {
        "Open": {"fits": [], "near": 200.0, "nat_width": 40.0},
        "Close": {"fits": ["choke"], "near": 70.0, "nat_width": 5.0},
        "Far": {"fits": ["choke"], "near": 160.0, "nat_width": 9.0},
    }
    assert rank(rows) == ["Far", "Close", "Open"]


def test_the_saved_table_is_read_back(tmp_path: Path) -> None:
    rows = {
        "FearandFaithLE": {
            "fits": ["choke"],
            "near": 166.0,
            "nat_width": 4.7,
            "chokes": [{"start": [25.5, 148.5], "at": [51.5, 124.5]}],
        },
        "Flat128": {"fits": [], "near": 102.0, "nat_width": 41.0, "chokes": []},
    }
    path = tmp_path / "map_terrain.yaml"
    save(rows, Rules(), path)
    table = read_table(path)
    assert table.fits("FearandFaithLE_1v3") is True and table.fits("Flat128_1v3") is False
    assert table.fits("Simple64") is None  # not surveyed
    assert table.choke("FearandFaithLE_1v3", (25.0, 148.0)) == (51.5, 124.5)
    assert table.choke("FearandFaithLE_1v3", (150.5, 23.5)) is None  # no line for that start
    assert open_for_alone("1v3", "Flat128_1v3", table)
    assert not open_for_alone("1v3", "FearandFaithLE_1v3", table)
    assert not open_for_alone("1v1", "Flat128", table)  # 1v1: any map
    assert not open_for_alone("1v3", "Simple64", table)  # not surveyed: nothing said
    assert base_name("RustBucketLE_1v2") == "RustBucketLE" and base_name("Flat128") == "Flat128"


def test_the_window_lists_the_maps_that_fit_first() -> None:
    table = Table(
        {
            "FearandFaithLE": {"fits": ["choke"]},
            "RustBucketLE": {"fits": ["choke"]},
            "Flat128": {"fits": []},
        }
    )
    team = [
        MapEntry(f"{n}_1v3", "Teams")
        for n in ("Flat128", "RustBucketLE", "NewMap", "FearandFaithLE")
    ]
    four = lambda entry: 4  # noqa: E731
    shown = [m.name for m in maps_for_mode(team, "1v3", four, table)]
    assert shown == ["FearandFaithLE_1v3", "RustBucketLE_1v3", "NewMap_1v3"]  # no Flat128
    open_only = Table({"Flat128": {"fits": []}})
    assert [m.name for m in maps_for_mode(team[:1], "1v3", four, open_only)] == ["Flat128_1v3"]


def test_a_1v3_with_every_computer_across_has_its_own_verdict() -> None:
    """Deviation 358: a 1v3 on six or eight start locations has every computer across, so our
    side's starts are measured against theirs only (measure_far) and fit `far` when the nearest
    is at least rules.far_min by ground (far_1v3); the window lists it for 1v3, not for 1v2,
    and the coach does not call it open."""
    report = measure_far(terrain(walk(MAIN, RAMP, NATURAL, CHOKE, FAR)), STARTS[:1], STARTS[1:])
    assert [s.start for s in report.starts] == [0] and report.points == STARTS[:1]
    near = report.worst()["near"]
    assert 40.0 < near < 80.0  # our main to the nearer of theirs, by the ramp and the choke
    assert far_row(report, Rules(far_min=near)) == {
        "near": round(near, 1),
        "fits": ["far"],
        "not": "",
    }
    assert far_row(report, Rules())["not"] == f"a computer {near:.0f} away by ground"
    assert Rules().far_min == 120.0
    table = Table({"Slowdive": {"fits": [], "far_1v3": {"fits": ["far"]}}})
    assert table.fits("Slowdive_1v3") is True and table.fits("Slowdive_1v2") is False
    assert not open_for_alone("1v3", "Slowdive_1v3", table)
    assert open_for_alone("1v2", "Slowdive_1v2", table)
    team = [
        MapEntry(f"{n}_{m}", "Teams")
        for n in ("Slowdive", "FearandFaithLE")
        for m in ("1v2", "1v3")
    ]
    four = lambda entry: 4  # noqa: E731
    fits = Table({**table.maps, "FearandFaithLE": {"fits": ["choke"]}})
    shown = [m.name for m in maps_for_mode(team, "1v3", four, fits)]
    assert shown == ["Slowdive_1v3", "FearandFaithLE_1v3"]  # in the table's order
    assert [m.name for m in maps_for_mode(team, "1v2", four, fits)] == ["FearandFaithLE_1v2"]


# ---------------------------------------------------------------- the coach's open_map line


LATE = "  - { supply: 190, item: FORGE, say: 锻炉, label: Forge }\n"


def open_lines(c: Any, start: float, end: float) -> list[tuple[float, str]]:
    out = []
    t = start
    while t <= end + 1e-9:
        said = c.step(coach_snap([building(1, "NEXUS"), worker(90, "PROBE")], t), "auto", "auto")
        out += [(t, r.text) for r in said if r.rule == "open_map"]
        t += 0.5
    return out


def test_an_open_map_is_said_once_after_a_few_seconds(tmp_path: Path) -> None:
    c = coach_for("protoss", write_build(tmp_path, "protoss", LATE))
    c.open_map_now = True  # the bot: 1v3 on a map the table found open
    said = open_lines(c, 0.5, 60.0)
    assert said == [
        (c.cfg.open_map.after_s, "这张图很开阔，没有路口可守，也没有石头挡路，一打多会很难")
    ]
    quiet = coach_for("protoss", write_build(tmp_path, "protoss", LATE))
    assert open_lines(quiet, 0.5, 30.0) == []  # a map that fits, a 1v1, one not surveyed
