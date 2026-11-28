"""The army's upgrades (Steven, 2026-11-27, after a PvZ game: "他对我的兵种攻防也不管"; the only
upgrade the build had was +1 ground weapons, and the forge then sat idle to the end;
UpgradeNextConfig).

The race's chains (config/races/<race>.yaml `upgrades`: the levels in order, the units each
helps) that the army uses: their units at least min_share of the build's army mix (`army:`), or
of the army we have when there is no mix. For each, in the file's order, the next level that is
neither researched nor being researched, and not a step the build still has (build_next says
it): researched at a building of ours that is finished and idle (a Protoss one powered), when
the building it needs is there (level 2 at a forge needs a twilight council, at an evolution
chamber a lair: burnysc2's RESEARCH_INFO) and the money is there: "锻炉空着: 升地面攻击二级".
Its building missing, not on the way, and one you can start now (everything it needs there):
"地面攻击二级要先有暮光议会". Each line at most
1 + max_repeats times, repeat_after_s apart (the coach's said_log, kinds upgrade and
upgrade_prereq).

Before the chains, the key research of the units (Steven, 2026-11-27: "他也没有提醒我去升闪烁的
技能"; the race's `research`): blink when we have research_units stalkers, stim for marines,
roach speed... Researched at an idle building of
ours: "暮光议会空着: 升闪烁"; the building it is researched at, or the one it needs, missing and
not on the way: "闪烁要先有暮光议会" (the first building missing, requirements.first_missing).
Not one researched, being researched, or still a build step. The same rule as the chains, so the
same cooldown, cap and repeats: the two kinds never talk over each other.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from copilot.coach.requirements import first_missing, needs
from copilot.snapshot import Snapshot, UnitView

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys
# buildings that are a morph of another (not made by a worker): advised as buildings too
MORPHED = frozenset({"LAIR", "HIVE", "GREATERSPIRE", "ORBITALCOMMAND", "PLANETARYFORTRESS"})


@dataclass(frozen=True)
class UpgradeTip:
    item: str  # the level (UpgradeId name)
    maker: str  # where it is researched (FORGE)
    missing: str | None = None  # the building it needs first, none of it (TWILIGHTCOUNCIL)

    @property
    def kind(self) -> str:
        return "upgrade_prereq" if self.missing is not None else "upgrade"


def army_mix(coach: Coach, snap: Snapshot) -> dict[str, float]:
    """The build's army shares (or coach.army); without one, the army we have by type."""
    if coach.army:
        return dict(coach.army)
    mix: dict[str, float] = {}
    for u in snap.own.values():
        if not u.is_structure:
            mix[u.type_name] = mix.get(u.type_name, 0.0) + 1.0
    return mix


def chains(coach: Coach, snap: Snapshot) -> list[tuple[str, ...]]:
    """The race's chains the army uses, in the file's order."""
    mix = army_mix(coach, snap)
    total = sum(mix.values())
    if total <= 0:
        return []
    share = coach.cfg.upgrade_next.min_share
    return [
        tuple(chain.levels)
        for chain in coach.settings.upgrades
        if sum(mix.get(u, 0.0) for u in chain.units) / total >= share
    ]


def research(coach: Coach, snap: Snapshot) -> list[str]:
    """The race's key research of the units we have (research_units of them: "有追猎者就提示
    闪烁"; not the build's army mix, which named stim with no marine and no barracks), in the
    file's order."""
    need = coach.cfg.upgrade_next.research_units
    have: dict[str, int] = {}
    for u in snap.own.values():
        if not u.is_structure:
            have[u.type_name] = have.get(u.type_name, 0) + 1
    return [r.item for r in coach.settings.research if sum(have.get(u, 0) for u in r.units) >= need]


def present(coach: Coach, name: str, snap: Snapshot) -> bool:
    """We have one (finished or not), or a worker is on the way to build it. While auto_supply
    is on auto, the supply building counts as there (it makes one: missing_prereq's rule)."""
    if coach._auto_supply and name in coach._providers:
        return True
    if coach.has_building(name, snap):
        return True
    return coach.tracker is not None and coach.tracker.have(name, snap) > 0


def is_building(coach: Coach, name: str) -> bool:
    """A building to advise: one a worker builds, a morph of one (a lair), an add-on."""
    race = coach.race
    if name in MORPHED or name.endswith(("TECHLAB", "REACTOR")):
        return True
    return race is not None and race.worker in needs(name, coach.facts).by


def buildable(coach: Coach, name: str, snap: Snapshot) -> bool:
    """Nothing it needs is missing: "X needs a Y first" only names a Y you can start now (not
    "跳虫攻速要先有主巢" before there is a lair and an infestation pit)."""
    return first_missing(name, lambda n: present(coach, n, snap), coach.facts) is None


def research_tip(coach: Coach, item: str, snap: Snapshot) -> UpgradeTip | None:
    """One key research: at an idle building of ours, or what it needs first."""
    makers = makers_of(coach, item)
    if not makers:
        return None
    if not any(present(coach, m, snap) for m in makers):
        missing = first_missing(item, lambda n: present(coach, n, snap), coach.facts)
        if missing is None or not is_building(coach, missing):
            return None
        return UpgradeTip(item, makers[0], missing)
    idle = idle_makers(coach, item, snap)
    if not idle:
        return None  # being built, or busy
    required = needs(item, coach.facts).building
    if required is not None and not coach.finished(required, snap):
        if coach.has_building(required, snap) or not buildable(coach, required, snap):
            return None  # on the way, or not yet (adrenal glands' hive before a lair)
        return UpgradeTip(item, idle[0].type_name, required)
    return UpgradeTip(item, idle[0].type_name) if affordable(coach, item, snap) else None


