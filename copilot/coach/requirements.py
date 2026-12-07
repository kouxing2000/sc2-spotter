"""What a build step needs before it can be done (Steven, 2026-11-23: "建造顺序要考虑升级。如果
要升级某个东西是必要的, 那肯定要看看我们的建筑有没有。如果建筑没有, 记得提醒要去补建筑啊").

For a unit or structure (burnysc2's TRAIN_INFO): the building that makes it (a gateway for a
stalker; none when a worker or larva makes it), the building it requires (a cybernetics core
for a stalker, a spawning pool for zerglings), and a tech lab on its maker (a marauder). For an
upgrade (burnysc2's RESEARCH_INFO): the building that researches it (a twilight council for
blink, a barracks tech lab for stimpack, a forge for +1) and the one it requires (+2 needs a
twilight council, an armory, a lair). A tech lab or reactor is made by its building.

The game's own data wins for units when the game has started (rule 3: API data first):
`UnitTypeData.tech_requirement` and `require_attached`, read into GameFacts (burnysc2's static
table still says a cyclone needs a tech lab). Upgrades have no such fields in the API.

`first_missing` walks the chain and names the deepest building missing: with neither a
twilight council nor a cybernetics core, blink needs the core first.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from copilot.coach.facts import GameFacts

# They make buildings or units but are always there (a worker, larva): never "missing"
ALWAYS_THERE = frozenset({"SCV", "PROBE", "DRONE", "LARVA", "MULE"})
ADDON_MAKERS = ("BARRACKS", "FACTORY", "STARPORT")
GENERIC_ADDONS = frozenset({"TECHLAB", "REACTOR"})  # the game's names for any maker's add-on
MAX_DEPTH = 6


@dataclass(frozen=True)
class Needs:
    makers: tuple[str, ...] = ()  # one of these must exist (the building that makes it)
    building: str | None = None  # this must exist too (its tech requirement)
    addon: str | None = None  # a tech lab on its maker, e.g. BARRACKSTECHLAB
    # who makes it when that is a worker or a larva (ALWAYS_THERE: never "missing", but there
    # must be one to start it: build_afford, deviation 179)
    by: tuple[str, ...] = ()

    def names(self) -> set[str]:
        return {
            *self.makers,
            *([self.building] if self.building else []),
            *([self.addon] if self.addon else []),
        }


@cache
def static_needs(item: str) -> Needs:
    """From burnysc2's tables (no game needed)."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId

    for prefix in ADDON_MAKERS:
        if item in (f"{prefix}TECHLAB", f"{prefix}REACTOR"):
            return Needs(makers=(prefix,))
    if item in UpgradeId.__members__:
        upgrade = UpgradeId[item]
        researchers = sorted(b.name for b, ups in RESEARCH_INFO.items() if upgrade in ups)
        required_by = [
            ups[upgrade].get("required_building")
            for ups in RESEARCH_INFO.values()
            if upgrade in ups
        ]
        building = next((r.name for r in required_by if r is not None), None)  # type: ignore[union-attr]
        return Needs(makers=tuple(researchers), building=building)
    if item not in UnitTypeId.__members__:
        return Needs()
    unit = UnitTypeId[item]
    makers: list[str] = []
    by: list[str] = []
    building = None
    techlab = False
    for maker, products in TRAIN_INFO.items():
        info = products.get(unit)
        if info is None:
            continue
        if maker.name not in ALWAYS_THERE:
            makers.append(maker.name)
        elif maker.name != "MULE":
            by.append(maker.name)
        required = info.get("required_building")
        if required is not None:
            building = required.name  # type: ignore[union-attr]
        techlab = techlab or bool(info.get("requires_techlab", False))
    makers.sort()
    addon = f"{makers[0]}TECHLAB" if techlab and makers and makers[0] in ADDON_MAKERS else None
    return Needs(makers=tuple(makers), building=building, addon=addon, by=tuple(sorted(by)))


def needs(item: str, facts: GameFacts | None = None) -> Needs:
    """static_needs, with the game's own tech requirement and add-on rule for a unit."""
    base = static_needs(item)
    if facts is None:
        return base
    building = base.building
    addon = base.addon
    if item in facts.requires:
        building = facts.requires[item]
    maker = base.makers[0] if base.makers and base.makers[0] in ADDON_MAKERS else None
    if building in GENERIC_ADDONS:
        # SC2's tech_requirement for a marauder, a tank, a raven: the generic TECHLAB, a type no
        # unit has, so it was missing forever ("晶矿多了: 造TECHLAB, 掠夺者要用" with a barracks
        # tech lab there, runs/20261204-172623). It is the add-on on its maker.
        if maker is not None:
            addon = f"{maker}{building}"
        building = base.building
    if item in facts.attached and maker is not None:
        addon = f"{maker}TECHLAB" if facts.attached[item] else None
    return Needs(makers=base.makers, building=building, addon=addon, by=base.by)


def all_names(items: set[str]) -> set[str]:
    """Every building the items' chains name (for the game facts to read)."""
    out: set[str] = set()
    todo = list(items)
    while todo:
        name = todo.pop()
        for r in static_needs(name).names():
            if r not in out:
                out.add(r)
                todo.append(r)
    return out


def first_missing(
    item: str,
    present: Callable[[str], bool],
    facts: GameFacts | None = None,
    depth: int = 0,
) -> str | None:
    """The deepest building the item needs that is neither built nor on the way (`present`),
    or None when nothing is missing."""
    if depth > MAX_DEPTH:
        return None
    n = needs(item, facts)
    if n.makers and not any(present(m) for m in n.makers):
        maker = n.makers[0]
        return first_missing(maker, present, facts, depth + 1) or maker
    for required in (n.addon, n.building):
        if required is not None and not present(required):
            return first_missing(required, present, facts, depth + 1) or required
    return None
