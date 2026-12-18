"""Changing to another build when you have clearly gone another way (Steven, 2026-12-17, a 3v3,
runs/20261217-210744: he picked carrierturtle and went a robotics facility at 4:58, a twilight
council at 5:15 and blink at 5:52, with blink stalkers, and won; the build stuck at its Stargate
from 4:43 to the end, 10 of 41 steps done, and the coach said "落后了: 星门", then "晶矿多了, 先造
星门" 14 times until 13:22. "其实他是用的航母战术, 但是我还是用了闪烁". He chose: the coach notices,
changes to the closest build of the library and says so once; deviation 365, BuildSwitchConfig).

A clear switch (`check_switch`, each evaluation after build_skip's, while it skipped nothing):
  - the current step is one build_skip keeps: more than build_skip.max_dependents later steps
    need its item while there is none (a carrier build's first stargate). A step build_skip may
    skip is its own business;
  - it has been behind (build_behind's clock: due, doable, paid for) or passed (build_skip's:
    due, not waiting for a building on the way, with build_skip.behind_passed later steps done)
    for stuck_s;
  - you have min_tech kinds of tech the build never asks for: its steps' and its army's items
    and what they need (`chain`). Tech is a tech building
    (`tech_buildings`: one that researches something or that another unit or building needs,
    from burnysc2's tables; no town hall, supply or gas building, no static defense) of yours,
    finished or not, by its base form (a warp gate is a gateway), or the race's key research
    (config/races/<race>.yaml `research`: blink, charge, stim...), researched or researching.
    Upgrade levels and warp gate are no style. A slow start is not a switch: a late first
    gateway or core leaves no tech beyond it, and one forge or evolution chamber is one kind;
  - not: build_switch off, max_switches made this game already (then the step is only left
    out), a build you chose in game with !build less than chosen_hold_s ago (nothing then).

The closest build (`pick`): of the pool (the pipeline's: your race's library builds; 1v1 against
a known race only those meant for it, as the start window lists them; the library itself
without a pipeline), not the current one, one that has every off-build tech of yours (it may
want the stuck step's item too, later: a bio build's starport for medivacs); the most
alike by tech (`fit`: the tech you both have over all the tech either has), then one meant for
an opponent's race, then the one with less tech you lack, then by key. It fits when its fit is
at least min_fit and more than the current build's. 2026-12-17's game at 5:43 (the Stargate
behind 60 s): a robotics facility and a twilight council off the build; 3gateblink fits 0.83
(sentryblink, robo 0.71; carrierturtle 0.43).

Then (`switch`): Coach.set_build, the same as !build (the tracker, the plan, build_next and
bank_minerals follow the new build; what you have built counts as done); with catch_up its
steps already due that are no tech (a unit, gas, a base, a pylon) and not done are skipped
silently: you passed them. Said once (rule build_switch): "看你出了机械台、暮光议会, 开局换成:
...; 想换回打 !build carrierturtle"; on screen "Build: carrierturtle -> 3gateblink (...)"; a
`build_switch` event (the pipeline's) and the summary's build `switches`.
No build fits: the stuck step is left out (rules_skip.leave_out: with the steps that need it,
back once it is there) and said once: "看你出了..., 没有合适的开局, 先不提星门了".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any

from copilot.coach import rules_skip
from copilot.coach.build_tracker import BuildOrder, BuildStatus
from copilot.coach.requirements import ALWAYS_THERE, static_needs
from copilot.coach.upgrades import ascii_name
from copilot.snapshot import Snapshot
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys
SAID_TECH = 3  # the off-build tech named in the line, at most
OTHERS_KEPT = 3  # the next candidates in the event


@dataclass(frozen=True)
class Pick:
    """What `pick` found: the build (None: none fits), its fit and the current build's, the
    next candidates (key, fit) for the event."""

    build: BuildOrder | None
    fit: float
    current_fit: float
    others: tuple[tuple[str, float], ...] = ()


@cache
def tech_buildings() -> frozenset[str]:
    """Buildings that show a style: those that research something (burnysc2's RESEARCH_INFO),
    those another unit or building needs (the races' tech requirements, TRAIN_INFO's
    required_building), but town halls, supply and gas buildings, and what is always there.
    The production buildings are among them (a cybernetics core needs a gateway, a fleet beacon
    a stargate, an armory a factory); static defense is not (nothing needs a cannon)."""
    from sc2.constants import (
        PROTOSS_TECH_REQUIREMENT,
        TERRAN_TECH_REQUIREMENT,
        ZERG_TECH_REQUIREMENT,
    )
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO

    from copilot.races import get_race

    names = {b.name for b in RESEARCH_INFO}
    for table in (TERRAN_TECH_REQUIREMENT, PROTOSS_TECH_REQUIREMENT, ZERG_TECH_REQUIREMENT):
        names |= {b.name for b in table.values()}
    for products in TRAIN_INFO.values():
        for info in products.values():
            required = info.get("required_building")
            if required is not None:
                names.add(required.name)  # type: ignore[union-attr]
    names -= ALWAYS_THERE | {"NOTAUNIT"}
    for race in ("terran", "protoss", "zerg"):
        profile = get_race(race)
        names -= profile.townhalls | profile.supply_providers | profile.gas_buildings
    return frozenset(names)


def kind_of(coach: Coach, name: str) -> str:
    """The kind a type counts as: its base form, then the race's aliases (a WARPGATE is a
    GATEWAY, a GREATERSPIRE a SPIRE)."""
    return coach.canonical(base_form(name))


def key_research(coach: Coach) -> frozenset[str]:
    """The race's key research (config/races/<race>.yaml `research`)."""
    return frozenset(r.item for r in coach.settings.research)


