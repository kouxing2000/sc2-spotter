"""copilot simtest: a simulated player who does only what is not the copilot's job (Steven,
2026-11-24: "我们能不能有一种比较聪明的方式, 模拟一个玩家只做 Copilot 以外的事情? 这样的话,
我们的测试会更有效率一点, 不需要每次都等我"; deviation 165). Fast, unattended, against the
Computer; the test rig (scenarios/), never imported by the copilot.

What it plays (scenarios/sim_races.py's hands, through the synthetic human: the copilot takes
it for the human):
  - the build (any builds/<race>/*.yaml, the coach's): each step once it is due (as the coach
    says it: within supply_ahead or time_ahead_s) and the player has reacted; it saves for it
    (no army meanwhile) until step_give_up_s, then skips it. A step the copilot makes (the
    supply building while auto_supply is on auto; a queen while auto_queens is, up to its
    target) or that the coach's tracker has done already is left to it
  - army from idle production by the build's army mix, between steps; money floating adds a
    production building (Zerg: a hatchery, at the next expansion when the build takes bases,
    in the main when it never does: onebase, 2v2 on a small map. The Zerg coach's larva_short
    says the same, "去分矿补个孵化场" or "家里补个孵化场"; 2026-11-25: onebase took two new
    bases at 7:20 and 7:40 this way)
  - the army: gathers at the natural, attack-moves onto enemies near our bases (minimal:
    real fights are a later step)
  - each assist by its mode (auto: left to the copilot; remind: when the coach's line is said,
    after the player reacts; off: by itself): auto_supply (the supply building), auto_worker
    (workers), idle_worker (idle workers to mine), auto_gas (3 a gas building). A race's own
    assist that is not on auto is not played (reported as not played)
  - worker transfers, idle_worker's other half (the copilot balances the bases and sends
    workers ahead to a new one: copilot/macro/idle_worker.py), while idle_worker is not on
    auto (2026-11-25: the off arm mined 28 at the main and 3 at the natural): a finished
    townhall gets its worker rally onto its minerals (the profile forgets some); one just
    finished gets a batch from the fullest base; a base transfer_over over its ideal while
    another has transfer_room sends a batch there. After the reaction (remind:
    remind_fallback_s, it has no line) plus the profile's transfer_late_s; transfer_batch
    workers at a time (sloppy: fewer, later). Counted by the workers' orders, so a batch on its
    way is not sent twice
How (scenarios/sim_profile.py, config/simtest.yaml): a seeded profile. A reaction time after
each thing it sees (a step due, a line said, a building done), an APM cap, one thing at a time
(every think_s at most one), and mistakes on purpose (skip a step, spend money the copilot
holds, take workers off gas, order a unit the copilot leases, ignore a remind line a while).
Automatic marks (scenarios/sim_detectors.py): the same mark as `!bug`, `auto` true with the
detector's name; the summary lists them with their game times, the run index counts them.
The tally (the value report's macro numbers, scenarios/value.py; 2026-11-25), every step, the
same whoever does the job: worker production idle (a townhall free, Zerg: a larva, while
workers are short of auto_worker's own target, with supply and 50 minerals; the time
auto_worker holds the drones back for the build's step, Z39, is worker_held_s), army production
idle (the player's), workers without orders, a base IMBALANCE over its ideal while another is
IMBALANCE under, something that waits on gas (the coach's gas_wait: the minerals would pay,
the gas would not), and the workers at WORKERS_AT.
Passing: the game runs to the end without an error. Marks are findings, not failures.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.teams import TOWNHALLS as TOWNHALL_NAMES
from copilot.teams import describe, enemy_starts
from copilot.telemetry.refusals import unexpected
from copilot.wall_limit import wall_limit
from scenarios.coach_steps import FakeSay
from scenarios.sim_army import ArmyBrain, Seen
from scenarios.sim_detectors import CoachLine, Detectors, Observation
from scenarios.sim_profile import Apm, NeverCame, Scheduler, SimtestConfig, load_simtest
from scenarios.sim_races import PRODUCTION, TOWNHALLS, Hands, pending, raw_orders
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.coach.build_tracker import BuildStep

# the copilot's jobs the player plays when they are not on auto: assist -> what it does
TRANSFER = "transfer"  # worker transfers and rallies: idle_worker's (its balancing)
DUTIES = ("auto_supply", "auto_worker", "idle_worker", "auto_gas", TRANSFER)
DUTY_ASSIST = {TRANSFER: "idle_worker"}  # a duty that is not an assist: whose mode it follows
# the remind-mode lines each waits for (the coach's rule names)
LINES = {
    "auto_supply": ("supply_soon", "supply_blocked"),
    "auto_worker": ("worker_idle",),
    "idle_worker": ("idle_worker",),
    "auto_gas": ("gas_short", "gas_needed"),
}
BUILD_RULES = ("build_next", "build_behind", "build_ready", "build_prereq")
WORKER_IDLE_S = 10.0  # idle_worker off: an idle worker this long is sent to mine
TOWNHALL_IDLE_S = 5.0  # remind: an idle townhall this long, the worker line is due
# remind: a need (an idle townhall, supply short) gone this briefly is the same need: the
# coach's streak goes on (its backoff), the line said earlier in it answers it (the sloppy
# run's 5:51 mark, 2026-11-24: the worker target flickered as you trained one)
NEED_GRACE_S = 3.0
IMBALANCE = 4  # the tally: a base this many over its ideal while another is this many under
IDLE_SEEN_S = 5.0  # the tally: a worker idle this long is named (idle_seen), once a stretch
IDLE_SEEN_MAX = 40  # names kept a game
WORKERS_AT = (180.0, 300.0, 480.0)  # the tally: workers at 3:00, 5:00, 8:00
GAS_PER_BUILDING = 3
QUEEN = "QUEEN"  # a build step auto_queens makes while it is on auto (_copilots)
WORKERS_PER_BASE = 16
MAX_WORKERS = 66


@dataclass
class Results:
    race: str = ""
    build: str | None = None
    profile: str = ""
    seed: int = 0
    modes: dict[str, str] = field(default_factory=dict)
    not_played: list[str] = field(default_factory=list)  # a race's assist not on auto
    steps_done: list[str] = field(default_factory=list)
    steps_skipped: list[str] = field(default_factory=list)  # on purpose (the profile)
    steps_came_back: list[str] = field(default_factory=list)  # skipped, then done after all
    steps_given_up: list[str] = field(default_factory=list)  # could not in time
    units: dict[str, int] = field(default_factory=dict)  # army ordered
    duties: dict[str, int] = field(default_factory=dict)  # the copilot's jobs it did
    lines_heard: dict[str, int] = field(default_factory=dict)
    reactions: list[float] = field(default_factory=list)  # seconds, to a remind line
    ignored: int = 0
    mistakes: dict[str, int] = field(default_factory=dict)
    actions: int = 0
    apm: float = 0.0
    army_orders: int = 0
    production_added: int = 0  # production buildings added while money floated
    attacks: int = 0  # the army's decisions (scenarios/sim_army.py)
    retreats: int = 0
    defends: int = 0
    army_supply_peak: float = 0.0
    # how the game stood at the last look (the outcome at the time limit): army value and
    # supply, workers, bases, the enemy army value in sight
    end: dict[str, float] = field(default_factory=dict)
    marks: list[dict[str, Any]] = field(default_factory=list)  # the detectors' marks
    # the player's own production idle while banked (counted, not marked: idle_banked)
    player_idle_banked_s: float = 0.0
    player_blocked_s: float = 0.0  # supply blocked while the player builds the supply
    workers_moved: int = 0  # by the player's transfers (idle_worker not on auto)
    # the tally (the module's docstring): seconds, on and off alike
    worker_idle_production_s: float = 0.0
    # ... while auto_worker held the drones back for the build's next step, its minerals kept
    # for it (Zerg, Z39: 46-48 s a game); counted apart, not as idle (2026-11-26)
    worker_held_s: float = 0.0
    army_idle_production_s: float = 0.0
    idle_worker_s: float = 0.0  # summed over the workers
    imbalance_s: float = 0.0
    gas_wait_s: float = 0.0
    workers_at: dict[str, int] = field(default_factory=dict)  # "180" -> workers then
    # workers idle IDLE_SEEN_S or more: when, where, its last order, and what idle_worker made
    # of it as it stood (escort: near own mech army, parked: your order, arriving: at a new
    # base; the step it stood decides the depot builder's quick return) - the value report's
    # "who idles" (2026-11-25: Terran with the copilot on, 18 worker-s, off 0)
    idle_seen: list[dict[str, Any]] = field(default_factory=list)
    end_s: float | None = None
    notes: list[str] = field(default_factory=list)


class SimPlayer:
    def __init__(self, sim: SimtestConfig, profile: str, seed: int, end_s: float) -> None:
        self.sim = sim
        self.profile = sim.profiles[profile]
        self.sched = Scheduler(self.profile, seed)
        self.apm = Apm(self.profile.apm)
        self.detectors = Detectors(sim.detectors)  # the race's curve: at on_start
        self.brain = ArmyBrain(sim.army)
        self._float_since: float | None = None  # money floating since
        self._values: dict[UnitTypeId, float] = {}
        self.end_s = end_s
        self.results = Results(profile=profile, seed=seed)
        self.hands: Hands | None = None
        self.finished = False
        self._next_think = 0.0
        self._next_produce = 0.0
        self._next_army = 0.0
        self._never_came = NeverCame()
        self._t = 0.0  # the game time last seen
        self._steps: tuple[BuildStep, ...] = ()
        self._index = 0
        self._step_ready: float | None = None  # when the current step's reaction is over
        self._step_due: float | None = None
        self._skip_decided: dict[int, bool] = {}
        self._skipped: dict[int, float] = {}  # skipped step -> when the player comes back to it
        self._said: list[tuple[str, str]] = []  # (rule, text) spoken since the last step
        self._overrides: list[int] = []  # lease tags taken back since the last step
        self._pending: dict[str, float] = {}  # duty -> when to act on its line
        self._need_since: dict[str, float] = {}  # duty -> since when it is needed
        self._need_gone: dict[str, float] = {}  # expected line -> since when not needed
        self._dues: dict[tuple[str, float], float] = {}  # (rule, need began) -> its line's due
        self._idle_since: dict[int, float] = {}  # worker / townhall tag -> idle since
        self._last_think = 0.0
        self._holds_seen = False
        self._heard_now: list[tuple[str, str]] = []  # lines said, for the next think
        self._rally_spot: Point2 | None = None
        self._rallied: set[int] = set()  # townhalls whose worker rally was set (or forgotten)
        self._fed: set[int] | None = None  # townhalls fed or not to feed (the first ones)
        self._forgot: dict[int, bool] = {}  # townhall -> its rally forgotten (the profile)
        self._tally_t: float | None = None  # the game time the tally last counted
        self._idle_from: dict[int, float] = {}  # worker -> idle since (the tally)
        self._idle_named: set[int] = set()  # named in this idle stretch
        self._last_order: dict[int, int] = {}  # worker -> its last order's raw ability id
        self._idle_why_at: dict[int, dict[str, Any]] = {}  # worker -> _idle_why as it stood

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        race = bot.copilot.race
        assert race is not None
        r = self.results
        r.race = race.name
        self.hands = Hands(bot, SyntheticHuman(bot), race.name)
        coach = bot.copilot.coach
        tracker = coach.tracker
        self._steps = tracker.order.steps if tracker is not None else ()
        r.build = tracker.order.key if tracker is not None else None
        factor = self.profile.benchmark_factor  # the profile's share of the curve
        self.detectors = Detectors(self.sim.detectors, race.name, r.build, factor)
        r.modes = dict(bot.copilot.switches.modes())
        r.not_played = sorted(
            m for m, mode in r.modes.items() if m not in DUTIES and mode != "auto"
        )

        def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
            text = full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None) if env else argv[-1]
            return FakeSay(bot, text)

        bot.copilot.speaker = Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
        emit = bot.telemetry.emit

        def tee(kind: str, /, **fields: Any) -> None:
            if kind == "coach" and fields.get("spoken"):
                self._said.append((str(fields.get("rule")), str(fields.get("text"))))
            elif kind == "lease" and fields.get("reason") == "human_override":
                self._overrides.append(int(fields.get("tag", 0)))
            emit(kind, **fields)

        bot.telemetry.emit = tee  # type: ignore[method-assign]
        bot.telemetry.emit("scenario_start", scenario="simtest", profile=r.profile, seed=r.seed)

    def mode(self, bot: CopilotBot, assist: str) -> str:
        return bot.copilot.switches.mode(assist)  # type: ignore[arg-type]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.hands is None:
            return
        t = self._t = bot.time
        self._detect(bot)
        if t >= self.end_s:
            await self._end(bot)
            return
        if t < self._next_think:
            return
        self._next_think = t + self.sim.think_s
        dt, self._last_think = t - self._last_think, t
        await self._think(bot, dt)

    # ------------------------------------------------------------ one thing at a time

    async def _think(self, bot: CopilotBot, dt: float) -> None:
        t = bot.time
        self._note_lines(bot)
        for act in (
            self._mistake,
            self._react_to_lines,
            self._build_step,
            self._duties,
            self._produce,
            self._add_production,
            self._army,
        ):
            if not self.apm.take(t):
                return  # out of actions this moment
            if await act(bot, dt):
                return  # one focus at a time
            self.apm.tokens += 1  # nothing done: the action is not spent

    async def _mistake(self, bot: CopilotBot, dt: float) -> bool:
        assert self.hands is not None
        p, s, r = self.profile, self.sched, self.results
        holds = bot.copilot.holds
        if holds and not self._holds_seen:
            self._holds_seen = True
            if s.chance(p.spend_held) and await self.hands.train_worker():
                r.mistakes["spend_held"] = r.mistakes.get("spend_held", 0) + 1
                return True
        elif not holds:
            self._holds_seen = False
        if s.per_minute(p.pull_gas_per_min, dt):
            gas = {g.tag for g in bot.gas_buildings.ready if g.assigned_harvesters > 0}
            on_gas = [w.tag for w in bot.workers if raw_orders(w) and w.order_target in gas]
            if on_gas and await self.hands.to_minerals(on_gas[:2]):
                r.mistakes["pull_gas"] = r.mistakes.get("pull_gas", 0) + 1
                return True
        if s.per_minute(p.grab_leased_per_min, dt):
            leased = sorted(bot.copilot.manager.leases)
            tag = s.pick([t for t in leased if bot.units.find_by_tag(t) is not None])
            unit = bot.units.find_by_tag(tag) if tag is not None else None
            if unit is not None:
                await self.hands.order(
                    [unit.tag], AbilityId.MOVE_MOVE, unit.position.towards(bot.start_location, 3)
                )
                r.mistakes["grab_leased"] = r.mistakes.get("grab_leased", 0) + 1
                return True
        return False

    def _note_lines(self, bot: CopilotBot) -> None:
        """Remind-mode lines the player hears: it will act after its reaction (or ignore it a
        while, by the profile)."""
        t, r = bot.time, self.results
        about = bot.copilot.coach.line_steps
        for _rule, text in self._heard_now:
            for index in about.get(text, ()):  # the coach talks about a step it skipped
                if index in self._skipped:
                    self._skipped[index] = min(self._skipped[index], t + self.sched.reaction())
        for rule, _ in self._heard_now:
            r.lines_heard[rule] = r.lines_heard.get(rule, 0) + 1
            for duty, rules in LINES.items():
                if rule not in rules or self.mode(bot, duty) != "remind" or duty in self._pending:
                    continue
                wait = self.sched.reaction()
                if self.sched.chance(self.profile.ignore_reminder):
                    wait += self.sched.ignore_for()
                    r.ignored += 1
                self._pending[duty] = t + wait
                r.reactions.append(round(wait, 1))
        self._heard_now = []

    async def _react_to_lines(self, bot: CopilotBot, dt: float) -> bool:
        t = bot.time
        for duty, at in sorted(self._pending.items(), key=lambda kv: kv[1]):
            if t < at:
                continue
            del self._pending[duty]
            if await self._do_duty(bot, duty):
                return True
        return False

    # ------------------------------------------------------------ the build

    def _is_due(self, bot: CopilotBot, step: BuildStep) -> bool:
        coach = bot.copilot.cfg.coach.build_next
        if step.supply is not None:
            return bot.supply_used + coach.supply_ahead >= step.supply
        return bot.time >= (step.time_s or 0.0) - coach.time_ahead_s

    def _copilots(self, bot: CopilotBot, step: BuildStep) -> bool:
        """A step the copilot makes, or that is done already (the coach's tracker: by the
        copilot, or by an earlier building of yours): the supply building while auto_supply is
        on auto; a queen while auto_queens is (Zerg: a queen per hatchery plus creep queens)
        and its target covers the step's count. 2026-11-26, the Zerg session: the player made
        its own queens too, saved 350 for one with the copilot's 175 held, made no army
        meanwhile and gave both queen steps up after 60 s (2:30, 3:30): the third base 20-30 s
        late, ling speed about 50 s."""
        race = bot.copilot.race
        if race is None:
            return False
        tracker = bot.copilot.coach.tracker
        if tracker is not None and step.index in tracker.done:
            return True
        if step.item in race.same_as(race.supply_item):
            return self.mode(bot, "auto_supply") == "auto"
        if step.item == QUEEN and self.mode(bot, "auto_queens") == "auto":
            queens = bot.copilot.behaviors.get("auto_queens")
            target = getattr(queens, "target", None)
            snap = bot.copilot.last_snapshot
            return snap is not None and callable(target) and step.count <= target(snap)
        return False

    async def _build_step(self, bot: CopilotBot, dt: float) -> bool:
        """The current step, after the player reacted to it coming up; False: nothing to do
        (or saving for it: then no army either, see _produce)."""
        assert self.hands is not None
        r, t = self.results, bot.time
        if await self._come_back(bot):
            return True
        while self._index < len(self._steps) and self._copilots(bot, self._steps[self._index]):
            self._next_step()
        if self._index >= len(self._steps):
            return False
        step = self._steps[self._index]
        if not self._is_due(bot, step):
            return False
        if self._step_due is None:
            self._step_due = t
            self._step_ready = t + self.sched.reaction()
        if self._step_ready is not None and t < self._step_ready:
            return False
        stamp = f"{int(t // 60)}:{int(t % 60):02d} {step.item}"
        if self._skip_decided.setdefault(step.index, self.sched.chance(self.profile.skip_step)):
            r.steps_skipped.append(stamp)
            self._skipped[step.index] = t + self.profile.skip_return_s
            self._next_step()
            return False
        done = await self._do_step(bot, step)
        if done:
            r.steps_done.append(stamp)
            self._next_step()
            return True
        if t - (self._step_due or t) > self.sim.step_give_up_s:
            r.steps_given_up.append(f"{stamp} ({self.hands.why})")
            self._next_step()
        return False

    async def _do_step(self, bot: CopilotBot, step: BuildStep) -> bool:
        assert self.hands is not None
        item_id = UpgradeId[step.item] if step.kind == "upgrade" else UnitTypeId[step.item]
        if not self.leaves_held(bot, int(bot.calculate_cost(item_id).minerals)):
            self.hands.why = "not affordable"  # keeping what the copilot's Save line asks
            return False
        if step.kind == "upgrade":
            return await self.hands.research(UpgradeId[step.item])
        return await self.hands.make(UnitTypeId[step.item])

    async def _come_back(self, bot: CopilotBot) -> bool:
        """A skipped step the player comes back to: after the coach's line about it (and the
        reaction), or skip_return_s after skipping it. Done (or already there) leaves the
        list; otherwise it is tried again at the next think."""
        t = bot.time
        tracker = bot.copilot.coach.tracker
        by_index = {s.index: s for s in self._steps}
        for index, at in sorted(self._skipped.items(), key=lambda kv: kv[1]):
            if t < at:
                return False
            step = by_index[index]
            if tracker is not None and index in tracker.done:
                del self._skipped[index]  # done meanwhile (the copilot, a later step)
                continue
            if await self._do_step(bot, step):
                del self._skipped[index]
                self.results.steps_came_back.append(f"{int(t // 60)}:{int(t % 60):02d} {step.item}")
                return True
            return False
        return False

    def _next_step(self) -> None:
        self._index += 1
        self._step_due = self._step_ready = None

    @staticmethod
    def held(bot: CopilotBot) -> int:
        """What the copilot's Save line asks to keep (Save 100: Supply Depot): its items' cost."""
        return sum(h.cost for h in bot.copilot.holds)

    def leaves_held(self, bot: CopilotBot, minerals: int) -> bool:
        """Spending `minerals` keeps what the Save line asks (a person reads it; the sloppy
        profile's spend_held mistake is apart, deviation 170)."""
        keep = self.held(bot)
        return keep <= 0 or bot.minerals - keep >= minerals

    def saving(self, bot: CopilotBot) -> bool:
        """Waiting for money for the build's current step (the army only with money beyond
        it, _produce); not when it waits for something else (a building free)."""
        due = self._step_due is not None and self._index < len(self._steps)
        return due and (self.hands is None or self.hands.why in ("", "not affordable"))

    # ------------------------------------------------------------ the copilot's jobs

    async def _duties(self, bot: CopilotBot, dt: float) -> bool:
        """The jobs that are off: the player does them by itself, after reacting to the need.
        On remind it waits for the coach's line (_react_to_lines), or remind_fallback_s with
        no line (2026-11-25: sim-p-sentryblink's player waited for lines all game)."""
        t = bot.time
        for duty in DUTIES:
            mode = self.mode(bot, DUTY_ASSIST.get(duty, duty))
            if mode == "auto" or not self._needed(bot, duty):
                self._need_since.pop(duty, None)
                continue
            wait = self.sched.reaction() if mode == "off" else self.sim.remind_fallback_s
            if duty == TRANSFER and duty not in self._need_since:
                wait += self.sched.uniform(self.profile.transfer_late_s)
            since = self._need_since.setdefault(duty, t + wait)
            if t >= since and await self._do_duty(bot, duty):
                self._need_since.pop(duty, None)
                return True
        return False

    def _needed(self, bot: CopilotBot, duty: str) -> bool:
        if duty == "auto_supply":
            coming = pending(bot, self.hands.supply) if self.hands else 0
            return 0 < bot.supply_cap < 200 and bot.supply_left <= 3 and not coming
        if duty == "auto_worker":
            return self._worker_count(bot) < self._worker_target(bot)
        if duty == "idle_worker":
            return bool(self._idle_workers(bot))
        if duty == TRANSFER:
            return self._transfer_plan(bot) is not None
        return bool(self._gas_short(bot))

    async def _do_duty(self, bot: CopilotBot, duty: str) -> bool:
        assert self.hands is not None
        hands, r = self.hands, self.results
        if duty == "auto_supply":
            done = await hands.supply_building()
        elif duty == "auto_worker":
            done = self._worker_count(bot) < self._worker_target(bot) and await hands.train_worker()
        elif duty == "idle_worker":
            done = await hands.to_minerals([w.tag for w in self._idle_workers(bot)[:4]])
        elif duty == TRANSFER:
            done = await self._transfer(bot)
        else:
            short = self._gas_short(bot)
            done = bool(short) and await hands.fill_gas(short[0][0], short[0][1])
        if done:
            r.duties[duty] = r.duties.get(duty, 0) + 1
        return done

    def _transfer_plan(self, bot: CopilotBot) -> tuple[str, Any, Any] | None:
        """The player's next transfer: ("rally", hall, None) a finished townhall without its
        worker rally; ("feed", source, hall) a townhall just finished, from the fullest base;
        ("balance", source, target) a base transfer_over over its ideal while another has
        transfer_room. None: nothing to do. Counts are the workers' orders (Hands.miners_at):
        a batch on its way counts at its new base."""
        assert self.hands is not None
        halls = self.hands.mining_halls()
        if self._fed is None:
            self._fed = {h.tag for h in halls}  # the main: nothing to feed it from
        for h in halls:
            if h.tag in self._rallied:
                continue
            if h.tag not in self._forgot:  # decided once a base
                self._forgot[h.tag] = self.sched.chance(self.profile.forget_rally)
            if self._forgot[h.tag]:
                continue  # forgotten: its workers stand idle (idle_worker)
            return ("rally", h, None)
        if len(halls) < 2:
            return None
        load = {h.tag: len(self.hands.miners_at(h)) - h.ideal_harvesters for h in halls}
        for h in halls:
            if h.tag not in self._fed:
                others = [o for o in halls if o.tag != h.tag]
                return ("feed", max(others, key=lambda o: load[o.tag]), h)
        source = max(halls, key=lambda h: load[h.tag])
        target = min(halls, key=lambda h: load[h.tag])
        over, room = load[source.tag], -load[target.tag]
        if over >= self.sim.transfer_over and room >= self.sim.transfer_room:
            return ("balance", source, target)
        return None

    async def _transfer(self, bot: CopilotBot) -> bool:
        assert self.hands is not None and self._fed is not None
        plan = self._transfer_plan(bot)
        if plan is None:
            return False
        kind, source, target = plan
        if kind == "rally":
            self._rallied.add(source.tag)  # once: a failed rally is not tried again
            return await self.hands.rally(source)
        lo, hi = self.profile.transfer_batch
        batch = self.sched.rng.randint(lo, hi)
        have = len(self.hands.miners_at(source))
        room = target.ideal_harvesters - len(self.hands.miners_at(target))
        if kind == "feed":
            self._fed.add(target.tag)
            n = min(batch, room, have - source.ideal_harvesters // 2)  # it keeps half
        else:
            n = min(batch, room, have - source.ideal_harvesters)
        moved = await self.hands.transfer(source, target, n)
        if moved:
            self.results.workers_moved += moved
            bot.telemetry.emit(
                "sim_transfer",
                t=round(bot.time, 1),
                transfer=kind,  # "kind" is the event's own
                source=source.tag,
                target=target.tag,
                workers=moved,
            )
        return moved > 0

    def _worker_count(self, bot: CopilotBot) -> int:
        worker = self.hands.worker if self.hands else UnitTypeId.SCV
        return int(bot.workers.amount + pending(bot, worker))

    def _worker_target(self, bot: CopilotBot) -> int:
        """16 a base with minerals by it (not a macro hatchery: one base would take 66 drones
        with five of them), 3 a gas building."""
        hands = self.hands
        bases = (
            len(hands.mining_halls()) if isinstance(hands, Hands) else bot.townhalls.ready.amount
        )
        gas = bot.gas_buildings.ready.amount
        return min(MAX_WORKERS, WORKERS_PER_BASE * bases + GAS_PER_BUILDING * gas)

    def _idle_workers(self, bot: CopilotBot) -> list[Any]:
        t = bot.time
        idle = {w.tag for w in bot.workers if not raw_orders(w)}
        self._idle_since = {k: v for k, v in self._idle_since.items() if k in idle or k < 0}
        for tag in idle:
            self._idle_since.setdefault(tag, t)
        return [
            w for w in bot.workers if w.tag in idle and t - self._idle_since[w.tag] >= WORKER_IDLE_S
        ]

    def _gas_short(self, bot: CopilotBot) -> list[tuple[Any, int]]:
        return [
            (g, GAS_PER_BUILDING - g.assigned_harvesters)
            for g in bot.gas_buildings.ready
            if g.vespene_contents > 0 and g.assigned_harvesters < GAS_PER_BUILDING
        ]

    # ------------------------------------------------------------ the army

    def _step_minerals(self, bot: CopilotBot) -> int:
        """What the build's current step costs (the money it waits for)."""
        if self._index >= len(self._steps):
            return 0
        step = self._steps[self._index]
        item = UpgradeId[step.item] if step.kind == "upgrade" else UnitTypeId[step.item]
        return int(bot.calculate_cost(item).minerals)

    async def _produce(self, bot: CopilotBot, dt: float) -> bool:
        """One unit of the army mix, the one furthest below its share. It keeps spending down
        to a small reserve, and while it saves for the build's step, down to that step's cost
        (step 3, 2026-11-25: before, no army at all while saving; 6-12 army supply by 5:00)."""
        assert self.hands is not None
        t = bot.time
        army = bot.copilot.coach.army
        if not army or t < self._next_produce:
            return False
        reserve = 100 if self.mode(bot, "auto_supply") == "auto" else 0  # leave the supply some
        reserve = max(reserve, self.held(bot), self.sim.army.produce_reserve)  # the Save line
        floor = reserve + (self._step_minerals(bot) if self.saving(bot) else 0)
        if bot.minerals < floor + 50:
            return False
        have: defaultdict[str, float] = defaultdict(float)
        for u in bot.units:
            have[u.type_id.name] += 1
        for name in army:  # eggs, cocoons, units in production count
            have[name] += int(pending(bot, UnitTypeId[name]))
            self._never_came.seen(name, int(have[name]))
        weight = sum(army.values()) or 1.0
        made = 0
        if await self._merge_archons(bot, army, have, weight):
            return True
        # every free maker this look (a warp gate, a larva, a building), each order an action
        # (2026-11-25: one unit a look and 5 s after a miss: 13.5 commands a minute of 90)
        while made < self.sim.army.per_cycle and (made == 0 or self.apm.take(t)):
            total = sum(have[u] for u in army) + 1
            name = await self._produce_one(bot, army, have, weight, total, floor)
            if name is None:
                if made:
                    self.apm.tokens += 1  # the extra action was not spent
                break
            have[name] += 1
            made += 1
        if made:
            return True
        self._next_produce = t + self.profile.produce_retry_s
        return False

    async def _produce_one(
        self,
        bot: CopilotBot,
        army: dict[str, float],
        have: defaultdict[str, float],
        weight: float,
        total: float,
        floor: int,
    ) -> str | None:
        """Order one unit of the mix, the one furthest below its share that can be made now;
        its name, or None."""
        assert self.hands is not None
        t = bot.time
        for name in sorted(army, key=lambda u: have[u] - army[u] / weight * total):
            if self._never_came.paused(name, t):
                continue
            unit = MADE_FROM.get(name, UnitTypeId[name])  # an archon: two high templar
            if bot.minerals - bot.calculate_cost(unit).minerals < floor:
                continue  # it would eat into the step's money
            if await self.hands.make(unit):
                self.results.units[unit.name] = self.results.units.get(unit.name, 0) + 1
                if unit.name != name:
                    have[name] += 0.5  # half an archon on the way
                    have[unit.name] -= 1
                if self._never_came.ordered(name, t):
                    tries, pause = self._never_came.tries, self._never_came.pause_s
                    stamp = f"{int(t // 60)}:{int(t % 60):02d}"
                    sent = self.hands.human.sent
                    how = f" ({sent[-1]['ability']})" if sent else ""
                    note = f"{stamp} {name}: {tries} orders{how}, none came; left {pause:.0f} s"
                    self.results.notes.append(note)
                return name
        return None

    async def _merge_archons(
        self, bot: CopilotBot, army: dict[str, float], have: defaultdict[str, float], weight: float
    ) -> bool:
        """Two high templar beyond the mix's own share merge into an archon while archons are
        below theirs (2026-11-25: chargearchon's six templar stood around unmerged)."""
        assert self.hands is not None
        if "ARCHON" not in army:
            return False
        total = sum(have[u] for u in army) + 1
        if have["ARCHON"] >= army["ARCHON"] / weight * total:
            return False
        keep = army.get("HIGHTEMPLAR", 0.0) / weight * total
        morph = AbilityId.MORPH_ARCHON.value
        free = [u for u in bot.units(UnitTypeId.HIGHTEMPLAR) if morph not in raw_orders(u)]
        if len(free) - keep < 2:
            return False
        pair = sorted(free, key=lambda u: u.tag)[:2]
        await self.hands.order([u.tag for u in pair], AbilityId.MORPH_ARCHON)
        self.results.units["ARCHON"] = self.results.units.get("ARCHON", 0) + 1
        return True

    async def _add_production(self, bot: CopilotBot, dt: float) -> bool:
        """Money floats (army.float_minerals for army.float_s): one more production building,
        the race's (barracks, gateway; Zerg: a hatchery for larva), up to the cap."""
        assert self.hands is not None
        c, t = self.sim.army, bot.time
        if bot.minerals < c.float_minerals:
            self._float_since = None
            return False
        if self._float_since is None:
            self._float_since = t
        if t - self._float_since < c.float_s:
            return False
        kind = PRODUCTION.get(self.hands.race)
        if kind is None or not production_room(bot, self.hands.race, c):
            return False
        at_home = kind in TOWNHALLS and not self._build_expands()
        if not await self.hands.make(kind, at_home=at_home):
            return False
        self._float_since = t  # the next one after another float_s
        self.results.production_added += 1
        return True

    def _build_expands(self) -> bool:
        """The build takes more bases (a townhall step), or there is no build: the Zerg
        coach's build_expands (copilot/races/zerg_coach.py), for every race."""
        names = {t.name for t in TOWNHALLS}
        return not self._steps or any(step.item in names for step in self._steps)

    def _value(self, bot: CopilotBot, kind: UnitTypeId) -> float:
        value = self._values.get(kind)
        if value is None:
            try:
                cost = bot.calculate_unit_value(kind)
                value = float(cost.minerals + cost.vespene)
            except (KeyError, AttributeError):
                value = 0.0
            self._values[kind] = value
        return value

    async def _army(self, bot: CopilotBot, dt: float) -> bool:
        """The army's look (scenarios/sim_army.py): retreat, defend (ours and the ally's
        bases), attack, or gather at the natural; the orders through the SyntheticHuman."""
        assert self.hands is not None
        t = bot.time
        if t < self._next_army:
            return False
        self._next_army = t + self.sim.army.every_s
        copilot = bot.copilot
        army = [
            u for u in bot.units if u.type_id.name not in copilot.non_army and not u.is_structure
        ]
        ours = [
            Seen(
                (u.position.x, u.position.y),
                self._value(bot, u.type_id),
                bot.calculate_supply_cost(u.type_id),
                idle=not raw_orders(u),
            )
            for u in army
        ]
        enemies = [
            Seen((e.position.x, e.position.y), self._value(bot, e.type_id))
            for e in bot.enemy_units
            if not e.is_structure and e.type_id.name not in copilot.enemy_non_army
        ]
        self._note_state(bot, ours, enemies)
        if not army:
            return False
        allied = [u for u in bot.all_units if u.alliance == ALLY]
        ally_homes = [
            (u.position.x, u.position.y)
            for u in allied
            if u.is_structure and u.type_id.name in TOWNHALL_NAMES
        ]
        ally_out = [
            Seen((u.position.x, u.position.y), self._value(bot, u.type_id))
            for u in allied
            if not u.is_structure
            and u.type_id.name not in copilot.non_army | copilot.enemy_non_army
            and all(u.position.distance_to(Point2(h)) > ALLY_OUT for h in ally_homes)
        ]
        ally_army = center_of(ally_out) if len(ally_out) >= 3 else None
        known = [
            (s.position.x, s.position.y)
            for s in bot.enemy_structures
            if s.type_id.name in TOWNHALL_NAMES
        ]
        targets = known + [(p.x, p.y) for p in enemy_starts(bot)]
        rally = self._rally(bot)
        plan = self.brain.decide(
            t,
            ours,
            enemies,
            [(h.position.x, h.position.y) for h in bot.townhalls],
            (rally.x, rally.y),
            targets,
            ally_homes,
            ally_army,
        )
        r = self.results
        r.attacks, r.retreats, r.defends = (
            self.brain.attacks,
            self.brain.retreats,
            self.brain.defends,
        )
        if not plan.kind or plan.target is None:
            return False
        spot = Point2(plan.target)
        if plan.everyone:
            tags = [u.tag for u in army]
        else:  # only the idle ones, and in the gather phase only those away from the rally
            far = 8.0 if plan.phase == "gather" else 0.0
            tags = [
                u.tag
                for u, s in zip(army, ours, strict=True)
                if s.idle and u.distance_to(spot) > far
            ]
        if not tags:
            return False
        ability = AbilityId.ATTACK_ATTACK if plan.kind == "attack" else AbilityId.MOVE_MOVE
        await self.hands.order(tags, ability, spot)
        r.army_orders += 1
        if plan.everyone:
            bot.telemetry.emit(
                "sim_army",
                t=round(t, 1),
                phase=plan.phase,
                reason=plan.reason,
                target=plan.target,
                units=len(tags),
            )
        return True

    def _note_state(self, bot: CopilotBot, ours: list[Seen], enemies: list[Seen]) -> None:
        r = self.results
        supply = float(bot.supply_army)
        r.army_supply_peak = max(r.army_supply_peak, supply)
        r.end = {
            "t": round(bot.time, 1),
            "army_value": round(sum(u.value for u in ours)),
            "army_supply": supply,
            "workers": float(bot.supply_workers),
            # bases with minerals by them; a macro hatchery is a townhall, not a base
            "bases": float(len(self.hands.mining_halls()) if self.hands else 0),
            "townhalls": float(bot.townhalls.ready.amount),
            "enemy_army_value_seen": round(sum(e.value for e in enemies)),
        }
        score = getattr(bot.state, "score", None)
        if score is not None:  # the game's own count: what we killed and what we lost
            r.end["killed_value"] = float(score.killed_value_units + score.killed_value_structures)
            r.end["lost_army_value"] = float(score.lost_minerals_army + score.lost_vespene_army)

    def _rally(self, bot: CopilotBot) -> Point2:
        if self._rally_spot is None:
            start = bot.start_location
            locations: list[Point2] = list(bot.expansion_locations_list)
            spots = sorted(locations, key=lambda loc: loc.distance_to(start))
            natural = next((loc for loc in spots if loc.distance_to(start) > 10), start)
            self._rally_spot = natural.towards(bot.game_info.map_center, self.sim.army.rally_out)
        return self._rally_spot

    # ------------------------------------------------------------ automatic marks

    def _detect(self, bot: CopilotBot) -> None:
        snap = bot.copilot.last_snapshot
        if snap is None:
            self._said, self._overrides = [], []
            return
        said, self._said = self._said, []
        self._heard_now += said
        obs = self._observe(bot, snap, said)
        self._tally(bot, obs)
        obs.said = [rule for rule, _ in said]
        overrides, self._overrides = self._overrides, []
        obs.overrides = overrides
        for name, note in self.detectors.step(obs):
            mark = bot.copilot.mark(note, snap, source="simtest", detector=name)
            self.results.marks.append({"clock": mark["clock"], "detector": name, "note": note})

    def _tally(self, bot: CopilotBot, obs: Observation) -> None:
        """The copilot's jobs as they went this step (the module's docstring)."""
        r, t = self.results, obs.t
        dt = t - self._tally_t if self._tally_t is not None else 0.0
        self._tally_t = t
        for at in WORKERS_AT:
            if t >= at and str(int(at)) not in r.workers_at:
                r.workers_at[str(int(at))] = int(bot.supply_workers)
        idle = []
        for w in bot.workers:
            orders = raw_orders(w)
            if orders:
                self._last_order[w.tag] = orders[0]
            else:
                idle.append(w)
        self._name_idle(bot, idle, t)
        if dt <= 0:
            return
        makers = self._worker_makers_idle(bot)
        if makers and self._held_for_step(bot):
            r.worker_held_s += dt * makers  # kept for the build's step on purpose (Z39)
        else:
            r.worker_idle_production_s += dt * makers
        r.army_idle_production_s += dt * sum(1 for _, owner in obs.idle if owner == "player")
        r.idle_worker_s += dt * len(idle)
        over = any(a - i >= IMBALANCE for a, i in obs.bases)
        if over and any(i - a >= IMBALANCE for a, i in obs.bases):
            r.imbalance_s += dt
        if obs.gas_waiting is not None:
            r.gas_wait_s += dt

    def _name_idle(self, bot: CopilotBot, idle: list[Any], t: float) -> None:
        """A worker idle IDLE_SEEN_S: one idle_seen row a stretch (see Results)."""
        tags = {w.tag for w in idle}
        self._idle_from = {k: v for k, v in self._idle_from.items() if k in tags}
        self._idle_why_at = {k: v for k, v in self._idle_why_at.items() if k in tags}
        self._idle_named &= tags
        for w in idle:
            if w.tag not in self._idle_from:  # it just stood: what idle_worker made of it then
                where = (w.position.x, w.position.y)
                self._idle_why_at[w.tag] = self._idle_why(bot, w.tag, where)
            since = self._idle_from.setdefault(w.tag, t)
            if t - since < IDLE_SEEN_S or w.tag in self._idle_named:
                continue
            self._idle_named.add(w.tag)
            if len(self.results.idle_seen) >= IDLE_SEEN_MAX:
                continue
            last = self._last_order.get(w.tag)
            try:
                before = AbilityId(last).name if last is not None else None
            except ValueError:
                before = str(last)
            self.results.idle_seen.append(
                {
                    "t": round(since, 1),
                    "tag": w.tag,
                    "at": [round(w.position.x), round(w.position.y)],
                    "before": before,  # its last order before it stood
                }
                | self._idle_why_at.get(w.tag, {})
            )

    def _idle_why(self, bot: CopilotBot, tag: int, p: tuple[float, float]) -> dict[str, Any]:
        """What the copilot's idle_worker makes of an idle worker (its own checks)."""
        from copilot.macro.base import mech_army

        out: dict[str, Any] = {"idle_worker": self.mode(bot, "idle_worker")}
        worker = bot.copilot.behaviors.get("idle_worker")
        snap = bot.copilot.last_snapshot
        if worker is None or snap is None:
            return out
        mech = mech_army(snap)
        radius = getattr(getattr(worker, "idle_cfg", None), "escort_radius", 6.0)
        near = [u for u in mech if math.dist(u.position, p) <= radius]
        escorts = getattr(getattr(worker, "race", None), "escorts", False)
        out["escort"] = bool(escorts) and bool(near)
        out["mech_near"] = sorted({u.type_name for u in near})
        parked = getattr(worker, "parked", None)
        out["parked"] = bool(parked(tag, snap)) if callable(parked) else None
        out["arriving"] = tag in getattr(worker, "_arriving", {})
        return out

    @staticmethod
    def _held_for_step(bot: CopilotBot) -> bool:
        """auto_worker held drones back for the build's step at its last step (Zerg's
        LarvaDrones, Z39: `_yield_at` is that step's loop, None when it did not)."""
        worker = bot.copilot.behaviors.get("auto_worker")
        return getattr(worker, "_yield_at", None) is not None

    def _worker_makers_idle(self, bot: CopilotBot) -> int:
        """Townhalls (Zerg: 1 for the larva) that could make a worker and do not, while workers
        are short of the target, with supply and the money: auto_worker's job."""
        if bot.minerals < 50 or bot.supply_left < 1:
            return 0
        if self.hands is not None and self.hands.race == "zerg":
            idle = 1 if bot.larva else 0
        else:
            idle = sum(1 for h in bot.townhalls.ready if not raw_orders(h) and not h.is_flying)
        if not idle or self._workers_enough(bot):
            return 0
        return idle

    def _workers_enough(self, bot: CopilotBot) -> bool:
        """The tally's yardstick: auto_worker's own target, on and off alike (the job as the
        copilot does it: drying bases at their need, gas by auto_gas's plan). The player's
        target (16 a base, 3 a gas) measured the copilot against a target it stops below by
        design, and the off arm, which trains to it, at about 0 (the first value run,
        2026-11-25). The player's count where the race's auto_worker has none (Zerg)."""
        worker = bot.copilot.behaviors.get("auto_worker")
        snap = bot.copilot.last_snapshot
        target, count = getattr(worker, "target", None), getattr(worker, "worker_count", None)
        if snap is None or not callable(target):
            return self._worker_count(bot) >= self._worker_target(bot)
        have = count(snap) if callable(count) else self._worker_count(bot)
        return bool(have >= target(snap))

    def _observe(self, bot: CopilotBot, snap: Any, said: list[tuple[str, str]]) -> Observation:
        copilot, coach = bot.copilot, bot.copilot.coach
        t = bot.time
        stats = copilot.ledger.stats.as_dict()
        missing_by = stats.get("missing_by_behavior") or {}
        lines = [
            self._build_line(bot, snap, rule, text) for rule, text in said if rule in BUILD_RULES
        ]
        idle = self._idle_buildings(bot, snap)
        bases = [(h.assigned_harvesters, h.ideal_harvesters) for h in bot.townhalls.ready]
        gas_empty = sum(
            1
            for g in bot.gas_buildings.ready
            if g.vespene_contents > 0 and g.assigned_harvesters == 0
        )
        waiting = coach.gas_wait(snap)[1]
        return Observation(
            t=t,
            supply_left=bot.supply_left,
            supply_cap=bot.supply_cap,
            minerals=bot.minerals,
            supply_used=bot.supply_used,
            supply_auto=self.mode(bot, "auto_supply") == "auto",
            workers=int(bot.supply_workers),
            army_supply=float(bot.supply_army),
            idle=idle,
            # the ledger's own refusals and the game's that are not on config/refusals.yaml
            refused=int(stats.get("refused", 0))
            + sum(
                unexpected(
                    stats, f"simtest-{bot.copilot.race.name}" if bot.copilot.race else ""
                ).values()
            ),
            missing=int(stats.get("echoes_missing", 0)),
            missing_by={str(k): int(v) for k, v in missing_by.items()},
            lines=[line for line in lines if line is not None],
            bases=bases,
            gas_waiting=waiting,
            gas_empty=gas_empty,
            gas_auto=self.mode(bot, "auto_gas") == "auto",
            gas_short=bool(getattr(bot.copilot.behaviors.get("auto_gas"), "gas_short", False)),
            expected=self._expected(bot),
        )

    def _idle_buildings(self, bot: CopilotBot, snap: Any) -> list[tuple[str, str]]:
        """Production that could make a unit now and does not, and whose job it is
        (2026-11-26, the Zerg session: the measure had counted larva piling up while there was
        no money, and the injects made more larva with the copilot on):
          - an army building (the coach's `trains`) idle as the coach sees it (`_is_idle`: no
            orders; Protoss: powered, a warp gate off its cooldown, which no order shows),
            with the money and supply for the cheapest unit it can make now (its tech lab, its
            required building: `can_make`): the player's
          - Zerg's larva piling up (3 or more; auto_worker keeps a share for you), with an army
            unit it can make now: the player's
          - a townhall that trains workers (the race's worker_trainers: not a Zerg hatchery,
            lair or hive) while auto_worker is on auto, short of its own target, with supply:
            auto_worker's"""
        out: list[tuple[str, str]] = []
        coach = bot.copilot.coach
        trains = coach.trains
        own = snap.own if snap is not None else {}
        have = {u.type_name for u in own.values() if u.build_progress >= 1.0}
        is_idle = getattr(coach, "_is_idle", None)
        for s in bot.structures.ready:
            name = s.type_id.name
            if s.is_flying or name not in trains:
                continue
            view = own.get(s.tag)
            idle = is_idle(view) if callable(is_idle) and view is not None else not raw_orders(s)
            if idle and can_make(bot, coach, name, view.addon if view else None, have):
                out.append((name, "player"))
        zerg = bot.copilot.race is not None and bot.copilot.race.name == "zerg"
        if zerg and len(bot.larva) >= 3 and can_make(bot, coach, "LARVA", None, have):
            out.append(("LARVA", "player"))
        worker = bot.copilot.behaviors.get("auto_worker")
        target = getattr(worker, "target", None)
        count = getattr(worker, "worker_count", None)
        short = (
            self.mode(bot, "auto_worker") == "auto"
            and snap is not None
            and callable(target)
            and callable(count)
            and target(snap) > count(snap)
            and bot.supply_left >= 1
        )
        trainers = bot.copilot.race.worker_trainers if bot.copilot.race is not None else ()
        if short:
            for h in bot.townhalls.ready:
                if not raw_orders(h) and not h.is_flying and h.type_id.name in trainers:
                    out.append((h.type_id.name, "auto_worker"))
        return out

    def _build_line(self, bot: CopilotBot, snap: Any, rule: str, text: str) -> CoachLine | None:
        coach = bot.copilot.coach
        tracker = coach.tracker
        if tracker is None:
            return None
        current = coach.status.current if coach.status is not None else None
        # the steps the line is about (the coach's own record): every one of them started.
        # (Matching the words found the wrong steps: "two gateways" is the build's third and
        # fourth gateway, not the first one, whose word is in it; round 1, 2026-11-24.)
        steps = coach.line_steps.get(text, ())
        started = bool(steps) and all(i in tracker.done for i in steps)
        blocked = (
            current is not None
            and current.index in steps
            and coach.waiting_for(current, snap) is not None
        )
        return CoachLine(rule, text, started=started, blocked=blocked)

    def _expected(self, bot: CopilotBot) -> dict[str, tuple[float, float]]:
        """Remind mode: the lines the player waits for: (since when the need began, since
        when the line is due). A line said since the need began answers it."""
        t = bot.time
        out: dict[str, tuple[float, float]] = {}
        if self.mode(bot, "auto_supply") == "remind":
            coming = pending(bot, self.hands.supply) if self.hands else 0
            short = 0 < bot.supply_cap < 200 and bot.supply_left <= 2 and not coming
            since = self._need("expect:supply", t, short)
            if since is not None:
                out["supply_soon"] = (since, self._due(bot, "supply_soon", since, since, t))
        if self.mode(bot, "auto_worker") == "remind":
            # as the coach sees it: something that makes workers idle (Zerg: a larva, the Zerg
            # coach's rule; a hatchery makes no drones), and one affordable (2026-11-25:
            # zvtbane's 3:35 "no worker_idle line" while every larva went to zerglings)
            if self.hands is not None and self.hands.race == "zerg":
                idle = list(bot.larva)
            else:
                idle = [h for h in bot.townhalls.ready if not raw_orders(h)]
            worker = self.hands.worker if self.hands else UnitTypeId.SCV
            affordable = bot.minerals >= bot.calculate_cost(worker).minerals
            wanted = (
                bool(idle) and affordable and self._worker_count(bot) < self._worker_target(bot)
            )
            since = self._need("expect:workers", t, wanted)
            if since is not None and wanted and t - since >= TOWNHALL_IDLE_S:
                due = self._due(bot, "worker_idle", since, since + TOWNHALL_IDLE_S, t)
                out["worker_idle"] = (since, due)
        if self.mode(bot, "idle_worker") == "remind":
            since = self._need("expect:idle", t, bool(self._idle_workers(bot)))
            if since is not None:
                out["idle_worker"] = (since, since)
        return out

    def _due(self, bot: CopilotBot, rule: str, since: float, base: float, t: float) -> float:
        """When this need's line is due: once the coach may speak (its cooldown with the
        backoff, its per-minute cap: it holds a line back on purpose; round 3, 2026-11-25,
        deviation 172), the latest such time seen in this need, so a cap slot that just freed
        does not count as missed before the coach could take it."""
        key = (rule, since)
        due = max(base, bot.copilot.coach.next_allowed(rule, t), self._dues.get(key, base))
        self._dues = {k: v for k, v in self._dues.items() if k[0] != rule or k == key}
        self._dues[key] = due
        return due

    def _need(self, key: str, t: float, now: bool) -> float | None:
        """Since when this need began (None: not needed); gone less than NEED_GRACE_S, it is
        the same need."""
        if now:
            self._need_gone.pop(key, None)
            return self._need_since.setdefault(key, t)
        if key not in self._need_since:
            return None
        gone = self._need_gone.setdefault(key, t)
        if t - gone >= NEED_GRACE_S:
            self._need_since.pop(key, None)
            self._need_gone.pop(key, None)
        return None

    # ------------------------------------------------------------ the end

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        self._totals(bot.time)
        bot.telemetry.emit("simtest_results", **asdict(self.results))
        # no leave() here: the scenario's step runs before the copilot's, which would then
        # send to a game already left ("Not in a game"); the game's time limit ends it

    def _totals(self, t: float) -> None:
        r = self.results
        r.end_s = round(t, 1)
        r.player_idle_banked_s = round(self.detectors.player_idle_s, 1)
        r.player_blocked_s = round(self.detectors.player_blocked_s, 1)
        for name in (
            "worker_idle_production_s",
            "worker_held_s",
            "army_idle_production_s",
            "idle_worker_s",
            "imbalance_s",
            "gas_wait_s",
        ):
            setattr(r, name, round(getattr(r, name), 1))
        r.actions = self.hands.actions if self.hands else 0
        r.apm = round(r.actions / max(1.0, t / 60.0), 1)

    def report(self, error: str | None, summary: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        if not self.finished:  # the game ended first (a win, a loss, an error)
            self._totals(self._t)
            r.notes.append(f"the game ended at {self._t:.0f} s, before the {self.end_s:.0f} s end")
        return {"scenario": "simtest", "ok": error is None, "error": error, **asdict(r)}


MADE_FROM = {"ARCHON": UnitTypeId.HIGHTEMPLAR}  # nothing trains it: two of these merge
NOT_ARMY = frozenset({"DRONE", "OVERLORD"})  # a larva's other jobs (auto_worker, auto_supply)


def can_make(bot: Any, coach: Any, building: str, addon: str | None, have: set[str]) -> bool:
    """The building (or "LARVA") can make an army unit now: its tech lab where one is needed,
    its required building, and the minerals, gas and supply for it (the game data's: the
    coach's facts; the coach's idle_burst picks the cheapest the same way)."""
    facts = coach.facts
    for unit, row in coach.trains.get(building, {}).items():
        if unit in NOT_ARMY or (row.techlab and addon != "TECHLAB"):
            continue
        if row.requires is not None and row.requires not in have:
            continue
        cost = facts.costs.get(unit)
        if cost is None:
            continue
        supply = facts.supply.get(unit, 0.0)
        if bot.minerals >= cost[0] and bot.vespene >= cost[1] and bot.supply_left >= supply:
            return True
    return False


def production_room(bot: CopilotBot, race: str, c: Any) -> bool:
    """Room for one more production building: Zerg, town halls under max_hatcheries; the
    others, their barracks / gateways (warp gates too) under production_per_base a base."""
    halls = bot.townhalls.amount + pending(bot, UnitTypeId.HATCHERY)
    if race == "zerg":
        return bool(halls < c.max_hatcheries)
    kind = PRODUCTION[race]
    have = bot.structures(kind).amount + pending(bot, kind)
    if race == "protoss":
        have += bot.structures(UnitTypeId.WARPGATE).amount
    return bool(have < c.production_per_base * max(1, bot.townhalls.ready.amount))


ALLY = 2  # Unit.alliance
ALLY_OUT = 25.0  # the ally's army this far from its bases: out (we attack with it)


def center_of(units: list[Seen]) -> tuple[float, float] | None:
    from scenarios.sim_army import center

    return center(units)


# ---------------------------------------------------------------- running it


def run_simtest(
    cfg: Config,
    *,
    profile: str | None = None,
    seed: int | None = None,
    minutes: float | None = None,
    strict: bool = False,
) -> int:
    """0: ran to the end; 1: an error, or with `strict` any mark (the suites: a fixed seed's
    game with a finding fails; test audit, 2026-11-25)."""
    sim = load_simtest()
    profile = profile or sim.profile
    if profile not in sim.profiles:
        print(f"[simtest] profile {profile!r}: not one of {sorted(sim.profiles)}")
        return 2
    seed = sim.seed if seed is None else seed
    minutes = minutes or sim.minutes
    end_s = minutes * 60.0
    cfg = with_overrides(cfg, {"coach": {"chat_next": False}})
    player = SimPlayer(sim, profile, seed, end_s)
    g = cfg.game
    print(
        f"[simtest] {g.race} vs {g.opponent.race} {g.opponent.difficulty} on {g.map}, "
        + (f"{describe(g)}, " if g.mode != "1v1" else "")
        + f"build {cfg.coach.build or 'none'}, profile {profile}, seed {seed}, "
        + f"{minutes:g} min, fast",
        flush=True,
    )
    with wall_limit(cfg.limits.max_wall_s, "simtest"):
        outcome = run_copilot_game(
            cfg,
            realtime=False,
            run_prefix=f"simtest-{g.race}",
            scenario=player,
            game_time_limit=int(end_s) + 1,  # ends it just after the player is done
            random_seed=seed,
        )
    results = player.report(outcome.error, outcome.summary)
    write_json(outcome.run_dir / "simtest.json", results)
    print_report(results)
    print(f"  details: {outcome.run_dir / 'simtest.json'}", flush=True)
    code = exit_code(results, outcome.error, strict)
    if code and not outcome.error:
        print(f"[simtest] strict: {len(results['marks'])} mark(s): FAIL", flush=True)
    return code


def exit_code(results: dict[str, Any], error: str | None, strict: bool) -> int:
    """1 on a game error, or with `strict` on any mark; else 0 (the marks are findings to read)."""
    if error:
        return 1
    return 1 if strict and results.get("marks") else 0


def print_report(r: dict[str, Any]) -> None:
    reactions = r.get("reactions") or []
    mean = sum(reactions) / len(reactions) if reactions else math.nan
    print(
        f"\n[simtest] {r['race']} build {r['build']} profile {r['profile']} seed {r['seed']}: "
        f"{'ran to the end' if r['ok'] else 'ERROR ' + str(r['error'])} ({r.get('end_s')} s)"
    )
    print(f"  modes: {r['modes']}; not played: {r['not_played'] or 'none'}")
    print(
        f"  steps done {len(r['steps_done'])}, skipped on purpose {len(r['steps_skipped'])} "
        f"(came back to {len(r.get('steps_came_back') or [])}), "
        f"given up {len(r['steps_given_up'])} {r['steps_given_up']}"
    )
    print(f"  army ordered {r['units']}, army orders {r['army_orders']}; duties {r['duties']}")
    print(
        f"  lines heard {r['lines_heard']}; reactions {len(reactions)} (mean {mean:.1f} s), "
        f"ignored {r['ignored']}; mistakes {r['mistakes']}"
    )
    print(f"  actions {r['actions']} ({r['apm']} a minute)")
    idle = r.get("player_idle_banked_s") or 0
    print(f"  the player's production idle while banked: {idle} s (counted, not marked)")
    for note in r.get("notes") or []:
        print(f"  note: {note}")
    print(f"  marks {len(r['marks'])}:")
    for m in r["marks"]:
        print(f"    {m['clock']}  [{m['detector']}] {m['note']}")
