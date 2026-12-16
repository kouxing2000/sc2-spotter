"""What the simulated player measures while it plays (scenarios/simtest.py; code audit,
2026-11-26: this was about a third of SimPlayer, whose job is to play).

Two halves:
  reading the game  functions of the bot that hand back plain data and keep no state:
                    observe() (the detectors' Observation, scenarios/sim_detectors.py),
                    idle_buildings(), build_line(), expected() (with Needs), workers_seen(),
                    worker_makers_idle(), workers_enough(), held_for_step(), idle_why()
  counting          pure, tested without SC2 (tests/test_simtest.py): Needs (since when a need
                    began, when its line is due), Tally (the value report's macro numbers into
                    Results), totals() and report()

The tally (the value report's macro numbers, scenarios/value.py; 2026-11-25), every step, the
same whoever does the job: worker production idle (a townhall free, Zerg: a larva, while
workers are short of auto_worker's own target, with supply and 50 minerals; the time
auto_worker holds the drones back for the build's step, Z39, is worker_held_s), army production
idle (the player's), workers without orders, a base IMBALANCE over its ideal while another is
IMBALANCE under, something that waits on gas (the coach's gas_wait: the minerals would pay,
the gas would not), and the workers at WORKERS_AT.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.snapshot import WORKERS
from copilot.telemetry.refusals import unexpected
from scenarios.sim_detectors import CoachLine, Observation
from scenarios.sim_races import pending, raw_orders

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD_RULES = ("build_next", "build_behind", "build_ready", "build_prereq")
TOWNHALL_IDLE_S = 5.0  # remind: an idle townhall this long, the worker line is due
# remind: a need (an idle townhall, supply short) gone this briefly is the same need: the
# coach's streak goes on (its backoff), the line said earlier in it answers it (the sloppy
# run's 5:51 mark, 2026-11-24: the worker target flickered as you trained one)
NEED_GRACE_S = 3.0
IMBALANCE = 4  # the tally: a base this many over its ideal while another is this many under
IDLE_SEEN_S = 5.0  # the tally: a worker idle this long is named (idle_seen), once a stretch
IDLE_SEEN_MAX = 40  # names kept a game
WORKERS_AT = (180.0, 300.0, 480.0)  # the tally: workers at 3:00, 5:00, 8:00
NOT_ARMY = frozenset({"DRONE", "OVERLORD"})  # a larva's other jobs (auto_worker, auto_supply)
# the tally's seconds, rounded at the end (totals)
TALLIED = (
    "worker_idle_production_s",
    "worker_held_s",
    "army_idle_production_s",
    "idle_worker_s",
    "imbalance_s",
    "gas_wait_s",
)

Mode = Callable[[str], str]  # an assist's mode now (off, remind, auto)
Why = Callable[[int, tuple[float, float]], dict[str, Any]]  # idle_why for a worker, where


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
    drones_as_said: int = 0  # Zerg: drones morphed on a heard worker line (_drones_as_said)
    lines_heard: dict[str, int] = field(default_factory=dict)
    reactions: list[float] = field(default_factory=list)  # seconds, to a remind line
    ignored: int = 0
    mistakes: dict[str, int] = field(default_factory=dict)
    actions: int = 0
    apm: float = 0.0
    army_orders: int = 0
    # how much nearer the attack's target a support unit was than the fighters' center, at most
    # (each army look; sim_army.support_lead): a medivac alone ahead of the army is large
    support_lead_max: float = 0.0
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
    # game seconds each upgrade was first researched and each unit type (no building, no
    # worker) first out, and each plan phase began: [seconds, label] (auto_chrono's key path is
    # measured by these, deviation 340)
    firsts: dict[str, float] = field(default_factory=dict)
    plan_phases: list[list[Any]] = field(default_factory=list)


# ---------------------------------------------------------------- counting (pure)


def note_firsts(firsts: dict[str, float], t: float, snap: Any) -> None:
    """Results.firsts: each upgrade researched and each unit type out (finished; no building,
    no worker) the first time it is seen, at `t` game seconds."""
    for name in snap.upgrades:
        firsts.setdefault(name, round(t, 1))
    for u in snap.own.values():
        if u.is_structure or u.build_progress < 1.0 or u.type_name in WORKERS:
            continue
        firsts.setdefault(u.type_name, round(t, 1))


class Needs:
    """Remind mode: since when each need the player waits on began, and when its line is due."""

    def __init__(self) -> None:
        self._since: dict[str, float] = {}  # expected line -> since when it is needed
        self._gone: dict[str, float] = {}  # expected line -> since when not needed
        self._dues: dict[tuple[str, float], float] = {}  # (rule, need began) -> its line's due

    def need(self, key: str, t: float, now: bool) -> float | None:
        """Since when this need began (None: not needed); gone less than NEED_GRACE_S, it is
        the same need."""
        if now:
            self._gone.pop(key, None)
            return self._since.setdefault(key, t)
        if key not in self._since:
            return None
        gone = self._gone.setdefault(key, t)
        if t - gone >= NEED_GRACE_S:
            self._since.pop(key, None)
            self._gone.pop(key, None)
        return None

    def due(self, rule: str, since: float, base: float, allowed: float) -> float:
        """When this need's line is due: once the coach may speak (`allowed`: its cooldown with
        the backoff, its per-minute cap: it holds a line back on purpose; round 3, 2026-11-25,
        deviation 172), the latest such time seen in this need, so a cap slot that just freed
        does not count as missed before the coach could take it."""
        key = (rule, since)
        due = max(base, allowed, self._dues.get(key, base))
        self._dues = {k: v for k, v in self._dues.items() if k[0] != rule or k == key}
        self._dues[key] = due
        return due


@dataclass(frozen=True)
class WorkerSeen:
    tag: int
    order: int | None  # its first order's raw ability id; None: no orders (idle)
    at: tuple[float, float]


class Tally:
    """The copilot's jobs as they went, each step (the module's docstring), into `results`."""

    def __init__(self, results: Results) -> None:
        self.results = results
        self._t: float | None = None  # the game time the tally last counted
        self._idle_from: dict[int, float] = {}  # worker -> idle since
        self._idle_named: set[int] = set()  # named in this idle stretch
        self._last_order: dict[int, int] = {}  # worker -> its last order's raw ability id
        self._idle_why_at: dict[int, dict[str, Any]] = {}  # worker -> idle_why as it stood

    def step(
        self,
        obs: Observation,
        supply_workers: int,
        workers: Sequence[WorkerSeen],
        makers_idle: int,
        held: bool,
        why: Why,
    ) -> None:
        """`makers_idle`: worker_makers_idle; `held`: held_for_step; `why`: idle_why, asked for
        a worker as it stands idle."""
        r, t = self.results, obs.t
        dt = t - self._t if self._t is not None else 0.0
        self._t = t
        for at in WORKERS_AT:
            if t >= at and str(int(at)) not in r.workers_at:
                r.workers_at[str(int(at))] = supply_workers
        idle = []
        for w in workers:
            if w.order is not None:
                self._last_order[w.tag] = w.order
            else:
                idle.append(w)
        self._name_idle(idle, t, why)
        if dt <= 0:
            return
        if makers_idle and held:
            r.worker_held_s += dt * makers_idle  # kept for the build's step on purpose (Z39)
        else:
            r.worker_idle_production_s += dt * makers_idle
        r.army_idle_production_s += dt * sum(1 for _, owner in obs.idle if owner == "player")
        r.idle_worker_s += dt * len(idle)
        over = any(a - i >= IMBALANCE for a, i in obs.bases)
        if over and any(i - a >= IMBALANCE for a, i in obs.bases):
            r.imbalance_s += dt
        if obs.gas_waiting is not None:
            r.gas_wait_s += dt

    def _name_idle(self, idle: list[WorkerSeen], t: float, why: Why) -> None:
        """A worker idle IDLE_SEEN_S: one idle_seen row a stretch (see Results)."""
        tags = {w.tag for w in idle}
        self._idle_from = {k: v for k, v in self._idle_from.items() if k in tags}
        self._idle_why_at = {k: v for k, v in self._idle_why_at.items() if k in tags}
        self._idle_named &= tags
        for w in idle:
            if w.tag not in self._idle_from:  # it just stood: what idle_worker made of it then
                self._idle_why_at[w.tag] = why(w.tag, w.at)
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
                    "at": [round(w.at[0]), round(w.at[1])],
                    "before": before,  # its last order before it stood
                }
                | self._idle_why_at.get(w.tag, {})
            )


def totals(
    r: Results, t: float, player_idle_s: float, player_blocked_s: float, actions: int
) -> None:
    """The end: the tally's seconds rounded, the detectors' counts, the player's actions."""
    r.end_s = round(t, 1)
    r.player_idle_banked_s = round(player_idle_s, 1)
    r.player_blocked_s = round(player_blocked_s, 1)
    for name in TALLIED:
        setattr(r, name, round(getattr(r, name), 1))
    r.actions = actions
    r.apm = round(r.actions / max(1.0, t / 60.0), 1)