def chain(items: Iterable[str]) -> set[str]:
    """The items and what they need, at any depth: the first of its makers (a queen's
    hatchery, not the hive that also makes one: requirements.all_names walks every maker, and a
    hive needs an infestation pit), its tech requirement, its add-on."""
    out: set[str] = set()
    todo = list(items)
    while todo:
        name = todo.pop()
        if name in out:
            continue
        out.add(name)
        n = static_needs(name)
        todo += [r for r in (*n.makers[:1], n.building, n.addon) if r is not None]
    return out


def build_tech(coach: Coach, build: BuildOrder) -> frozenset[str]:
    """The tech a build asks for: of its steps' items, its army's units and what they need
    (`chain`), the tech buildings and the key research, by kind."""
    key = (build.race, build.key, build.name)
    found = coach._build_tech.get(key)
    if found is None:
        items = {s.item for s in build.steps} | {unit for unit, _ in build.army}
        research, tech = key_research(coach), tech_buildings()
        kinds = {kind_of(coach, name) for name in chain(items)}
        found = frozenset(k for k in kinds if k in tech or k in research)
        coach._build_tech[key] = found
    return found


def his_tech(coach: Coach, snap: Snapshot) -> frozenset[str]:
    """Your tech: your tech buildings, finished or not, by kind; the key research researched
    or being researched."""
    tech, tracker = tech_buildings(), coach.tracker
    kinds = {
        kind_of(coach, u.type_name)
        for u in snap.own.values()
        if u.is_structure and u.tag not in snap.dead
    }
    out = {k for k in kinds if k in tech}
    out |= {
        r
        for r in key_research(coach)
        if r in snap.upgrades or (tracker is not None and tracker.researched(r, snap))
    }
    return frozenset(out)


def fit(mine: frozenset[str], theirs: frozenset[str]) -> float:
    """The tech both have over the tech either has (0 when neither has any)."""
    either = mine | theirs
    return len(mine & theirs) / len(either) if either else 0.0


def stuck_for(coach: Coach, status: BuildStatus, snap: Snapshot) -> float:
    """How long the current step has been behind (build_behind's clock) or passed
    (build_skip's, with build_skip.behind_passed later steps done), the longer."""
    step, tracker = status.current, coach.tracker
    if step is None or tracker is None:
        return 0.0
    behind = coach.behind_for_s(status, snap)
    passed = rules_skip.passed_for_s(coach, status, snap)
    if tracker.passed(step) < coach.cfg.build_skip.behind_passed:
        passed = 0.0
    return max(behind, passed)


