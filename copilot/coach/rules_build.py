"""The coach's build-order rules: next, can afford, behind, needs a building first, and what a step
is made at (section 8; deviations 166, 169, 179).

Each function is the body of a Coach method of the same rule (Coach keeps a one-line forward, so
a race coach can override it).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildStatus, BuildStep
from copilot.coach.requirements import first_missing, needs
from copilot.snapshot import Snapshot
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.rules import Coach, Reminder


Line = tuple[str, str | None]  # words, hotkeys

# build_afford, every race (deviation 179): Protoss buildings need power but these; a power
# field to warp into; the warp-ins (ids checked in burnysc2 and the game's stableid: 1413-1419,
# the adept's TRAINWARP_ADEPT) and the unit each makes
POWER_FREE = frozenset({"NEXUS", "PYLON", "ASSIMILATOR", "ASSIMILATORRICH"})
POWER_FIELDS = frozenset({"PYLON", "WARPPRISMPHASING"})
WARP_IN = {
    AbilityId[name].value: unit
    for name, unit in (
        ("WARPGATETRAIN_ZEALOT", "ZEALOT"),
        ("WARPGATETRAIN_STALKER", "STALKER"),
        ("WARPGATETRAIN_HIGHTEMPLAR", "HIGHTEMPLAR"),
        ("WARPGATETRAIN_DARKTEMPLAR", "DARKTEMPLAR"),
        ("WARPGATETRAIN_SENTRY", "SENTRY"),
        ("TRAINWARP_ADEPT", "ADEPT"),
    )
}


def build_next(coach: Coach, snap: Snapshot) -> Line | None:
    """The current step, once, when it comes near: "下一步: 闪烁"; made at a building that
    is still being built, "暮光议会造好后升闪烁" instead; and once that building is done
    (or one that was missing is there), "暮光议会好了, 升闪烁" (Steven, 2026-11-24).
    Fires every time it returns a line (no cooldown), so it keeps its state here."""
    status = coach.status
    if status is None or status.current is None:
        return None
    step = status.current
    waiting = coach.waiting_for(step, snap)
    if step.index in coach._announced:
        if waiting is not None:
            coach._waited.setdefault(step.index, waiting)
            return None
        waited = coach._waited.get(step.index)
        if waited is None or coach.said_log.has("ready", step.index):
            return None
        coach.said_log.said("ready", step.index, snap.time)
        if coach.tracker is not None and coach.tracker.complete(step, snap):
            return None  # you started it already: nothing to tell
        if not coach.affordable(step, snap):
            coach._short.add(step.index)  # build_afford says it once the money is there
        return coach._step_line("build_ready", step, waited)
    if not status.near:
        return None
    run = coach.same_run(step)
    coach._announced |= {s.index for s in run}
    if not coach.affordable(step, snap):
        coach._short.add(step.index)  # build_afford says it once the money is there
    if waiting is not None and coach.has_building(waiting, snap):
        coach._waited[step.index] = waiting
        return coach._step_line("build_after", step, waiting)
    if waiting is not None:
        coach._waited[step.index] = waiting  # missing: build_prereq names it
    coach._shown["build_next"] = coach._other_keys(step, snap)
    coach._about["build_next"] = tuple(s.index for s in run)
    return coach.messages.build_line("build_next", coach.words(run)), coach.hotkeys.get(step.item)


def step_line(coach: Coach, key: str, step: BuildStep, building: str) -> Line:
    """ "暮光议会造好后升闪烁" / "暮光议会好了, 升闪烁" (build_next's rule)."""
    verb = coach.messages.reminder("verb_upgrade" if step.kind == "upgrade" else "verb_unit")
    text = coach.messages.reminder(key).format(
        maker=coach.messages.unit_name(building), verb=verb, item=step.say
    )
    coach._shown["build_next"] = coach._other_keys(step, None)
    coach._about["build_next"] = (step.index,)
    return text, coach.hotkeys.get(step.item)


def behind_for_s(coach: Coach, status: BuildStatus, snap: Snapshot) -> float:
    """How long the current step has been due, doable and paid for: a step made at a
    building that is not finished yet (or missing) is not behind; nor is one you could not
    pay for yet (Steven, 2026-11-26: "等有了足够的钱的时候..."; deviation 179): from when
    it could be done and the money was there."""
    step = status.current
    if step is None or not status.due:
        return 0.0
    if coach.waiting_for(step, snap) is not None:
        coach._doable_at.pop(step.index, None)
        return 0.0
    since = coach._doable_at.setdefault(step.index, snap.time)
    if coach.affordable(step, snap):
        paid = coach._paid_at.setdefault(step.index, snap.time)
    else:
        paid_or_none = coach._paid_at.get(step.index)
        if paid_or_none is None:
            return 0.0  # the money was never there: no "behind" for it
        paid = paid_or_none
    return min(status.due_for_s, snap.time - max(since, paid))


def affordable(coach: Coach, step: BuildStep, snap: Snapshot) -> bool:
    """You could start this step now: its minerals and gas (the game data) are left after
    what the copilot holds (money_free: Budget.left), a unit's supply is free, and its
    buildings are there (waiting_for, missing_prereq). An item without a cost in the game
    data counts as affordable (nothing to wait for)."""
    cost = coach.facts.costs.get(step.item)
    if cost is None:
        return True
    minerals, gas = (
        coach.money_free if coach.money_free is not None else (snap.minerals, snap.vespene)
    )
    if minerals < cost[0] or gas < cost[1]:
        return False
    if step.kind == "unit" and snap.supply_left < coach.facts.supply.get(step.item, 0.0):
        return False
    if coach.waiting_for(step, snap) is not None or coach.missing_prereq(step, snap) is not None:
        return False
    return coach.can_make(step, snap)


def can_make(coach: Coach, step: BuildStep, snap: Snapshot) -> bool:
    """Who makes it can start it now, every race (Steven 2026-11-26: "钱够了再提醒 这个是
    所有种族通用的"): a worker for a building (Zerg spends a drone), a larva for a larva
    unit; a Protoss building but a nexus, pylon or assimilator needs a finished pylon
    (power); a unit only warp gates can make (every gateway became one) needs a warp gate
    off its cooldown (build_afford.warp_cooldown_s from its last warp-in) and a power field
    (a finished pylon, a phasing warp prism)."""
    n = needs(step.item, coach.facts)
    done = [u for u in snap.own.values() if u.build_progress >= 1.0]
    # a form counts as its unit too (an overcharged pylon still powers: copilot/unit_forms.py)
    kinds = {u.type_name for u in done} | {base_form(u.type_name) for u in done}
    if n.by and not kinds & set(n.by):
        return False
    if "PROBE" in n.by and step.item not in POWER_FREE and "PYLON" not in kinds:
        return False
    if "WARPGATE" in n.makers and "GATEWAY" not in kinds and "WARPGATE" in kinds:
        ready = any(coach._warp_ready(u.tag, snap.time) for u in done if u.type_name == "WARPGATE")
        return ready and bool(kinds & POWER_FIELDS)
    return True


def note_warps(coach: Coach, snap: Snapshot) -> None:
    for c in snap.commands:
        unit = WARP_IN.get(c.ability_id)
        if unit is not None:
            for tag in c.unit_tags:
                coach._warped[tag] = (snap.time, unit)


def warp_ready(coach: Coach, tag: int, now: float) -> bool:
    last = coach._warped.get(tag)
    if last is None:
        return True
    at, unit = last
    return now - at >= coach.cfg.build_afford.warp_cooldown_s.get(unit, 0.0)


def build_afford(coach: Coach, snap: Snapshot) -> Line | None:
    """A step said while you could not pay for it, once you can: "钱够了: 兵营" with its
    keys, and "Can afford now: Barracks [B B]" on screen; once a step, not when you
    started it already. Steps said together (same_run): the current one, the one you can
    start now (deviation 179)."""
    status = coach.status
    if status is None or status.current is None:
        return None
    step = status.current
    if step.index not in coach._short or coach.said_log.has("afford", step.index):
        return None
    if coach.tracker is not None and coach.tracker.complete(step, snap):
        return None
    if not coach.affordable(step, snap):
        return None
    coach.said_log.said("afford", step.index, snap.time)
    coach._paid_at.setdefault(step.index, snap.time)
    keys = coach.shown_keys(step, snap)
    coach.show(f"Can afford now: {step.label}" + (f" [{keys}]" if keys else ""), snap.time)
    coach._shown["build_afford"] = coach._other_keys(step, snap)
    coach._about["build_afford"] = (step.index,)
    return coach.messages.build_line("build_afford", step.say), coach.hotkeys.get(step.item)


def still_true(coach: Coach, reminder: Reminder) -> bool:
    """Asked by the voice just before a waiting line starts: a build line whose steps were
    all started (or done) since is no longer true (deviation 166). Other lines: True."""
    if not reminder.steps or coach.tracker is None:
        return True
    return not all(i in coach.tracker.done for i in reminder.steps)


def build_behind(coach: Coach, snap: Snapshot) -> Line | None:
    """Side-effect free but for when the step could first be done (the loop also calls it
    while the rule waits): _fired counts. Counted from when the step can be done."""
    status = coach.status
    if status is None or status.current is None:
        return None
    if coach.behind_for_s(status, snap) <= coach.cfg.build_behind.behind_s:
        return None
    step = status.current
    if coach.said_log.times("behind", step.index) >= coach.cfg.build_behind.max_repeats:
        return None  # said enough; BEHIND stays on screen
    run = coach.same_run(step)
    words = coach.words(run)
    coach._shown["build_behind"] = coach._other_keys(step, snap)
    coach._about["build_behind"] = tuple(s.index for s in run)
    return coach.messages.build_line("build_behind", words), coach.hotkeys.get(step.item)


def made_at(coach: Coach, step: BuildStep) -> tuple[str, ...]:
    """The buildings this step's item is made at (researched, trained, morphed): a
    twilight council for blink, a barracks tech lab for stim, a gateway or warp gate for
    a stalker; none for what a worker or larva makes (a building, a zergling)."""
    return needs(step.item, coach.facts).makers


def finished(coach: Coach, name: str, snap: Snapshot) -> bool:
    names = {name, *coach.aliases.get(name, [])}
    return any(u.type_name in names and u.build_progress >= 1.0 for u in snap.own.values())


def has_building(coach: Coach, name: str, snap: Snapshot) -> bool:
    names = {name, *coach.aliases.get(name, [])}
    return any(u.type_name in names for u in snap.own.values())


def waiting_for(coach: Coach, step: BuildStep, snap: Snapshot) -> str | None:
    """The building this step waits for: its maker (none finished), else its tech lab or
    required building (not finished); None when it can be done now. A maker being built
    is named before a missing one."""
    makers = coach.made_at(step)
    if makers and not any(coach.finished(m, snap) for m in makers):
        building = [m for m in makers if coach.has_building(m, snap)]
        return (building or list(makers))[0]
    if not makers:
        return None
    n = needs(step.item, coach.facts)
    for required in (n.addon, n.building):
        if required is not None and not coach.finished(required, snap):
            return required
    return None


def other_keys(coach: Coach, step: BuildStep, snap: Snapshot | None) -> str | None:
    """The shown keys when they differ from the spoken ones (a Reminder's shown_keys)."""
    shown = coach.shown_keys(step, snap)
    return shown if shown != coach.hotkeys.get(step.item) else None


def shown_keys(coach: Coach, step: BuildStep, snap: Snapshot | None) -> str | None:
    """The step's keys for the screen and the chat: made at a building, that building's
    label first ("Twilight Council: B"; a finished one of its makers when there is one);
    made by a worker or larva, the keys as they are ("V C")."""
    keys = coach.hotkeys.get(step.item)
    makers = coach.made_at(step)
    if keys is None or not makers:
        return keys
    done = [m for m in makers if snap is not None and coach.finished(m, snap)]
    return f"{coach.label((done or list(makers))[0])}: {keys}"


def build_prereq(coach: Coach, snap: Snapshot) -> Line | None:
    """The current step needs a building that is missing: build that first."""
    status = coach.status
    if status is None or status.current is None or not status.near:
        return None
    step = status.current
    missing = coach.missing_prereq(step, snap)
    if missing is None:
        return None
    c = coach.cfg.build_prereq
    said, last = (
        coach.said_log.times("prereq", step.index),
        coach.said_log.last("prereq", step.index),
    )
    if said > c.max_repeats or snap.time - last < c.repeat_after_s:
        return None
    text = coach.messages.reminder("build_prereq").format(
        building=coach.messages.unit_name(missing), item=step.say
    )
    coach._about["build_prereq"] = (step.index,)
    return text, coach.hotkeys.get(missing)


def same_run(coach: Coach, step: BuildStep) -> list[BuildStep]:
    """This step and the steps right after it for the same item at the same supply or
    time that are not done yet (two gateways at 20)."""
    if coach.tracker is None:
        return [step]
    run = [step]
    for s in coach.tracker.order.steps[step.index + 1 :]:
        if s.item != step.item or s.supply != step.supply or s.time_s != step.time_s:
            break
        if s.index not in coach.tracker.done:
            run.append(s)
    return run


def words(coach: Coach, run: list[BuildStep]) -> str:
    """What to say for these steps: the step's own words, or "两个传送门" for several."""
    step = run[0]
    if len(run) == 1:
        return step.say
    word = coach.messages.numbers.get(len(run))
    if word is not None and word in step.say:  # the build's words say it: "四只蟑螂"
        return step.say
    name = coach.messages.unit_names.get(step.item, step.say)
    return coach.messages.many(len(run), name)


def missing_prereq(coach: Coach, step: BuildStep, snap: Snapshot) -> str | None:
    """The building this step needs first that is neither built nor on the way. While
    auto_supply is on auto the supply building is never named: it is about to make one
    (a gateway at 15 before the first pylon is down)."""
    tracker = coach.tracker
    if tracker is None:
        return None
    supply = set(coach._providers) if coach._auto_supply else set()

    def present(name: str) -> bool:
        return name in supply or tracker.have(name, snap) > 0

    return first_missing(step.item, present, coach.facts)


def skipper(coach: Coach, auto_supply: bool) -> Callable[[BuildStep], bool]:
    """Build steps the coach leaves to auto_supply while it is on auto (Steven: auto supply
    is enough): the race's supply building; not announced, counted as done."""
    items = {coach.race.supply_item} if coach.race is not None else set()
    return lambda step: auto_supply and step.item in items


def next_line(coach: Coach, status: BuildStatus, snap: Snapshot) -> str | None:
    step = status.current
    if step is None:
        return "Build done" if coach.tracker is not None else None
    keys = coach.shown_keys(step, snap)
    run = coach.same_run(step)
    many = f" x{len(run)}" if len(run) > 1 else ""
    text = f"Next: {step.label}{many}" + (f" [{keys}]" if keys else "") + f" {step.when()}"
    if status.near:
        missing = coach.missing_prereq(step, snap)
        waiting = coach.waiting_for(step, snap)
        if missing is not None:
            text += f"  NEED {coach.label(missing)}"
        elif waiting is not None:
            text += f"  AFTER {coach.label(waiting)}"  # being built
    behind = coach.behind_for_s(status, snap) > coach.cfg.build_behind.behind_s
    return text + "  BEHIND" if behind else text
