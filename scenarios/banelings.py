"""banelings: 10 marines vs 4 charging banelings (section 10, gate G1).

One game, several trials in a row at the same spot. Each trial:
  1. set the baneling_split switch for this trial, spawn 10 marines (they stay idle: no human)
  2. after `settle_s`, spawn 4 enemy banelings `gap` away and attack-move them at the marines'
     centroid (re-sent every RETARGET_LOOPS, since the Computer AI may also move them)
  3. when every baneling is gone (or every marine is dead) wait RESOLVE_S, count the marines
     still alive, then debug-kill what is left
With --compare the trials alternate on, off, on, off... so drift over the game hits both groups
alike. Pass: mean survivors with the behavior on beat the control by at least MIN_GAIN.

The spawn distance decides whether the banelings reach the marines at all. The default is 4.0,
the trigger range: they hit, and the gate measures what the split saves (Steven's choice for G1,
2026-11-22). From 6.0 on, ten idle marines shoot most of them down first and the split shows no
measurable effect. `--gap` overrides it (docs/progress.md, Phase 1 gate G1, deviation 34).

No human plays, so every human override in a trial is a false positive of the IntentDetector;
the summary counts them. `--drill` is the exception: a realtime version near the human's base
for the manual G1 check (docs/manual-test.md), where overrides are the point.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal, cast

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BEHAVIOR = "baneling_split"
MARINES = 10
BANELINGS = 4
# Spawn distance from the marines; = trigger_range (4.0). Marine range is 5. Steven chose 4 for G1.
DEFAULT_GAP = 4.0
RESOLVE_S = 1.5
RETARGET_LOOPS = 8
MIN_GAIN = 2.0  # marines; "clearly better than the control" made concrete
DRILL_BASE_OFFSET = 12.0  # drill arena: this far from the start location toward the map center
BANNER_POS = (0.01, 0.06)
BANNER_GAP = 0.035


@dataclass(frozen=True)
class Setup:
    gap: float = DEFAULT_GAP
    settle_s: float = 1.5  # marines on the field before the banelings come
    timeout_s: float = 12.0
    cleanup_s: float = 1.0
    drill: bool = False  # realtime, near the human's base, with on-screen instructions

    @classmethod
    def for_drill(cls, gap: float) -> Setup:
        return cls(gap=gap, settle_s=8.0, timeout_s=15.0, cleanup_s=4.0, drill=True)

    @property
    def seconds_per_trial(self) -> float:
        return self.settle_s + self.timeout_s + RESOLVE_S + self.cleanup_s + 2


@dataclass
class Trial:
    index: int
    split_on: bool
    marines: list[int] = field(default_factory=list)
    banelings_seen: list[int] = field(default_factory=list)
    survivors: int | None = None
    leases: int = 0
    human_overrides: int = 0
    timed_out: bool = False
    start_time: float = 0.0
    fight_seconds: float = 0.0
    drill_task: str = ""  # drill only: watch / single / group
    group_orders_kept: int = 0


def find_pathable(bot: CopilotBot, near: Point2, max_radius: int = 12) -> Point2:
    """The pathable grid point closest to `near` (rings of growing radius)."""
    if bot.in_pathing_grid(near):
        return near
    for r in range(1, max_radius + 1):
        for i in range(16):
            a = 2 * math.pi * i / 16
            p = Point2((near.x + r * math.cos(a), near.y + r * math.sin(a)))
            if bot.in_map_bounds(p) and bot.in_pathing_grid(p):
                return p
    raise RuntimeError(f"no pathable ground within {max_radius} of {near}")


# The gate runs (no `toward`) were measured with this order: +x, then -x (taken on Simple64).
SPAWN_DIRECTIONS_DEG = (0, 180, 90, 270, 45, 135, 225, 315)
# The drill fans out from `toward` (the map center) so banelings do not come from the base side.
TOWARD_DIRECTIONS_DEG = (0, 45, -45, 90, -90, 135, -135, 180)


def spawn_spot(bot: CopilotBot, center: Point2, gap: float, toward: Point2 | None = None) -> Point2:
    """A point exactly `gap` from center with pathable ground all the way between, so the
    banelings charge straight in (a nudged or walled-off spot changes the test: the first runs'
    "6.0" was really 7.0). Directions are tried from `toward` (or +x) round the compass."""
    base = 0.0
    if toward is not None and toward.distance_to(center) > 0.5:
        base = math.degrees(math.atan2(toward.y - center.y, toward.x - center.x))
    steps = max(2, int(gap / 0.5))
    directions = TOWARD_DIRECTIONS_DEG if toward is not None else SPAWN_DIRECTIONS_DEG
    for offset in directions:
        a = math.radians(base + offset)
        spot = Point2((center.x + gap * math.cos(a), center.y + gap * math.sin(a)))
        line = [
            Point2(
                (
                    center.x + (spot.x - center.x) * i / steps,
                    center.y + (spot.y - center.y) * i / steps,
                )
            )
            for i in range(steps + 1)
        ]
        if all(bot.in_map_bounds(p) and bot.in_pathing_grid(p) for p in line):
            return spot
    raise RuntimeError(f"no open straight line of length {gap} from {center}")


def player(player_id: int) -> Literal[1, 2]:
    """debug_create_unit's owner argument (a 1v1 game has players 1 and 2)."""
    if player_id not in (1, 2):
        raise ValueError(f"player id {player_id} in a 1v1 game")
    return cast(Literal[1, 2], player_id)


def mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


# Drill waves in pairs: watch the copilot, take one marine back, give the whole group an order.
DRILL_TASKS = ("watch", "single", "group")
DRILL_TEXT: dict[str, dict[str, list[str]]] = {
    "watch": {
        "settle": ["This wave: hands OFF, just watch.", "Banelings come in a few seconds."],
        "fight": [
            "Watch: circled (AI-split) marines dodge and spread,",
            "then the circles vanish on their own.",
        ],
    },
    "single": {
        "settle": [
            "This wave: take ONE marine back.",
            "When circles show: click ONE circled marine, right-click away.",
        ],
        "fight": [
            "Click ONE circled marine, then right-click away:",
            "its circle must vanish at once (yours for 3 s).",
        ],
    },
    "group": {
        "settle": [
            "This wave: box-select ALL marines now and wait.",
            "When circles show: right-click or A-move the whole group.",
        ],
        "fight": [
            "Right-click or A-move ALL marines now:",
            "circles stay briefly, then they follow your order.",
        ],
    },
}
DRILL_CLEANUP = ["Next wave soon."]


def drill_task(index: int) -> str:
    """Waves 1-2 watch, 3-4 single, 5-6 group, then round again."""
    return DRILL_TASKS[(index // 2) % len(DRILL_TASKS)]


def drill_lines(phase: str, index: int, waves: int) -> list[str]:
    """On-screen drill text (ASCII only, S4) for wave `index` (0-based) in `phase`."""
    task = DRILL_TEXT[drill_task(index)]
    body = DRILL_CLEANUP if phase == "cleanup" else task.get(phase, [])
    return [f"DRILL wave {index + 1}/{waves}", *body] if body else []


class BanelingsScenario:
    def __init__(self, plan: list[bool], setup: Setup | None = None) -> None:
        self.plan = plan
        self.setup = setup or Setup()
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.resolving_since: float | None = None
        self.center = Point2((0, 0))
        self.bane_spot = Point2((0, 0))
        self.known_marines: set[int] = set()
        self.finished = False
        self._baseline = (0, 0, 0)
        self._last_retarget = -RETARGET_LOOPS

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        if self.setup.drill:
            anchor = bot.start_location.towards(bot.game_info.map_center, DRILL_BASE_OFFSET)
        else:
            anchor = bot.game_info.map_center
        self.center = find_pathable(bot, anchor)
        toward = bot.game_info.map_center if self.setup.drill else None
        self.bane_spot = spawn_spot(bot, self.center, self.setup.gap, toward)
        bot.telemetry.emit(
            "scenario_start",
            scenario="banelings",
            plan=self.plan,
            setup=asdict(self.setup),
            center=tuple(self.center),
            bane_spot=tuple(self.bane_spot),
            spawn_distance=round(self.center.distance_to(self.bane_spot), 2),
        )
        print(
            f"[banelings] marines at {tuple(self.center)}, banelings at "
            f"{tuple(round(c, 2) for c in self.bane_spot)} "
            f"({self.center.distance_to(self.bane_spot):.2f} away)",
            flush=True,
        )

    def _counts(self, bot: CopilotBot) -> tuple[int, int, int]:
        stats = bot.copilot.stats
        return (
            stats.acquires[BEHAVIOR],
            stats.releases[BEHAVIOR]["human_override"],
            stats.group_orders_kept,
        )

    def _trial_marines(self, bot: CopilotBot, trial: Trial) -> list[int]:
        alive = {u.tag for u in bot.units(UnitTypeId.MARINE)}
        return [t for t in trial.marines if t in alive]

    def _banner(self, bot: CopilotBot) -> None:
        if not self.trials:
            return
        lines = drill_lines(self.phase, len(self.trials) - 1, len(self.plan))
        for i, line in enumerate(lines):
            pos = (BANNER_POS[0], BANNER_POS[1] + BANNER_GAP * i)
            shadow = (pos[0] + 0.0012, pos[1] + 0.0016)
            bot.client.debug_text_screen(line, shadow, color=(0, 0, 0), size=18)
            bot.client.debug_text_screen(line, pos, color=(255, 255, 0), size=18)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.setup.drill:
            self._banner(bot)
        t = bot.time
        if self.phase == "setup":
            index = len(self.trials)
            trial = Trial(index=index, split_on=self.plan[index], start_time=round(t, 2))
            if self.setup.drill:
                trial.drill_task = drill_task(index)
            self.trials.append(trial)
            bot.copilot.queue_switch(BEHAVIOR, trial.split_on)
            self.known_marines = {u.tag for u in bot.units(UnitTypeId.MARINE)}
            await bot.client.debug_create_unit(
                [(UnitTypeId.MARINE, MARINES, self.center, player(bot.player_id))]
            )
            if self.setup.drill:
                await bot.client.move_camera(self.center)
            task = f" - {trial.drill_task}" if trial.drill_task else ""
            print(
                f"[banelings] trial {index + 1}/{len(self.plan)}: split "
                f"{'ON' if trial.split_on else 'off'}{task}",
                flush=True,
            )
            self.phase, self.since = "settle", t
            return

        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.marines:
                trial.marines = sorted(
                    u.tag for u in bot.units(UnitTypeId.MARINE) if u.tag not in self.known_marines
                )
            if t - self.since >= self.setup.settle_s and trial.marines:
                await bot.client.debug_create_unit(
                    [(UnitTypeId.BANELING, BANELINGS, self.bane_spot, player(3 - bot.player_id))]
                )
                self._baseline = self._counts(bot)
                self.resolving_since = None
                self.phase, self.since = "fight", t
            return

        if self.phase == "fight":
            banes = bot.enemy_units(UnitTypeId.BANELING)
            for b in banes:
                if b.tag not in trial.banelings_seen:
                    trial.banelings_seen.append(b.tag)
            marines = [u for u in bot.units(UnitTypeId.MARINE) if u.tag in set(trial.marines)]
            loop = bot.state.game_loop
            if banes and marines and loop - self._last_retarget >= RETARGET_LOOPS:
                centroid = Point2.center([m.position for m in marines])
                for b in banes:
                    b.attack(centroid)  # the opponent's unit, under debug_control_enemy
                self._last_retarget = loop
            over = (trial.banelings_seen and not banes) or not marines
            if over and self.resolving_since is None:
                self.resolving_since = t
            timed_out = t - self.since > self.setup.timeout_s
            resolved = self.resolving_since is not None and t - self.resolving_since >= RESOLVE_S
            if timed_out or resolved:
                await self._finish_trial(bot, trial, timed_out)
            return

        if self.phase == "cleanup" and t - self.since >= self.setup.cleanup_s:
            if len(self.trials) < len(self.plan):
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(BEHAVIOR, True)
                await bot.client.leave()

    async def _finish_trial(self, bot: CopilotBot, trial: Trial, timed_out: bool) -> None:
        survivors = self._trial_marines(bot, trial)
        acquires, overrides, kept = self._counts(bot)
        trial.survivors = len(survivors)
        trial.leases = acquires - self._baseline[0]
        trial.human_overrides = overrides - self._baseline[1]
        trial.group_orders_kept = kept - self._baseline[2]
        trial.timed_out = timed_out
        trial.fight_seconds = round(bot.time - self.since, 2)
        bot.telemetry.emit("trial", **asdict(trial))
        print(
            f"[banelings]   survivors {trial.survivors}/{MARINES}, leases {trial.leases}, "
            f"human overrides {trial.human_overrides}, group orders kept {trial.group_orders_kept}"
            + (", TIMED OUT" if timed_out else ""),
            flush=True,
        )
        leftovers = {u.tag for u in bot.units(UnitTypeId.MARINE) if u.tag in set(trial.marines)}
        leftovers |= {u.tag for u in bot.enemy_units(UnitTypeId.BANELING)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.survivors is not None]
        on = [t.survivors for t in done if t.split_on and t.survivors is not None]
        off = [t.survivors for t in done if not t.split_on and t.survivors is not None]
        mean_on, mean_off = mean(on), mean(off)
        gain = None
        if mean_on is not None and mean_off is not None:
            gain = round(mean_on - mean_off, 2)
        compare = any(self.plan) and not all(self.plan)
        complete = len(done) == len(self.plan)
        overrides = sum(t.human_overrides for t in done)
        if not complete:
            verdict = "FAIL (not every trial finished)"
        elif self.setup.drill:
            verdict = "DRILL (judged by the human: see docs/manual-test.md)"
        elif not compare:
            verdict = "RAN (no control group; use --compare for the gate)"
        elif gain is not None and gain >= MIN_GAIN:
            verdict = "PASS"
        else:
            verdict = "FAIL"
        return {
            "scenario": "banelings",
            "setup": asdict(self.setup),
            "center": tuple(self.center),
            "bane_spot": tuple(self.bane_spot),
            "spawn_distance": round(self.center.distance_to(self.bane_spot), 2),
            "trials_planned": len(self.plan),
            "trials_done": len(done),
            "survivors_on": on,
            "survivors_off": off,
            "mean_survivors_on": mean_on,
            "mean_survivors_off": mean_off,
            "gain": gain,
            "min_gain": MIN_GAIN,
            # Without a human every override is a detector false positive; in a drill they are
            # the human taking marines back.
            "human_overrides": overrides,
            "false_human_overrides": None if self.setup.drill else overrides,
            "timed_out_trials": sum(1 for t in done if t.timed_out),
            "verdict": verdict,
            "trials": [asdict(t) for t in self.trials],
        }


def run(
    cfg: Config, *, compare: bool, trials: int, gap: float | None = None, drill: bool = False
) -> int:
    gap = DEFAULT_GAP if gap is None else gap
    if drill:
        setup = Setup.for_drill(gap)
        plan = [True] * trials
    else:
        setup = Setup(gap=gap)
        plan = [True, False] * trials if compare else [True] * trials
    # A passive opponent keeps the field empty; the fight is all debug-spawned.
    cfg = with_overrides(cfg, {"game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}})
    scenario = BanelingsScenario(plan, setup)
    outcome = run_copilot_game(
        cfg,
        realtime=drill,
        run_prefix="drill-banelings" if drill else "scenario-banelings",
        scenario=scenario,
        game_time_limit=int(30 + setup.seconds_per_trial * len(plan)),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[banelings] result (gap {gap})")
    keys = ["survivors_on", "survivors_off", "mean_survivors_on", "mean_survivors_off", "gain"]
    keys += ["human_overrides" if drill else "false_human_overrides", "timed_out_trials"]
    for key in [*keys, "verdict"]:
        print(f"  {key}: {results[key]}")
    if not drill and results["false_human_overrides"]:
        print("  WARNING: no human played; every human override is a detector false positive")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"].startswith("FAIL") else 0