def pool(coach: Coach) -> list[BuildOrder]:
    """The builds to pick from: the pipeline's (switch_pool), else the library's for the race,
    in the coach's language (a coach made without a pipeline: the tests)."""
    if coach.switch_pool is None:
        from copilot.coach.library import load_library

        race = coach.race.name if coach.race is not None else ""
        library = load_library().localized(coach.messages.language)
        coach.switch_pool = library.for_race(race)
    return coach.switch_pool


def pick(coach: Coach, mine: frozenset[str], off: frozenset[str]) -> Pick:
    """The closest build with every off-build tech (module docstring); build None when none
    fits."""
    c, tracker = coach.cfg.build_switch, coach.tracker
    if tracker is None:
        return Pick(None, 0.0, 0.0)
    current = tracker.order
    current_fit = fit(mine, build_tech(coach, current))
    meant = coach.switch_meant
    scored: list[tuple[float, bool, int, str, BuildOrder]] = []
    for build in pool(coach):
        if build.race != current.race or build.key == current.key or build.name == current.name:
            continue
        theirs = build_tech(coach, build)
        if not off <= theirs:
            continue
        is_meant = bool(meant & set(build.vs))
        scored.append((fit(mine, theirs), is_meant, len(theirs - mine), build.key, build))
    scored.sort(key=lambda x: (-x[0], not x[1], x[2], x[3]))
    others = tuple((s[3], round(s[0], 2)) for s in scored[1 : 1 + OTHERS_KEPT])
    if not scored:
        return Pick(None, 0.0, current_fit)
    best, best_fit = scored[0][4], scored[0][0]
    if best_fit < c.min_fit or best_fit <= current_fit:
        return Pick(None, best_fit, current_fit, tuple((s[3], round(s[0], 2)) for s in scored[:3]))
    return Pick(best, best_fit, current_fit, others)


def said_order(coach: Coach, off: Iterable[str]) -> list[str]:
    """The off-build tech in the order the line names it: the key research first (blink says
    the style), then the buildings, each by name."""
    research = key_research(coach)
    return sorted(off, key=lambda item: (item not in research, item))


def shown_name(coach: Coach, item: str) -> str:
    """ASCII words for the screen: a research's English name, a building's label."""
    return ascii_name(item) if item in key_research(coach) else coach.label(item)


def check_switch(coach: Coach, snap: Snapshot) -> Line | None:
    """After build_skip's check skipped nothing: a clear switch (module docstring) changes the
    build, or leaves the stuck step out; the words to say (rule build_switch), else None."""
    c = coach.cfg.build_switch
    tracker, status = coach.tracker, coach.status
    if not c.enabled or tracker is None or status is None or status.current is None:
        return None
    if coach._chosen_at is not None and snap.time - coach._chosen_at < c.chosen_hold_s:
        return None  # a build you chose in game: yours
    step = status.current
    run = coach.same_run(step)
    needing = rules_skip.dependents(coach, {s.item for s in run}, run[-1], snap)
    if len(needing) <= coach.cfg.build_skip.max_dependents:
        return None  # build_skip's to skip (or nothing needs it)
    stuck = stuck_for(coach, status, snap)
    if stuck < c.stuck_s:
        return None
    mine = his_tech(coach, snap)
    off = mine - build_tech(coach, tracker.order)
    if len(off) < c.min_tech:
        return None  # a slow start, or one more building: not another build
    limit = coach.auto_switches >= c.max_switches
    if limit:  # changed max_switches times this game: no more, the step is only left out
        chosen = Pick(None, 0.0, fit(mine, build_tech(coach, tracker.order)))
    else:
        chosen = pick(coach, mine, off)
    names = said_order(coach, off)
    record: dict[str, Any] = {
        "auto": True,
        "from": tracker.order.key,
        "stuck": step.label,
        "stuck_s": round(stuck, 1),
        "tech": names,
        "fit": round(chosen.fit, 2),
        "fit_before": round(chosen.current_fit, 2),
        "others": dict(chosen.others),
    }
    tech_words = coach.messages.joined(
        [coach.messages.unit_name(i) for i in names[:SAID_TECH]], pause=True
    )
    shown_tech = ", ".join(shown_name(coach, i) for i in names[:SAID_TECH])
    if chosen.build is None:
        why = f"{coach.auto_switches} build change(s) made already" if limit else "no build fits"
        return leave_out(coach, run, needing, snap, record, tech_words, shown_tech, why)
    return switch(coach, chosen.build, snap, record, tech_words, shown_tech)


