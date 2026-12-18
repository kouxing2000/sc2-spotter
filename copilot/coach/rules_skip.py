"""Skipping a build step left behind (Steven, 2026-11-27, after a PvZ game: "下一步: 星门" from
2:39 to 8:28 while he built gateways, a forge and +1, then "先造先知" from 9:22 to the end, so the
sixth gateway after it was never said; BuildSkipConfig).

The current step is skipped once you have moved on past it: behind for behind_s (build_behind's
clock: due, doable and paid for) with behind_passed later steps done, or passed_steps later steps
done and due for passed_s (the passed clock: not while it waits for a building on the way, so
research waits for its twilight council). The run of the same item and supply goes with it, and
the later steps that need its item while there is none (a void ray, an oracle after the
stargate); a step more than max_dependents later steps need (the first gateway, a cybernetics
core) is never skipped: a slow start is not a different build. "先跳过星门" once,
"Skipped: Stargate" on screen; the tracker never makes it the current step again, and counts it
done if it is done later.

The steps that went with it come back once what they waited for is there (`bring_back`,
build_skip.dependents_back; deviation 207): 2026-12-06 (runs/20261206-210858, 3rax) the tech lab
was skipped at 4:06 with stim and Combat Shield, the tech lab was started at 4:11, and Combat
Shield was never in the build again (nor researched; the plan's push waited for it all game).

Each function is the body of a Coach method of the same name (Coach keeps a one-line forward, so
a race coach can override it).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.coach.build_tracker import BuildStatus, BuildStep
from copilot.coach.requirements import all_names
from copilot.snapshot import Snapshot

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys


def passed_for_s(coach: Coach, status: BuildStatus, snap: Snapshot) -> float:
    """How long the current step has been due, not counting while it waits for a building that
    is on the way (being built or walked to)."""
    step = status.current
    if step is None or not status.due:
        return 0.0
    waiting = coach.waiting_for(step, snap)
    if waiting is not None and coach.has_building(waiting, snap):
        coach._skip_clock.pop(step.index, None)
        return 0.0
    return snap.time - coach._skip_clock.setdefault(step.index, snap.time)


def check_skip(coach: Coach, snap: Snapshot) -> Line | None:
    """After the tracker's update: skip the current step when it is left behind, and the words
    to say (build_skip's line). At most one skip an evaluation: the next step starts fresh."""
    c = coach.cfg.build_skip
    tracker, status = coach.tracker, coach.status
    if not c.enabled or tracker is None or status is None or status.current is None:
        return None
    step = status.current
    passed = passed_for_s(coach, status, snap)  # its clock runs every evaluation
    later = tracker.passed(step)
    behind = coach.behind_for_s(status, snap)
    stalled = c.behind_s > 0 and later >= c.behind_passed and behind >= c.behind_s
    if not stalled and not (later >= c.passed_steps and passed >= c.passed_s):
        return None
    run = coach.same_run(step)
    items = {s.item for s in run}
    needing = dependents(coach, items, run[-1], snap)
    if len(needing) > c.max_dependents:
        return None  # much of the build needs it (the first gateway): a slow start, keep it
    leave_out(coach, run, needing, snap)
    many = f" x{len(run)}" if len(run) > 1 else ""
    coach.show(f"Skipped: {step.label}{many}", snap.time)
    coach._about["build_skip"] = tuple(s.index for s in run)
    return coach.messages.reminder("build_skip").format(name=coach.words(run)), None


def leave_out(coach: Coach, run: list[BuildStep], needing: list[BuildStep], snap: Snapshot) -> None:
    """Skip `run` (a step and the rest of its run) and, with build_skip.dependents, the later
    steps that need its item while there is none (`needing`): those come back once it is there
    (bring_back). build_switch leaves a stuck step out this way when no build fits (deviation
    365)."""
    tracker = coach.tracker
    if tracker is None or not run:
        return
    items = {s.item for s in run}
    gone = [s.index for s in run]
    if coach.cfg.build_skip.dependents:
        gone += [s.index for s in needing]
    missing = missing_items(coach, items, snap)
    waiting = {s.index: frozenset(missing & all_names({s.item})) for s in needing}
    tracker.skip(gone, snap.time, waiting)
    coach.said_log.said("skip", run[0].index, snap.time)
    # bank_minerals' lines were about this step ("晶矿多了, 先造星门"): its backoff starts over
    coach._streak.pop("bank_minerals", None)


def dependents(coach: Coach, items: set[str], after: BuildStep, snap: Snapshot) -> list[BuildStep]:
    """The later steps, not done, that need one of `items` (made at it, or its tech
    requirement, at any depth) while we have none of it: they go with the skipped step."""
    tracker = coach.tracker
    if tracker is None:
        return []
    missing = missing_items(coach, items, snap)
    if not missing:
        return []
    return [
        s
        for s in tracker.order.steps[after.index + 1 :]
        if s.index not in tracker.done
        and s.index not in tracker.skipped
        and missing & all_names({s.item})
    ]


def there(coach: Coach, item: str, snap: Snapshot) -> bool:
    """One of ours, finished or not, or a worker's order to build it (the tracker's `have`)."""
    tracker = coach.tracker
    return (tracker is not None and tracker.have(item, snap) > 0) or coach.has_building(item, snap)


def missing_items(coach: Coach, items: set[str], snap: Snapshot) -> set[str]:
    return {i for i in items if not there(coach, i, snap)}


def bring_back(coach: Coach, snap: Snapshot) -> list[int]:
    """The steps skipped with another for want of its building come back once one is there
    (build_skip.dependents_back; module docstring): the first of them not done is the current
    step again, and build_next says it ("下一步: 兴奋剂"). The ones brought back."""
    tracker = coach.tracker
    if tracker is None or not tracker.skipped_for or not coach.cfg.build_skip.dependents_back:
        return []
    back = sorted(
        i
        for i, wanted in tracker.skipped_for.items()
        if any(there(coach, item, snap) for item in wanted)
    )
    tracker.unskip(back)
    return back