def researching(coach: Coach, item: str, snap: Snapshot) -> bool:
    """Researched, or an order of ours researching it."""
    if item in snap.upgrades:
        return True
    ability = coach.facts.research.get(item)
    return ability is not None and any(
        o.ability_id == ability for u in snap.own.values() for o in u.orders
    )


def next_level(coach: Coach, levels: Iterable[str], snap: Snapshot) -> str | None:
    """The chain's first level not researched; None when it is done or one is being researched."""
    for item in levels:
        if item in snap.upgrades:
            continue
        return None if researching(coach, item, snap) else item
    return None


def in_build(coach: Coach, item: str) -> bool:
    """A step of the build still to come (not done, not skipped) has this item."""
    tracker = coach.tracker
    if tracker is None:
        return False
    return any(
        s.item == item and s.index not in tracker.done and s.index not in tracker.skipped
        for s in tracker.order.steps
    )


def makers_of(coach: Coach, item: str) -> tuple[str, ...]:
    """Where the level is researched, with the forms that count (a greater spire is a spire)."""
    out: list[str] = []
    for maker in needs(item, coach.facts).makers:
        out += [maker, *coach.aliases.get(maker, [])]
    return tuple(dict.fromkeys(out))


def idle_makers(coach: Coach, item: str, snap: Snapshot) -> list[UnitView]:
    names = set(makers_of(coach, item))
    return sorted(
        (u for u in snap.own.values() if u.type_name in names and coach._is_idle(u)),
        key=lambda u: u.tag,
    )


def affordable(coach: Coach, item: str, snap: Snapshot) -> bool:
    cost = coach.facts.costs.get(item)
    if cost is None:
        return False  # the game data has none: nothing to say (wanted_upgrades reads it)
    free = coach.money_free
    minerals, gas = free if free is not None else (snap.minerals, snap.vespene)
    return minerals >= cost[0] and gas >= cost[1]


def tip(coach: Coach, snap: Snapshot, sayable: bool = True) -> UpgradeTip | None:
    """The first upgrade to tell (module docstring); `sayable`: only one its repeats allow."""
    c = coach.cfg.upgrade_next
    for key in research(coach, snap):
        if next_level(coach, (key,), snap) is None or in_build(coach, key):
            continue  # researched, being researched, or the build's
        told = research_tip(coach, key, snap)
        if told is None:
            continue
        if not sayable or may_say(coach, told, snap.time, c.max_repeats, c.repeat_after_s):
            return told
    for levels in chains(coach, snap):
        item = next_level(coach, levels, snap)
        if item is None or in_build(coach, item):
            continue
        idle = idle_makers(coach, item, snap)
        if not idle:
            continue  # none, or all busy: the next chain may have an idle one
        required = needs(item, coach.facts).building
        found: UpgradeTip | None = None
        if required is not None and not coach.finished(required, snap):
            if not coach.has_building(required, snap) and buildable(coach, required, snap):
                found = UpgradeTip(item, idle[0].type_name, required)
        elif affordable(coach, item, snap):
            found = UpgradeTip(item, idle[0].type_name)
        if found is None:
            continue
        if not sayable or may_say(coach, found, snap.time, c.max_repeats, c.repeat_after_s):
            return found
    return None


def may_say(coach: Coach, t: UpgradeTip, now: float, max_repeats: int, after_s: float) -> bool:
    log = coach.said_log
    times = log.times(t.kind, t.item)
    return times <= max_repeats and now - log.last(t.kind, t.item) >= after_s


def upgrade_next(coach: Coach, snap: Snapshot) -> Line | None:
    """The rule. Side effects only on what it would say (the loop also calls it while the rule
    waits): fired() marks it said."""
    found = tip(coach, snap)
    coach._upgrade_tip = found
    if found is None:
        return None
    m = coach.messages
    item = m.unit_name(found.item)
    if found.missing is not None:
        text = m.reminder("upgrade_prereq").format(item=item, building=m.unit_name(found.missing))
        return text, coach.hotkeys.get(found.missing)
    text = m.reminder("upgrade_next").format(maker=m.unit_name(found.maker), item=item)
    return text, coach.hotkeys.get(found.item)


def fired(coach: Coach, snap: Snapshot) -> None:
    """The line was said: count it, and "Upgrade: ..." on screen (ASCII)."""
    found = coach._upgrade_tip
    if found is None:
        return
    coach.said_log.said(found.kind, found.item, snap.time)
    label = ascii_name(found.item)
    if found.missing is not None:  # "Upgrade: Blink needs Twilight Council"
        coach.show(f"Upgrade: {label} needs {coach.label(found.missing)}", snap.time)
    else:
        coach.show(f"Upgrade: {label} at {coach.label(found.maker)}", snap.time)


@cache
def english_upgrade_names() -> dict[str, str]:
    from copilot.coach.messages import load_messages

    out: dict[str, str] = {}
    for race in ("terran", "protoss", "zerg"):
        out.update(load_messages(race=race, language="en").upgrade_names)
    return out


def ascii_name(item: str) -> str:
    """The English words of an upgrade for the screen (S4: ASCII only)."""
    name = english_upgrade_names().get(item, item.title())
    return name if name.isascii() else item.title()


def wanted(coach: Coach) -> tuple[set[str], set[str]]:
    """The units and upgrades the rule needs game data for: every chain's levels, and the
    buildings they are researched at and need."""
    upgrades: set[str] = {r.item for r in coach.settings.research}
    for chain in coach.settings.upgrades:
        upgrades |= set(chain.levels)
    units: set[str] = set()
    for item in upgrades:
        n = needs(item)
        units |= set(n.makers) | ({n.building} if n.building else set())
    return units, upgrades