def switch(
    coach: Coach,
    build: BuildOrder,
    snap: Snapshot,
    record: dict[str, Any],
    tech_words: str,
    shown_tech: str,
) -> Line:
    """Follow `build` from now on (Coach.set_build, as !build), its steps done counted, the
    passed ones skipped (catch_up); the line, the screen, the event and the summary's record."""
    old = coach.tracker.order if coach.tracker is not None else None
    old_key = old.key if old is not None else ""
    coach.set_build(build)
    coach.auto_switches += 1
    coach._streak.pop("bank_minerals", None)  # its lines were about the old build's step
    caught: list[str] = []
    tracker = coach.tracker
    if tracker is not None:
        status = tracker.update(snap, coach._skipper(coach._auto_supply))
        coach._note_completed(status)  # what you have built: done in the new build
        if coach.cfg.build_switch.catch_up:
            caught = catch_up(coach, snap)
    why = (
        f"{record['stuck']} stuck {record['stuck_s']:.0f} s; tech off the build: "
        f"{', '.join(record['tech'])}; {build.key} fits {record['fit']:.2f} "
        f"({old_key} {record['fit_before']:.2f})"
    )
    record.update(key=build.key, to=build.key, why=why, caught_up=caught)
    coach.switch_record = record
    coach.switches.append(
        {
            "time": round(snap.time, 1),
            "clock": clock(snap.time),
            "by": "auto",
            "from": old_key,
            "to": build.key,
            "why": why,
            "tech": record["tech"],
        }
    )
    coach.show(f"Build: {old_key} -> {build.key} (you went {shown_tech})", snap.time)
    text = coach.messages.reminder("build_switch")
    return text.format(tech=tech_words, name=build.name, key=old_key), None


def leave_out(
    coach: Coach,
    run: list[Any],
    needing: list[Any],
    snap: Snapshot,
    record: dict[str, Any],
    tech_words: str,
    shown_tech: str,
    reason: str = "no build fits",
) -> Line:
    """No build fits (or max_switches made: `reason`): the stuck step left out with what needs
    it (rules_skip.leave_out); the line, the screen and the event (key: the build followed,
    unchanged; to: None)."""
    rules_skip.leave_out(coach, run, needing, snap)
    step = run[0]
    key = coach.tracker.order.key if coach.tracker is not None else ""
    why = (
        f"{record['stuck']} stuck {record['stuck_s']:.0f} s; tech off the build: "
        f"{', '.join(record['tech'])}; {reason} (best {record['fit']:.2f}, "
        f"{key} {record['fit_before']:.2f}): left out"
    )
    left = [s.label for s in run] + [s.label for s in needing]
    record.update(key=key, to=None, why=why, left_out=left)
    coach.switch_record = record
    coach.switches.append(
        {
            "time": round(snap.time, 1),
            "clock": clock(snap.time),
            "by": "auto",
            "from": key,
            "to": None,
            "why": why,
            "tech": record["tech"],
        }
    )
    coach.show(f"Left out: {step.label} (you went {shown_tech}; no build fits)", snap.time)
    text = coach.messages.reminder("build_switch_none")
    return text.format(tech=tech_words, name=coach.words(run)), None


def catch_up(coach: Coach, snap: Snapshot) -> list[str]:
    """The new build's steps already due (their supply or time reached) that are no tech (a
    unit, gas, a base, a pylon) and not done: skipped silently (you passed them; done later,
    they count). Tech steps stay: they are what the build is about. Their labels."""
    tracker = coach.tracker
    if tracker is None:
        return []
    tech, research = tech_buildings(), key_research(coach)
    passed = [
        s
        for s in tracker.order.steps
        if s.index not in tracker.done
        and s.index not in tracker.skipped
        and kind_of(coach, s.item) not in tech
        and s.item not in research
        and tracker.reached(s, snap, ahead=False)
    ]
    tracker.skip([s.index for s in passed], snap.time)
    return [s.label for s in passed]


def clock(seconds: float) -> str:
    """ "5:43"."""
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"