def report(r: Results, error: str | None) -> dict[str, Any]:
    return {"scenario": "simtest", "ok": error is None, "error": error, **asdict(r)}


# ---------------------------------------------------------------- reading the game


def workers_seen(bot: CopilotBot) -> list[WorkerSeen]:
    out = []
    for w in bot.workers:
        orders = raw_orders(w)
        out.append(WorkerSeen(w.tag, orders[0] if orders else None, (w.position.x, w.position.y)))
    return out


def idle_why(bot: CopilotBot, mode: Mode, tag: int, p: tuple[float, float]) -> dict[str, Any]:
    """What the copilot's idle_worker makes of an idle worker (its own checks)."""
    from copilot.macro.base import mech_army

    out: dict[str, Any] = {"idle_worker": mode("idle_worker")}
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


def held_for_step(bot: CopilotBot) -> bool:
    """auto_worker held drones back for the build's step at its last step (Zerg's
    LarvaDrones, Z39: `_yield_at` is that step's loop, None when it did not)."""
    worker = bot.copilot.behaviors.get("auto_worker")
    return getattr(worker, "_yield_at", None) is not None


def worker_makers_idle(bot: CopilotBot, zerg: bool, enough: Callable[[], bool]) -> int:
    """Townhalls (Zerg: 1 for the larva) that could make a worker and do not, while workers
    are short of the target (`enough`: workers_enough), with supply and the money:
    auto_worker's job."""
    if bot.minerals < 50 or bot.supply_left < 1:
        return 0
    if zerg:
        idle = 1 if bot.larva else 0
    else:
        idle = sum(1 for h in bot.townhalls.ready if not raw_orders(h) and not h.is_flying)
    if not idle or enough():
        return 0
    return idle


