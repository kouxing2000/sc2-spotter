"""The coach (section 8): rules over the Snapshot every `interval_s`, each with its own cooldown;
what fires goes to the voice queue with the rule's priority. It only talks, never commands.

Rules (config `coach.<rule>`, lines in config/messages.zh.yaml `reminders`):
  supply_blocked   0 supply left (cap < 200)
  money_taken      the money held for the supply building was spent by you and supply will
                   block soon (auto_supply's `money_short`, the pipeline passes it): "money gone,
                   build the pylon first", at most 1 + max_repeats per occasion; on auto too
  expand_soon      a base's mineral fields down to low_share (0.4) of what they had when first
                   seen (or low_minerals): "主矿快挖完了, 该开分矿了" once per base, with the
                   townhall's hotkeys; not while a townhall with its own fields is being built.
                   On screen (the Make: line): "Expand: main 3900 minerals left [B C]"
  build_behind     the build's current step due for > behind_s; at most max_repeats (1) per
                   step: with build_next that is two lines (Steven: "两次就够了")
  build_prereq     the current step (near or due) needs a building that is neither built nor
                   on the way: "先造暮光议会, 闪烁要用" (copilot/coach/requirements.py), at most
                   1 + max_repeats per step
  supply_soon      supply left <= 3 early / 6 later, no supply building on the way
  idle_production  a production building idle > idle_s and the cheapest unit affordable
  worker_idle      a townhall idle > idle_s and fewer workers than the target
  bank_minerals    minerals > 600 for 5 s
  energy_ready     a caster (orbital command) with >= 50 energy (messages `energy`)
  build_next       the build's current step within 2 supply or 10 s (once per step); the steps
                   right after it for the same item at the same supply or time are said with it,
                   with how many: "下一步: 两个传送门" (Steven: "需要造两个或多个同样建筑的话,
                   这个也要提醒的")
Priorities (section 8): supply_blocked > build_behind > supply_soon > the rest.

Steven, 2026-11-22 (Phase 3 requirements in docs/progress.md):
  - supply_soon / supply_blocked stay quiet while auto_supply is on auto, and the build's
    depot steps are left to auto_supply (counted as done, not announced)
  - build_next / build_behind say the hotkeys too, from `coach.hotkeys`; the voice says them
    after the words, slowly, one by one (G3 game: "it is too fast")
  - idle_production says which unit to make (G3 game: "it didn't tell me which army I should
    build"): of the units the idle building can make now (tech lab, required building,
    affordable), the one furthest below its share in the build's `army:` (or `coach.army`);
    without shares, the first of `idle_production.structures`. Also on screen: "Make: ..."
  - backoff (G3 game: 176 lines in 12 minutes): a reminder that keeps firing waits longer
    each time (`backoff`, up to `max_cooldown_s`) until its condition clears
  - a cap (game 3: up to 16 lines in a minute): the `capped` rules together say at most
    `max_per_min` lines in any 60 s; a held-back line is not counted as said, so it comes
    back at the next evaluation once there is room

By race (docs/progress.md, deviation 71): the worker, its townhalls, the gas and supply
buildings and the aliases come from the RaceProfile (copilot/races/<race>.py); what
idle_production watches and suggests (`suggest`), the casters, the hotkeys and the screen labels
from its RaceConfig (config/races/<race>.yaml). A race whose rules differ subclasses Coach in
its own module (RaceProfile.coach).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache

from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder, BuildStatus, BuildStep, BuildTracker
from copilot.coach.facts import GameFacts, train_table
from copilot.coach.messages import Messages, load_messages
from copilot.coach.plan import GamePlan, need_met, plan_items
from copilot.coach.requirements import all_names, first_missing, needs
from copilot.coach.scout import Scout
from copilot.coach.voice import full_text
from copilot.config import CoachConfig, CoachRuleConfig, RaceConfig
from copilot.macro.bases import base_fields, minerals_left
from copilot.micro.strength import Strength
from copilot.races.base import RaceProfile
from copilot.snapshot import Point, Snapshot, UnitView, distance
from copilot.teams import free_bases_in
from copilot.unit_forms import base_form

Line = tuple[str, str | None]  # words, hotkeys
LINE_STEPS_KEPT = 32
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


def expansion_type(race: RaceProfile) -> str | None:
    """The townhall the race's worker builds to expand (COMMANDCENTER, NEXUS, HATCHERY),
    from burnysc2's TRAIN_INFO."""
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.unit_typeid import UnitTypeId

    builds = TRAIN_INFO.get(UnitTypeId[race.worker], {})
    names = sorted(t for t in race.townhalls if UnitTypeId[t] in builds)
    return names[0] if names else None


@dataclass(frozen=True)
class GasSoon:
    """The gas the build wants soon (auto_gas, deviation 163): each of its steps within the
    window with when it is wanted, and what the army mix's production buildings spend."""

    # (wanted in s, 0: due now; gas; ASCII label), soonest first
    items: tuple[tuple[float, int, str], ...]
    army_per_s: float  # the army mix: gas a second of the production buildings
    window_s: float

    @property
    def gas(self) -> int:
        """In all over the window."""
        return sum(g for _, g, _ in self.items) + round(self.army_per_s * self.window_s)


@cache
def all_unit_names() -> dict[str, str]:
    """Every race's words for units and buildings (the scout names the enemy's; the messages
    are our race's)."""
    names: dict[str, str] = {}
    for race in ("terran", "protoss", "zerg"):
        names.update(load_messages(race=race).unit_names)
    return names


@dataclass(frozen=True)
class Reminder:
    rule: str
    text: str  # the words; the voice says `keys` after them
    priority: int
    keys: str | None = None
    # ASCII keys for the screen and the chat, naming the building they are pressed at
    # ("Twilight Council: B"); None: `keys` as they are
    shown_keys: str | None = None
    # the build steps the line is about (build_next, build_behind, build_prereq): the voice
    # drops it when they were all started while it waited (Coach.still_true)
    steps: tuple[int, ...] = field(default=(), compare=False)

    @property
    def said(self) -> str:
        return full_text(self.text, self.keys)


