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
  build_skip       the current step left behind once you moved on (behind 60 s and a later
                   step done, or 2 later steps done and due 60 s): skipped, "先跳过星门" once,
                   with the steps that need it (not one that more than 3 need); the next
                   step is the build's real next one (Steven, 2026-11-27; rules_skip.py). The
                   steps that need it come back once it is there (deviation 207)
  build_pause      you clearly went another way: a step build_skip keeps stuck 60 s and two
                   kinds of tech the build never asks for (a twilight council, blink): the
                   build's prompts stop for the rest of the game (the coach goes on as with no
                   build), said once with the closest build's command ("换打法了, 不再提示开局;
                   要换打 !build 3gateblink"); !build KEY resumes (Steven, 2026-12-18;
                   rules_pause.py, deviation 366, which replaced 365's switch of build)
  upgrade_next     an idle upgrade building and the next level of a chain the army uses:
                   "锻炉空着: 升地面攻击二级", or "地面攻击二级要先有暮光议会" (upgrades.py)
  build_prereq     the current step (near or due) needs a building that is neither built nor
                   on the way: "先造暮光议会, 闪烁要用" (copilot/coach/requirements.py), at most
                   1 + max_repeats per step
  building_lost    a key building lost, none of its kind left or being built (production, or
                   what something we made, the build or the army needs): "兵营没了, 补一个",
                   "控制核心没了, 追猎者出不来, 补一个", again every repeat_s, 1 + max_repeats at
                   most (Steven, 2026-12-15; rules_lost.py, deviation 304)
  supply_soon      supply left <= 3 early / 6 later, no supply building on the way
  idle_production  a production building idle > idle_s and its unit affordable; with army
                   shares only one that makes a unit of the mix (deviation 205: a bio build's
                   factory is tech, rules_production.watched); the same words again only
                   same_line_s after they were said (deviation 344)
  worker_idle      a townhall idle > idle_s and fewer workers than the target: auto_worker's
                   own target and count, so remind says what auto would train (a townhall
                   being built counts; deviation 200)
  bank_minerals    minerals > 600 for 5 s: what to spend on (the behind step, tech, an upgrade
                   building, expand; spend.py), each line twice at most, then "花钱"
  energy_ready     a caster (orbital command) with >= 50 energy (messages `energy`)
  build_next       the build's current step within 2 supply or 10 s (once per step); the steps
                   right after it for the same item at the same supply or time are said with it,
                   with how many: "下一步: 两个传送门" (Steven: "需要造两个或多个同样建筑的话,
                   这个也要提醒的")
  map_bases        the bases this map gives us, read at the start (Steven, 2026-12-15:
                   "本来就只有两矿, 你怎么让我开三基地、四基地啊?"; copilot/coach/map_bases.py,
                   deviation 313): the build's steps past them counted as done, never said;
                   once, "这张图只有两个矿, 后面的开矿步骤跳过, 钱多了就多造兵和科技"
Priorities (section 8): supply_blocked > build_behind > supply_soon > the rest.

Steven, 2026-11-22 (Phase 3 requirements in docs/progress.md):
  - supply_soon / supply_blocked stay quiet while auto_supply is on auto, and the build's
    depot steps are left to auto_supply (counted as done, not announced)
  - build_next / build_behind say the hotkeys too, from `coach.hotkeys`; the voice says them
    after the words, slowly, one by one (G3 game: "it is too fast")
  - idle_production says which unit to make (G3 game: "it didn't tell me which army I should
    build"): of the units the idle building can make now (tech lab, required building), the
    one furthest below its share in the build's `army:` (or `coach.army`), the money aside,
    said once affordable (deviation 344: rules_production.suggest); without shares, the first
    of the race's `suggest` it can make and afford. Also on screen: "Make: ..."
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

import copy
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Any

from copilot.coach import (
    economy,
    rules_build,
    rules_lost,
    rules_pause,
    rules_production,
    rules_skip,
    rules_supply,
    spend,
    upgrades,
)
from copilot.coach.build_tracker import BuildOrder, BuildStatus, BuildStep, BuildTracker
from copilot.coach.economy import GasSoon
from copilot.coach.facts import GameFacts, train_table
from copilot.coach.map_bases import (
    MapBases,
    base_words,
    names_missing,
    off_map,
    read_map_bases,
)
from copilot.coach.messages import Messages, load_messages
from copilot.coach.plan import GamePlan, need_met, plan_items
from copilot.coach.requirements import Needs, all_names
from copilot.coach.said import SaidLog
from copilot.coach.scout import Scout
from copilot.coach.tell import TELL_PRIORITY, HelpsBuild, TellFirst, TellsFirst
from copilot.coach.voice import full_text
from copilot.config import CoachConfig, CoachRuleConfig, RaceConfig
from copilot.control.switches import with_coach_rule
from copilot.micro.strength import Strength
from copilot.races.base import RaceProfile
from copilot.snapshot import Point, Snapshot, UnitView, distance
from copilot.teams import TAKEN_WITHIN

Line = tuple[str, str | None]  # words, hotkeys
LINE_STEPS_KEPT = 32
HELP_SETTLE_S = 5.0  # auto_step's order: said once its step is done, forgotten after this long


def expansion_type(race: RaceProfile) -> str | None:
    """The townhall the race's worker builds to expand (COMMANDCENTER, NEXUS, HATCHERY),
    from burnysc2's TRAIN_INFO."""
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.unit_typeid import UnitTypeId

    builds = TRAIN_INFO.get(UnitTypeId[race.worker], {})
    names = sorted(t for t in race.townhalls if UnitTypeId[t] in builds)
    return names[0] if names else None


@cache
def all_unit_names(language: str = "zh") -> dict[str, str]:
    """Every race's words for units and buildings (the scout names the enemy's; the messages
    are our race's), in `language`."""
    names: dict[str, str] = {}
    for race in ("terran", "protoss", "zerg"):
        names.update(load_messages(race=race, language=language).unit_names)
    return names


def plan_names(messages: Messages, build: BuildOrder) -> Callable[[str], str]:
    """The words the plan says for a unit or an upgrade ("一个凤凰骚扰对面矿区", "等闪烁"): the
    name in the language's files (unit_names, upgrade_names), else the say of the item's first
    build step, else the item. Not the step's say first (2026-12-04): phoenix's first phoenix
    step said "凤凰, 之后星门一直出凤凰", and the plan said "一个凤凰, 之后星门一直出凤凰骚扰对面
    矿区"; tests/test_plan_names.py checks every build's plan and army units have names."""
    said = {s.item: s.say for s in reversed(build.steps)}  # an item's first step's words
    return lambda item: messages.known_name(item) or said.get(item) or item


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
        # 1v2, 1v3 on a map config/map_terrain.yaml found open (the bot sets it; deviation 315)
        self.open_map_now = False
        self._open_map_said = False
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
        # what was said, how often, when last: behind, prereq, money, afford, ready, low
        self.said_log = SaidLog()
        self.tellers: list[TellFirst] = []  # the behaviors' tell-first (collect_tellers)
        self.helpers: list[HelpsBuild] = []  # auto_step: "帮你造了..." (collect_tellers)
        self.helped_lines = 0  # those said (the summary, the scenario)
        self.tell_lines = 0  # their lines said (the summary / scenarios)
        # a step made at a building (research at a twilight council, a stalker at a gateway;
        # Steven, 2026-11-24): the building it waited for after it was announced, when it
        # first could be done (build_behind counts from then), the "好了" lines said
        self._waited: dict[int, str] = {}
        self._doable_at: dict[int, float] = {}
        # build_afford (Steven, 2026-11-26; deviation 179): steps said while you could not pay
        # for them, those whose "钱够了" was said, and when each could first be paid for (the
        # 15 s of build_behind count from then); the pipeline sets money_free each step: the
        # minerals and gas the copilot does not hold (Budget.left), None: all of it
        self._short: set[int] = set()
        self._paid_at: dict[int, float] = {}
        self.money_free: tuple[int, int] | None = None
        # deviation 187: since when every production building is busy with money banked, the
        # kind to add (this evaluation), when a "build more" line was said (bank_minerals is
        # quiet after it), gas waiting over the last gas_more.window_s
        self._busy_since: float | None = None
        self._ever_busy: set[int] = set()  # production buildings seen making something
        self._more: str | None = None
        self._more_to: int | None = None  # how many of _more to have (said), None: one more
        self._more_target: int | None = None  # how many to have, this evaluation
        # (kind, how many to have) said last: the number kept until there are that many
        # (deviation 344, production_more)
        self._more_said: tuple[str, int] | None = None
        # (kind, how many to have, how many there are) while all busy and fewer (track_busy)
        self._more_kind: tuple[str, int, int] | None = None
        # 2026-11-27: a step left behind is skipped (rules_skip.py): each step's passed clock,
        # the line of this evaluation; what upgrade_next and bank_minerals would say
        self._skip_clock: dict[int, float] = {}
        self._skip_line: Line | None = None
        # build_pause (deviation 366, rules_pause.py): the builds its line may name (the
        # pipeline's; None: the library's, read when first needed), the opponents' races (a
        # build meant for one first), when you last chose a build in game (!build), the pause of
        # this game (its record, with `resumed` once a !build ends it: the summary), the event to
        # leave (the pipeline takes it), the build's tracker set aside while paused (None: not
        # paused), a !build typed while paused (its passed steps skipped at the next
        # evaluation), the line of this evaluation, each build's tech; every !build this game
        self.suggest_pool: list[BuildOrder] | None = None
        self.suggest_meant: frozenset[str] = frozenset()
        self.chosen_at: float | None = None
        self.pause: dict[str, Any] | None = None
        self.pause_record: dict[str, Any] | None = None
        self.held: BuildTracker | None = None
        self._catch_up = False
        self._pause_line: Line | None = None
        self._build_tech: dict[tuple[str, str, str], frozenset[str]] = {}
        self.switches: list[dict[str, Any]] = []
        self._upgrade_tip: upgrades.UpgradeTip | None = None
        self._spend: spend.Advice | None = None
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
        # the pipeline: auto_worker's target and worker count (worker_idle, deviation 200)
        self.worker_target: Callable[[Snapshot], int] | None = None
        self.worker_count: Callable[[Snapshot], int] | None = None
        self._auto_supply = True  # auto_supply on auto this step: it makes the supply building
        self.money_short: tuple[int, str] | None = None  # set by the pipeline each step
        # expand_soon: each base's most minerals seen, its number (the main 1), the bases told
        # (or already expanding when they ran low), and the one it would tell now
        self._base_most: dict[int, int] = {}
        self._base_number: dict[int, int] = {}
        self._low_now: tuple[int, int] | None = None  # (base, minerals left)
        # building_lost (deviation 304, rules_lost.py): the kinds we had a finished one of, every
        # own type seen this game, the kinds lost now, the line this evaluation would say (kind,
        # when it was lost, the unit it stops), each type's kind
        self._had_kinds: set[str] = set()
        self._seen_types: set[str] = set()
        self._lost_kinds: dict[str, rules_lost.LostKind] = {}
        self._lost_now: tuple[str, float, str | None] | None = None
        self._kind_of: dict[str, str] = {}
        # map_bases (deviation 313, map_bases.py): the bases this map gives us (read once, at the
        # game's first snapshot; None: not read, switched off, or not known), the build's steps
        # for a base it does not give us, the line said once (this evaluation's), and what was
        # found for the pipeline's `map_bases` event (taken once)
        self.map_bases: MapBases | None = None
        self._map_read = False
        self._off_map: frozenset[int] = frozenset()
        self._map_line: Line | None = None
        self._map_said = False
        self.map_record: dict[str, Any] | None = None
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
        # scouting (deviation 186): the build's timings, "很久没看对面了", what a look saw.
        # scout_quiet: while it says True, a scout of scout_run reports what it sees and the
        # coach's scout does not (the pipeline sets it; 2026-12-07)
        self.scout_quiet: Callable[[], bool] | None = None
        self.scout = self._make_scout(build)
        self._scout_line: Line | None = None
        # what the rules work out from the step's snapshot alone (snap_memo, deviation 281)
        self._memo_snap: Snapshot | None = None
        self._memo: dict[Any, Any] = {}

    def snap_memo(self, snap: Snapshot) -> dict[Any, Any]:
        """Values worked out from `snap` alone (and the game data), kept while it is the
        snapshot asked about: idle_production asks army_count the same for each idle building
        (deviation 281: 1 ms an evaluation in a late game). A new snapshot starts it empty."""
        if self._memo_snap is not snap:
            self._memo_snap, self._memo = snap, {}
        return self._memo

    def _make_scout(self, build: BuildOrder | None) -> Scout | None:
        if self.race is None or not self.cfg.scout.enabled:
            return None
        names = all_unit_names(self.messages.language)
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
        scout.quiet = lambda: self.scout_quiet is not None and self.scout_quiet()
        return scout

    def _make_plan(self, build: BuildOrder | None) -> GamePlan | None:
        if build is None or not build.plan or self.race is None:
            return None
        plan = GamePlan(
            build.plan,
            self.cfg.plan,
            self.messages,
            plan_names(self.messages, build),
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

    def set_build(self, build: BuildOrder | None, chosen_at: float | None = None) -> None:
        """Follow another build from now on (`!build`). Steps already built count as done: the
        tracker counts what exists, against what the game started with. `chosen_at`: the game
        time you chose it in game (!build): no build_pause for build_pause.chosen_hold_s, and
        the summary lists it. While the build's prompts are paused (build_pause, rules_pause.py;
        deviation 366) a !build ends the pause: the prompts go on with this build, and with
        build_pause.catch_up its steps already passed are skipped at its first evaluation."""
        if chosen_at is not None:
            self.chosen_at = chosen_at
            old = self.tracker if self.tracker is not None else self.held
            change: dict[str, Any] = {
                "time": round(chosen_at, 1),
                "clock": rules_pause.clock(chosen_at),
                "from": old.order.key if old is not None else None,
                "to": build.key if build is not None else None,
            }
            if self.held is not None and self.pause is not None:  # resumed
                change["resumed"] = True
                self.pause["resumed"] = {k: change[k] for k in ("time", "clock", "to")}
                self._catch_up = build is not None and self.cfg.build_pause.catch_up
            self.switches.append(change)
        self.held = None
        self.build = build
        self.tracker = self._tracker(build)
        self.status = None
        self.next_line = None
        self._announced = set()
        self.said_log.forget("behind", "ready", "afford", "prereq")
        self._waited, self._doable_at = {}, {}
        self._short, self._paid_at = set(), {}
        self._last_fired.pop("build_behind", None)
        self._streak.pop("build_behind", None)
        self._skip_clock, self._skip_line = {}, None
        self._pause_line = None
        self.said_log.forget("skip")
        self.army = dict(build.army) if build is not None and build.army else dict(self.cfg.army)
        self.army_name = ""
        self.plan = self._make_plan(build)
        self._plan_line = None
        if self.scout is not None:  # what was seen stays; the new build's timings
            self.scout.steps = build.scout if build is not None else ()
            self.scout.done = set()
        self._off_map = frozenset()
        self._fit_map()  # the new build on this map (deviation 313), when it is read
        self._next_eval = float("-inf")  # look at it on the next step

    def pause_build(self, record: dict[str, Any], next_line: str) -> None:
        """build_pause (rules_pause.py, deviation 366): the build's prompts stop for the rest of
        the game. The coach goes on as with no build: its tracker set aside (`held`: the summary
        reads it, nothing else), no status, the army mix back to coach.army; the build itself,
        its plan and its scout timings kept. `next_line`: the build's line on screen meanwhile.
        A !build ends it (set_build)."""
        self.pause = dict(record, resumed=None)
        self.pause_record = dict(record)
        self.held, self.tracker, self.status = self.tracker, None, None
        self.next_line = next_line
        self.army = dict(self.cfg.army)
        self.army_name = ""
        self._streak.pop("bank_minerals", None)  # its lines were about the build's step

    @property
    def build_paused(self) -> bool:
        """The build's prompts are paused now (build_pause; deviation 366)."""
        return self.held is not None

    def set_rule(self, rule: str, on: bool) -> None:
        """Switch one of the coach's rules (!plan, !scout, !afford, !more, !gasmore; deviation
        190): its config's `enabled` (each evaluation reads it); the scout goes with its switch,
        as at the start (made only when it starts on): off, it looks at nothing and holds no
        plan back; on again, it starts over. The plan keeps running while off (advice only)."""
        self.cfg = with_coach_rule(self.cfg, rule, on)
        if rule == "scout" and not on:
            self.scout = None
        elif rule == "scout" and self.scout is None:
            self.scout = self._make_scout(self.build)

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
        self._memo_snap = None  # worked out with the facts before
        if self.tracker is not None:
            self.tracker.facts = facts
        if self.plan is not None:
            self.plan.research_abilities = {a: name for name, a in facts.research.items()}

    # ------------------------------------------------------------ the step

    def collect_tellers(self, behaviors: Mapping[str, object]) -> None:
        """The behaviors' tell-first, whose lines this coach says (copilot/coach/tell.py): the
        pipeline's, once, when the copilot is built."""
        self.tellers = [b.tell for b in behaviors.values() if isinstance(b, TellsFirst)]
        self.helpers = [b for b in behaviors.values() if isinstance(b, HelpsBuild)]

    def step(
        self, snap: Snapshot, auto_supply_mode: str = "auto", auto_worker_mode: str = "off"
    ) -> list[Reminder]:
        """Every `interval_s` of game time: the reminders that fire now; every step, the
        tell-first lines the behaviors asked for in it (TellFirst.take: once an occasion, their
        own cooldown). Highest priority first."""
        out = self._evaluate(snap, auto_supply_mode, auto_worker_mode)
        told = self._told(snap) if self.enabled else []
        return sorted([*out, *told], key=lambda r: -r.priority) if told else out

    def _helped(self, snap: Snapshot) -> list[Reminder]:
        """auto_step made a build step (Steven, 2026-11-27): "帮你造了先知" once the step is done
        (the order was taken), with "Spotter made: Oracle" on screen; an order whose step is
        not done within HELP_SETTLE_S (refused) is forgotten."""
        out: list[Reminder] = []
        tracker = self.tracker
        for helper in self.helpers:
            keep = []
            for index, item, at in helper.helped:
                if self.said_log.has("helped", index):
                    continue  # said once a step
                if (
                    tracker is not None
                    and index in tracker.done
                    and 0 <= index < len(tracker.order.steps)
                ):
                    self.said_log.said("helped", index, snap.time)
                    step = tracker.order.steps[index]
                    text = self.messages.reminder("build_helped").format(name=step.say)
                    # no steps=: the voice drops a build line whose steps are done (still_true)
                    out.append(Reminder("auto_step", text, TELL_PRIORITY))
                    self.show(f"Spotter made: {step.label}", snap.time)
                    self.helped_lines += 1
                elif snap.time - at < HELP_SETTLE_S:
                    keep.append((index, item, at))
            helper.helped[:] = keep
        return out

    def _told(self, snap: Snapshot) -> list[Reminder]:
        out = self._helped(snap)
        for tell in self.tellers:
            key = tell.take(snap)
            if key is not None:
                self.tell_lines += 1
                out.append(Reminder(key, self.messages.reminder(key), TELL_PRIORITY))
        return out

    def _evaluate(
        self, snap: Snapshot, auto_supply_mode: str, auto_worker_mode: str
    ) -> list[Reminder]:
        """The rules, every `interval_s` of game time, highest priority first."""
        if self._first is None:
            self._first = snap
        if not self._map_read:
            self._read_map(snap)
        if self.race is None or snap.time < self._next_eval:
            return []
        self._next_eval = snap.time + self.cfg.interval_s
        auto_supply = auto_supply_mode == "auto"
        self._auto_supply = auto_supply
        self._track_idle(snap)
        self._track_bank(snap)
        if self.tracker is not None:
            rules_skip.bring_back(self, snap)  # skipped for want of a building that is there now
            self.status = self.tracker.update(snap, self._skipper(auto_supply))
            self._note_completed(self.status)
            if self._catch_up:  # a !build typed while the prompts were paused (deviation 366)
                self._catch_up = False
                caught = rules_pause.catch_up(self, snap)
                if self.pause is not None and self.pause.get("resumed") is not None:
                    self.pause["resumed"]["caught_up"] = caught
                if caught:  # the next step not passed is current from now
                    self.status = self.tracker.update(snap, self._skipper(auto_supply))
                    self._note_completed(self.status)
            self._skip_line = self._check_skip(snap) if self.enabled else None
            # deviation 366: nothing skipped, a clear switch to another style pauses the build's
            # prompts (rules_pause.py): no tracker and no status from here
            self._pause_line = None
            if self._skip_line is None and self.enabled:
                self._pause_line = self._check_pause(snap)
            tracker = self.tracker
            if self._skip_line is not None and tracker is not None:
                # the next step is current from now
                self.status = tracker.update(snap, self._skipper(auto_supply))
                self._note_completed(self.status)
            if tracker is not None and self.status is not None:
                self.next_line = self._next_line(self.status, snap)
        self._track_busy(snap)  # deviation 187: after the build's status (gas_wait reads it)
        self._track_gas(snap)
        rules_lost.track(self, snap)  # deviation 304: after the build's status (the steps to do)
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
            "map_bases": self._take_map_line,
            "supply_blocked": lambda s: (
                self._supply_blocked_auto(s) if auto_supply else self._supply_blocked(s)
            ),
            "money_taken": self._money_taken,
            "build_behind": self._build_behind,
            "build_skip": self._take_skip_line,
            "build_pause": self._take_pause_line,
            "expand_soon": self._expand_soon,
            "open_map": self._open_map,
            "building_lost": self._building_lost,
            "build_prereq": self._build_prereq,
            "supply_soon": lambda s: (
                self._supply_soon_auto(s) if auto_supply else self._supply_soon(s)
            ),
            "idle_production": self._idle_production,
            "worker_idle": lambda s: None if auto_worker_mode == "auto" else self._worker_idle(s),
            "bank_minerals": self._bank_minerals,
            "gas_more": self._gas_more,
            "upgrade_next": self._upgrade_next,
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
                self._not_said(rule)
                continue
            if not self._ready(rule, snap.time, rule_cfg) and rule != "build_next":
                if checks[rule](snap) is None:  # cleared while waiting: start over
                    self._streak.pop(rule, None)
                self._not_said(rule)
                continue
            line = checks[rule](snap)
            if line is None:
                self._streak.pop(rule, None)
                self._not_said(rule)
                continue
            if self._said_lately(rule, line[0], snap.time):
                self._not_said(rule)
                continue  # the same words again too soon (deviation 344)
            if rule in capped:
                if len(self._capped_times) >= self.cfg.max_per_min:
                    self.held_back += 1
                    self._not_said(rule)
                    continue
                self._capped_times.append(snap.time)
            self._last_fired[rule] = snap.time
            self._streak[rule] = self._streak.get(rule, 0) + 1
            self.said_log.said("line", (rule, line[0]), snap.time)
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

    def _not_said(self, rule: str) -> None:
        """A rule's check that did not speak this evaluation: what it noted for its line (the
        steps it is about, its shown keys) is dropped, so a later line of the rule does not carry
        it. Deviation 366: bank_minerals worked out "晶矿多了, 先造星门" while it waited, and its
        next line, "晶矿多了, 花钱", went out about the Stargate's step (the voice drops a line
        about a step once the build's prompts are paused)."""
        self._about.pop(rule, None)
        self._shown.pop(rule, None)

    # ------------------------------------------------------------ the map's bases (deviation 313)

    def _read_map(self, snap: Snapshot) -> None:
        """The bases this map gives us, once, from the game's first snapshot (map_bases.py);
        then the build, the plan and the scout fitted to them. coach.map_bases off: never."""
        self._map_read = True
        if self.race is None or not self.cfg.map_bases.enabled:
            return
        self.map_bases = read_map_bases(snap)
        self._fit_map()

    def _fit_map(self) -> None:
        """The build's steps for a base the map does not give us (counted as done, never said:
        the skipper), a step whose words name one (the item's name instead), the plan's squads
        and phases, the scout's words; the line said once when a townhall step is not on it."""
        bases, race, tracker, first = self.map_bases, self.race, self.tracker, self._first
        if bases is None or race is None:
            return
        missing = names_missing(base_words(self.messages.reminders), bases.ours)
        record: dict[str, Any] = {
            "bases": bases.ours,
            "geysers": bases.geysers,
            "spots": [[round(x, 1), round(y, 1)] for x, y in bases.spots],
        }
        if tracker is not None and first is not None:
            found = off_map(
                tracker.order.steps,
                lambda item: tracker.have(item, first),
                race.townhalls,
                race.gas_buildings,
                bases,
            )
            self._off_map = found
            before = tracker.order.steps
            steps = tuple(
                replace(s, say=self.messages.known_name(s.item) or s.label)
                if s.index not in found and missing(s.say)
                else s
                for s in before
            )
            renamed = [
                f"{s.index} {old.say} -> {s.say}"
                for s, old in zip(steps, before, strict=True)
                if s != old
            ]
            if renamed:
                tracker.order = replace(tracker.order, steps=steps)
            halls = any(s.index in found and s.item in race.townhalls for s in steps)
            if halls and not self._map_said:
                self._map_said = True
                count = self.messages.numbers.get(bases.ours, str(bases.ours))
                self._map_line = (self.messages.reminder("map_bases").format(count=count), None)
            record.update(
                build=tracker.order.key,
                off_map=[f"{s.index} {s.item}" for s in steps if s.index in found],
                renamed=renamed,
            )
        if self.plan is not None:
            self.plan.fit_map(bases.ours, missing)
            record["plan"] = [p.label for p in self.plan.phases]
        self.map_record = record
        if self.scout is not None:
            self.scout.fit_map(bases.ours, missing)

    def _take_map_line(self, snap: Snapshot) -> Line | None:
        """map_bases: its line once ("这张图只有两个矿……"), with an ASCII note on screen."""
        line, self._map_line = self._map_line, None
        if line is not None and self.map_bases is not None:
            self.show(f"Map: {self.map_bases.ours} bases for us, more skipped", snap.time)
        return line

    def no_base_left(self, snap: Snapshot) -> bool:
        """We hold every base this map gives us (a townhall of ours at each; map_bases.py): no
        "开分矿" from bank_minerals, no expand_soon. False when the map's bases are not read."""
        bases, race = self.map_bases, self.race
        if bases is None or race is None:
            return False
        halls = [u.position for u in snap.own.values() if u.type_name in race.townhalls]
        held = sum(1 for p in bases.spots if any(distance(p, h) < TAKEN_WITHIN for h in halls))
        return held >= bases.ours

    def _note_completed(self, status: BuildStatus) -> None:
        """The steps done in this update, for the `build_step` events; not those the map does
        not give us (counted as done, never built: the `map_bases` event names them)."""
        self._completed.extend(s for s in status.completed if s.index not in self._off_map)

    def _take_plan_line(self, snap: Snapshot) -> Line | None:
        """The plan's line of this evaluation, once (it keeps its own cooldowns)."""
        line, self._plan_line = self._plan_line, None
        return line

    def _take_skip_line(self, snap: Snapshot) -> Line | None:
        """The skip of this evaluation (rules_skip.check_skip), once."""
        line, self._skip_line = self._skip_line, None
        return line

    def _check_skip(self, snap: Snapshot) -> Line | None:
        return rules_skip.check_skip(self, snap)

    def _take_pause_line(self, snap: Snapshot) -> Line | None:
        """The build's pause of this evaluation (rules_pause.check_pause), once."""
        line, self._pause_line = self._pause_line, None
        return line

    def _check_pause(self, snap: Snapshot) -> Line | None:
        return rules_pause.check_pause(self, snap)

    def _upgrade_next(self, snap: Snapshot) -> Line | None:
        return upgrades.upgrade_next(self, snap)

    def _take_scout_line(self, snap: Snapshot) -> Line | None:
        """The scout's line of this evaluation, once (it keeps its own cooldowns)."""
        line, self._scout_line = self._scout_line, None
        return line

    def _ready(self, rule: str, now: float, c: CoachRuleConfig) -> bool:
        return now >= self._cooled_at(rule, c)

    def _said_lately(self, rule: str, words: str, now: float) -> bool:
        """These words of this rule were said less than its same_line_s ago (idle_production;
        deviation 344): its cooldown and backoff start over each time its condition clears,
        so "星门都在忙, 钱也攒着: 补到五个星门" came every 20 s (production_more is quiet for
        short_s after each line), 11 times in 3.5 minutes (runs/20261216-105245)."""
        wait = self.cfg.idle_production.same_line_s if rule == "idle_production" else 0.0
        return now - self.said_log.last("line", (rule, words)) < wait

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

    def workers_short(self, snap: Snapshot, bases: int, have: int) -> bool:
        """worker_idle: fewer workers than the target. auto_worker's own target and count when
        the pipeline gives them (deviation 200: r3-terran-3rax in remind mode, 2026-12-01: no
        "补农民" from 2:05 to 3:44 while the natural was being built, 20 SCVs and 515 banked;
        auto mode counts a townhall being built, the drying bases, the SCVs inside a refinery
        and the ones in production). Without them (a coach alone, a test): per_base a finished
        townhall (`bases`) + per_gas a finished gas building, at most max_workers, against
        `have`."""
        if self.worker_target is not None and self.worker_count is not None:
            return self.worker_count(snap) < self.worker_target(snap)
        c, race = self.cfg.worker_idle, self.race
        gas = race.gas_buildings if race is not None else frozenset()
        gases = sum(1 for u in snap.own.values() if u.type_name in gas and u.build_progress >= 1.0)
        return have < min(c.max_workers, c.per_base * bases + c.per_gas * gases)

    # ------------------------------------------------------------ rules

    def _supply_blocked(self, snap: Snapshot) -> Line | None:
        return rules_supply.supply_blocked(self, snap)

    def _supply_blocked_auto(self, snap: Snapshot) -> Line | None:
        """supply_blocked while auto_supply is on auto: quiet (it makes the supply). Race hook:
        Zerg says it when the copilot could not (copilot/races/zerg_coach.py)."""
        return None

    def _supply_soon_auto(self, snap: Snapshot) -> Line | None:
        """supply_soon while auto_supply is on auto: quiet; a race may override it, as above."""
        return None

    def supply_threshold(self, snap: Snapshot) -> int:
        return rules_supply.supply_threshold(self, snap)

    def provider_on_the_way(self, snap: Snapshot) -> bool:
        return rules_supply.provider_on_the_way(self, snap)

    def _supply_soon(self, snap: Snapshot) -> Line | None:
        return rules_supply.supply_soon(self, snap)

    def _idle_production(self, snap: Snapshot) -> Line | None:
        return rules_production.idle_production(self, snap)

    def suggest(self, building: UnitView, snap: Snapshot) -> str | None:
        return rules_production.suggest(self, building, snap)

    def army_count(self, unit: str, snap: Snapshot) -> int:
        return rules_production.army_count(self, unit, snap)

    def watched(self, type_name: str) -> bool:
        return rules_production.watched(self, type_name)

    # ------------------------------------------------------------ build more (deviation 187)

    def _production(self, snap: Snapshot) -> list[UnitView]:
        return rules_production.production(self, snap)

    def _busy(self, u: UnitView, now: float) -> bool:
        return rules_production.busy(self, u, now)

    def _track_busy(self, snap: Snapshot) -> None:
        rules_production.track_busy(self, snap)

    def _production_more(self, snap: Snapshot) -> Line | None:
        return rules_production.production_more(self, snap)

    def _track_gas(self, snap: Snapshot) -> None:
        rules_production.track_gas(self, snap)

    def _gas_more(self, snap: Snapshot) -> Line | None:
        return rules_production.gas_more(self, snap)

    def _show_make(self, snap: Snapshot) -> None:
        rules_production.show_make(self, snap)

    def label(self, type_name: str) -> str:
        return self.settings.labels.get(type_name, type_name.title())

    def _worker_idle(self, snap: Snapshot) -> Line | None:
        return rules_production.worker_idle(self, snap)

    def _bank_minerals(self, snap: Snapshot) -> Line | None:
        return rules_production.bank_minerals(self, snap)

    def _energy_ready(self, snap: Snapshot) -> Line | None:
        return rules_production.energy_ready(self, snap)

    def _build_next(self, snap: Snapshot) -> Line | None:
        return rules_build.build_next(self, snap)

    def _step_line(self, key: str, step: BuildStep, building: str) -> Line:
        return rules_build.step_line(self, key, step, building)

    def behind_for_s(self, status: BuildStatus, snap: Snapshot) -> float:
        return rules_build.behind_for_s(self, status, snap)

    def affordable(self, step: BuildStep, snap: Snapshot) -> bool:
        return rules_build.affordable(self, step, snap)

    def can_make(self, step: BuildStep, snap: Snapshot) -> bool:
        return rules_build.can_make(self, step, snap)

    def _race_can_make(self, step: BuildStep, n: Needs, kinds: set[str], snap: Snapshot) -> bool:
        """The race's own conditions on who makes a step, after the shared ones (can_make;
        `kinds`: our finished types and their forms). None here; ProtossCoach: power, a warp
        gate off its cooldown."""
        return True

    def canonical(self, type_name: str) -> str:
        """The type it counts as for our race (RaceProfile.canonical: a WARPGATE is a GATEWAY)."""
        return self.race.canonical(type_name) if self.race is not None else type_name

    def _build_afford(self, snap: Snapshot) -> Line | None:
        return rules_build.build_afford(self, snap)

    def still_true(self, reminder: Reminder) -> bool:
        return rules_build.still_true(self, reminder)

    def _build_behind(self, snap: Snapshot) -> Line | None:
        return rules_build.build_behind(self, snap)

    # ------------------------------------------------------------ made at a building

    def made_at(self, step: BuildStep) -> tuple[str, ...]:
        return rules_build.made_at(self, step)

    def finished(self, name: str, snap: Snapshot) -> bool:
        return rules_build.finished(self, name, snap)

    def has_building(self, name: str, snap: Snapshot) -> bool:
        return rules_build.has_building(self, name, snap)

    def waiting_for(self, step: BuildStep, snap: Snapshot) -> str | None:
        return rules_build.waiting_for(self, step, snap)

    def _other_keys(self, step: BuildStep, snap: Snapshot | None) -> str | None:
        return rules_build.other_keys(self, step, snap)

    def shown_keys(self, step: BuildStep, snap: Snapshot | None) -> str | None:
        return rules_build.shown_keys(self, step, snap)

    def _build_prereq(self, snap: Snapshot) -> Line | None:
        return rules_build.build_prereq(self, snap)

    def _money_taken(self, snap: Snapshot) -> Line | None:
        return rules_supply.money_taken(self, snap)

    def _expand_soon(self, snap: Snapshot) -> Line | None:
        return rules_production.expand_soon(self, snap)

    def _building_lost(self, snap: Snapshot) -> Line | None:
        return rules_lost.building_lost(self, snap)

    def _open_map(self, snap: Snapshot) -> Line | None:
        """1v2, 1v3 on an open map (the bot sets `open_map_now` at the start; deviation 315):
        once, after_s into the game."""
        if not self.open_map_now or self._open_map_said:
            return None
        if snap.time < self.cfg.open_map.after_s:
            return None
        return self.messages.reminder("open_map"), None

    def gas_soon(self, snap: Snapshot, window_s: float, supply_rate: float) -> GasSoon | None:
        return economy.gas_soon(self, snap, window_s, supply_rate)

    def production_rate(self, snap: Snapshot) -> float:
        return economy.production_rate(self, snap)

    def gas_wait(self, snap: Snapshot) -> tuple[bool, str | None]:
        return economy.gas_wait(self, snap)

    def _can_make(self, unit: str, snap: Snapshot) -> bool:
        return economy.producer_ready(self, unit, snap)

    def idle_burst(self, snap: Snapshot) -> float:
        return economy.idle_burst(self, snap)

    def supply_waiting(self, snap: Snapshot) -> str | None:
        return economy.supply_waiting(self, snap)

    def army_gas_per_s(self, snap: Snapshot) -> float:
        return economy.army_gas_per_s(self, snap)

    def _fired(self, rule: str, snap: Snapshot) -> None:
        """Count a build line that was said (the checks above only look)."""
        # "build more": ours, or Zerg's larva_short (zerg_coach.py sets _hatch_text for it)
        if rule == "idle_production" and (
            self._more is not None or getattr(self, "_hatch_text", None) is not None
        ):
            self._more_at = snap.time
            if self._more is not None:
                self._busy_since = snap.time  # again only after another short_s all busy
                if self._more_target is not None:
                    self._more_said = (self._more, self._more_target)
        if rule == "upgrade_next":
            upgrades.fired(self, snap)
            return
        if rule == "bank_minerals" and self._spend is not None:
            spend.said(self, self._spend.key, snap.time)
            if self._spend.shown is not None:
                self.show(self._spend.shown, snap.time)
            return
        if rule == "expand_soon" and self._low_now is not None:
            tag, left = self._low_now
            self.said_log.said("low", tag, snap.time)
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
            self.said_log.said("money", occasion, snap.time)
            return
        if rule == "building_lost":
            rules_lost.fired(self, snap)
            return
        if rule == "open_map":
            self._open_map_said = True
            return
        step = self.status.current if self.status is not None else None
        if step is None:
            return
        if rule == "build_behind":
            for s in self.same_run(step):  # "落后了: 两个传送门" counts for both
                self.said_log.said("behind", s.index, snap.time)
        elif rule == "build_prereq":
            self.said_log.said("prereq", step.index, snap.time)

    def same_run(self, step: BuildStep) -> list[BuildStep]:
        return rules_build.same_run(self, step)

    def words(self, run: list[BuildStep]) -> str:
        return rules_build.words(self, run)

    def missing_prereq(self, step: BuildStep, snap: Snapshot) -> str | None:
        return rules_build.missing_prereq(self, step, snap)

    # ------------------------------------------------------------ build helpers

    def _skipper(self, auto_supply: bool) -> Callable[[BuildStep], bool]:
        return rules_build.skipper(self, auto_supply)

    def _next_line(self, status: BuildStatus, snap: Snapshot) -> str | None:
        return rules_build.next_line(self, status, snap)

    def drain_completed(self) -> list[BuildStep]:
        out, self._completed = self._completed, []
        return out

    def build_summary(self) -> dict[str, object] | None:
        """The build followed (while its prompts are paused, the one paused, as it was then)."""
        tracker = self.tracker if self.tracker is not None else self.held
        if tracker is None:
            return None
        current = self.status.current if self.status is not None else None
        return {
            "name": tracker.order.name,
            "steps": len(tracker.order.steps),
            "done": len(tracker.done),
            "current": current.label if current is not None else None,
            "key": tracker.order.key,
            # 2026-11-27: the steps left behind and skipped (rules_skip.py)
            "skipped": [tracker.order.steps[i].label for i in sorted(tracker.skipped)],
            # the steps for a base this map does not give us (deviation 313)
            "not_on_map": [tracker.order.steps[i].label for i in sorted(self._off_map)],
            # each !build this game, with from and to (resumed: it ended the pause)
            "switches": [dict(s) for s in self.switches],
            # build_pause (deviation 366): the prompts paused now; the pause of this game (when,
            # why, the build named) and the !build that ended it (`resumed`), None: none
            "paused": self.held is not None,
            "pause": copy.deepcopy(self.pause),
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
        names |= upgrades.wanted(self)[0]  # upgrade_next: where the levels are researched
        if self.tracker is not None:
            names |= self.tracker.order.unit_items()
        if self.build is not None:
            names |= plan_items(self.build.plan)[0]
        names |= rules_lost.wanted(self)  # building_lost: one on the way (deviation 304)
        # what the build steps need first (build_prereq): their creation ability, to see one
        # on the way, and the game's own tech requirement
        wanted = (
            self._also_upgrades
            | upgrades.wanted(self)[1]
            | (self.tracker.order.upgrade_items() if self.tracker is not None else set())
        )
        return names | all_names(names | wanted)

    def wanted_upgrades(self) -> set[str]:
        mine = self.tracker.order.upgrade_items() if self.tracker is not None else set()
        planned = plan_items(self.build.plan)[1] if self.build is not None else set()
        return mine | planned | self._also_upgrades | upgrades.wanted(self)[1]
