"""The key path: what the build and its plan wait for now (Steven, 2026-12-15, asking whether
the copilot could "识别一些关键的路径或者技能，自动去加速，或者是提醒玩家去加速", then "对开关分清楚
是提醒还是自动帮忙加速，这种关键路径上的东西都可以用来加速"; deviation 340). Protoss's
auto_chrono boosts the building making one of these before its fixed order of building types
(copilot/races/protoss_chrono.py). Nothing here is a race's but BOOSTABLE.

key_items(build, next_phase, snap): unit or upgrade name -> why it is on the key path:

  plan    the plan's next phase waits for it: a unit count or an upgrade of its `when` that
          does not hold yet (CARRIER: 8 with five carriers, PROTOSSAIRWEAPONSLEVEL1: done before
          it is researched; copilot/coach/plan.py). Only the next phase: a later one's needs
          would put a far-off item ahead of the one the plan moves on with.
  chrono  a build step marked `chrono: true` (where the build's source chrono boosts it;
          builds/protoss/README.md) whose count is not finished yet
  build   any other unit or upgrade step of the build not finished yet: the warp gate
          research, the first carrier, blink, charge

"Finished" is the game's: an upgrade researched, a unit there and finished (its other forms
count: a phasing warp prism, an observer in surveillance; copilot/unit_forms.py), as many as the
step's count. Not the build tracker's "done", which counts one on the way: a carrier being made
is the build's step done, and still the key path until it is out. What the game starts with
(a town hall, workers) is no building's to make, so the counts start at nothing.

made_by(item): the unit types that train, build or research it (burnysc2's TRAIN_INFO and
RESEARCH_INFO: rule 3). order_items: such an ability id -> its item (what a building is making,
from its order). BOOSTABLE: the Protoss buildings Chrono Boost speeds; a step marked
`chrono: true` names an item one of them makes (copilot/coach/build_tracker.py checks it).
"""  # noqa: RUF002 (his words, with their full-width commas)

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from functools import cache
from typing import TYPE_CHECKING, Literal

from copilot.snapshot import Snapshot
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.build_tracker import BuildOrder
    from copilot.coach.plan import Phase

Why = Literal["plan", "chrono", "build"]
# what a nexus's Chrono Boost speeds: what these train or research (and a warp gate's cooldown)
BOOSTABLE = frozenset(
    {
        "NEXUS",
        "GATEWAY",
        "WARPGATE",
        "ROBOTICSFACILITY",
        "STARGATE",
        "FORGE",
        "CYBERNETICSCORE",
        "TWILIGHTCOUNCIL",
        "ROBOTICSBAY",
        "FLEETBEACON",
        "TEMPLARARCHIVE",
        "DARKSHRINE",
    }
)
PLAN: Why = "plan"
CHRONO: Why = "chrono"
BUILD: Why = "build"


@cache
def _makers() -> tuple[dict[str, frozenset[str]], dict[int, str]]:
    """(item -> the unit types that make it, ability id -> item), from burnysc2's tables."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.ability_id import AbilityId

    makers: dict[str, set[str]] = {}
    abilities: dict[int, str] = {}
    for table in (TRAIN_INFO, RESEARCH_INFO):
        for maker, rows in table.items():
            for item, info in rows.items():
                ability = info.get("ability")
                if not isinstance(ability, AbilityId):
                    continue
                makers.setdefault(item.name, set()).add(maker.name)
                abilities.setdefault(ability.value, item.name)
    return {k: frozenset(v) for k, v in makers.items()}, abilities


def made_by(item: str) -> frozenset[str]:
    """The unit types (structures and units alike: a larva, a probe) that train, build or
    research this item with an ability of their own; empty for none."""
    return _makers()[0].get(item, frozenset())


def order_items() -> Mapping[int, str]:
    """A train or research ability id (exact, as an order shows it) -> the unit or upgrade."""
    return _makers()[1]


def finished(snap: Snapshot) -> Counter[str]:
    """Own finished units by their base form (a phasing warp prism is a WARPPRISM)."""
    return Counter(base_form(u.type_name) for u in snap.own.values() if u.build_progress >= 1.0)


def key_items(build: BuildOrder | None, next_phase: Phase | None, snap: Snapshot) -> dict[str, Why]:
    """Unit and upgrade names on the key path, with why (the module docstring); the plan's
    first, then the steps marked chrono, then the build's other steps."""
    out: dict[str, Why] = {}
    have = finished(snap)
    if next_phase is not None:
        for need in next_phase.when:
            upgrade = need.kind == "upgrade" and need.item not in snap.upgrades
            if upgrade or (need.kind == "unit" and have[need.item] < need.value):
                out.setdefault(need.item, PLAN)
    if build is not None:
        steps = [s for s in build.steps if not _done(s.item, s.kind, s.count, have, snap.upgrades)]
        for step in sorted(steps, key=lambda s: not s.chrono):  # the marked ones first
            out.setdefault(step.item, CHRONO if step.chrono else BUILD)
    return out


def _done(
    item: str, kind: str, count: int, have: Mapping[str, int], upgrades: Iterable[str]
) -> bool:
    if kind == "upgrade":
        return item in upgrades
    return have.get(item, 0) >= count
