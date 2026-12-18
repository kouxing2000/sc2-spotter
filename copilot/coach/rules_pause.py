"""Pausing the build's prompts when you have clearly gone another way (Steven, 2026-12-18: "我觉得
其实不要主动切换 build. 如果发现用户偏离严重, 就不再提醒用户, 现在只做最简短的提醒, 或者告知用户可以
通过什么命令来切换到某个 build"; deviation 366, BuildPauseConfig). It replaces deviation 365, which
changed to the closest build of the library by itself: the coach never changes the build now.

The case (2026-12-17, a 3v3, runs/20261217-210744): he picked carrierturtle and went a robotics
facility at 4:58, a twilight council at 5:15 and blink at 5:52, with blink stalkers, and won; the
build stuck at its Stargate from 4:43 to the end, 10 of 41 steps done, and the coach said "落后了:
星门", then "晶矿多了, 先造星门" 13 times until 13:22. "其实他是用的航母战术, 但是我还是用了闪烁".

A clear switch (`check_pause`, each evaluation after build_skip's, while it skipped nothing):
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
  - not: build_pause off, a pause this game already (once a game: not again after a !build that
    ended it), a build you chose in game with !build less than chosen_hold_s ago.

The build the line names (`pick`): of the pool (the pipeline's: your race's library builds; 1v1
against a known race only those meant for it, as the start window lists them; the library itself
without a pipeline), not the current one, one that has every off-build tech of yours (it may
want the stuck step's item too, later: a bio build's starport for medivacs); the most alike by
tech (`fit`: the tech you both have over all the tech either has), then one meant for an
opponent's race, then the one with less tech you lack, then by key. It fits when its fit is at
least min_fit and more than the current build's. 2026-12-17's game at 5:43 (the Stargate behind
60 s): a robotics facility and a twilight council off the build; 3gateblink fits 0.83
(sentryblink, robo 0.71; carrierturtle 0.43).

Then (`pause`): the build's prompts stop for the rest of the game. The coach goes on as with no
build: its tracker is set aside (Coach.held), its status is None, so build_next, build_behind,
build_afford, build_prereq, build_skip and bank_minerals' "先造星门" have no step to name, a build
line still waiting in the voice queue is dropped (Coach.still_true), and the pipeline gives the
behaviors no build step (auto_step makes nothing, auto_worker saves for nothing); the army mix
goes back to coach.army (the build's carriers no longer pick what idle_production, upgrade_next
and bank_minerals' tech go by: the army you have does). Kept: the build's plan (attack, defend,
"兵力占优, 可以提前打") and scout timings, and every rule that names no build step. Said once
(rule build_pause): "换打法了, 不再提示开局; 要换打 !build 3gateblink", or "换打法了, 不再提示开局"
when no build fits; on screen "Build paused (Blink, Twilight Council). !build 3gateblink", and
"Build paused  !build 3gateblink" in the build's line; a `build_pause` event (the pipeline's)
and the summary's build `pause`.

Resume: !build KEY (the one named, the one paused, any other) through the normal !build path
(Coach.set_build); with catch_up, at its first evaluation the new build's steps already due that
are no tech (a unit, gas, a base, a pylon) and not done are skipped silently (`catch_up`): you
passed them. A !build outside a pause does not catch up (as before).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any

from copilot.coach import rules_skip
from copilot.coach.build_tracker import BuildOrder, BuildStatus, BuildStep
from copilot.coach.requirements import ALWAYS_THERE, static_needs
from copilot.coach.upgrades import ascii_name
from copilot.snapshot import Snapshot
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys
SAID_TECH = 3  # the off-build tech shown on screen, at most
OTHERS_KEPT = 3  # the next candidates in the event


@dataclass(frozen=True)
class Pick:
    """What `pick` found: the build (None: none fits), its fit and the current build's, the
    candidates after it (key, fit) for the event (all the best ones when none fits)."""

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
    """The builds to name: the pipeline's (suggest_pool), else the library's for the race, in
    the coach's language (a coach made without a pipeline: the tests)."""
    if coach.suggest_pool is None:
        from copilot.coach.library import load_library

        race = coach.race.name if coach.race is not None else ""
        library = load_library().localized(coach.messages.language)
        coach.suggest_pool = library.for_race(race)
    return coach.suggest_pool


