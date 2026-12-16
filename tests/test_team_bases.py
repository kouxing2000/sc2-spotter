"""Team games for every race (2026-11-26; Zerg's Z33 first): the allies' helpers and the free
bases are shared (copilot/teams.py), the snapshot carries the map's bases, the enemy townhalls
and starts, and the coach's expand_soon says nothing in a team game where every base is taken.
1v1 (no allies) is as before."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import FIELDS, MAIN, expand, hall, left, snapshot, unit
from fakes import bases_coach as coach
from fakes_bot import fake_bot
from sc2.position import Point2

from copilot.snapshot import BaseInfo, OpenTerrain, Snapshot, SnapshotBuilder, UnitView
from copilot.teams import (
    ALLY,
    TAKEN_WITHIN,
    ally_buildings,
    ally_halls,
    free_bases,
    free_bases_in,
    nearest,
)

START = (30.0, 30.0)
NATURAL = (60.0, 60.0)  # nearer you than either enemy start
ALLY_START = (110.0, 110.0)
ENEMIES = ((30.0, 110.0), (110.0, 30.0))
ALLY_NATURAL = (90.0, 90.0)  # nearer an enemy start than yours: never yours
BASES = (START, NATURAL, ALLY_NATURAL, ALLY_START, *ENEMIES)
TOWNHALL = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}
KEYS = {"terran": "B C", "protoss": "B N", "zerg": "B H"}


def bot_unit(name: str, at: tuple[float, float], alliance: int, structure: bool = True) -> Any:
    return SimpleNamespace(
        alliance=alliance,
        type_id=SimpleNamespace(name=name),
        position=Point2(at),
        is_structure=structure,
        radius=2.75 if structure else 0.375,
    )


# ---------------------------------------------------------------- the shared helpers


def test_the_allies_from_the_bot() -> None:
    bot = SimpleNamespace(
        all_units=[
            bot_unit("NEXUS", ALLY_START, ALLY),
            bot_unit("PYLON", (100.0, 100.0), ALLY),
            bot_unit("STALKER", (95.0, 95.0), ALLY, structure=False),
            bot_unit("HATCHERY", ENEMIES[0], 4),  # an enemy's
        ]
    )
    assert ally_halls(bot) == [ALLY_START]
    assert [p for p, _ in ally_buildings(bot)] == [ALLY_START, (100.0, 100.0)]
    assert ally_halls(SimpleNamespace()) == []  # a stand-in bot without units
    assert nearest(START, [ALLY_START, NATURAL]) == NATURAL and nearest(START, []) is None


def test_free_bases_leave_out_the_taken_the_enemys_side_and_danger() -> None:
    assert free_bases(BASES, [START], START, ENEMIES) == [NATURAL]  # the rest: an enemy's side
    taken = [(NATURAL[0] + TAKEN_WITHIN - 0.5, NATURAL[1])]  # an ally's townhall at it
    assert free_bases(BASES, [START, *taken], START, ENEMIES) == []
    assert free_bases(BASES, [START], START, ENEMIES, threats=[NATURAL], safe_distance=15.0) == []
    far = free_bases(BASES, [START], START, ENEMIES, near=[START], within=30.0)
    assert far == []  # the natural is 42 away
    # no enemy starts: every base not taken, nearest first
    assert free_bases(BASES, [START], START, []) == [NATURAL, *ENEMIES, ALLY_NATURAL, ALLY_START]


class Standin:
    """A burnysc2 unit as the snapshot builder reads one (tests/test_snapshot.py's way)."""

    radius = 2.75
    health_percentage = 1.0
    is_structure = True
    is_flying = False
    is_burrowed = False
    facing = 0.0
    can_attack_ground = False
    ground_range = 0.0
    shield = 0.0
    build_progress = 1.0
    is_mechanical = False
    health_max = 1500.0
    weapon_cooldown = 0.0
    movement_speed = 0.0

    def __init__(self, tag: int, name: str, at: tuple[float, float], alliance: int) -> None:
        self.tag, self.alliance = tag, alliance
        self.type_id = SimpleNamespace(name=name)
        self.position3d = SimpleNamespace(x=at[0], y=at[1], z=10.0)
        self.position = Point2(at)


def test_the_snapshot_has_the_bases_the_enemy_townhalls_and_starts() -> None:
    bot = fake_bot([])
    bot.expansion_locations_list = [Point2(p) for p in BASES]
    bot.enemy_start_locations = [Point2(ENEMIES[0]), Point2(ENEMIES[1]), Point2(ALLY_START)]
    bot.all_units = [Standin(800, "NEXUS", ALLY_START, ALLY)]
    bot.enemy_structures = [Standin(700, "HATCHERY", ENEMIES[0], 4)]
    snap = SnapshotBuilder().take(bot, 3, OpenTerrain())
    assert snap.expansions == BASES
    assert snap.enemy_halls == (ENEMIES[0],)
    assert snap.enemy_starts == ENEMIES  # the ally's start left out
    assert [a.type_name for a in snap.allies] == ["NEXUS"]
    bare = SnapshotBuilder().take(fake_bot([]), 3, OpenTerrain())
    assert bare.expansions == () and bare.enemy_halls == () and bare.enemy_starts == ()


# ---------------------------------------------------------------- expand_soon


def team_snap(
    race: str,
    ally_at: list[tuple[float, float]],
    t: float,
    contents: dict[int, int],
    enemy_at: tuple[tuple[float, float], ...] = (),
) -> Snapshot:
    """Your main running low; the allies' townhalls at `ally_at` (none: a 1v1)."""
    own = [hall(MAIN, START, 16, name=TOWNHALL[race])]
    allies = [unit(800 + i, "NEXUS", pos=p, is_structure=True) for i, p in enumerate(ally_at)]
    s = snapshot(
        own, loop=int(t * 22.4), time=t, mineral_fields=FIELDS, mineral_left=contents, allies=allies
    )
    return replace(
        s,
        expansions=BASES,
        enemy_halls=(*ENEMIES, *enemy_at),
        enemy_starts=ENEMIES,
        base=BaseInfo(START, None, None),
    )


def said(
    race: str,
    ally_at: list[tuple[float, float]],
    enemy_at: tuple[tuple[float, float], ...] = (),
    map_bases: bool = True,
) -> list[str]:
    c = coach(race)
    off = c.cfg.map_bases.model_copy(update={"enabled": map_bases})  # deviation 313
    c.cfg = c.cfg.model_copy(update={"map_bases": off})
    out: list[str] = []
    for t, contents in ((1.0, left(1500)), (2.0, left(500))):  # 12000, then 4000: 33%
        s = team_snap(race, ally_at, t, contents, enemy_at)
        out += [r.said for r in c.step(s, "auto", "auto") if r.rule == "expand_soon"]
    return out


@pytest.mark.parametrize("race", sorted(TOWNHALL))
def test_expand_soon_in_a_team_game_only_with_a_free_base(race: str) -> None:
    line = [expand("expand_main", KEYS[race], race)]
    assert said(race, [ALLY_START]) == line  # 2v2, the natural free: as before
    assert said(race, [ALLY_START, NATURAL]) == []  # 2v2, the ally took the natural: nowhere
    # 1v1 (no allies): the team rule does not apply, even with every base taken (an enemy at
    # the natural too; with coach.map_bases off: as before) ...
    assert said(race, [], enemy_at=(NATURAL,), map_bases=False) == line
    # ... but the map's bases do (deviation 313): the enemy at the natural from the start, the
    # map gives us the main only, and we hold it
    assert said(race, [], enemy_at=(NATURAL,)) == []
    assert said(race, []) == line  # the natural free: ours to take
    assert said(race, [ALLY_START], enemy_at=(NATURAL,)) == []  # the same, a team game


def test_without_the_maps_bases_the_line_is_as_before() -> None:
    """free_bases_in knows nothing (no bases: tests, a map burnysc2 finds none on): None."""
    s = team_snap("terran", [ALLY_START, NATURAL], 2.0, left(500))
    assert free_bases_in(replace(s, expansions=())) is None
    assert free_bases_in(replace(s, base=None)) is None
    assert free_bases_in(s) == []
    own: list[UnitView] = [hall(MAIN, START, 16)]
    assert free_bases_in(replace(s, allies=(), own={u.tag: u for u in own})) == [NATURAL]
