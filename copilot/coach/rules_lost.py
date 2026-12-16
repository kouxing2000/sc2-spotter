"""The coach's lost-building rule (Steven, 2026-12-15: "如果发现是一个关键建筑会影响我们出兵什么的,
那我们需要 Copilot 提醒我们去把它 rebuild 出来呀"; deviation 304). The build tracker keeps a step
done once its building existed, so auto_step never makes a destroyed one again (Steven: "Leave it
as is"); this rule tells the human instead. Advice only, every race.

  track         each evaluation: the kinds of our structures (by base form and the race's
                aliases: a lowered depot is a depot, a warp gate a gateway, a flying barracks a
                barracks, a greater spire a spire), the kinds we have had a finished one of, and
                every own type seen this game. A kind we had and now have none of (not one
                being built either) is lost from then; whether it is key is decided then
  is_key        never a town hall, a supply or gas building, static defense (the scout's
                DEFENSE) or an add-on. Key: a production building of the race's `suggest` (a
                barracks, a factory, a starport, a gateway, a robotics facility, a stargate;
                Zerg's larva is its town halls'), or a building in the requirement chain
                (copilot/coach/requirements.py: the game data's tech requirements, who makes
                it) of something we made this game, of the build's steps still to do, or of
                the army mix: a cybernetics core for stalkers, a spawning pool for zerglings and
                queens, a factory for a starport, an armory for +2
  building_lost the line, once a lost key kind's time has come: "兵营没了, 补一个" with its
                hotkeys; a building that is not production says the unit it stops when there
                is one (the army mix's units first, then the units we have, most first):
                "控制核心没了, 追猎者出不来, 补一个". Again every repeat_s while it is still
                missing, at most max_repeats more times (SaidLog "lost", by kind and when it
                was lost). Not while a worker is on its way to build one, nor while the build's
                own line is about it (its near step is that building or needs it first:
                build_next, build_prereq)
  fired         counts the line and puts "Rebuild: Barracks [B B] (lost)" on screen (the Make:
                line; "(lost, Stalker needs it)")

Only a finished one counts as had: one killed while it was being built was never there (and
auto_cancel's cancels are its own). One being built again ends the loss: lost once more later,
it is said from the start.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from copilot.coach.requirements import ADDON_MAKERS, GENERIC_ADDONS, MAX_DEPTH, needs
from copilot.coach.scout import DEFENSE
from copilot.snapshot import Snapshot
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys
ADDONS = frozenset({f"{m}{a}" for m in ADDON_MAKERS for a in GENERIC_ADDONS} | GENERIC_ADDONS)


@dataclass(frozen=True)
class LostKind:
    """A kind of building we had and have none of now."""

    since: float  # game seconds it was first seen gone
    key: bool  # is_key, when it was lost


def kind(coach: Coach, name: str) -> str:
    """The kind a type counts as: its base form (copilot/unit_forms.py), then the race's
    aliases (RaceProfile.canonical: a WARPGATE is a GATEWAY, a GREATERSPIRE a SPIRE)."""
    found = coach._kind_of.get(name)
    if found is None:
        found = coach._kind_of[name] = coach.canonical(base_form(name))
    return found


def track(coach: Coach, snap: Snapshot) -> None:
    """Each evaluation, while the rule is on (module docstring)."""
    if coach.race is None or not coach.cfg.building_lost.enabled:
        return
    present: set[str] = set()
    seen, had = coach._seen_types, coach._had_kinds
    for u in snap.own.values():
        if u.tag in snap.dead:
            continue
        seen.add(u.type_name)
        k = kind(coach, u.type_name)
        present.add(k)  # any unit: a lifted barracks counts, whatever its attributes say
        if u.is_structure and u.build_progress >= 1.0:
            had.add(k)
    lost = coach._lost_kinds
    for k in [k for k in lost if k in present]:
        del lost[k]  # one there again (being built or done): the loss is over
    for k in sorted(had - present - set(lost)):
        lost[k] = LostKind(snap.time, is_key(coach, k))


def never(coach: Coach) -> set[str]:
    """Kinds never key: town halls, supply and gas buildings, static defense, add-ons."""
    race = coach.race
    names = set(DEFENSE | ADDONS)
    if race is not None:
        names |= race.townhalls | race.gas_buildings | race.supply_providers
    return {kind(coach, n) for n in names}


def production(coach: Coach) -> set[str]:
    """The race's production buildings (its `suggest` but larva)."""
    return {kind(coach, k) for k in coach.settings.suggest if k != "LARVA"} - never(coach)


def needed(coach: Coach) -> set[str]:
    """The kinds in the requirement chains (makers and required buildings, all the way down) of
    every own type seen this game, the build's steps still to do (not done, not skipped) and
    the army mix. A maker is followed as its kind: an SCV is made at a command center, an
    orbital or a planetary fortress, and only the last needs an engineering bay (each was key
    while an SCV was there)."""
    items = set(coach._seen_types) | set(coach.army)
    tracker = coach.tracker
    if tracker is not None:
        items |= {
            s.item
            for s in tracker.order.steps
            if s.index not in tracker.done and s.index not in tracker.skipped
        }
    out: set[str] = set()
    walked: set[str] = set()
    todo = sorted(items)
    while todo:
        item = todo.pop()
        if item in walked:
            continue
        walked.add(item)
        n = needs(item, coach.facts)
        makers = sorted({kind(coach, m) for m in n.makers})
        for r in (*makers, *([n.building] if n.building else [])):
            out.add(kind(coach, r))
            todo.append(r)
    return out