def pick(coach: Coach, mine: frozenset[str], off: frozenset[str]) -> Pick:
    """The closest build with every off-build tech (module docstring); build None when none
    fits."""
    c, tracker = coach.cfg.build_pause, coach.tracker
    if tracker is None:
        return Pick(None, 0.0, 0.0)
    current = tracker.order
    current_fit = fit(mine, build_tech(coach, current))
    meant = coach.suggest_meant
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
    """The off-build tech in the order the screen names it: the key research first (blink says
    the style), then the buildings, each by name."""
    research = key_research(coach)
    return sorted(off, key=lambda item: (item not in research, item))


def shown_name(coach: Coach, item: str) -> str:
    """ASCII words for the screen: a research's English name, a building's label."""
    return ascii_name(item) if item in key_research(coach) else coach.label(item)


def check_pause(coach: Coach, snap: Snapshot) -> Line | None:
    """After build_skip's check skipped nothing: a clear switch (module docstring) pauses the
    build's prompts; the words to say (rule build_pause), else None."""
    c = coach.cfg.build_pause
    tracker, status = coach.tracker, coach.status
    if not c.enabled or tracker is None or status is None or status.current is None:
        return None
    if coach.pause is not None:
        return None  # once a game
    if coach.chosen_at is not None and snap.time - coach.chosen_at < c.chosen_hold_s:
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
    return pause(coach, step, stuck, said_order(coach, off), pick(coach, mine, off), snap)


def pause(
    coach: Coach, step: BuildStep, stuck: float, tech: list[str], chosen: Pick, snap: Snapshot
) -> Line:
    """The build's prompts stop for the rest of the game (Coach.pause_build); the line, the
    screen, the event and the summary's record."""
    tracker = coach.tracker
    paused = tracker.order.key if tracker is not None else ""
    key = chosen.build.key if chosen.build is not None else None
    why = f"{step.label} stuck {stuck:.0f} s; tech off the build: {', '.join(tech)}; "
    if key is not None:
        why += f"{key} fits {chosen.fit:.2f} ({paused} {chosen.current_fit:.2f})"
    else:
        why += f"no build fits (best {chosen.fit:.2f}, {paused} {chosen.current_fit:.2f})"
    record: dict[str, Any] = {
        "time": round(snap.time, 1),
        "clock": clock(snap.time),
        "from": paused,
        "stuck": step.label,
        "stuck_s": round(stuck, 1),
        "tech": tech,
        "key": key,
        "fit": round(chosen.fit, 2) if key is not None else None,
        "fit_before": round(chosen.current_fit, 2),
        "others": dict(chosen.others),
        "why": why,
    }
    command = f"!build {key}" if key is not None else ""
    shown_tech = ", ".join(shown_name(coach, i) for i in tech[:SAID_TECH])
    coach.pause_build(record, "Build paused" + (f"  {command}" if command else ""))
    coach.show(f"Build paused ({shown_tech})" + (f". {command}" if command else ""), snap.time)
    if key is None:
        return coach.messages.reminder("build_pause_none"), None
    return coach.messages.reminder("build_pause").format(key=key), None


def catch_up(coach: Coach, snap: Snapshot) -> list[str]:
    """The build's steps already due (their supply or time reached) that are no tech (a unit,
    gas, a base, a pylon) and not done: skipped silently (you passed them; done later, they
    count). Tech steps stay: they are what the build is about. Their labels. For a !build
    typed while the prompts were paused (Coach._evaluate)."""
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
