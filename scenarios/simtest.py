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
  - the army: scenarios/sim_army.py's ArmyBrain decides each look (gather at the natural,
    defend a base, attack at its supply or time, retreat from a fight it loses); the player
    gives its orders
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
What it measures while it plays, the marks' look and the value report's tally, is
scenarios/sim_tally.py (code audit, 2026-11-26); this module plays.
Passing: the game runs to the end without an error. Marks are findings, not failures, unless
--strict (the suites' simtests): then any mark fails the run (exit_code).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.config import SUPPORT_TYPES, Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.teams import TOWNHALLS as TOWNHALL_NAMES
from copilot.teams import describe, enemy_starts, team_seed
from copilot.wall_limit import wall_limit
from scenarios.recording import silent_voice
from scenarios.sim_army import (
    ArmyBrain,
    Seen,
    army_orders,
    count_mix,
    produce_order,
    support_lead,
)
from scenarios.sim_detectors import Detectors, Observation
from scenarios.sim_profile import Apm, NeverCame, Scheduler, SimtestConfig, load_simtest
from scenarios.sim_races import (
    PRODUCTION,
    TOWNHALLS,
    Hands,
    Sent,
    base_of,
    is_swap,
    pending,
    raw_orders,
    swap_donor,
)
from scenarios.sim_tally import (
    Needs,
    Results,
    Tally,
    expected,
    held_for_step,
    idle_why,
    note_firsts,
    observe,
    report,
    totals,
    worker_makers_idle,
    workers_enough,
    workers_seen,
    workers_short,
)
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
WORKER_IDLE_S = 10.0  # idle_worker off: an idle worker this long is sent to mine
GAS_PER_BUILDING = 3
QUEEN = "QUEEN"  # a build step auto_queens makes while it is on auto (_copilots)
WORKERS_PER_BASE = 16
MAX_WORKERS = 66
SUPPORT = frozenset(SUPPORT_TYPES)  # follow the fighters in an attack (sim_army.army_orders)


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
        self.tally = Tally(self.results)  # what it measures (scenarios/sim_tally.py)
        self.needs = Needs()  # remind mode: the lines it waits for
        self.hands: Hands | None = None
        self.finished = False
        self._next_think = 0.0
        self._next_firsts = 0.0  # _firsts: once a game second
        self._next_produce = 0.0
        self._next_army = 0.0
        self._never_came = NeverCame()
        self._t = 0.0  # the game time last seen
        self._steps: tuple[BuildStep, ...] = ()
        self._index = 0
        self._step_ready: float | None = None  # when the current step's reaction is over
        self._step_due: float | None = None
        self._sent: Sent | None = None  # the current step's build order, until it shows
        self._retry: int | None = None  # a step whose build order was not taken: ordered again
        self._skip_decided: dict[int, bool] = {}
        self._skipped: dict[int, float] = {}  # skipped step -> when the player comes back to it
        self._said: list[tuple[str, str]] = []  # (rule, text) spoken since the last step
        self._overrides: list[int] = []  # lease tags taken back since the last step
        self._pending: dict[str, float] = {}  # duty -> when to act on its line
        self._need_since: dict[str, float] = {}  # duty -> since when it is needed
        self._idle_since: dict[int, float] = {}  # worker / townhall tag -> idle since
        self._last_think = 0.0
        self._holds_seen = False
        self._took_held_at: float | None = None  # spend_held took the supply building's money
        self._heard_now: list[tuple[str, str]] = []  # lines said, for the next think
        self._rally_spot: Point2 | None = None
        self._rallied: set[int] = set()  # townhalls whose worker rally was set (or forgotten)
        self._fed: set[int] | None = None  # townhalls fed or not to feed (the first ones)
        self._forgot: dict[int, bool] = {}  # townhall -> its rally forgotten (the profile)

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        race = bot.copilot.race
        assert race is not None
        r = self.results
        r.race = race.name
        self.hands = Hands(bot, SyntheticHuman(bot), race.name, notes=r.notes)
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

        bot.copilot.speaker = silent_voice(bot)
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
                if any(h.who == "auto_supply" for h in holds):  # supply_blocked's took_held_s
                    self._took_held_at = bot.time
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
            if await self._do_duty(bot, duty, heard=True):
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
        refused = step.index == self._retry and step.index in getattr(tracker, "on_order", {})
        if tracker is not None and step.index in tracker.done and not refused:
            return True  # (not the order the game refused: the tracker counts it a while)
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
        if self._sent is not None:  # the step's build order, sent at an earlier look
            step = self._steps[self._index]
            shown = self.hands.check(self._sent)
            stamp = f"{int(t // 60)}:{int(t % 60):02d} {step.item}"
            if shown is False and t - (self._step_due or t) <= self.sim.step_give_up_s:
                return False  # on its way (the coach's tracker may count the order already)
            if shown is False:
                r.steps_given_up.append(f"{stamp} ({self.hands.why})")
                self._next_step()
                return False
            self._sent = None
            if shown:
                r.steps_done.append(stamp)
                self._next_step()
                return False
            self._retry = self._index  # not taken: ordered again, another spot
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
        skips = step.item not in self.profile.skip_never and self.sched.skips(step.index)
        if self._skip_decided.setdefault(step.index, skips):
            r.steps_skipped.append(stamp)
            self._skipped[step.index] = t + self.profile.skip_return_s
            self._next_step()
            return False
        done = await self._do_step(bot, step)
        if done and self.hands.sent is not None:  # a worker's build: done once it shows
            self._sent = self.hands.sent
            return True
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
        swap = is_swap(step)  # an add-on swap: whose add-on, from the build
        donor = swap_donor(self._steps, step) if swap else None
        base = base_of(step) if self.hands.race == "protoss" else None  # its words: where
        return await self.hands.make(
            UnitTypeId[step.item], swap=swap, donor=donor, fit=True, base=base
        )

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
        self._sent = self._retry = None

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
        # "build ordered": its worker is on its way, the money not spent yet
        whys = ("", "not affordable", "build ordered")
        return due and (self.hands is None or self.hands.why in whys)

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

    async def _do_duty(self, bot: CopilotBot, duty: str, heard: bool = False) -> bool:
        """`heard`: the coach's remind line said it. A worker line is then done as said, one
        worker at an idle townhall (or a larva) when it is affordable with the supply for it,
        like a person told "补农民" (2026-12-01, deviation 200: the player checked its own
        target again, 16 a finished base + 3 a gas building, and ignored three of the coach's
        lines while the natural was being built; r3-terran-3rax 20 SCVs from 2:30 to 3:44).
        Zerg makes the coach's whole gap at once from the larva there (`_drones_as_said`).
        Off mode, and remind with no line (remind_fallback_s): its own target."""
        assert self.hands is not None
        hands, r = self.hands, self.results
        if duty == "auto_supply":
            done = await hands.supply_building()
        elif duty == "auto_worker" and heard and hands.race == "zerg":
            done = await self._drones_as_said(bot) > 0
        elif duty == "auto_worker":
            wanted = heard or self._worker_count(bot) < self._worker_target(bot)
            done = wanted and await hands.train_worker()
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

    async def _drones_as_said(self, bot: CopilotBot) -> int:
        """A Zerg player told "补农民" morphs the drones the coach is short of (auto_worker's
        target and count: workers_short, the tally's yardstick) from the larva there, as many
        as the money, the supply and the larva allow, each order an action (the first is the
        duty's own). 2026-12-01, r3-zerg-zvtbane: one drone a line, 7 lines from 2:45 to 4:56
        and 30 drones at 5:00 of 32, while the build's zerglings and queens took the rest. A
        hatchery makes one worker at a time, so Terran and Protoss stay at one a line."""
        assert self.hands is not None
        t = bot.time
        short = workers_short(
            bot, lambda: self._worker_count(bot), lambda: self._worker_target(bot)
        )
        n = min(short, self.hands.drones_room())
        if n <= 0:
            return 0
        extra = 0
        while extra < n - 1 and self.apm.take(t):
            extra += 1
        made = await self.hands.drones(1 + extra)
        self.apm.tokens += max(0, extra - max(0, made - 1))  # actions not spent
        self.results.drones_as_said += made
        return made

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

    def _step_cost(self, bot: CopilotBot) -> tuple[int, int]:
        """What the build's current step costs, minerals and gas (the money it waits for)."""
        if self._index >= len(self._steps):
            return 0, 0
        step = self._steps[self._index]
        item = UpgradeId[step.item] if step.kind == "upgrade" else UnitTypeId[step.item]
        cost = bot.calculate_cost(item)
        return int(cost.minerals), int(cost.vespene)

    async def _produce(self, bot: CopilotBot, dt: float) -> bool:
        """One unit of the army mix, the one furthest below its share. It keeps spending down
        to a small reserve, and while it saves for the build's step, down to that step's cost
        (step 3, 2026-11-25: before, no army at all while saving; 6-12 army supply by 5:00),
        its gas too (2026-11-27: minedrop's combat shield, 100/100, was given up "not
        affordable" after 60 s of marauders, medivacs and mines taking the gas)."""
        assert self.hands is not None
        t = bot.time
        army = bot.copilot.coach.army
        if not army or t < self._next_produce:
            return False
        reserve = 100 if self.mode(bot, "auto_supply") == "auto" else 0  # leave the supply some
        reserve = max(reserve, self.held(bot), self.sim.army.produce_reserve)  # the Save line
        step_minerals, step_gas = self._step_cost(bot) if self.saving(bot) else (0, 0)
        floor = reserve + step_minerals
        if bot.minerals < floor + 50:
            return False
        race = bot.copilot.race
        have = count_mix(  # a sieged tank, an observer in surveillance mode: by the race's aliases
            [u.type_id.name for u in bot.units],
            list(army),
            race.same_as if race is not None else (lambda name: frozenset({name})),
        )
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
            name = await self._produce_one(bot, army, have, weight, total, floor, step_gas)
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
        gas_floor: int = 0,
    ) -> str | None:
        """Order one unit of the mix, the one furthest below its share that can be made now
        and leaves `floor` minerals (and `gas_floor` gas, if it costs gas); its name, or None.
        One below its share that only waits for minerals (and has a maker: `could_make`) is
        waited for: no type at or over its share meanwhile (2026-12-04, adept: 40 sentries to
        21 adepts for a 12:2 mix, the 50-mineral sentry bought each time the money passed 50
        on its way to an adept's 100). Waiting for gas, the others go on (gas can take long)."""
        assert self.hands is not None
        t = bot.time
        waiting = False  # a type below its share waits for its minerals
        for name in produce_order(army, have, total, SUPPORT):
            if self._never_came.paused(name, t):
                continue
            below = have[name] < army[name] / weight * total
            if waiting and not below:
                break  # sorted by share: the rest are at or over theirs too
            unit = MADE_FROM.get(name, UnitTypeId[name])  # an archon: two high templar
            cost = bot.calculate_cost(unit)
            if cost.vespene and bot.vespene - cost.vespene < gas_floor:
                continue  # it would eat into the step's gas (or there is not enough)
            if bot.minerals - cost.minerals < floor:
                waiting = waiting or (below and self.hands.could_make(unit))
                continue  # ...or its money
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
        # every known enemy building (creep tumors are not: hidden, and a human does not chase
        # them with the army), and the map's bases that are not ours or the ally's: where the
        # army looks once nothing known is left (Steven, 2026-12-14: the army stood still)
        buildings = [
            (s.position.x, s.position.y)
            for s in bot.enemy_structures
            if not s.type_id.name.startswith("CREEPTUMOR")
        ]
        homes = [h.position for h in bot.townhalls] + [Point2(h) for h in ally_homes]
        bases: list[Point2] = list(bot.expansion_locations_list)
        hunt = [(p.x, p.y) for p in bases if all(p.distance_to(h) > HOME_BASE for h in homes)]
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
            buildings,
            hunt,
        )
        r = self.results
        r.attacks, r.retreats, r.defends = (
            self.brain.attacks,
            self.brain.retreats,
            self.brain.defends,
        )
        if not plan.kind or plan.target is None:
            return False
        # support units follow the fighters in an attack (sim_army.army_orders)
        support = [u.type_id.name in SUPPORT for u in army]
        lead = support_lead(plan, ours, support)
        r.support_lead_max = max(r.support_lead_max, round(lead, 1))
        orders = army_orders(plan, ours, support)
        if not orders:
            return False
        for order in orders:
            ability = AbilityId.ATTACK_ATTACK if order.kind == "attack" else AbilityId.MOVE_MOVE
            tags = [army[i].tag for i in order.units]
            await self.hands.order(tags, ability, Point2(order.target))
        r.army_orders += 1
        if plan.everyone:
            bot.telemetry.emit(
                "sim_army",
                t=round(t, 1),
                phase=plan.phase,
                reason=plan.reason,
                target=plan.target,
                units=sum(len(o.units) for o in orders),
                support=sum(len(o.units) for o in orders if o.target != plan.target),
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
        self._firsts(bot, snap)
        obs = observe(bot, snap, said, self._mode_of(bot), self._expected(bot), self._took_held_at)
        self._tally(bot, obs)
        obs.said = [rule for rule, _ in said]
        overrides, self._overrides = self._overrides, []
        obs.overrides = overrides
        for name, note in self.detectors.step(obs):
            mark = bot.copilot.mark(note, snap, source="simtest", detector=name)
            self.results.marks.append({"clock": mark["clock"], "detector": name, "note": note})

    def _firsts(self, bot: CopilotBot, snap: Any) -> None:
        """Results.firsts and plan_phases, once a game second (deviation 340's measurement)."""
        t, r = bot.time, self.results
        if t < self._next_firsts:
            return
        self._next_firsts = t + 1.0
        note_firsts(r.firsts, t, snap)
        plan = bot.copilot.coach.plan
        if plan is not None and len(r.plan_phases) <= plan.at:
            r.plan_phases.append([round(t, 1), plan.phase.label])

    def _mode_of(self, bot: CopilotBot) -> Callable[[str], str]:
        return lambda assist: self.mode(bot, assist)

    def _tally(self, bot: CopilotBot, obs: Observation) -> None:
        """This step into the tally (scenarios/sim_tally.py), from the game as it is."""
        mode = self._mode_of(bot)
        zerg = self.hands is not None and self.hands.race == "zerg"

        def enough() -> bool:
            count, target = (lambda: self._worker_count(bot)), (lambda: self._worker_target(bot))
            return workers_enough(bot, count, target)

        self.tally.step(
            obs,
            int(bot.supply_workers),
            workers_seen(bot),
            worker_makers_idle(bot, zerg, enough),
            held_for_step(bot),
            lambda tag, p: idle_why(bot, mode, tag, p),
        )

    def _expected(self, bot: CopilotBot) -> dict[str, tuple[float, float]]:
        """Remind mode: the lines the player waits for (scenarios/sim_tally.py expected)."""
        return expected(
            bot,
            self.needs,
            self._mode_of(bot),
            self.hands,
            lambda: self._worker_count(bot),
            lambda: self._worker_target(bot),
            lambda: bool(self._idle_workers(bot)),
        )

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
        idle_s, blocked_s = self.detectors.player_idle_s, self.detectors.player_blocked_s
        totals(self.results, t, idle_s, blocked_s, self.hands.actions if self.hands else 0)

    def report(self, error: str | None, summary: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        if not self.finished:  # the game ended first (a win, a loss, an error)
            self._totals(self._t)
            r.notes.append(f"the game ended at {self._t:.0f} s, before the {self.end_s:.0f} s end")
        return report(r, error)


MADE_FROM = {"ARCHON": UnitTypeId.HIGHTEMPLAR}  # nothing trains it: two of these merge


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
HOME_BASE = 6.0  # a base of the map this close to a town hall of ours or the ally's: not hunted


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
    long: bool = False,
) -> int:
    """0: ran to the end; 1: an error, or with `strict` any mark (the suites: a fixed seed's
    game with a finding fails; test audit, 2026-11-25). `long`: a one-off full game, at most
    limits.long_wall_s of wall time instead of max_wall_s (Steven, 2026-12-14: 8 minutes; it
    still ends as soon as the game does)."""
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
    # 3v3: the seed-th of the map's team_seeds (the Computer allies on our side; deviation 357)
    team = team_seed(g, seed)
    sc2_seed = seed if team is None else team
    if team is not None:
        print(f"[simtest] 3v3: SC2 seed {team}, the {seed}-th checked one", flush=True)
    cap = cfg.limits.long_wall_s if long else cfg.limits.max_wall_s
    with wall_limit(cap, "simtest (--long)" if long else "simtest"):
        outcome = run_copilot_game(
            cfg,
            realtime=False,
            run_prefix=f"simtest-{g.race}",
            scenario=player,
            game_time_limit=int(end_s) + 1,  # ends it just after the player is done
            random_seed=sc2_seed,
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
    print(
        f"  army ordered {r['units']}, army orders {r['army_orders']}; duties {r['duties']}"
        + (f" ({r['drones_as_said']} drones on a line)" if r.get("drones_as_said") else "")
        + f"; support ahead of the army at most {r.get('support_lead_max', 0)}"
    )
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