class Coach:
    def __init__(
        self,
        cfg: CoachConfig,
        messages: Messages,
        race: RaceProfile | None,
        settings: RaceConfig,
        facts: GameFacts | None = None,
        build: BuildOrder | None = None,
    ) -> None:
        """`race` None (micro_only): the coach is off and stays quiet."""
        self.cfg = cfg
        self.messages = messages
        self.race = race
        self.settings = settings
        self.hotkeys = settings.hotkeys
        self.aliases: dict[str, list[str]] = (
            {k: list(v) for k, v in race.aliases.items()} if race is not None else {}
        )
        self.enabled = cfg.enabled and race is not None
        self.facts = facts if facts is not None else GameFacts()
        self.build = build
        self._first: Snapshot | None = None  # the game's first snapshot (start counts)
        self.tracker = self._tracker(build)
        self._also_units: set[str] = set()
        self._also_upgrades: set[str] = set()
        self.status: BuildStatus | None = None
        self.next_line: str | None = None  # ASCII, for the overlay
        self.make_line: str | None = None  # ASCII: which unit to make, for make_line_s
        self._make_until = float("-inf")
        self._suggested: tuple[str, str] | None = None  # (unit, building) last suggested
        self._streak: dict[str, int] = {}  # rule -> times fired while its condition held
        self._capped_times: deque[float] = deque()  # when capped rules spoke, last 60 s
        self.held_back = 0
        self.trains = train_table(settings.suggest)
        self._train_ability = {
            u: t.ability for table in self.trains.values() for u, t in table.items()
        }
        self.army = dict(build.army) if build is not None and build.army else dict(cfg.army)
        self.army_name = ""  # "": the build's army: section
        self._next_eval = float("-inf")
        self._last_fired: dict[str, float] = {}
        self._announced: set[int] = set()
        self._behind_said: dict[int, int] = {}  # step index -> build_behind lines said
        self._prereq_said: dict[int, tuple[int, float]] = {}  # step -> (lines, last said)
        # a step made at a building (research at a twilight council, a stalker at a gateway;
        # Steven, 2026-11-24): the building it waited for after it was announced, when it
        # first could be done (build_behind counts from then), the "好了" lines said
        self._waited: dict[int, str] = {}
        self._doable_at: dict[int, float] = {}
        self._ready_said: set[int] = set()
        # build_afford (Steven, 2026-11-26; deviation 179): steps said while you could not pay
        # for them, those whose "钱够了" was said, and when each could first be paid for (the
        # 15 s of build_behind count from then); the pipeline sets money_free each step: the
        # minerals and gas the copilot does not hold (Budget.left), None: all of it
        self._short: set[int] = set()
        self._afford_said: set[int] = set()
        self._paid_at: dict[int, float] = {}
        self.money_free: tuple[int, int] | None = None
        self._warped: dict[int, tuple[float, str]] = {}  # warp gate -> (when, the unit warped)
        # deviation 187: since when every production building is busy with money banked, the
        # kind to add (this evaluation), when a "build more" line was said (bank_minerals is
        # quiet after it), gas waiting over the last gas_more.window_s
        self._busy_since: float | None = None
        self._more: str | None = None
        self._more_at = float("-inf")
        self._gas_window: deque[tuple[float, bool]] = deque()
        self._shown: dict[str, str | None] = {}  # rule -> its shown keys, for step()
        self._about: dict[str, tuple[int, ...]] = {}  # rule -> the build steps its line is about
        # a build line as said (words and keys) -> its steps, the last LINE_STEPS_KEPT: for the
        # test rig, which hears the words only (simtest's stale_line; deviation 169)
        self.line_steps: dict[str, tuple[int, ...]] = {}
        # the pipeline: auto_supply's look ahead and its opening (supply_soon, deviation 171)
        self.supply_ahead: Callable[[Snapshot], int] | None = None
        self.supply_opening: Callable[[Snapshot], bool] | None = None
        self._auto_supply = True  # auto_supply on auto this step: it makes the supply building
        self.money_short: tuple[int, str] | None = None  # set by the pipeline each step
        self._money_said: dict[int, tuple[int, float]] = {}  # occasion -> (lines, last said)
        # expand_soon: each base's most minerals seen, its number (the main 1), the bases told
        # (or already expanding when they ran low), and the one it would tell now
        self._base_most: dict[int, int] = {}
        self._base_number: dict[int, int] = {}
        self._low_done: set[int] = set()
        self._low_now: tuple[int, int] | None = None  # (base, minerals left)
        self.expansion = expansion_type(race) if race is not None else None
        self._idle_since: dict[int, float] = {}
        self._bank_since: float | None = None
        self._completed: list[BuildStep] = []  # build steps done, not yet drained
        # supply buildings (no townhalls: a CC takes about 71 s and would silence supply_soon)
        self._supply_providers = sorted(race.supply_providers) if race is not None else []
        self._providers = {
            name for p in self._supply_providers for name in (p, *self.aliases.get(p, []))
        }
        # the build's plan (deviation 178): the armies weighed as auto_join weighs a fight (the
        # pipeline gives it auto_join's settings), the map's targets from the bot (set_map)
        self.strength = Strength()
        self.strength.value_of = lambda name: self.facts.values.get(name)
        self.map_points: dict[str, Point] = {}
        self.plan = self._make_plan(build)
        self._plan_line: Line | None = None
        # scouting (deviation 186): the build's timings, "很久没看对面了", what a look saw
        self.scout = self._make_scout(build)
        self._scout_line: Line | None = None

    def _make_scout(self, build: BuildOrder | None) -> Scout | None:
        if self.race is None or not self.cfg.scout.enabled:
            return None
        names = all_unit_names()
        scout = Scout(
            build.scout if build is not None else (),
            self.cfg.scout,
            self.messages,
            self.race.name,
            self.label,
            need_met,
            lambda item: names.get(item, item),
        )
        scout.points = self.map_points
        return scout

    def _make_plan(self, build: BuildOrder | None) -> GamePlan | None:
        if build is None or not build.plan or self.race is None:
            return None
        said = {s.item: s.say for s in reversed(build.steps)}  # an item's words: its first step's
        plan = GamePlan(
            build.plan,
            self.cfg.plan,
            self.messages,
            lambda item: said.get(item) or self.messages.unit_name(item),
            self.label,
            frozenset(self.race.townhalls),
        )
        plan.points = self.map_points
        plan.research_abilities = {a: name for name, a in self.facts.research.items()}
        return plan

    def set_map(self, points: dict[str, Point]) -> None:
        """The plan's targets on this map (copilot/coach/plan.py read_map_points)."""
        self.map_points = dict(points)
        if self.plan is not None:
            self.plan.points = self.map_points
        if self.scout is not None:
            self.scout.points = self.map_points

    def _tracker(self, build: BuildOrder | None) -> BuildTracker | None:
        if build is None:
            return None
        c = self.cfg
        return BuildTracker(
            build,
            self.facts,
            self.aliases,
            c.build_next.supply_ahead,
            c.build_next.time_ahead_s,
            start=self._first,
        )

    def set_build(self, build: BuildOrder | None) -> None:
        """Follow another build from now on (`!build`). Steps already built count as done:
        the tracker counts what exists, against what the game started with."""
        self.build = build
        self.tracker = self._tracker(build)
        self.status = None
        self.next_line = None
        self._announced = set()
        self._behind_said = {}
        self._waited, self._doable_at, self._ready_said = {}, {}, set()
        self._short, self._afford_said, self._paid_at = set(), set(), {}
        self._prereq_said = {}
        self._last_fired.pop("build_behind", None)
        self._streak.pop("build_behind", None)
        self.army = dict(build.army) if build is not None and build.army else dict(self.cfg.army)
        self.army_name = ""
        self.plan = self._make_plan(build)
        self._plan_line = None
        if self.scout is not None:  # what was seen stays; the new build's timings
            self.scout.steps = build.scout if build is not None else ()
            self.scout.done = set()
        self._next_eval = float("-inf")  # look at it on the next step

    def set_army(self, name: str) -> bool:
        """Switch to one of the build's `armies:` mixes (`!army`); False when there is none."""
        mix = self.build.army_mix(name) if self.build is not None else None
        if mix is None:
            return False
        self.army = dict(mix)
        self.army_name = name
        return True

    def show(self, text: str, now: float) -> None:
        """An ASCII notice in the Make: line for make_line_s (the !build / !army lists)."""
        self.make_line = text
        self._make_until = now + self.cfg.make_line_s

    def also_want(self, units: set[str], upgrades: set[str]) -> None:
        """Game data to read for builds the human may switch to (the library)."""
        self._also_units |= units
        self._also_upgrades |= upgrades

    def set_facts(self, facts: GameFacts) -> None:
        """The game data, once the game has started (the bot reads it in on_start)."""
        self.facts = facts
        if self.tracker is not None:
            self.tracker.facts = facts
        if self.plan is not None:
            self.plan.research_abilities = {a: name for name, a in facts.research.items()}

    # ------------------------------------------------------------ the step

    def step(
        self, snap: Snapshot, auto_supply_mode: str = "auto", auto_worker_mode: str = "off"
    ) -> list[Reminder]:
        """Every `interval_s` of game time: the reminders that fire now, highest priority first."""
        if self._first is None:
            self._first = snap
        self._note_warps(snap)  # every step: a warp-in seen once
        if self.race is None or snap.time < self._next_eval:
            return []
        self._next_eval = snap.time + self.cfg.interval_s
        auto_supply = auto_supply_mode == "auto"
        self._auto_supply = auto_supply
        self._track_idle(snap)
        self._track_bank(snap)
        if self.tracker is not None:
            self.status = self.tracker.update(snap, self._skipper(auto_supply))
            self._completed.extend(self.status.completed)
            self.next_line = self._next_line(self.status, snap)
        self._track_busy(snap)  # deviation 187: after the build's status (gas_wait reads it)
        self._track_gas(snap)
        if snap.time > self._make_until:
            self.make_line = None
        if self.scout is not None:  # on screen even while the coach is quiet
            seen = self.scout.step(snap)
            self._scout_line = (seen[1], None) if seen is not None else None
            if seen is not None and seen[0] in ("rush", "proxy") and self.plan is not None:
                self.plan.rush_until = snap.time + self.cfg.scout.rush_hold_s
        if self.plan is not None:  # on screen even while the coach is quiet
            research = {
                n: t for n, t in self.facts.times.items() if n in self.facts.research
            }  # an upgrade's research time
            said = self.plan.step(snap, self.strength, research)
            self._plan_line = (said[1], None) if said is not None else None
        if not self.enabled:
            return []
        checks: dict[str, Callable[[Snapshot], Line | None]] = {
            "supply_blocked": lambda s: (
                self._supply_blocked_auto(s) if auto_supply else self._supply_blocked(s)
            ),
            "money_taken": self._money_taken,
            "build_behind": self._build_behind,
            "expand_soon": self._expand_soon,
            "build_prereq": self._build_prereq,
            "supply_soon": lambda s: (
                self._supply_soon_auto(s) if auto_supply else self._supply_soon(s)
            ),
            "idle_production": self._idle_production,
            "worker_idle": lambda s: None if auto_worker_mode == "auto" else self._worker_idle(s),
            "bank_minerals": self._bank_minerals,
            "gas_more": self._gas_more,
            "energy_ready": self._energy_ready,
            "build_next": self._build_next,
            "build_afford": self._build_afford,
            "plan": self._take_plan_line,
            "scout": self._take_scout_line,
        }
        out = []
        while self._capped_times and snap.time - self._capped_times[0] >= 60.0:
            self._capped_times.popleft()
        capped = set(self.cfg.capped)
        for rule, rule_cfg in self.cfg.rules().items():
            if not rule_cfg.enabled:
                continue
            if not self._ready(rule, snap.time, rule_cfg) and rule != "build_next":
                if checks[rule](snap) is None:  # cleared while waiting: start over
                    self._streak.pop(rule, None)
                continue
            line = checks[rule](snap)
            if line is None:
                self._streak.pop(rule, None)
                continue
            if rule in capped:
                if len(self._capped_times) >= self.cfg.max_per_min:
                    self.held_back += 1
                    continue
                self._capped_times.append(snap.time)
            self._last_fired[rule] = snap.time
            self._streak[rule] = self._streak.get(rule, 0) + 1
            self._fired(rule, snap)
            if rule == "idle_production":
                self._show_make(snap)
            shown, about = self._shown.pop(rule, None), self._about.pop(rule, ())
            reminder = Reminder(rule, line[0], rule_cfg.priority, line[1], shown, about)
            out.append(reminder)
            if about:
                self.line_steps.pop(reminder.said, None)
                self.line_steps[reminder.said] = about
                while len(self.line_steps) > LINE_STEPS_KEPT:
                    del self.line_steps[next(iter(self.line_steps))]
        return sorted(out, key=lambda r: -r.priority)

    def _take_plan_line(self, snap: Snapshot) -> Line | None:
        """The plan's line of this evaluation, once (it keeps its own cooldowns)."""
        line, self._plan_line = self._plan_line, None
        return line

    def _take_scout_line(self, snap: Snapshot) -> Line | None:
        """The scout's line of this evaluation, once (it keeps its own cooldowns)."""
        line, self._scout_line = self._scout_line, None
        return line

    def _ready(self, rule: str, now: float, c: CoachRuleConfig) -> bool:
        return now >= self._cooled_at(rule, c)

    def _cooled_at(self, rule: str, c: CoachRuleConfig) -> float:
        """When this rule's cooldown (with its backoff) lets it speak again."""
        last = self._last_fired.get(rule)
        if last is None:
            return float("-inf")
        repeats = max(0, self._streak.get(rule, 0) - 1)
        wait = min(c.cooldown_s * c.backoff**repeats, max(c.cooldown_s, c.max_cooldown_s))
        return last + wait

    def next_allowed(self, rule: str, now: float) -> float:
        """The game time from which this rule may speak (in the past when it may now): its
        cooldown with the backoff, and for a capped rule the max_per_min slot (Steven's
        "quieter" rule). For the test rig, which expects a line (round 3, 2026-11-25:
        worker_idle held back by the cap twice; deviation 172)."""
        rule_cfg = self.cfg.rules().get(rule)
        at = self._cooled_at(rule, rule_cfg) if rule_cfg is not None else float("-inf")
        if rule in self.cfg.capped:
            recent = [t for t in self._capped_times if now - t < 60.0]
            if len(recent) >= self.cfg.max_per_min:
                at = max(at, recent[len(recent) - self.cfg.max_per_min] + 60.0)
        return at

    # ------------------------------------------------------------ state kept between steps

    def _track_idle(self, snap: Snapshot) -> None:
        trainers = self.race.worker_trainers if self.race is not None else frozenset()
        watched = set(self.settings.suggest) | set(trainers)
        idle_now = {u.tag for u in snap.own.values() if u.type_name in watched and self._is_idle(u)}
        self._idle_since = {tag: self._idle_since.get(tag, snap.time) for tag in idle_now}

    def _track_bank(self, snap: Snapshot) -> None:
        if snap.minerals > self.cfg.bank_minerals.minerals:
            if self._bank_since is None:
                self._bank_since = snap.time
        else:
            self._bank_since = None

    @staticmethod
    def _is_idle(u: UnitView) -> bool:
        return u.build_progress >= 1.0 and not u.is_flying and not u.orders

    def _idle_for(self, u: UnitView, now: float) -> float:
        since = self._idle_since.get(u.tag)
        return now - since if since is not None else 0.0

    def _affordable(self, unit_type: str, snap: Snapshot) -> bool:
        cost = self.facts.costs.get(unit_type)
        return cost is not None and snap.minerals >= cost[0] and snap.vespene >= cost[1]

    # ------------------------------------------------------------ rules

    def _supply_blocked(self, snap: Snapshot) -> Line | None:
        if 0 < snap.supply_cap < 200 and snap.supply_left <= 0:
            return self.messages.reminder("supply_blocked"), None
        return None

    def _supply_blocked_auto(self, snap: Snapshot) -> Line | None:
        """supply_blocked while auto_supply is on auto: quiet (it makes the supply). Race hook:
        Zerg says it when the copilot could not (copilot/races/zerg_coach.py)."""
        return None

    def _supply_soon_auto(self, snap: Snapshot) -> Line | None:
        """supply_soon while auto_supply is on auto: quiet; a race may override it, as above."""
        return None

    def supply_threshold(self, snap: Snapshot) -> int:
        """supply_soon's: early_supply_left in the opening, late_supply_left after it; after
        it also auto_supply's look ahead (`supply_ahead`, the pipeline gives it: the rate x
        the lead + margin), so the line comes in time for a depot at that rate (round 2,
        2026-11-25: said at 6 left while supply rose 0.4 a second, blocked 8 s; deviation
        171). The opening ends for good once the cap got there (`supply_opening`)."""
        c = self.cfg.supply_soon
        if self.supply_opening is not None:
            opening = self.supply_opening(snap)
        else:
            opening = snap.supply_cap < c.late_from_cap
        if opening:
            return c.early_supply_left
        ahead = self.supply_ahead(snap) if self.supply_ahead is not None else 0
        return max(c.late_supply_left, ahead)

    def provider_on_the_way(self, snap: Snapshot) -> bool:
        creation = {
            self.facts.creation[p] for p in self._supply_providers if p in self.facts.creation
        }
        for u in snap.own.values():
            if u.type_name in self._providers and u.build_progress < 1.0:
                return True
            if any(o.ability_id in creation for o in u.orders):
                return True
        return False

    def _supply_soon(self, snap: Snapshot) -> Line | None:
        if not 0 < snap.supply_cap < 200 or snap.supply_left <= 0:
            return None  # blocked is supply_blocked's
        if snap.supply_left > self.supply_threshold(snap) or self.provider_on_the_way(snap):
            return None
        return self.messages.reminder("supply_soon"), None

    def _idle_production(self, snap: Snapshot) -> Line | None:
        c = self.cfg.idle_production
        self._more = None
        if snap.supply_left < 1:
            return None  # blocked: supply_blocked says it
        choices = []
        for u in snap.own.values():
            if u.type_name not in self.settings.suggest or not self._is_idle(u):
                continue
            if self._idle_for(u, snap.time) < c.idle_s:
                continue
            unit = self.suggest(u, snap)
            if unit is not None:
                choices.append((self._idle_for(u, snap.time), -u.tag, u.type_name, unit))
        if not choices:
            return self._production_more(snap)
        _, _, building, unit = max(choices)
        self._suggested = (unit, building)
        text = self.messages.reminder("idle_production").format(
            name=self.messages.unit_name(building), unit=self.messages.unit_name(unit)
        )
        return text, self.hotkeys.get(unit)

    def suggest(self, building: UnitView, snap: Snapshot) -> str | None:
        """The unit this idle building should make now, or None when it can make nothing."""
        table = self.trains.get(building.type_name, {})
        have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}

        def can(unit: str) -> bool:
            t = table.get(unit)
            return (
                t is not None
                and (not t.techlab or building.addon == "TECHLAB")
                and (t.requires is None or t.requires in have)
                and self._affordable(unit, snap)
            )

        options = [u for u in self.army if can(u)]
        if not options:
            fallback = [u for u in self.settings.suggest.get(building.type_name, []) if can(u)]
            return fallback[0] if fallback else None
        counts = {u: self.army_count(u, snap) for u in self.army}
        total, weight = sum(counts.values()), sum(self.army.values())

        def short(unit: str) -> tuple[float, int]:
            cost = self.facts.costs.get(unit, (0, 0))
            return self.army[unit] / weight * (total + 1) - counts[unit], -(cost[0] + cost[1])

        return max(options, key=short)

    def army_count(self, unit: str, snap: Snapshot) -> int:
        """Own units of this type (sieged tanks, burrowed mines count) plus those in production:
        an order with its train ability (burnysc2's table) or its creation ability (the game
        data: a morph, e.g. the baneling cocoon carrying 4124, deviation 167)."""
        names = {unit, *self.aliases.get(unit, [])}
        abilities = {self._train_ability.get(unit), self.facts.creation.get(unit)} - {None}
        count = 0
        for u in snap.own.values():
            if u.type_name in names:
                count += 1
            if abilities:
                count += sum(1 for o in u.orders if o.ability_id in abilities)
        return count

    # ------------------------------------------------------------ build more (deviation 187)

    def _production(self, snap: Snapshot) -> list[UnitView]:
        """Our finished production buildings: the race's `suggest`, but larva (Zerg's is its
        own: larva_short)."""
        kinds = {k for k in self.settings.suggest if k != "LARVA"}
        return [
            u
            for u in snap.own.values()
            if u.type_name in kinds and u.build_progress >= 1.0 and not u.is_flying
        ]

    def _busy(self, u: UnitView, now: float) -> bool:
        if u.type_name == "WARPGATE":
            return not self._warp_ready(u.tag, now)
        return bool(u.orders)

    def _track_busy(self, snap: Snapshot) -> None:
        """Since when every production building is busy with min_minerals free."""
        c = self.cfg.idle_production.more
        made = self._production(snap)
        minerals = self.money_free[0] if self.money_free is not None else snap.minerals
        busy = bool(made) and all(self._busy(u, snap.time) for u in made)
        if busy and minerals >= c.min_minerals:
            if self._busy_since is None:
                self._busy_since = snap.time
        else:
            self._busy_since = None

    def _production_more(self, snap: Snapshot) -> Line | None:
        """Every production building busy for short_s with money banked: one more of the kind
        there is most of ("兵营都在忙, 钱也攒着: 再造一个兵营"). Not supply blocked, under 200, not
        while one is being built or the build's step is one."""
        c = self.cfg.idle_production.more
        since = self._busy_since
        if not c.enabled or since is None or snap.time - since < c.short_s:
            return None
        if snap.supply_left < 2 or snap.supply_used >= 200:
            return None
        kinds = {k for k in self.settings.suggest if k != "LARVA"} | {"GATEWAY"}
        if any(u.type_name in kinds and u.build_progress < 1.0 for u in snap.own.values()):
            return None
        status = self.status
        step = status.current if status is not None else None
        if step is not None and step.item in kinds:
            return None  # the build's own line
        count: dict[str, int] = {}
        for u in self._production(snap):
            name = "GATEWAY" if u.type_name == "WARPGATE" else u.type_name
            count[name] = count.get(name, 0) + 1
        building = max(sorted(count), key=lambda k: count[k])
        self._more = building
        text = self.messages.reminder("production_more").format(
            name=self.messages.unit_name(building)
        )
        return text, self.hotkeys.get(building)

    def _track_gas(self, snap: Snapshot) -> None:
        c = self.cfg.gas_more
        self._gas_window.append((snap.time, self.gas_wait(snap)[1] is not None))
        while self._gas_window and snap.time - self._gas_window[0][0] > c.window_s:
            self._gas_window.popleft()

    def _gas_more(self, snap: Snapshot) -> Line | None:
        """Gas short with every gas building full: one more (GasMoreConfig)."""
        c, race, window = self.cfg.gas_more, self.race, self._gas_window
        if race is None or len(window) < 2 or snap.time - window[0][0] < c.window_s - 1.0:
            return None
        if sum(1 for _, waiting in window if waiting) < c.waiting_share * len(window):
            return None
        minerals = self.money_free[0] if self.money_free is not None else snap.minerals
        if minerals < c.min_minerals:
            return None
        gas = [u for u in snap.own.values() if u.type_name in race.gas_buildings]
        if not gas or any(u.build_progress < 1.0 for u in gas):
            return None  # none yet: the build's; one coming: it helps soon
        if any(u.assigned_harvesters < u.ideal_harvesters for u in gas):
            return None  # workers first: auto_gas ("派农民去采气")
        status = self.status
        step = status.current if status is not None else None
        if step is not None and step.item in race.gas_buildings:
            return None
        halls = [
            u.position
            for u in snap.own.values()
            if u.type_name in race.townhalls and u.build_progress >= 1.0
        ]
        taken = [u.position for u in gas]
        free = [
            p
            for p in snap.geysers.values()
            if any(distance(p, h) <= c.base_radius for h in halls)
            and all(distance(p, g) > 1.0 for g in taken)
        ]
        if not free:
            return None
        item = min(g for g in race.gas_buildings if not g.endswith("RICH"))
        keys = self.hotkeys.get(item)
        self.show(
            f"Make: {self.label(item)}" + (f" [{keys}]" if keys else "") + " (gas short, all full)",
            snap.time,
        )
        return self.messages.reminder("gas_more"), keys

    def _show_make(self, snap: Snapshot) -> None:
        if self._more is not None:
            keys = self.hotkeys.get(self._more)
            self.make_line = (
                f"Make: {self.label(self._more)}" + (f" [{keys}]" if keys else "") + " (all busy)"
            )
            self._make_until = snap.time + self.cfg.make_line_s
            return
        if self._suggested is None:
            return
        unit, building = self._suggested
        keys = self.hotkeys.get(unit)
        self.make_line = (
            f"Make: {self.label(unit)}"
            + (f" [{keys}]" if keys else "")
            + f" at {self.label(building)}"
        )
        self._make_until = snap.time + self.cfg.make_line_s

    def label(self, type_name: str) -> str:
        return self.settings.labels.get(type_name, type_name.title())

    def _worker_idle(self, snap: Snapshot) -> Line | None:
        c, race = self.cfg.worker_idle, self.race
        if race is None:
            return None
        bases = [
            u
            for u in snap.own.values()
            if u.type_name in race.worker_trainers and u.build_progress >= 1.0
        ]
        idle = [u for u in bases if self._is_idle(u) and self._idle_for(u, snap.time) >= c.idle_s]
        if not idle:
            return None
        gases = sum(
            1
            for u in snap.own.values()
            if u.type_name in race.gas_buildings and u.build_progress >= 1.0
        )
        target = min(c.max_workers, c.per_base * len(bases) + c.per_gas * gases)
        worker = race.worker
        workers = sum(1 for u in snap.own.values() if u.type_name == worker and snap.alive(u.tag))
        if workers >= target:
            return None
        if worker in self.facts.costs and not self._affordable(worker, snap):
            return None
        return self.messages.reminder("worker_idle"), self.hotkeys.get(worker)

    def _bank_minerals(self, snap: Snapshot) -> Line | None:
        """Minerals piling up: "晶矿多了, 花钱"; while the build is behind on a step that can
        be done now, what to spend on: "晶矿多了, 先造血池" with its keys (the coordinator's
        call, deviation 171: build_behind stays at Steven's "两次就够了"; a Zerg game sat 6
        minutes on a skipped pool with only "晶矿多了, 花钱" said)."""
        since = self._bank_since
        if since is None or snap.time - since < self.cfg.bank_minerals.for_s:
            return None
        if self._busy_since is not None:
            return None  # every production building busy: idle_production's "再造一个" comes
        if snap.time - self._more_at < self.cfg.idle_production.max_cooldown_s:
            return None  # "build more" was said (Zerg: its hatchery line): not "花钱" on top
        status = self.status
        step = status.current if status is not None else None
        if (
            step is not None
            and status is not None
            and self.behind_for_s(status, snap) > self.cfg.build_behind.behind_s
            and self.waiting_for(step, snap) is None
        ):
            run = self.same_run(step)
            verb = self.messages.reminder("verb_upgrade" if step.kind == "upgrade" else "verb_unit")
            text = self.messages.reminder("bank_minerals_step").format(
                verb=verb, name=self.words(run)
            )
            self._shown["bank_minerals"] = self._other_keys(step, snap)
            self._about["bank_minerals"] = tuple(st.index for st in run)
            return text, self.hotkeys.get(step.item)
        return self.messages.reminder("bank_minerals"), None

    def _energy_ready(self, snap: Snapshot) -> Line | None:
        casters = self.settings.casters
        ready = sorted(
            u.type_name
            for u in snap.own.values()
            if u.type_name in casters
            and u.build_progress >= 1.0
            and u.energy >= casters[u.type_name]
        )
        return (self.messages.energy_line(ready[0]), None) if ready else None

    def _build_next(self, snap: Snapshot) -> Line | None:
        """The current step, once, when it comes near: "下一步: 闪烁"; made at a building that
        is still being built, "暮光议会造好后升闪烁" instead; and once that building is done
        (or one that was missing is there), "暮光议会好了, 升闪烁" (Steven, 2026-11-24).
        Fires every time it returns a line (no cooldown), so it keeps its state here."""
        status = self.status
        if status is None or status.current is None:
            return None
        step = status.current
        waiting = self.waiting_for(step, snap)
        if step.index in self._announced:
            if waiting is not None:
                self._waited.setdefault(step.index, waiting)
                return None
            waited = self._waited.get(step.index)
            if waited is None or step.index in self._ready_said:
                return None
            self._ready_said.add(step.index)
            if self.tracker is not None and self.tracker.complete(step, snap):
                return None  # you started it already: nothing to tell
            if not self.affordable(step, snap):
                self._short.add(step.index)  # build_afford says it once the money is there
            return self._step_line("build_ready", step, waited)
        if not status.near:
            return None
        run = self.same_run(step)
        self._announced |= {s.index for s in run}
        if not self.affordable(step, snap):
            self._short.add(step.index)  # build_afford says it once the money is there
        if waiting is not None and self.has_building(waiting, snap):
            self._waited[step.index] = waiting
            return self._step_line("build_after", step, waiting)
        if waiting is not None:
            self._waited[step.index] = waiting  # missing: build_prereq names it
        self._shown["build_next"] = self._other_keys(step, snap)
        self._about["build_next"] = tuple(s.index for s in run)
        return self.messages.build_line("build_next", self.words(run)), self.hotkeys.get(step.item)

    def _step_line(self, key: str, step: BuildStep, building: str) -> Line:
        """ "暮光议会造好后升闪烁" / "暮光议会好了, 升闪烁" (build_next's rule)."""
        verb = self.messages.reminder("verb_upgrade" if step.kind == "upgrade" else "verb_unit")
        text = self.messages.reminder(key).format(
            maker=self.messages.unit_name(building), verb=verb, item=step.say
        )
        self._shown["build_next"] = self._other_keys(step, None)
        self._about["build_next"] = (step.index,)
        return text, self.hotkeys.get(step.item)

    def behind_for_s(self, status: BuildStatus, snap: Snapshot) -> float:
        """How long the current step has been due, doable and paid for: a step made at a
        building that is not finished yet (or missing) is not behind; nor is one you could not
        pay for yet (Steven, 2026-11-26: "等有了足够的钱的时候..."; deviation 179): from when
        it could be done and the money was there."""
        step = status.current
        if step is None or not status.due:
            return 0.0
        if self.waiting_for(step, snap) is not None:
            self._doable_at.pop(step.index, None)
            return 0.0
        since = self._doable_at.setdefault(step.index, snap.time)
        if self.affordable(step, snap):
            paid = self._paid_at.setdefault(step.index, snap.time)
        else:
            paid_or_none = self._paid_at.get(step.index)
            if paid_or_none is None:
                return 0.0  # the money was never there: no "behind" for it
            paid = paid_or_none
        return min(status.due_for_s, snap.time - max(since, paid))

    def affordable(self, step: BuildStep, snap: Snapshot) -> bool:
        """You could start this step now: its minerals and gas (the game data) are left after
        what the copilot holds (money_free: Budget.left), a unit's supply is free, and its
        buildings are there (waiting_for, missing_prereq). An item without a cost in the game
        data counts as affordable (nothing to wait for)."""
        cost = self.facts.costs.get(step.item)
        if cost is None:
            return True
        minerals, gas = (
            self.money_free if self.money_free is not None else (snap.minerals, snap.vespene)
        )
        if minerals < cost[0] or gas < cost[1]:
            return False
        if step.kind == "unit" and snap.supply_left < self.facts.supply.get(step.item, 0.0):
            return False
        if self.waiting_for(step, snap) is not None or self.missing_prereq(step, snap) is not None:
            return False
        return self.can_make(step, snap)

    def can_make(self, step: BuildStep, snap: Snapshot) -> bool:
        """Who makes it can start it now, every race (Steven 2026-11-26: "钱够了再提醒 这个是
        所有种族通用的"): a worker for a building (Zerg spends a drone), a larva for a larva
        unit; a Protoss building but a nexus, pylon or assimilator needs a finished pylon
        (power); a unit only warp gates can make (every gateway became one) needs a warp gate
        off its cooldown (build_afford.warp_cooldown_s from its last warp-in) and a power field
        (a finished pylon, a phasing warp prism)."""
        n = needs(step.item, self.facts)
        done = [u for u in snap.own.values() if u.build_progress >= 1.0]
        # a form counts as its unit too (an overcharged pylon still powers: copilot/unit_forms.py)
        kinds = {u.type_name for u in done} | {base_form(u.type_name) for u in done}
        if n.by and not kinds & set(n.by):
            return False
        if "PROBE" in n.by and step.item not in POWER_FREE and "PYLON" not in kinds:
            return False
        if "WARPGATE" in n.makers and "GATEWAY" not in kinds and "WARPGATE" in kinds:
            ready = any(
                self._warp_ready(u.tag, snap.time) for u in done if u.type_name == "WARPGATE"
            )
            return ready and bool(kinds & POWER_FIELDS)
        return True

    def _note_warps(self, snap: Snapshot) -> None:
        for c in snap.commands:
            unit = WARP_IN.get(c.ability_id)
            if unit is not None:
                for tag in c.unit_tags:
                    self._warped[tag] = (snap.time, unit)

    def _warp_ready(self, tag: int, now: float) -> bool:
        last = self._warped.get(tag)
        if last is None:
            return True
        at, unit = last
        return now - at >= self.cfg.build_afford.warp_cooldown_s.get(unit, 0.0)

    def _build_afford(self, snap: Snapshot) -> Line | None:
        """A step said while you could not pay for it, once you can: "钱够了: 兵营" with its
        keys, and "Can afford now: Barracks [B B]" on screen; once a step, not when you
        started it already. Steps said together (same_run): the current one, the one you can
        start now (deviation 179)."""
        status = self.status
        if status is None or status.current is None:
            return None
        step = status.current
        if step.index not in self._short or step.index in self._afford_said:
            return None
        if self.tracker is not None and self.tracker.complete(step, snap):
            return None
        if not self.affordable(step, snap):
            return None
        self._afford_said.add(step.index)
        self._paid_at.setdefault(step.index, snap.time)
        keys = self.shown_keys(step, snap)
        self.show(f"Can afford now: {step.label}" + (f" [{keys}]" if keys else ""), snap.time)
        self._shown["build_afford"] = self._other_keys(step, snap)
        self._about["build_afford"] = (step.index,)
        return self.messages.build_line("build_afford", step.say), self.hotkeys.get(step.item)

    def still_true(self, reminder: Reminder) -> bool:
        """Asked by the voice just before a waiting line starts: a build line whose steps were
        all started (or done) since is no longer true (deviation 166). Other lines: True."""
        if not reminder.steps or self.tracker is None:
            return True
        return not all(i in self.tracker.done for i in reminder.steps)

    def _build_behind(self, snap: Snapshot) -> Line | None:
        """Side-effect free but for when the step could first be done (the loop also calls it
        while the rule waits): _fired counts. Counted from when the step can be done."""
        status = self.status
        if status is None or status.current is None:
            return None
        if self.behind_for_s(status, snap) <= self.cfg.build_behind.behind_s:
            return None
        step = status.current
        if self._behind_said.get(step.index, 0) >= self.cfg.build_behind.max_repeats:
            return None  # said enough; BEHIND stays on screen
        run = self.same_run(step)
        words = self.words(run)
        self._shown["build_behind"] = self._other_keys(step, snap)
        self._about["build_behind"] = tuple(s.index for s in run)
        return self.messages.build_line("build_behind", words), self.hotkeys.get(step.item)

    # ------------------------------------------------------------ made at a building

    def made_at(self, step: BuildStep) -> tuple[str, ...]:
        """The buildings this step's item is made at (researched, trained, morphed): a
        twilight council for blink, a barracks tech lab for stim, a gateway or warp gate for
        a stalker; none for what a worker or larva makes (a building, a zergling)."""
        return needs(step.item, self.facts).makers

    def finished(self, name: str, snap: Snapshot) -> bool:
        names = {name, *self.aliases.get(name, [])}
        return any(u.type_name in names and u.build_progress >= 1.0 for u in snap.own.values())

    def has_building(self, name: str, snap: Snapshot) -> bool:
        names = {name, *self.aliases.get(name, [])}
        return any(u.type_name in names for u in snap.own.values())

    def waiting_for(self, step: BuildStep, snap: Snapshot) -> str | None:
        """The building this step waits for: its maker (none finished), else its tech lab or
        required building (not finished); None when it can be done now. A maker being built
        is named before a missing one."""
        makers = self.made_at(step)
        if makers and not any(self.finished(m, snap) for m in makers):
            building = [m for m in makers if self.has_building(m, snap)]
            return (building or list(makers))[0]
        if not makers:
            return None
        n = needs(step.item, self.facts)
        for required in (n.addon, n.building):
            if required is not None and not self.finished(required, snap):
                return required
        return None

    def _other_keys(self, step: BuildStep, snap: Snapshot | None) -> str | None:
        """The shown keys when they differ from the spoken ones (a Reminder's shown_keys)."""
        shown = self.shown_keys(step, snap)
        return shown if shown != self.hotkeys.get(step.item) else None

    def shown_keys(self, step: BuildStep, snap: Snapshot | None) -> str | None:
        """The step's keys for the screen and the chat: made at a building, that building's
        label first ("Twilight Council: B"; a finished one of its makers when there is one);
        made by a worker or larva, the keys as they are ("V C")."""
        keys = self.hotkeys.get(step.item)
        makers = self.made_at(step)
        if keys is None or not makers:
            return keys
        done = [m for m in makers if snap is not None and self.finished(m, snap)]
        return f"{self.label((done or list(makers))[0])}: {keys}"

    def _build_prereq(self, snap: Snapshot) -> Line | None:
        """The current step needs a building that is missing: build that first."""
        status = self.status
        if status is None or status.current is None or not status.near:
            return None
        step = status.current
        missing = self.missing_prereq(step, snap)
        if missing is None:
            return None
        c = self.cfg.build_prereq
        said, last = self._prereq_said.get(step.index, (0, float("-inf")))
        if said > c.max_repeats or snap.time - last < c.repeat_after_s:
            return None
        text = self.messages.reminder("build_prereq").format(
            building=self.messages.unit_name(missing), item=step.say
        )
        self._about["build_prereq"] = (step.index,)
        return text, self.hotkeys.get(missing)

    def _money_taken(self, snap: Snapshot) -> Line | None:
        """Held money spent by you, supply soon: build the supply building first."""
        short = self.money_short
        if short is None:
            return None
        occasion, item = short
        c = self.cfg.money_taken
        said, last = self._money_said.get(occasion, (0, float("-inf")))
        if said > c.max_repeats or snap.time - last < c.repeat_after_s:
            return None
        name = self.messages.unit_name(item)
        return self.messages.reminder("money_taken").format(name=name), self.hotkeys.get(item)

    def _expand_soon(self, snap: Snapshot) -> Line | None:
        """A base running low on minerals (Steven, 2026-11-24, "主矿矿快干了"): expand now,
        once per base. Side effects only on what was seen (idempotent: the loop also calls it
        while the rule waits); _fired marks the base told."""
        self._low_now = None
        race = self.race
        if race is None:
            return None
        c = self.cfg.expand_soon
        fields = base_fields(snap, race.townhalls)
        finished = sorted(
            (snap.own[tag] for tag in fields if snap.own[tag].build_progress >= 1.0),
            key=lambda u: u.tag,
        )
        expanding = any(
            fields[tag] and snap.own[tag].build_progress < 1.0 for tag in fields
        )  # a new townhall with its own fields is on the way
        for hall in finished:
            self._base_number.setdefault(hall.tag, len(self._base_number) + 1)
            left = minerals_left(snap, fields[hall.tag])
            if left is None:
                continue
            most = max(self._base_most.get(hall.tag, 0), left)
            self._base_most[hall.tag] = most
            if hall.tag in self._low_done or most <= 0:
                continue
            low = left <= c.low_share * most or (c.low_minerals > 0 and left <= c.low_minerals)
            if not low:
                continue
            if expanding:
                self._low_done.add(hall.tag)  # already on it: nothing to say for this one
                continue
            if snap.allies and free_bases_in(snap) == []:
                # a team game with every base taken (yours, the allies', the enemies' seen, or
                # nearer an enemy start): nowhere to expand, so no nagging; said once one is
                # free. 1v1 (no allies): as before (2026-11-26)
                return None
            self._low_now = (hall.tag, left)
            main = self._base_number[hall.tag] == 1
            base = self.messages.reminder("expand_main" if main else "expand_other")
            text = self.messages.reminder("expand_soon").format(base=base)
            return text, self.hotkeys.get(self.expansion) if self.expansion else None
        return None

    def gas_soon(self, snap: Snapshot, window_s: float, supply_rate: float) -> GasSoon | None:
        """What the build wants within `window_s`, gas only (buildings, units, morphs and
        upgrades, the costs from the game data), each step with when it is wanted: a step by
        time at its time, a step by supply when the supply gets there at `supply_rate` a
        second; a step already due is wanted now (0). Plus the army mix's production. None
        without a build or once every step is done (auto_gas then keeps 3 a gas building)."""
        tracker = self.tracker
        if tracker is None:
            return None
        left = [s for s in tracker.order.steps if s.index not in tracker.done]
        if not left:
            return None
        items = []
        for step in left:
            cost = self.facts.costs.get(step.item, (0, 0))[1]
            if cost <= 0:
                continue
            if step.supply is not None:
                short = step.supply - snap.supply_used
                when = 0.0 if short <= 0 else short / supply_rate if supply_rate > 0 else 1e9
            else:
                when = max(0.0, (step.time_s or 0.0) - snap.time)
            if when <= window_s:
                items.append((round(when, 1), cost, step.label))
        items.sort(key=lambda i: i[0])
        return GasSoon(tuple(items), self.army_gas_per_s(snap), window_s)

    def production_rate(self, snap: Snapshot) -> float:
        """Supply a second the production buildings take while they keep making what they
        make now (auto_supply's look ahead, deviation 169): for each finished building's
        units in production (two at a building with a reactor, else one; queued ones come
        after), its supply over its build time (the game data). Eggs and cocoons are not
        buildings: larva production is not counted. A Terran game at 4:50 (simtest
        2026-11-24) went 48 -> 53 of 54 in 5 s; the supply seen rising over the last 10-30 s
        said 0.2 a second, too late for a 21 s depot."""
        facts = self.facts
        made = {ability: unit for unit, ability in facts.creation.items()}
        rate = 0.0
        for u in snap.own.values():
            if not u.is_structure or u.build_progress < 1.0 or not u.orders:
                continue
            slots = 2 if u.addon == "REACTOR" else 1
            for order in u.orders[:slots]:
                unit = made.get(order.ability_id)
                if unit is None:
                    continue
                supply, seconds = facts.supply.get(unit, 0.0), facts.times.get(unit, 0.0)
                if supply > 0 and seconds > 0:
                    rate += supply / seconds
        return rate

    def gas_wait(self, snap: Snapshot) -> tuple[bool, str | None]:
        """auto_gas's signal (Steven, 2026-11-24: "如果发现气矿总是不够用的, 就多拖; 如果发现气
        满了用不了了, 就少拖"; deviation 163). (anything to watch, what waits on gas now):
        watched while the build has a step left that costs gas, or the army mix has a unit
        that does. Waiting: the build's current step is due, or an army mix unit (the biggest
        share first) can be made now by a finished producer (its tech lab, its required
        building), and the minerals would pay for it but the gas would not. Its ASCII label."""
        costs = self.facts.costs
        tracker, status = self.tracker, self.status
        left = (
            [st for st in tracker.order.steps if st.index not in tracker.done]
            if tracker is not None
            else []
        )
        by_share = sorted(self.army, key=lambda u: -self.army[u])
        army = [u for u in by_share if costs.get(u, (0, 0))[1] > 0]
        watched = bool(army) or any(costs.get(st.item, (0, 0))[1] > 0 for st in left)
        if not watched:
            return False, None
        step = status.current if status is not None and status.due else None
        if step is not None and step.index not in (tracker.done if tracker else set()):
            minerals, gas = costs.get(step.item, (0, 0))
            if gas > 0 and snap.minerals >= minerals and snap.vespene < gas:
                return True, step.label
        for unit in army:
            minerals, gas = costs[unit]
            if snap.minerals >= minerals and snap.vespene < gas and self._can_make(unit, snap):
                return True, self.label(unit)
        return True, None

    def _can_make(self, unit: str, snap: Snapshot) -> bool:
        """A finished producer of `unit` (its tech lab where one is needed) and the building it
        requires (e.g. a roach warren)."""
        have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}
        for u in snap.own.values():
            table = self.trains.get(u.type_name)
            if table is None or unit not in table or u.build_progress < 1.0 or u.is_flying:
                continue
            row = table[unit]
            if row.techlab and u.addon != "TECHLAB":
                continue
            if row.requires is None or row.requires in have:
                return True
        return False

    def idle_burst(self, snap: Snapshot) -> float:
        """Supply the idle production buildings could start right now with the money banked
        (auto_supply's look ahead, deviation 172): each finished building's free slots (two at
        a reactor, one otherwise, less what it makes now) take its cheapest unit it can make
        (its tech lab, its required building: the game data's cost and supply), cheapest
        first, while the minerals and gas last. Round 3, 2026-11-25: 79/93 with 320 minerals
        and the barracks idle, then 80 -> 86 in 5 s when the money came; the rate seen said
        0.2 a second, and the depot went out 6 s late."""
        costs, supply = self.facts.costs, self.facts.supply
        have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}
        picks: list[tuple[int, int, float]] = []  # (minerals, gas, supply) one per free slot
        for u in snap.own.values():
            table = self.trains.get(u.type_name)
            if table is None or u.build_progress < 1.0 or u.is_flying:
                continue
            free = (2 if u.addon == "REACTOR" else 1) - len(u.orders)
            if free <= 0:
                continue
            options = [
                (*costs[name], supply[name])
                for name, row in table.items()
                if name in costs
                and supply.get(name, 0.0) > 0
                and (not row.techlab or u.addon == "TECHLAB")
                and (row.requires is None or row.requires in have)
            ]
            if options:
                picks += [min(options)] * free
        minerals, gas, total = snap.minerals, snap.vespene, 0.0
        for m, g, food in sorted(picks):
            if m > minerals or g > gas:
                continue
            minerals, gas, total = minerals - m, gas - g, total + food
        return total

    def army_gas_per_s(self, snap: Snapshot) -> float:
        """Gas a second the army mix would take: each finished production building that can
        make one of its units (a tech lab where one is needed) makes them by their shares, one
        at a time, at the game data's build time. Larva (Zerg) are left out: their army comes
        in bursts the build's steps already name, and most larva become drones early on."""
        if not self.army:
            return 0.0
        costs, times = self.facts.costs, self.facts.times
        total = 0.0
        for u in snap.own.values():
            table = self.trains.get(u.type_name)
            if table is None or u.type_name == "LARVA" or u.build_progress < 1.0 or u.is_flying:
                continue
            options = [
                (share, costs[unit][1] / times[unit])
                for unit, share in self.army.items()
                if unit in table
                and unit in costs
                and times.get(unit, 0.0) > 0
                and (not table[unit].techlab or u.addon == "TECHLAB")
            ]
            weight = sum(share for share, _ in options)
            if weight > 0:
                total += sum(share * rate for share, rate in options) / weight
        return total

    def _fired(self, rule: str, snap: Snapshot) -> None:
        """Count a build line that was said (the checks above only look)."""
        # "build more": ours, or Zerg's larva_short (zerg_coach.py sets _hatch_text for it)
        if rule == "idle_production" and (
            self._more is not None or getattr(self, "_hatch_text", None) is not None
        ):
            self._more_at = snap.time
            if self._more is not None:
                self._busy_since = snap.time  # again only after another short_s all busy
        if rule == "expand_soon" and self._low_now is not None:
            tag, left = self._low_now
            self._low_done.add(tag)
            number = self._base_number.get(tag, 0)
            where = "main" if number == 1 else f"base {number}"
            keys = self.hotkeys.get(self.expansion) if self.expansion else None
            self.show(
                f"Expand: {where} {left} minerals left" + (f" [{keys}]" if keys else ""),
                snap.time,
            )
            return
        if rule == "money_taken" and self.money_short is not None:
            occasion = self.money_short[0]
            said, _ = self._money_said.get(occasion, (0, 0.0))
            self._money_said[occasion] = (said + 1, snap.time)
            return
        step = self.status.current if self.status is not None else None
        if step is None:
            return
        if rule == "build_behind":
            for s in self.same_run(step):  # "落后了: 两个传送门" counts for both
                self._behind_said[s.index] = self._behind_said.get(s.index, 0) + 1
        elif rule == "build_prereq":
            said, _ = self._prereq_said.get(step.index, (0, 0.0))
            self._prereq_said[step.index] = (said + 1, snap.time)

    def same_run(self, step: BuildStep) -> list[BuildStep]:
        """This step and the steps right after it for the same item at the same supply or
        time that are not done yet (two gateways at 20)."""
        if self.tracker is None:
            return [step]
        run = [step]
        for s in self.tracker.order.steps[step.index + 1 :]:
            if s.item != step.item or s.supply != step.supply or s.time_s != step.time_s:
                break
            if s.index not in self.tracker.done:
                run.append(s)
        return run

    def words(self, run: list[BuildStep]) -> str:
        """What to say for these steps: the step's own words, or "两个传送门" for several."""
        step = run[0]
        if len(run) == 1:
            return step.say
        word = self.messages.numbers.get(len(run))
        if word is not None and word in step.say:  # the build's words say it: "四只蟑螂"
            return step.say
        name = self.messages.unit_names.get(step.item, step.say)
        return self.messages.many(len(run), name)

    def missing_prereq(self, step: BuildStep, snap: Snapshot) -> str | None:
        """The building this step needs first that is neither built nor on the way. While
        auto_supply is on auto the supply building is never named: it is about to make one
        (a gateway at 15 before the first pylon is down)."""
        tracker = self.tracker
        if tracker is None:
            return None
        supply = set(self._providers) if self._auto_supply else set()

        def present(name: str) -> bool:
            return name in supply or tracker.have(name, snap) > 0

        return first_missing(step.item, present, self.facts)

    # ------------------------------------------------------------ build helpers

    def _skipper(self, auto_supply: bool) -> Callable[[BuildStep], bool]:
        """Build steps the coach leaves to auto_supply while it is on auto (Steven: auto supply
        is enough): the race's supply building; not announced, counted as done."""
        items = {self.race.supply_item} if self.race is not None else set()
        return lambda step: auto_supply and step.item in items

    def _next_line(self, status: BuildStatus, snap: Snapshot) -> str | None:
        step = status.current
        if step is None:
            return "Build done" if self.tracker is not None else None
        keys = self.shown_keys(step, snap)
        run = self.same_run(step)
        many = f" x{len(run)}" if len(run) > 1 else ""
        text = f"Next: {step.label}{many}" + (f" [{keys}]" if keys else "") + f" {step.when()}"
        if status.near:
            missing = self.missing_prereq(step, snap)
            waiting = self.waiting_for(step, snap)
            if missing is not None:
                text += f"  NEED {self.label(missing)}"
            elif waiting is not None:
                text += f"  AFTER {self.label(waiting)}"  # being built
        behind = self.behind_for_s(status, snap) > self.cfg.build_behind.behind_s
        return text + "  BEHIND" if behind else text

    def drain_completed(self) -> list[BuildStep]:
        out, self._completed = self._completed, []
        return out

    def build_summary(self) -> dict[str, object] | None:
        if self.tracker is None:
            return None
        current = self.status.current if self.status is not None else None
        return {
            "name": self.tracker.order.name,
            "steps": len(self.tracker.order.steps),
            "done": len(self.tracker.done),
            "current": current.label if current is not None else None,
            "key": self.tracker.order.key,
        }

    def wanted_units(self) -> set[str]:
        """UnitTypeId names whose creation ability or cost the rules use (for GameFacts)."""
        names = set(self._supply_providers)
        if self.race is not None:
            names.add(self.race.worker)
        for structure, units in self.settings.suggest.items():
            names |= {structure, *units}
        for table in self.trains.values():
            names |= set(table)
        names |= set(self.army) | self._also_units
        if self.tracker is not None:
            names |= self.tracker.order.unit_items()
        if self.build is not None:
            names |= plan_items(self.build.plan)[0]
        # what the build steps need first (build_prereq): their creation ability, to see one
        # on the way, and the game's own tech requirement
        upgrades = self._also_upgrades | (
            self.tracker.order.upgrade_items() if self.tracker is not None else set()
        )
        return names | all_names(names | upgrades)

    def wanted_upgrades(self) -> set[str]:
        mine = self.tracker.order.upgrade_items() if self.tracker is not None else set()
        planned = plan_items(self.build.plan)[1] if self.build is not None else set()
        return mine | planned | self._also_upgrades