def workers_enough(bot: CopilotBot, count: Callable[[], int], target: Callable[[], int]) -> bool:
    """The tally's yardstick: auto_worker's own target, on and off alike (the job as the
    copilot does it: drying bases at their need, gas by auto_gas's plan). The player's
    target (`count`, `target`: 16 a base, 3 a gas) measured the copilot against a target it
    stops below by design, and the off arm, which trains to it, at about 0 (the first value
    run, 2026-11-25). The player's count where the race's auto_worker has none (Zerg)."""
    return workers_short(bot, count, target) <= 0


def workers_short(bot: CopilotBot, count: Callable[[], int], target: Callable[[], int]) -> int:
    """Workers short of workers_enough's yardstick (0 or less: enough): what the coach's
    "补农民" is about, so the simulated Zerg player fills it at once (simtest `_drones_as_said`)."""
    worker = bot.copilot.behaviors.get("auto_worker")
    snap = bot.copilot.last_snapshot
    own_target, own_count = getattr(worker, "target", None), getattr(worker, "worker_count", None)
    if snap is None or not callable(own_target):
        return target() - count()
    have = own_count(snap) if callable(own_count) else count()
    return int(own_target(snap)) - int(have)


def observe(
    bot: CopilotBot,
    snap: Any,
    said: list[tuple[str, str]],
    mode: Mode,
    expected: dict[str, tuple[float, float]],
    took_held_at: float | None = None,
) -> Observation:
    """The detectors' look at this step (`expected`: the player's, from expected();
    `took_held_at`: when the player last spent the money held for the supply building)."""
    copilot, coach = bot.copilot, bot.copilot.coach
    t = bot.time
    stats = copilot.ledger.stats.as_dict()
    missing_by = stats.get("missing_by_behavior") or {}
    lines = [build_line(bot, snap, rule, text) for rule, text in said if rule in BUILD_RULES]
    idle = idle_buildings(bot, snap, mode)
    bases = [(h.assigned_harvesters, h.ideal_harvesters) for h in bot.townhalls.ready]
    gas_empty = sum(
        1 for g in bot.gas_buildings.ready if g.vespene_contents > 0 and g.assigned_harvesters == 0
    )
    waiting = coach.gas_wait(snap)[1]
    # the supply block as the summary counts it (deviation 213; the mark's since 225): the
    # copilot's snapshot and the coach's supply_waiting, which the pipeline gives RunStats
    supply_waiting = coach.supply_waiting(snap) if copilot.race is not None else None
    return Observation(
        t=t,
        supply_left=snap.supply_left,
        supply_cap=snap.supply_cap,
        supply_waiting=supply_waiting,
        supply_waits=None if copilot.race is None else supply_waiting is not None,
        minerals=bot.minerals,
        supply_used=bot.supply_used,
        supply_auto=mode("auto_supply") == "auto",
        took_held_at=took_held_at,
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
        gas_auto=mode("auto_gas") == "auto",
        gas_short=bool(getattr(bot.copilot.behaviors.get("auto_gas"), "gas_short", False)),
        expected=expected,
    )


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


