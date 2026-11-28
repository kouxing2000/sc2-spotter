"""What to spend banked minerals on (Steven, 2026-11-27, after a PvZ game: "我的钱花不光, 他也不知道
怎么让我去花掉它"; "他总是不让我去多补点兵营", "文献馆也没让我造啊"; SpendConfig,
ProductionMoreConfig).

bank_minerals (copilot/coach/rules_production.py) says, in this order: the build's step that is
behind; nothing while idle_production has a line (a production building idle: what to make;
all busy below their number: production_more's "补到六个传送门"); then the first of these that
may be said:
  tech      a building the army needs, missing and not on the way: of the build's army mix (or
            coach.army), the units it cannot make, by the first building each needs
            (requirements.first_missing), the one that the most of the mix waits for, at least
            tech_share of it; not one the build still has as a step, nor one it skipped:
            "晶矿多了: 造圣堂文献馆, 高阶圣堂武士要用"
  upgrades  from upgrades_from_s, no building for the first upgrade chain the army uses
            (copilot/coach/upgrades.py): "晶矿多了: 造锻炉, 升攻防"
  expand    every base full (worker_idle's target), no townhall on the way, a base free (team
            games), the townhall paid for: "晶矿多了, 农民也满了: 开分矿"
and nothing while upgrade_next has a level to say; else "晶矿多了, 花钱". Each line at most
1 + max_repeats times, repeat_after_s apart, then not for forget_s (said_log kind "spend").

The production number (production_more): the most of the kind the build's steps ask for, or
the mineral income (a minute, the score's, from income_from_s) times spend_share over what one
building spends a minute (the race's production_spend; a reactor doubles it), counting what the
production we have spends already.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from copilot.coach.requirements import first_missing, needs
from copilot.coach.upgrades import chains, makers_of
from copilot.snapshot import Snapshot
from copilot.teams import free_bases_in

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys
# buildings that are a morph of another (not made by a worker): advised as buildings too
MORPHED = frozenset({"LAIR", "HIVE", "GREATERSPIRE", "ORBITALCOMMAND", "PLANETARYFORTRESS"})


@dataclass(frozen=True)
class Advice:
    key: str  # what it is about: "tech:TEMPLARARCHIVE", "expand", "generic"
    text: str
    keys: str | None = None  # hotkeys
    shown: str | None = None  # ASCII, for the Make: line


def may_say(coach: Coach, key: str, now: float) -> bool:
    """At most 1 + max_repeats times, repeat_after_s apart; again after forget_s."""
    c = coach.cfg.bank_minerals.spend
    log = coach.said_log
    times, last = log.times("spend", key), log.last("spend", key)
    if times == 0 or now - last >= c.forget_s:
        return True
    return times <= c.max_repeats and now - last >= c.repeat_after_s


def said(coach: Coach, key: str, now: float) -> None:
    c = coach.cfg.bank_minerals.spend
    log = coach.said_log
    if log.times("spend", key) and now - log.last("spend", key) >= c.forget_s:
        log.forget_key("spend", key)
    log.said("spend", key, now)


def present(coach: Coach, name: str, snap: Snapshot) -> bool:
    """We have one (finished or not), or a worker is on the way to build it. While auto_supply
    is on auto, the supply building counts as there (it makes one: missing_prereq's rule)."""
    if coach._auto_supply and name in coach._providers:
        return True
    if coach.has_building(name, snap):
        return True
    return coach.tracker is not None and coach.tracker.have(name, snap) > 0


def in_build(coach: Coach, item: str) -> bool:
    """The build has a step of this item not done: still to come, or skipped."""
    tracker = coach.tracker
    return tracker is not None and any(
        s.item == item and s.index not in tracker.done for s in tracker.order.steps
    )


def is_building(coach: Coach, name: str) -> bool:
    """A building to advise: one a worker builds, a morph of one (a lair), an add-on."""
    race = coach.race
    if name in MORPHED or name.endswith(("TECHLAB", "REACTOR")):
        return True
    return race is not None and race.worker in needs(name, coach.facts).by


def tech(coach: Coach, snap: Snapshot) -> list[Advice]:
    """The buildings the army mix waits for, the one the most of it waits for first."""
    mix = dict(coach.army)
    total = sum(mix.values())
    if total <= 0:
        return []
    waiting: dict[str, float] = {}
    first_unit: dict[str, str] = {}
    for unit, share in sorted(mix.items(), key=lambda kv: -kv[1]):
        missing = first_missing(unit, lambda n: present(coach, n, snap), coach.facts)
        if missing is None or not is_building(coach, missing) or in_build(coach, missing):
            continue
        waiting[missing] = waiting.get(missing, 0.0) + share
        first_unit.setdefault(missing, unit)
    share = coach.cfg.bank_minerals.spend.tech_share
    m = coach.messages
    out = []
    for building in sorted(sorted(waiting), key=lambda b: -waiting[b]):
        if waiting[building] / total < share:
            continue
        text = m.reminder("spend_tech").format(
            building=m.unit_name(building), unit=m.unit_name(first_unit[building])
        )
        keys = coach.hotkeys.get(building)
        shown = f"Make: {coach.label(building)}" + (f" [{keys}]" if keys else "") + " (tech)"
        out.append(Advice(f"tech:{building}", text, keys, shown))
    return out


def upgrade_building(coach: Coach, snap: Snapshot) -> list[Advice]:
    if snap.time < coach.cfg.bank_minerals.spend.upgrades_from_s:
        return []
    for levels in chains(coach, snap):
        makers = makers_of(coach, levels[0])
        if not makers or any(present(coach, m, snap) for m in makers):
            continue
        maker = makers[0]
        if in_build(coach, maker) or not is_building(coach, maker):
            continue
        keys = coach.hotkeys.get(maker)
        text = coach.messages.reminder("spend_upgrades").format(
            building=coach.messages.unit_name(maker)
        )
        shown = f"Make: {coach.label(maker)}" + (f" [{keys}]" if keys else "") + " (upgrades)"
        return [Advice(f"upgrades:{maker}", text, keys, shown)]
    return []


def expand(coach: Coach, snap: Snapshot) -> list[Advice]:
    race, item = coach.race, coach.expansion
    if not coach.cfg.bank_minerals.spend.expand or race is None or item is None:
        return []
    halls = [u for u in snap.own.values() if u.type_name in race.townhalls]
    if not halls or any(u.build_progress < 1.0 for u in halls):
        return []  # none, or one on the way: you are expanding
    if coach.tracker is not None and coach.tracker.have(item, snap) > len(halls):
        return []  # a worker is on the way to build it
    c = coach.cfg.worker_idle
    gases = sum(
        1
        for u in snap.own.values()
        if u.type_name in race.gas_buildings and u.build_progress >= 1.0
    )
    target = min(c.max_workers, c.per_base * len(halls) + c.per_gas * gases)
    workers = sum(1 for u in snap.own.values() if u.type_name == race.worker)
    if workers < target:
        return []
    if snap.allies and free_bases_in(snap) == []:
        return []  # a team game with every base taken
    cost = coach.facts.costs.get(item)
    minerals = coach.money_free[0] if coach.money_free is not None else snap.minerals
    if cost is not None and minerals < cost[0]:
        return []
    keys = coach.hotkeys.get(item)
    shown = f"Expand: {workers} workers, every base full" + (f" [{keys}]" if keys else "")
    return [Advice("expand", coach.messages.reminder("spend_expand"), keys, shown)]


def advice(coach: Coach, snap: Snapshot) -> Advice | None:
    """The first of tech, upgrades, expand that may be said now (module docstring)."""
    for find in (tech, upgrade_building, expand):
        for found in find(coach, snap):
            if may_say(coach, found.key, snap.time):
                return found
    return None


# ------------------------------------------------------------ production's number


def build_count(coach: Coach, kind: str) -> int:
    """The most of this production kind the build's steps ask for (a warp gate is a gateway)."""
    tracker = coach.tracker
    if tracker is None:
        return 0
    return max((s.count for s in tracker.order.steps if coach.canonical(s.item) == kind), default=0)


def production_target(coach: Coach, snap: Snapshot, counts: dict[str, int]) -> tuple[str, int]:
    """The production kind to add and how many to have (module docstring): the kind furthest
    below its number, the one there is most of when none is; the number at least one more than
    there are when the income is not known (or the race has no production_spend)."""
    spend = coach.settings.production_spend
    income = snap.income_minerals
    settled = snap.time >= coach.cfg.idle_production.more.income_from_s
    known = settled and income > 0 and bool(spend)
    capacity = 0.0
    for u in coach._production(snap):
        doubled = 2 if u.addon == "REACTOR" else 1
        capacity += spend.get(coach.canonical(u.type_name), 0.0) * doubled
    room = max(0.0, income * coach.cfg.idle_production.more.spend_share - capacity)

    def number(kind: str) -> int:
        have = counts[kind]
        per = spend.get(kind, 0.0)
        by_income = have + math.ceil(room / per) if known and per > 0 else have
        target = max(build_count(coach, kind), by_income)
        return target if known else max(target, have + 1)

    numbers = {kind: number(kind) for kind in counts}
    kind = max(sorted(counts), key=lambda k: (numbers[k] - counts[k], counts[k]))
    return kind, numbers[kind]
