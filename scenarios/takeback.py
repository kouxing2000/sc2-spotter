"""The take-back drills, unattended, with the synthetic human (deviation 72; scenarios cocontrol,
protoss_cocontrol, zerg_cocontrol): one rig, each race's lease and checks as hooks (the code
audit's second batch, 2026-11-27: the three were one file each, 366, 356 and 418 lines).

A race's copilot holds a lease on one of its units (TakebackDrill.holder): Terran auto_repair's
SCV repairing the command center, Protoss auto_supply's probe walking to place a pylon, Zerg
auto_inject's queen walking to inject. While it runs, the synthetic human
(scenarios/synthetic_human.py) does one thing per trial:

  single    takes the unit back (`take_back`: a right-click onto minerals, a move). The lease
            must end at once (a human_override within RELEASE_STEPS steps of the order), the
            unit stay in HUMAN_COOLDOWN for lease.human_cooldown_s (3 s, within
            COOLDOWN_SLACK_S), and nothing may lease it before.
  group     moves the unit and two others (`group_others`) at once (>= lease.group_order_min_units,
            3): his, as an order to one unit (Steven, 2026-12-17, "Right-click gives back";
            deviation 355). single's checks, and the take-back is a group one
            (group_order_takebacks +1), no lease kept.
  amove     attack-moves the unit and the two others to the same point (an a-move on the ground,
            the one group order that keeps a lease). The lease must stay, the bot re-send its
            order, and when the lease ends the unit must head for the human's point (the race's
            `check_task`; `restore`: the rig watches for that after the check)
  select    selection only (UI): select army, recall group 2 (auto_group's), select idle workers.
            No override, no group order.
  the race's fourth task (`fourth`):
  unleased  (Terran, Protoss) moves a miner nobody leases. No lease may change for it, and it
            must not be leased for idle_worker's min_human_quiet_ms (5 s; rule 4).
  larva     (Zerg: zerg_cocontrol.py) a larva morphed by hand pauses auto_worker.

A trial, as the rig runs it: `start_trial` (the race readies the lease: damage the command
center, remove the last pylon, send the queen back out) -> wait_lease (until `holder` has a
lease that began in the trial, at most `lease_wait_s`) -> act (after `act_after_s`) -> check
(every step `_watch`; after `check_s[task]` the checks) -> restore (amove, `restore`: the lease
ends within `lease_end_wait_s`, then the unit heads for the point within HEADING_WAIT_S) -> end
(`wait_lease_end`: until no lease holds the unit, at most END_WAIT_S) -> settle (SETTLE_S, the
cooldowns clear) -> the next trial. Each trial reports the counters (human overrides, group
orders kept, group take-backs, the bot's re-sends, superseded human commands; the race's
`extra_counters`) as deltas over the trial.

Each race's run turns lease.takeback_backoff off: single and group take the same unit back
within takeback_window_s, and the second cooldown would be 6 s (deviation 171, its own tests).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.lease.models import TagState
from copilot.runner import run_copilot_game, write_json
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import first_target_point, order_ids

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.runner import GameOutcome

TASKS = ("single", "group", "amove", "select")  # and the race's fourth
TAKEN = ("single", "group")  # tasks that take the unit back: the shared checks
NO_BACKOFF = {"lease": {"takeback_backoff": False}}  # the module docstring
RELEASE_STEPS = 3  # the order's echo comes back the next step; a little slack
COOLDOWN_SLACK_S = 0.3
SETTLE_S = 3.5  # cooldowns clear before the next trial
END_WAIT_S = 5.0  # wait_lease_end: at most this for the lease to end after the trial
HEADING_NEAR = 1.5  # a move this close to the human's point: the group a-move is back
HEADING = (AbilityId.MOVE_MOVE.value, AbilityId.ATTACK_ATTACK.value)  # its order (a restore)
ARRIVED = 2.5  # ... or the unit is this close to it
HEADING_WAIT_S = 2.5  # restore: after the lease ends, at most this for the unit to head there
LOOPS_PER_S = 22.4


@dataclass
class Trial:
    index: int
    task: str
    ok: bool = False
    unit: int | None = None  # the leased unit (the SCV, the probe, the queen)
    others: list[int] = field(default_factory=list)  # the other units the human ordered
    order_loop: int | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    values: dict[str, Any] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)  # deltas over the trial
    notes: list[str] = field(default_factory=list)


class TakebackDrill:
    """The rig (the module docstring); a race's drill sets the class fields and the hooks."""

    name: ClassVar[str]
    behavior: ClassVar[str]  # whose lease the human takes back
    lease: ClassVar[str]  # its word in the notes: "repair", "pylon", "inject"
    fourth: ClassVar[str] = "unleased"
    word: ClassVar[str] = "unit"  # unleased's check names: ordered_a_free_<word>, ...
    gather: ClassVar[AbilityId | None] = None  # a miner's order (unleased, group_others)
    lease_wait_s: ClassVar[float]
    act_after_s: ClassVar[float]
    check_s: ClassVar[dict[str, float]]
    point_offset: ClassVar[float]  # the human's point: from the start toward the map's middle
    restore: ClassVar[bool] = False  # amove: watch the restore after the check
    lease_end_wait_s: ClassVar[float] = END_WAIT_S
    not_ended_note: ClassVar[str] = ""
    wait_lease_end: ClassVar[bool] = False  # after a trial: until no lease holds the unit

    def __init__(self, cycles: int) -> None:
        tasks = (*TASKS, self.fourth)
        self.plan = [tasks[i % len(tasks)] for i in range(cycles * len(tasks))]
        self.trials: list[Trial] = []
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.point = Point2((0, 0))
        self._base: dict[str, int] = {}
        self._steps = 0
        self._release_loop: int | None = None
        self._release_time: float | None = None  # when the lease went (during the check)
        self._cooldown_end_loop: int | None = None
        self._leased_early = False
        self._lease_end_time: float | None = None  # restore: when the lease ended
        self._trial_loop = -1  # a trial takes only a lease that began after it

    # ------------------------------------------------------------ the race's hooks

    def holder(self, bot: CopilotBot, since_loop: int = -1) -> int | None:
        """The unit on the race's lease (one that began at or after `since_loop`)."""
        raise NotImplementedError

    def still_leased(self, bot: CopilotBot, tag: int) -> bool:
        """restore: the lease still holds the unit (any lease, by default)."""
        return tag in bot.copilot.manager.leases

    def extra_counters(self, bot: CopilotBot) -> dict[str, int]:
        return {}

    async def setup(self, bot: CopilotBot) -> None:
        """At the game's start, after the human is made: the race's units and money."""

    async def ready(self, bot: CopilotBot, t: float) -> bool:
        """Every step from the start until True: the first trial begins."""
        return True

    async def start_trial(self, bot: CopilotBot, trial: Trial) -> str:
        """The race readies the lease; returns the trial's first phase (wait_lease)."""
        return "wait_lease"

    async def before_next(self, bot: CopilotBot) -> None:
        """Before each trial and after the last (Protoss: the last trial's pylon goes)."""

    def lease_started(self, bot: CopilotBot) -> None:
        """The trial's lease began (Zerg: its counters from here)."""

    async def take_back(self, bot: CopilotBot, tag: int) -> None:
        """single: the human takes the unit back."""
        raise NotImplementedError

    def group_others(self, bot: CopilotBot, tag: int) -> list[int]:
        """group, amove: the two units ordered with it (two miners by default)."""
        return self.miners(bot, {tag})[:2]

    async def act_other(self, bot: CopilotBot, trial: Trial) -> bool:
        """The fourth task's act when it is not unleased; True: handled."""
        return False

    def watch_more(self, bot: CopilotBot, trial: Trial) -> None:
        """Every step of the check, after the shared watch."""

    def measure(self, bot: CopilotBot, trial: Trial) -> None:
        """At the check, before every task's checks (Protoss: was the pylon placed)."""

    async def check_task(self, bot: CopilotBot, trial: Trial, delta: dict[str, int]) -> None:
        """The checks of amove, select and unleased (single's and group's are shared)."""
        raise NotImplementedError

    async def checked(self, bot: CopilotBot, trial: Trial) -> None:
        """After the checks (Terran: the command center is healed, the repair lease ends)."""

    def lease_ended(self, bot: CopilotBot, trial: Trial) -> None:
        """restore: the lease just ended (Zerg: did the inject land)."""

    async def trial_ended(self, bot: CopilotBot, trial: Trial) -> None:
        """At the trial's end (Terran, Protoss: the ordered units back to mining)."""

    async def other_phase(self, bot: CopilotBot, trial: Trial) -> None:
        """A phase of the race's own (Zerg: larva)."""

    # ------------------------------------------------------------ helpers

    def counters(self, bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "human_overrides": stats.releases[self.behavior]["human_override"],
            "group_orders_kept": stats.group_orders_kept,
            "group_order_takebacks": stats.group_order_takebacks,
            "group_order_reasserts": stats.group_order_reasserts,
            "superseded": stats.superseded,
            **self.extra_counters(bot),
        }

    def delta(self, bot: CopilotBot) -> dict[str, int]:
        return {k: v - self._base[k] for k, v in self.counters(bot).items()}

    def miners(self, bot: CopilotBot, exclude: set[int]) -> list[int]:
        """Workers nobody leases, mining (their first order the race's gather)."""
        leased = set(bot.copilot.manager.leases)
        gather = self.gather.value if self.gather is not None else -1
        out = [
            w.tag
            for w in bot.workers
            if w.tag not in exclude and w.tag not in leased and order_ids(w)[:1] == [gather]
        ]
        return sorted(out)

    async def back_to_mining(self, bot: CopilotBot, trial: Trial) -> None:
        """The human sends the units he ordered back to mining."""
        ordered = [t for t in (trial.unit, *trial.others) if t is not None]
        if ordered and self.human is not None and bot.townhalls and bot.mineral_field:
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await self.human.right_click(ordered, mineral.tag)

    def heading(self, bot: CopilotBot, tag: int | None) -> bool:
        """The unit is moving to the human's point, or there."""
        unit = bot.units.find_by_tag(tag) if tag is not None else None
        if unit is None:
            return False
        target = first_target_point(unit)
        first = order_ids(unit)[:1]
        moving = bool(first) and first[0] in HEADING  # a move or an a-move (the restore)
        if moving and target is not None and target.distance_to(self.point) < HEADING_NEAR:
            return True
        return unit.distance_to(self.point) < ARRIVED

    def kept_by_lease(self, bot: CopilotBot, trial: Trial) -> bool:
        return trial.unit is not None and trial.unit in bot.copilot.manager.leases

    def unleased_checks(self, bot: CopilotBot, trial: Trial, kept: dict[str, bool]) -> None:
        """unleased: a free miner was ordered and left alone, seen as the human's; `kept`: the
        race's checks that the lease stayed."""
        c, other = trial.checks, trial.others[0] if trial.others else None
        c[f"ordered_a_free_{self.word}"] = other is not None
        c.update(kept)
        c[f"free_{self.word}_left_alone"] = not trial.values.get("other_leased", False)
        manager = bot.copilot.manager
        seen = manager.last_human_loop.get(other, -1) if other is not None else -1
        c["seen_as_human"] = trial.order_loop is not None and seen >= trial.order_loop

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        self.point = bot.start_location.towards(bot.game_info.map_center, self.point_offset)
        await self.setup(bot)
        bot.telemetry.emit("scenario_start", scenario=self.name, tasks=self.plan)
        self.since = bot.time

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            if await self.ready(bot, t):
                await self._next_trial(bot)
            return
        trial = self.trials[-1]
        if self.phase == "wait_lease":
            tag = self.holder(bot, self._trial_loop)
            if tag is not None:
                trial.unit = tag
                self.lease_started(bot)
                self.phase, self.since = "act", t
            elif t - self.since > self.lease_wait_s:
                trial.notes.append(f"no {self.lease} lease started")
                await self._end_trial(bot, trial)
        elif self.phase == "act":
            if t - self.since >= self.act_after_s:
                await self._act(bot, trial)
        elif self.phase == "check":
            self._watch(bot, trial)
            if t - self.since >= self.check_s[trial.task]:
                await self._check(bot, trial)
        elif self.phase == "restore":
            await self._watch_restore(bot, trial)
        elif self.phase == "end":
            if self.holder(bot) is None or t - self.since > END_WAIT_S:
                self.phase, self.since = "settle", t
        elif self.phase == "settle":
            if t - self.since >= SETTLE_S:
                await self._next_trial(bot)
        else:
            await self.other_phase(bot, trial)

    async def _next_trial(self, bot: CopilotBot) -> None:
        await self.before_next(bot)
        if len(self.trials) >= len(self.plan):
            self.finished = True
            await bot.client.leave()
            return
        trial = Trial(len(self.trials) + 1, self.plan[len(self.trials)])
        self.trials.append(trial)
        self._base = self.counters(bot)
        self._steps = 0
        self._release_loop = self._cooldown_end_loop = None
        self._release_time = self._lease_end_time = None
        self._leased_early = False
        self._trial_loop = bot.state.game_loop
        print(f"[{self.name}] trial {trial.index}: {trial.task}", flush=True)
        self.phase = await self.start_trial(bot, trial)
        self.since = bot.time

    async def _act(self, bot: CopilotBot, trial: Trial) -> None:
        human = self.human
        assert human is not None
        if trial.task not in TASKS and await self.act_other(bot, trial):
            return
        tag = trial.unit
        if tag is None or self.holder(bot) != tag:
            trial.notes.append(f"the {self.lease} lease ended before the human acted")
            await self._end_trial(bot, trial)
            return
        trial.order_loop = bot.state.game_loop
        if trial.task == "single":
            await self.take_back(bot, tag)
        elif trial.task == "group":  # a group move: his at once (deviation 355)
            trial.others = self.group_others(bot, tag)
            await human.move([tag, *trial.others], self.point)
        elif trial.task == "amove":  # a group a-move on the ground: the lease keeps helping
            trial.others = self.group_others(bot, tag)
            await human.order([tag, *trial.others], AbilityId.ATTACK_ATTACK, self.point)
        elif trial.task == "select":
            await human.select_army()
            await human.recall_group(bot.cfg.auto_group.group)
            await human.select_idle_worker()
        else:  # unleased
            trial.others = self.miners(bot, {tag})[:1]
            far = bot.start_location.towards(bot.game_info.map_center, -self.point_offset)
            await human.move(trial.others, far)
        self.phase, self.since = "check", bot.time

    def _watch(self, bot: CopilotBot, trial: Trial) -> None:
        """Every step of the check: when the lease went, the cooldown, leases it should not
        get."""
        manager, loop = bot.copilot.manager, bot.state.game_loop
        self._steps += 1
        tag = trial.unit
        if tag is None:
            return
        if self._release_loop is None and tag not in manager.leases:
            self._release_loop = loop
            self._release_time = bot.time
            trial.values["release_steps"] = self._steps
        if trial.task in TAKEN and self._release_loop is not None:
            cooling = manager.state(tag, loop) is TagState.HUMAN_COOLDOWN
            if cooling and tag in manager.leases:
                self._leased_early = True
            if not cooling and self._cooldown_end_loop is None:
                self._cooldown_end_loop = loop
        if trial.task == "unleased" and any(o in manager.leases for o in trial.others):
            trial.values["other_leased"] = True
        self.watch_more(bot, trial)

    async def _check(self, bot: CopilotBot, trial: Trial) -> None:
        delta = trial.counters = self.delta(bot)
        self.measure(bot, trial)
        if trial.task in TAKEN:
            self._single_checks(bot, trial, delta)
        else:
            await self.check_task(bot, trial, delta)
        if trial.task == "group":  # a group take-back, not a kept group order (355)
            trial.checks["group_take_back"] = delta["group_order_takebacks"] == 1
            trial.checks["no_group_order_kept"] = delta["group_orders_kept"] == 0
        await self.checked(bot, trial)
        if trial.task == "amove" and self.restore and trial.checks.get("lease_kept"):
            self.phase, self.since = "restore", bot.time
            return
        await self._end_trial(bot, trial)

    def _single_checks(self, bot: CopilotBot, trial: Trial, delta: dict[str, int]) -> None:
        c = trial.checks
        steps = trial.values.get("release_steps")
        c["released_at_once"] = steps is not None and steps <= RELEASE_STEPS
        c["one_override"] = delta["human_overrides"] == 1
        if self._release_loop is not None and self._cooldown_end_loop is not None:
            cooldown = (self._cooldown_end_loop - self._release_loop) / LOOPS_PER_S
            trial.values["cooldown_s"] = round(cooldown, 2)
            want = bot.copilot.cfg.lease.human_cooldown_s
            c["human_cooldown_3s"] = abs(cooldown - want) <= COOLDOWN_SLACK_S
        else:
            c["human_cooldown_3s"] = False
        c["not_leased_in_cooldown"] = not self._leased_early

    async def _watch_restore(self, bot: CopilotBot, trial: Trial) -> None:
        """amove: the lease ends (at most lease_end_wait_s), then the unit heads for the point
        (at most HEADING_WAIT_S)."""
        t, tag = bot.time, trial.unit
        if self._lease_end_time is None:
            if tag is None or not self.still_leased(bot, tag):
                self._lease_end_time = t
                self.lease_ended(bot, trial)
            elif t - self.since > self.lease_end_wait_s:
                trial.checks["group_order_restored"] = False
                trial.notes.append(self.not_ended_note)
                await self._end_trial(bot, trial)
            return
        heading = self.heading(bot, tag)
        if heading or t - self._lease_end_time > HEADING_WAIT_S:
            trial.checks["group_order_restored"] = heading
            trial.values["restored_after_s"] = round(t - self._lease_end_time, 2)
            await self._end_trial(bot, trial)

    async def _end_trial(self, bot: CopilotBot, trial: Trial) -> None:
        if not trial.counters:
            trial.counters = self.delta(bot)
        trial.ok = bool(trial.checks) and all(trial.checks.values()) and not trial.notes
        await self.trial_ended(bot, trial)
        failed = [k for k, v in trial.checks.items() if not v] + trial.notes
        c = trial.counters
        print(
            f"[{self.name}] trial {trial.index} {trial.task}: {'PASS' if trial.ok else 'FAIL'}"
            f" {failed or ''} human overrides {c['human_overrides']}, group orders kept "
            f"{c['group_orders_kept']}, group take-backs {c['group_order_takebacks']}, "
            f"bot re-sends {c['group_order_reasserts']}, "
            f"superseded {c['superseded']} {trial.values}",
            flush=True,
        )
        self.phase = "end" if self.wait_lease_end else "settle"
        self.since = bot.time

    def results(self) -> dict[str, Any]:
        done = len(self.trials) == len(self.plan)
        ok = done and all(t.ok for t in self.trials)
        return {
            "scenario": self.name,
            "verdict": "PASS" if ok else "FAIL",
            "trials_planned": len(self.plan),
            "trials_done": len(self.trials),
            "trials": [asdict(t) for t in self.trials],
            "synthetic_human": self.human.sent if self.human is not None else [],
        }


def run_drill(
    cfg: Config,
    drill: TakebackDrill,
    overrides: dict[str, Any],
    game_time_limit: int,
    extra: dict[str, Any] | None = None,
) -> int:
    """One game of the drill's trials, not realtime; scenario.json, the exit code. `extra`:
    a field of the game's summary to report beside the verdict ({"ledger": "ledger"})."""
    outcome: GameOutcome = run_copilot_game(
        with_overrides(cfg, overrides),
        realtime=False,
        run_prefix=f"scenario-{drill.name}",
        scenario=drill,
        game_time_limit=game_time_limit,
    )
    results = drill.results()
    results["game_error"] = outcome.error
    shown = ""
    for key, field_name in (extra or {}).items():
        results[key] = outcome.summary.get(field_name)
        shown += f"  {key}: {results[key]}"
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{drill.name}] result: {results['verdict']}{shown}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
