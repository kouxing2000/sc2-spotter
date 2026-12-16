"""How many bases this map gives us (Steven, 2026-12-15, runs/20261215-204223: masscarrier vs Zerg
on Simple64, a main and a natural a side, and the coach said "下一步: 开三矿", "落后了: 开三矿",
"晶矿多了, 先造开三矿", "先跳过开三矿", later "开四矿", bank_minerals "开分矿" with two bases and
~2000 minerals banked, and the plan "开三矿了……守三矿" at 5:10 on two bases:
"最好根据地图来看。本来就只有两矿, 你怎么让我开三基地、四基地啊? 能把地图的情况考虑进去吗?";
deviation 313; coach.map_bases).

Ours: our main, and the map's bases (burnysc2's expansion_locations_list: the snapshot's
`expansions`) that nobody holds and that are nearer our start than any enemy start, by straight
distance (copilot.teams.free_bases; the codebase has no cheap ground distance). Read once, from
the game's first snapshot: a base freed later (the enemy's natural) is not counted. Simple64:
two (the main and the natural); Simple96: three (its corner thirds are 68.0 from our main, 68.1
from theirs). The geysers at our bases: those within GEYSER_RADIUS of them (0: none known).

What the coach does with it (copilot/coach/rules.py `_fit_map`):
  - the build's steps for a base the map does not give us (`off_map`): a townhall past our bases
    (what the game started with plus the step's count: the third nexus on a two-base map, a
    third orbital command), a gas building past our geysers; counted as done, never said, never
    made (auto_step reads the same build status), as the steps left to auto_supply
  - a step whose words name such a base ("三矿光子炮"): the item's own name (`names_missing`)
  - said once when a townhall step is not on the map: "这张图只有两个矿……"
  - no "开分矿" from bank_minerals and no expand_soon once we hold as many bases as the map
    gives us (`no_base_left`)
  - the plan (copilot/coach/plan.py GamePlan.fit_map) and the scout's words
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from copilot.coach.build_tracker import BuildStep
from copilot.snapshot import Point, Snapshot, distance
from copilot.teams import TOWNHALLS, free_bases

GEYSER_RADIUS = 10.0  # a geyser this near a base's spot is that base's (gas_more's base_radius)
BASE_WORDS = range(3, 9)  # the messages' map_base_N: the words for the Nth base ("三矿")


@dataclass(frozen=True)
class MapBases:
    ours: int  # our main and the bases ours to take at the start
    geysers: int  # at those bases (0: not known)
    spots: tuple[Point, ...]  # those bases: our start first, then nearest first


def read_map_bases(snap: Snapshot) -> MapBases | None:
    """The bases this map gives us, from the snapshot (module docstring); None when it does not
    know the map's bases or our start (a test's snapshot, a map burnysc2 finds no bases on)."""
    if not snap.expansions or snap.base is None:
        return None
    start = snap.base.start
    taken = [start]  # our main: counted as ours below
    taken += [a.position for a in snap.allies if a.is_structure and a.type_name in TOWNHALLS]
    taken += list(snap.enemy_halls)
    spots = (start, *free_bases(snap.expansions, taken, start, snap.enemy_starts))
    geysers = sum(
        1 for g in snap.geysers.values() if any(distance(g, s) <= GEYSER_RADIUS for s in spots)
    )
    return MapBases(len(spots), geysers, spots)


def off_map(
    steps: Iterable[BuildStep],
    started: Callable[[str], int],
    townhalls: frozenset[str],
    gas_buildings: frozenset[str],
    bases: MapBases,
) -> frozenset[int]:
    """The build steps for a base the map does not give us: a townhall whose number (`started`:
    how many the game started with, plus the step's count) is past our bases, a gas building
    past our geysers (when they are known)."""
    out = set()
    for step in steps:
        if step.kind != "unit":
            continue
        number = started(step.item) + step.count
        if (step.item in townhalls and number > bases.ours) or (
            step.item in gas_buildings and bases.geysers > 0 and number > bases.geysers
        ):
            out.add(step.index)
    return frozenset(out)


def base_words(reminders: Mapping[str, str]) -> dict[int, str]:
    """The language's words for the Nth base (messages `map_base_N`: zh "三矿", en "the third")."""
    out = {}
    for n in BASE_WORDS:
        word = reminders.get(f"map_base_{n}", "").strip()
        if word:
            out[n] = word.lower()
    return out


def names_missing(words: Mapping[int, str], bases: int) -> Callable[[str], bool]:
    """Whether a text names a base past the map's (`words`: base_words): "开三矿了" on a
    two-base map."""
    missing = [w for n, w in words.items() if n > bases]

    def check(text: str) -> bool:
        low = text.lower()
        return any(w in low for w in missing)

    return check