def is_key(coach: Coach, k: str) -> bool:
    if k in never(coach):
        return False
    return k in production(coach) or k in needed(coach)


def on_the_way(coach: Coach, k: str, snap: Snapshot) -> bool:
    """A worker sent to build one (an order with its creation ability, the game data's)."""
    creation = coach.facts.creation.get(k)
    if creation is None:
        return False
    return any(o.ability_id == creation for u in snap.own.values() for o in u.orders)


def the_builds(coach: Coach, k: str, snap: Snapshot) -> bool:
    """The build's own line is about it: its near step is that building, or needs it first."""
    status = coach.status
    if status is None or status.current is None or not status.near:
        return False
    step = status.current
    if kind(coach, step.item) == k:
        return True
    missing = coach.missing_prereq(step, snap)
    return missing is not None and kind(coach, missing) == k


def stops(coach: Coach, item: str, k: str, present: Callable[[str], bool], depth: int = 0) -> bool:
    """Kind `k`, missing, keeps `item` from being made: it is one of what the item needs that is
    missing, or of what that needs (down missing ones only: blink is not stopped by a lost
    cybernetics core while the twilight council stands)."""
    if depth > MAX_DEPTH:
        return False
    n = needs(item, coach.facts)
    missing: list[str] = []
    if n.makers and not any(present(m) for m in n.makers):
        missing += n.makers
    missing += [r for r in (n.addon, n.building) if r is not None and not present(r)]
    return any(kind(coach, m) == k or stops(coach, m, k, present, depth + 1) for m in missing)


def blocked_unit(coach: Coach, k: str, snap: Snapshot) -> str | None:
    """The unit the lost kind stops, to name in the line: of the army mix (the biggest share
    first), then of the units we have (the most first); one with words in the messages."""

    def present(name: str) -> bool:
        return coach.has_building(name, snap)

    worker = coach.race.worker if coach.race is not None else ""
    army = sorted(coach.army, key=lambda u: (-coach.army[u], u))
    counts = Counter(
        u.type_name
        for u in snap.own.values()
        if not u.is_structure and u.type_name != worker and snap.alive(u.tag)
    )
    have = sorted(counts, key=lambda n: (-counts[n], n))
    for unit in dict.fromkeys([*army, *have]):
        if coach.messages.known_name(unit) and stops(coach, unit, k, present):
            return unit
    return None


def building_lost(coach: Coach, snap: Snapshot) -> Line | None:
    """The lost key kind whose time has come (the first lost first): its line. Side effects
    only on what was seen (the loop also calls it while the rule waits): fired counts."""
    coach._lost_now = None
    if not coach._lost_kinds:
        return None
    c = coach.cfg.building_lost
    made_at = production(coach)
    for k, lost in sorted(coach._lost_kinds.items(), key=lambda kv: (kv[1].since, kv[0])):
        if not lost.key:
            continue
        said = coach.said_log.times("lost", (k, lost.since))
        if said > c.max_repeats:
            continue
        if said and snap.time - coach.said_log.last("lost", (k, lost.since)) < c.repeat_s:
            continue
        if on_the_way(coach, k, snap) or the_builds(coach, k, snap):
            continue
        unit = None if k in made_at else blocked_unit(coach, k, snap)
        coach._lost_now = (k, lost.since, unit)
        m = coach.messages
        if unit is None:
            text = m.reminder("building_lost").format(name=m.unit_name(k))
        else:
            text = m.reminder("building_lost_blocks").format(
                name=m.unit_name(k), unit=m.unit_name(unit)
            )
        return text, coach.hotkeys.get(k)
    return None


def fired(coach: Coach, snap: Snapshot) -> None:
    """The line was said: counted, and "Rebuild: Barracks [B B] (lost)" on screen."""
    if coach._lost_now is None:
        return
    k, since, unit = coach._lost_now
    coach.said_log.said("lost", (k, since), snap.time)
    keys = coach.hotkeys.get(k)
    why = f"lost, {coach.label(unit)} needs it" if unit is not None else "lost"
    shown = f"Rebuild: {coach.label(k)}" + (f" [{keys}]" if keys else "") + f" ({why})"
    coach.show(shown, snap.time)


def wanted(coach: Coach) -> set[str]:
    """Every structure our worker builds (burnysc2's TRAIN_INFO), for the game data
    (Coach.wanted_units): its creation ability says one is on the way (on_the_way)."""
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.unit_typeid import UnitTypeId

    if coach.race is None:
        return set()
    return {u.name for u in TRAIN_INFO.get(UnitTypeId[coach.race.worker], {})}