def idle_buildings(bot: CopilotBot, snap: Any, mode: Mode) -> list[tuple[str, str]]:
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
        mode("auto_worker") == "auto"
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


def build_line(bot: CopilotBot, snap: Any, rule: str, text: str) -> CoachLine | None:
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


def expected(
    bot: CopilotBot,
    needs: Needs,
    mode: Mode,
    hands: Any,
    worker_count: Callable[[], int],
    worker_target: Callable[[], int],
    idle_workers: Callable[[], bool],
) -> dict[str, tuple[float, float]]:
    """Remind mode: the lines the player waits for: (since when the need began, since
    when the line is due). A line said since the need began answers it. `hands`: the player's
    (its race, worker and supply building; None: not started); the rest the player's counts."""
    t = bot.time

    def next_allowed(rule: str, t: float) -> float:  # asked only when a line is due, as before
        return float(bot.copilot.coach.next_allowed(rule, t))

    out: dict[str, tuple[float, float]] = {}
    if mode("auto_supply") == "remind":
        coming = pending(bot, hands.supply) if hands else 0
        short = 0 < bot.supply_cap < 200 and bot.supply_left <= 2 and not coming
        since = needs.need("expect:supply", t, short)
        if since is not None:
            due = needs.due("supply_soon", since, since, next_allowed("supply_soon", t))
            out["supply_soon"] = (since, due)
    if mode("auto_worker") == "remind":
        # as the coach sees it: something that makes workers idle (Zerg: a larva, the Zerg
        # coach's rule; a hatchery makes no drones), and one affordable (2026-11-25:
        # zvtbane's 3:35 "no worker_idle line" while every larva went to zerglings); short by
        # auto_worker's own target and count, the coach's since deviation 200 (2026-12-01:
        # sim-p-sentryblink's probes inside assimilators made the player's 16 + 3 short)
        if hands is not None and hands.race == "zerg":
            idle = list(bot.larva)
        else:
            idle = [h for h in bot.townhalls.ready if not raw_orders(h)]
        worker = hands.worker if hands else UnitTypeId.SCV
        affordable = bot.minerals >= bot.calculate_cost(worker).minerals
        short = not workers_enough(bot, worker_count, worker_target)
        wanted = bool(idle) and affordable and short
        since = needs.need("expect:workers", t, wanted)
        if since is not None and wanted and t - since >= TOWNHALL_IDLE_S:
            base = since + TOWNHALL_IDLE_S
            due = needs.due("worker_idle", since, base, next_allowed("worker_idle", t))
            out["worker_idle"] = (since, due)
    if mode("idle_worker") == "remind":
        since = needs.need("expect:idle", t, idle_workers())
        if since is not None:
            out["idle_worker"] = (since, since)
    return out
