"""`copilot builds --check KEY --game`: one game that plays a build through and says whether every
step got done (Steven, 2026-12-18: a contributor's new build should be easy to check; deviation
372). The test rig (scenarios/), never imported by the copilot.

The game is copilot simtest's (scenarios/simtest.py): the simulated player follows the build
with the coach and the copilot beside it, at the settings that keep it honest and fast:
  - fast mode (no realtime) at game.game_step, as every simtest of the suites;
  - the careful profile: it makes no mistakes on purpose and skips no step, reacts like a
    person (0.8-2 s), at most 90 actions a minute; a step it cannot do 60 s after it is due
    (step_give_up_s) it gives up, with why (not affordable, no worker, nothing to make it at...);
  - a VeryEasy Computer of the build's first `vs` race on Simple128 (four bases a side, so a
    third and fourth base fit; --vs, --difficulty, --map change them);
  - the assists as config/default.yaml has them (auto_supply builds the supply: those steps are
    the copilot's, shown as such).
It stops as soon as every step is done; or once the player is through the list and nothing got
done for SETTLE_S game seconds; or WALL_MARGIN_S before limits.max_wall_s (4 minutes), so the
whole command stays under it; or at GAME_MINUTES.

Verdict: PASS when the coach's tracker counts every step done (on the way counts, as in a game;
the steps the copilot took over and those for a base the map does not have count, and are
named). Otherwise FAIL with the first step not done and why: given up (the player's reason),
never due (the game ended before its supply or time: the build is longer than one test can
play, not proven wrong), or due and still open at the end. Then every step: planned supply or
time against when it was started (the game time and supply the tracker first counted it at).

It also compares the requirements the offline check reads (burnysc2's tables) with this SC2's
own game data for the build's units (copilot/coach/requirements.py `needs`): a difference is
printed, not failed (the game data has gaps of its own: a ghost's tech requirement).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from copilot import wall_limit as wall
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.wall_limit import wall_limit
from scenarios.sim_profile import load_simtest
from scenarios.simtest import SimPlayer

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.coach.build_tracker import BuildOrder, BuildStep
    from copilot.coach.facts import GameFacts

PROFILE = "careful"
DIFFICULTY = "VeryEasy"
MAP = "Simple128"
GAME_MINUTES = 20.0  # the wall limit comes first in practice
WALL_MARGIN_S = 25.0  # leave this long before limits.max_wall_s: SC2 closes within the 4 minutes
SETTLE_S = 20.0  # through the list and nothing new done this long (game seconds): the end
LATE_SUPPLY = 8  # a step started this much supply after its own (or LATE_S): said, not failed
LATE_S = 30.0


def clock(seconds: float) -> str:
    s = max(0, round(seconds))
    return f"{s // 60}:{s % 60:02d}"


@dataclass
class Seen:
    """What the game check saw of the build (step index keys)."""

    started: dict[int, tuple[float, int]] = field(default_factory=dict)  # game s, supply
    due: dict[int, float] = field(default_factory=dict)  # when it came due (game s)
    gave_up: dict[int, str] = field(default_factory=dict)  # the player's "m:ss ITEM (why)"
    done: set[int] = field(default_factory=set)  # the tracker's, at the end
    copilot: set[int] = field(default_factory=set)  # left to auto_supply (auto queens...)
    off_map: set[int] = field(default_factory=set)  # for a base this map does not have
    end_t: float = 0.0
    end_supply: int = 0
    ended: str = ""  # why the game ended
    waiting: str = ""  # the player's why for its current step at the end


class BuildGamePlayer(SimPlayer):
    """The simulated player, watching the coach's tracker and ending the game once the build is
    through (the module docstring)."""

    def __init__(self, profile: str, seed: int, end_s: float) -> None:
        sim = load_simtest()
        super().__init__(sim, profile, seed, end_s)
        self.seen = Seen()
        self.facts: GameFacts | None = None
        self._given = 0
        self._last_done_at = 0.0
        self._through_at: float | None = None  # when the player was through the list
        self._left = False

    async def on_start(self, bot: CopilotBot) -> None:
        await super().on_start(bot)
        self.facts = bot.copilot.coach.facts

    def _next_step(self) -> None:
        given = self.results.steps_given_up
        if len(given) > self._given:  # the step it moves on from was given up
            self.seen.gave_up[self._index] = given[-1]
            self._given = len(given)
        super()._next_step()

    async def on_step(self, bot: CopilotBot) -> None:
        if self._left:
            return
        self._watch(bot)
        await super().on_step(bot)
        if self.finished:  # GAME_MINUTES: the game's time limit ends it
            self.seen.ended = self.seen.ended or f"the {GAME_MINUTES:g} game minutes"
            return
        why = self._over(bot)
        if why:
            self.seen.ended = why
            self._watch(bot)
            await self._end(bot)
            self._left = True
            await bot.client.leave()

    def _watch(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        tracker = coach.tracker
        if tracker is None:
            return
        s, t, supply = self.seen, bot.time, int(bot.supply_used)
        for step in tracker.order.steps:
            i = step.index
            if i in tracker.done and i not in s.started:
                s.started[i] = (t, supply)
                self._last_done_at = t
            reached = supply >= step.supply if step.supply is not None else t >= (step.time_s or 0)
            if reached and i not in s.due:
                s.due[i] = t
        s.done = set(tracker.done)
        s.copilot = set(tracker.auto) - set(getattr(coach, "_off_map", ()))
        s.off_map = set(getattr(coach, "_off_map", ()))
        s.end_t, s.end_supply = t, supply
        s.waiting = self.hands.why if self.hands is not None else ""

    def _over(self, bot: CopilotBot) -> str:
        tracker = bot.copilot.coach.tracker
        if tracker is None:
            return "no build followed"
        if len(tracker.done) >= len(tracker.order.steps):
            return "every step done"
        left = wall.remaining_s()
        if left is not None and left < WALL_MARGIN_S:
            return f"the wall-clock limit ({left:.0f} s left of limits.max_wall_s)"
        through = self._index >= len(self._steps) and self._sent is None and not self._skipped
        if not through:
            self._through_at = None
            return ""
        if self._through_at is None:  # its last order this look: the tracker sees it next
            self._through_at = bot.time
        if bot.time - max(self._last_done_at, self._through_at) >= SETTLE_S:
            return f"the player went through the list; nothing more done in {SETTLE_S:g} s"
        return ""


# ---------------------------------------------------------------- the verdict (no game)


def verdict(steps: tuple[BuildStep, ...], seen: Seen) -> tuple[bool, list[str]]:
    """(passed, the lines to print): PASS when every step is done; else the first step not done
    and why, then every step planned against started."""
    missing = [s for s in steps if s.index not in seen.done]
    lines: list[str] = []
    others = [
        (len(seen.copilot & seen.done), "left to the copilot's auto_supply"),
        (len(seen.off_map), "for a base this map does not have: counted as done, not played"),
    ]
    notes = "; ".join(f"{n} {what}" for n, what in others if n)
    count = f"{len(steps) - len(missing)}/{len(steps)} steps done"
    if not missing:
        lines.append(f"PASS: {count}" + (f" ({notes})" if notes else ""))
    else:
        first = missing[0]
        lines.append(f"FAIL: {count}; the first not done is step {first.index + 1} {first.item}")
        lines.append(f"  why: {why_not(first, seen)}")
        if notes:
            lines.append(f"  ({notes})")
    lines.append(f"  the game ended at {clock(seen.end_t)}, supply {seen.end_supply}: {seen.ended}")
    late = late_steps(steps, seen)
    if late:
        worst = max(late, key=lambda x: x[1])
        lines.append(
            f"  started later than planned by over {LATE_SUPPLY} supply or {LATE_S:g} s: "
            f"{len(late)} step(s), the most step {worst[0].index + 1} {worst[0].item} "
            f"({worst[2]}); not a failure, but look at the timings"
        )
    lines.append("  step  planned  item                            started        note")
    for s in steps:
        lines.append("  " + row(s, seen))
    return not missing, lines


def late_steps(steps: tuple[BuildStep, ...], seen: Seen) -> list[tuple[BuildStep, float, str]]:
    """(step, how late as a share of the limit, the words) of the steps started later than
    planned by over LATE_SUPPLY supply or LATE_S seconds (the copilot's steps aside)."""
    out = []
    for s in steps:
        if s.index not in seen.started or s.index in seen.copilot | seen.off_map:
            continue
        t, supply = seen.started[s.index]
        if s.supply is not None and supply - s.supply > LATE_SUPPLY:
            out.append((s, (supply - s.supply) / LATE_SUPPLY, f"{supply - s.supply:+d} supply"))
        elif s.time_s is not None and t - s.time_s > LATE_S:
            out.append((s, (t - s.time_s) / LATE_S, f"{t - s.time_s:+.0f} s"))
    return out


def why_not(step: BuildStep, seen: Seen) -> str:
    i = step.index
    if i in seen.gave_up:
        return f"the player gave it up 60 s after it was due: {seen.gave_up[i]}"
    if i not in seen.due:
        return (
            f"it never came due: the game ended at {clock(seen.end_t)} with supply "
            f"{seen.end_supply}, the step is {step.when()} (out of time: the build is longer "
            "than one game check plays, not proven wrong)"
        )
    waiting = f" (the player: {seen.waiting})" if seen.waiting else ""
    due = seen.due[i]
    if seen.end_t - due < SETTLE_S:
        return (
            f"due at {clock(due)}, {seen.end_t - due:.0f} s before the game ended{waiting} (out "
            "of time: not proven wrong)"
        )
    return f"due at {clock(due)}, still not done at the end{waiting}"


def row(step: BuildStep, seen: Seen) -> str:
    i = step.index
    planned = step.when()
    if i in seen.off_map:
        started, note = "-", "not on this map"
    elif i in seen.copilot and i in seen.done:
        started, note = "-", "the copilot's"
    elif i in seen.started and i in seen.done:
        t, supply = seen.started[i]
        started = f"{clock(t)} @{supply}"
        if step.supply is not None:
            note = f"{supply - step.supply:+d} supply"
        else:
            note = f"{t - (step.time_s or 0):+.0f} s"
    else:
        started = "not done"
        note = "given up" if i in seen.gave_up else ("never due" if i not in seen.due else "open")
    return f"{i + 1:4}  {planned:>7}  {step.item:30}  {started:13}  {note}"


def data_differences(build: BuildOrder, facts: GameFacts | None) -> list[str]:
    """The build's units (steps, army mixes, their requirements' chains) whose tech requirement
    or add-on this SC2's game data gives otherwise than burnysc2's tables."""
    from copilot.coach.requirements import all_names, needs, static_needs

    if facts is None:
        return []
    items = {s.item for s in build.steps if s.kind == "unit"}
    items |= {u for u, _ in build.army} | {u for _, mix in build.armies for u, _ in mix}
    items |= all_names(items)
    out = []
    for item in sorted(i for i in items if i in facts.requires or i in facts.attached):
        ours, game = static_needs(item), needs(item, facts)
        for what, a, b in (
            ("tech requirement", ours.building, game.building),
            ("add-on", ours.addon, game.addon),
        ):
            if a != b:
                out.append(f"{item} {what}: burnysc2 {a or 'none'}, this SC2 {b or 'none'}")
    return out


# ---------------------------------------------------------------- running it


def game_config(
    cfg: Config,
    build: BuildOrder,
    vs: str | None = None,
    difficulty: str = DIFFICULTY,
    map_name: str = MAP,
) -> Config:
    """The game the check plays: the build's race and the build, against `vs` (the build's
    first opponent race when not given) at `difficulty`, on `map_name`. The command gives only
    `vs` (and the seed): one game every contributor plays alike; a harder test is simtest's."""
    opponent = vs or build.vs[0]
    return with_overrides(
        cfg,
        {
            "game": {
                "race": build.race,
                "mode": "1v1",
                "map": map_name,
                "opponent": {"race": opponent, "difficulty": difficulty},
            },
            "coach": {"build": build.path, "chat_next": False},
        },
    )


def run_build_game(cfg: Config, build: BuildOrder, seed: int | None = None) -> int:
    """0: PASS; 1: FAIL or a game error."""
    sim = load_simtest()
    seed = sim.seed if seed is None else seed
    player = BuildGamePlayer(PROFILE, seed, GAME_MINUTES * 60.0)
    g = cfg.game
    print(
        f"[builds --game] {build.key} ({build.race}) vs {g.opponent.race} {g.opponent.difficulty} "
        f"on {g.map}, profile {PROFILE}, seed {seed}, fast; at most {cfg.limits.max_wall_s:g} s",
        flush=True,
    )
    began = time.monotonic()
    with wall_limit(cfg.limits.max_wall_s, "builds --check --game"):
        outcome = run_copilot_game(
            cfg,
            realtime=False,
            run_prefix=f"buildgame-{build.key}",
            scenario=player,
            game_time_limit=int(GAME_MINUTES * 60) + 1,
            random_seed=seed,
        )
    wall_s = time.monotonic() - began  # SC2's start and end too
    if not player.seen.ended:  # the game ended by itself: the computer beaten (or us)
        player.seen.ended = f"the game ended by itself ({outcome.result or outcome.error})"
    results = player.report(outcome.error, outcome.summary)
    passed, lines = verdict(build.steps, player.seen)
    differences = data_differences(build, player.facts)
    report: dict[str, Any] = {
        "build": build.key,
        "race": build.race,
        "path": build.path,
        "passed": passed and not outcome.error,
        "error": outcome.error,
        "wall_s": round(wall_s, 1),
        "game_s": round(outcome.game_seconds, 1),
        "lines": lines,
        "data_differences": differences,
        "seen": {
            "started": {str(k): v for k, v in sorted(player.seen.started.items())},
            "due": {str(k): v for k, v in sorted(player.seen.due.items())},
            "gave_up": {str(k): v for k, v in sorted(player.seen.gave_up.items())},
            "done": sorted(player.seen.done),
            "copilot": sorted(player.seen.copilot),
            "off_map": sorted(player.seen.off_map),
            "ended": player.seen.ended,
        },
    }
    write_json(outcome.run_dir / "simtest.json", results)
    write_json(outcome.run_dir / "buildgame.json", report)
    print(f"\n[builds --game] {build.key}:", flush=True)
    for line in lines:
        print(line)
    if differences:
        print("  this SC2's game data differs from burnysc2's tables (the offline check's):")
        for d in differences:
            print(f"    {d}")
    if outcome.error:
        print(f"  game error: {outcome.error}")
    print(
        f"  wall {wall_s:.0f} s; details: {outcome.run_dir / 'buildgame.json'}",
        flush=True,
    )
    return 0 if report["passed"] else 1
