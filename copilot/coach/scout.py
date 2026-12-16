"""Scouting reminders (Steven, 2026-11-26: "我觉得我们的Copilot也可以提醒一下去做侦查之类的";
deviation 186). Advice only: the copilot sends no scout. Every race (docs/agents.md).

  1. the build's scouting timings, `scout:` in the build file (builds/protoss/README.md): who
     goes (a worker, a reaper, an overlord, a sentry's hallucination, a scan, a changeling...),
     when (the plan's `when`: a time, a supply, a unit or building done), what to look at
     (their gas, natural, proxies, tech...), and where the timing comes from (`source`: the
     build's source, or "ours"). Said once when due: "侦查: 派探机去看对面的气矿、分矿".
  2. no enemy building in sight for `stale_s`: "很久没看对面了, 用观察者去看一眼", with the
     first thing we have to look with (`lookers`, by race: a scan with 50 energy, an observer,
     a sentry with 75, an overseer with 50, a zergling...); again `stale_s` later while still
     unseen. A scouting timing said counts as a look.
  3. what was seen, judged only where it is reliable:
     - an enemy building nearer our main than any enemy start before `proxy_until_s`: a proxy,
       "发现对面的野兵营: 可能要早攻, 先守"
     - their natural first seen taken by `natural_by_s`: "对面1:40就开了分矿, 不像要早攻, 可以按计划
       压制" (seen later, we cannot tell when it was made: nothing is said about it)
     - their natural seen empty after `natural_by_s`, with production worth `rush_production`
       (`rush_weights`: a barracks or gateway 1, a spawning pool 3): "对面没开分矿, 3个兵营: 可能
       早期进攻, 先守"
     Otherwise, a look that found something new is reported once its sightings settle
     (`report_settle_s`), at most every `report_cooldown_s`. Only what is new since the last
     report (`report_new_only`; Steven, 2026-12-14: "前面那个发现敌方建筑的播报太烦人了";
     deviation 294): more of their town halls off their start locations than said, "又开了一个
     分矿", and building types never said, by base form ("新发现: 感染深渊"); never gas, supply,
     static defense (DEFENSE) or a count; nothing new: nothing. The reads count as said (the
     proxy's building, the rush's production, the early natural). Off: the whole list each
     time, "看到了: 2个气矿, 已开分矿, 1个兵营". Not while a scout of scout_run says what it
     sees (`quiet`, 2026-12-07): that counts as said.
The plan hears a rush or a proxy (GamePlan.rush_until): it does not move on to a harass or an
attack for `rush_hold_s` unless our army is ahead (plan.early_above).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from copilot.coach.plan import TOWNHALLS, Need, _when
from copilot.races import canonical
from copilot.snapshot import Point, Snapshot, distance
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.messages import Messages
    from copilot.config import ScoutConfig

WHO = (
    "worker",
    "reaper",
    "overlord",
    "zergling",
    "hallucination",
    "scan",
    "changeling",
    "observer",
    "adept",
    "oracle",
    "unit",
)
LOOKS = ("gas", "natural", "proxy", "tech", "army", "third")
SCOUT_KEYS = {"who", "when", "look", "say", "say_en", "label", "source"}
GAS = frozenset(
    {"ASSIMILATOR", "ASSIMILATORRICH", "EXTRACTOR", "EXTRACTORRICH", "REFINERY", "REFINERYRICH"}
)
SUPPLY = frozenset({"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED", "PYLON"})
# spread toward us as the game goes: never a proxy, never news
CREEP = frozenset({"CREEPTUMOR", "CREEPTUMORBURROWED", "CREEPTUMORQUEEN"})
# static defense, by base form (an uprooted crawler is its crawler; a raven's auto-turret and an
# oracle's stasis ward are structures too): never news in the new-only report (deviation 294)
DEFENSE = frozenset(
    {
        "SPINECRAWLER",
        "SPORECRAWLER",
        "PHOTONCANNON",
        "SHIELDBATTERY",
        "MISSILETURRET",
        "BUNKER",
        "AUTOTURRET",
        "ORACLESTASISTRAP",
    }
)
ON_BASE = 6.0  # a town hall this close to a base's spot stands on it
# a timing that is a cast waits for its caster's energy (the race's lookers say how much): a
# sentry comes out with 50, a hallucination costs 75 (sentryblink's line came ~30 s early)
CASTERS = {"hallucination": "SENTRY", "scan": "ORBITALCOMMAND", "changeling": "OVERSEER"}


@dataclass(frozen=True)
class ScoutStep:
    index: int
    who: str
    when: tuple[Need, ...]
    look: tuple[str, ...]
    source: str  # where the timing comes from: the build's source, or "ours"
    say: str = ""  # the words, instead of the made-up ones
    label: str = ""  # ASCII, on screen
    say_en: str = ""  # say in English (game.language en; else the made-up English ones)


def parse_scouts(raw: Any, where: str) -> tuple[ScoutStep, ...]:
    """The `scout:` section of a build file; every problem names the file and the step."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{where}: scout must be a non-empty list")
    out = []
    for i, item in enumerate(raw):
        at = f"{where}: scout {i + 1}"
        if not isinstance(item, dict):
            raise ValueError(f"{at}: must be a mapping")
        unknown = sorted(set(item) - SCOUT_KEYS)
        if unknown:
            raise ValueError(f"{at}: unknown keys {unknown}")
        who = str(item.get("who", ""))
        if who not in WHO:
            raise ValueError(f"{at}: who must be one of {WHO}, got {who!r}")
        when = _when(item.get("when"), at)
        if not when:
            raise ValueError(f"{at}: when is missing")
        look_raw = item.get("look", [])
        if isinstance(look_raw, str):
            look_raw = [look_raw]
        if not isinstance(look_raw, list) or any(x not in LOOKS for x in look_raw):
            raise ValueError(f"{at}: look must list some of {LOOKS}, got {look_raw!r}")
        source = str(item.get("source", "")).strip()
        if not source:
            raise ValueError(f"{at}: source is missing (the build's source, or ours)")
        label = str(item.get("label", ""))
        if not label.isascii():
            raise ValueError(f"{at}: label must be ASCII (S4), got {label!r}")
        say = str(item.get("say", "")).strip()
        say_en = str(item.get("say_en", "")).strip()
        if not say_en.isascii():
            raise ValueError(f"{at}: say_en must be English (ASCII), got {say_en!r}")
        looks = tuple(str(x) for x in look_raw)
        out.append(ScoutStep(i, who, when, looks, source, say, label, say_en))
    return tuple(out)


@dataclass
class Seen:
    type_name: str
    position: Point
    first: float  # game seconds
    last: float


def clock(seconds: float) -> str:
    s = max(0, round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def kind_of(type_name: str) -> str:
    """The building type an enemy structure counts as: its base form, then every race's
    canonical one (a lifted barracks a barracks, a warp gate a gateway, a lair a hatchery)."""
    return canonical(base_form(type_name))


class Scout:
    def __init__(
        self,
        steps: tuple[ScoutStep, ...],
        cfg: ScoutConfig,
        messages: Messages,
        race: str,
        label_of: Callable[[str], str],
        met: Callable[[Need, Snapshot], bool],
        name_of: Callable[[str], str] | None = None,
    ) -> None:
        """`race`: ours (the worker's word, the lookers); `met`: the plan's conditions;
        `name_of`: an enemy building's words (every race's names: messages are our race's)."""
        self.steps = steps
        self.cfg = cfg
        self.messages = messages
        self.race = race
        self.label_of = label_of
        self.met = met
        self.name_of = name_of or messages.unit_name
        self.points: Mapping[str, Point] = {}
        self.seen: dict[int, Seen] = {}  # enemy buildings, by tag, until they die
        self.last_seen: float | None = None  # an enemy building last in sight
        self.natural_at: float | None = None  # their natural first seen taken
        self.natural_empty_at: float | None = None  # their natural last seen empty
        self.done: set[int] = set()  # scouting timings said
        self.reads: dict[str, float] = {}  # proxy / natural / rush -> when said
        self.rush_at: float | None = None  # a rush or a proxy read
        self._looked: float | None = None  # a scouting timing or a stale reminder said
        self._new_at: float | None = None  # something new seen, not reported yet
        self._reported: tuple[Any, ...] | None = None
        self._reported_at: float | None = None
        # report_new_only: their landed town halls by tag (where last seen landed), the bases
        # off their starts said, the building types said, the last news said (on screen)
        self.halls: dict[int, Point] = {}
        self._bases_said = 0
        self._types_said: set[str] = set()
        self.news: tuple[float, int, tuple[str, ...]] | None = None  # (when, bases, types)
        self.screen: str | None = None
        self.said: list[tuple[float, str, str]] = []  # (game time, kind, words)
        # True while a scout of scout_run reports what it sees itself (2026-12-07): the report
        # is not said, and what was seen then counts as said
        self.quiet: Callable[[], bool] | None = None

    def fit_map(self, bases: int, names_missing: Callable[[str], bool]) -> None:
        """The scouting words on a map that gives each side `bases` bases (copilot/coach/
        map_bases.py, deviation 313): fewer than three, no look at their third (but the only
        look); words of the build's that name a base the map does not give are made up."""

        def fit(s: ScoutStep) -> ScoutStep:
            look = s.look
            if bases < 3 and "third" in look and len(look) > 1:
                look = tuple(x for x in look if x != "third")
            return replace(s, look=look, say="" if names_missing(s.say) else s.say)

        self.steps = tuple(fit(s) for s in self.steps)

    # ------------------------------------------------------------ the step

    def step(self, snap: Snapshot) -> tuple[str, str] | None:
        """What was seen this evaluation, then (kind, words) to say, or None."""
        self._look(snap)
        line = self._read(snap) or self._timing(snap) or self._stale(snap) or self._report(snap)
        self.screen = self._screen(snap)
        if line is not None:
            self.said.append((round(snap.time, 1), *line))
        return line

    def _look(self, snap: Snapshot) -> None:
        now = snap.time
        for tag in snap.dead:
            self.seen.pop(tag, None)
            self.halls.pop(tag, None)
        for s in snap.enemy_structures:
            if s.type_name in CREEP:
                continue
            if s.type_name in TOWNHALLS:  # landed: a command center floated to a base counts there
                was = self.halls.get(s.tag)
                if was is not None and distance(was, s.position) > ON_BASE:
                    self._new_at = now
                self.halls[s.tag] = s.position
            old = self.seen.get(s.tag)
            if old is None:
                self.seen[s.tag] = Seen(s.type_name, s.position, now, now)
                self._new_at = now
            else:
                old.last = now
        if any(s.type_name not in CREEP for s in snap.enemy_structures):
            self.last_seen = now
        natural = self.points.get("enemy_natural")
        if natural is None:
            return
        halls = [
            t
            for t, s in self.seen.items()
            if s.type_name in TOWNHALLS and distance(s.position, natural) <= ON_BASE
        ]
        if halls:
            if self.natural_at is None:
                self.natural_at = min(self.seen[t].first for t in halls)
                self._new_at = now
        elif snap.sight.visible(natural):
            self.natural_empty_at = now

    # ------------------------------------------------------------ what it means

    def _enemy_starts(self) -> list[Point]:
        return [p for k, p in self.points.items() if k.startswith("enemy_start")] or [
            p for k, p in self.points.items() if k == "enemy_main"
        ]

    def _proxy(self) -> Seen | None:
        ours = self.points.get("our_main")
        starts = self._enemy_starts()
        if ours is None or not starts:
            return None
        for s in sorted(self.seen.values(), key=lambda s: s.first):
            if s.first > self.cfg.proxy_until_s:
                continue
            mine = distance(s.position, ours)
            if all(mine < distance(s.position, p) for p in starts):
                return s
        return None

    def production(self) -> list[tuple[str, int]]:
        """Their production buildings seen (rush_weights' types), most first."""
        counts: dict[str, int] = {}
        for s in self.seen.values():
            kind = base_form(s.type_name)  # a lifted barracks is a barracks
            if kind in self.cfg.rush_weights:
                name = canonical(kind)  # a warp gate is a gateway
                counts[name] = counts.get(name, 0) + 1
        return sorted(counts.items(), key=lambda kv: -kv[1])

    def _many(self, items: list[tuple[str, int]]) -> str:
        return self.messages.joined(
            [self.messages.many(n, self.name_of(t)) for t, n in items], pause=True
        )

    def _read(self, snap: Snapshot) -> tuple[str, str] | None:
        c = self.cfg
        now = snap.time
        if "proxy" not in self.reads:
            proxy = self._proxy()
            if proxy is not None:
                self.reads["proxy"] = self.rush_at = now
                self._types_said.add(kind_of(proxy.type_name))  # named here: no news after
                self._bases_said += proxy.type_name in TOWNHALLS  # a proxy hatchery: no base
                name = self.name_of(proxy.type_name)
                return ("proxy", self.messages.reminder("scout_proxy").format(name=name))
        natural = self.natural_at
        if "natural" not in self.reads and natural is not None and natural <= c.natural_by_s:
            self.reads["natural"] = now
            self._bases_said = max(self._bases_said, 1)  # said here: no "又开了一个分矿" after
            text = self.messages.reminder("scout_natural").format(at=clock(natural))
            return ("natural", text)
        if "rush" not in self.reads and "proxy" not in self.reads and self.natural_at is None:
            empty = self.natural_empty_at
            made = self.production()
            weight = sum(c.rush_weights.get(t, 0) * n for t, n in made)
            if empty is not None and empty >= c.natural_by_s and weight >= c.rush_production:
                self.reads["rush"] = self.rush_at = now
                self._types_said.update(t for t, _ in made)
                text = self.messages.reminder("scout_rush").format(what=self._many(made))
                return ("rush", text)
        return None

    # ------------------------------------------------------------ the reminders

    def _timing(self, snap: Snapshot) -> tuple[str, str] | None:
        for step in self.steps:
            if step.index in self.done or not all(self.met(n, snap) for n in step.when):
                continue
            if not self.caster_ready(step.who, snap):
                continue
            self.done.add(step.index)
            self._looked = snap.time
            return ("timing", step.say or self.timing_words(step))
        return None

    def caster_ready(self, who: str, snap: Snapshot) -> bool:
        """A cast (hallucination, scan, changeling): a finished caster of ours with the energy
        the race's lookers give it. Anything else: ready (its `when` says the unit)."""
        caster = CASTERS.get(who)
        if caster is None:
            return True
        need = next(
            (x.energy for x in self.cfg.lookers.get(self.race, []) if x.unit == caster), 0.0
        )
        return any(
            base_form(u.type_name) == caster and u.build_progress >= 1.0 and u.energy >= need
            for u in snap.own.values()
        )

    def worker_word(self) -> str:
        """The race's worker (reminders.worker: 工程车, 探机, 工蜂; the shared file: 农民)."""
        return self.messages.reminder("worker")

    def who_words(self, who: str) -> str:
        """ "派探机", "用扫描": who goes, with its verb."""
        return self.messages.reminder(f"scout_who_{who}").format(worker=self.worker_word())

    def timing_words(self, step: ScoutStep) -> str:
        looks = self.messages.joined(
            [self.messages.reminder(f"scout_look_{x}") for x in step.look], pause=True
        )
        key = "scout_timing" if looks else "scout_timing_any"
        return self.messages.reminder(key).format(who=self.who_words(step.who), what=looks)

    def looker(self, snap: Snapshot) -> str | None:
        """What we have to look with: the first of the race's lookers we own (with its
        energy), as a key of messages scout_with; None: nothing but a worker."""
        own = [u for u in snap.own.values() if u.build_progress >= 1.0]
        for item in self.cfg.lookers.get(self.race, []):
            # an observer in surveillance mode, an overseer in oversight: still lookers
            if any(base_form(u.type_name) == item.unit and u.energy >= item.energy for u in own):
                return item.unit
        return None

    def _stale(self, snap: Snapshot) -> tuple[str, str] | None:
        now = snap.time
        last = max(self.last_seen or 0.0, self._looked or 0.0)
        if now - last < self.cfg.stale_s:
            return None
        self._looked = now
        unit = self.looker(snap)
        what = self.messages.reminder(f"scout_with_{unit}" if unit else "scout_with_worker")
        what = what.format(worker=self.worker_word())
        text = self.messages.reminder("scout_stale").format(how=what)
        return ("stale", text)

    def _summary(self) -> tuple[Any, ...]:
        gas = sum(1 for s in self.seen.values() if s.type_name in GAS)
        natural = (
            "taken"
            if self.natural_at is not None
            else ("empty" if self.natural_empty_at is not None else None)
        )
        skip = GAS | TOWNHALLS | SUPPLY
        other: dict[str, int] = {}
        for s in self.seen.values():
            name = canonical(base_form(s.type_name))
            if name not in skip:
                other[name] = other.get(name, 0) + 1
        return (gas, natural, tuple(sorted(other.items(), key=lambda kv: (-kv[1], kv[0]))))

    def bases(self) -> int:
        """Their town halls seen landed off their start locations (alive as far as we know):
        the bases they took (no start known: all but one)."""
        starts = self._enemy_starts()
        if not starts:
            return max(0, len(self.halls) - 1)
        return sum(1 for p in self.halls.values() if all(distance(p, s) > ON_BASE for s in starts))

    def _news(self) -> tuple[int, tuple[str, ...]]:
        """What is new since the last report: bases more than said, and the building types
        never said, first seen first (no gas, supply, town hall or static defense)."""
        skip = GAS | SUPPLY | TOWNHALLS | DEFENSE
        types: list[str] = []
        for s in sorted(self.seen.values(), key=lambda s: s.first):
            kind = kind_of(s.type_name)
            if kind not in skip and kind not in self._types_said and kind not in types:
                types.append(kind)
        return max(0, self.bases() - self._bases_said), tuple(types)

    def _report_new(self, now: float) -> tuple[str, str] | None:
        """report_new_only (deviation 294): "又开了一个分矿, 新发现: 感染深渊", or nothing."""
        bases, types = self._news()
        self._new_at = None
        if not bases and not types:
            return None
        self._bases_said += bases
        self._types_said.update(types)
        self._reported_at = now
        if self.quiet is not None and self.quiet():
            return None  # the scout of scout_run said it
        self.news = (now, bases, types)
        say = self.messages.reminder
        parts = []
        if bases:
            parts.append(
                say("scout_new_bases").format(what=self.messages.many(bases, say("scout_base")))
            )
        if types:
            names = self.messages.joined([self.name_of(t) for t in types], pause=True)
            parts.append(say("scout_new").format(what=names))
        return ("report", self.messages.joined(parts))

    def _report(self, snap: Snapshot) -> tuple[str, str] | None:
        c = self.cfg
        now = snap.time
        if self._new_at is None or now - self._new_at < c.report_settle_s:
            return None
        if self._reported_at is not None and now - self._reported_at < c.report_cooldown_s:
            return None
        if c.report_new_only:
            return self._report_new(now)
        summary = self._summary()
        self._new_at = None
        if self.quiet is not None and self.quiet():
            self._reported, self._reported_at = summary, now
            return None
        if summary == self._reported:
            return None
        self._reported, self._reported_at = summary, now
        gas, natural, other = summary
        parts = []
        if gas:
            parts.append(self.messages.many(gas, self.messages.reminder("scout_gas")))
        if natural is not None:
            parts.append(self.messages.reminder(f"scout_natural_{natural}"))
        if other:
            parts.append(self._many(list(other)))
        if not parts:
            return None
        return (
            "report",
            self.messages.reminder("scout_report").format(what=self.messages.joined(parts)),
        )

    # ------------------------------------------------------------ the screen

    def _screen(self, snap: Snapshot) -> str:
        if self.last_seen is None:
            text = "SCOUT: not seen yet"
        else:
            text = f"SCOUT: seen {clock(snap.time - self.last_seen)} ago"
        gas, natural, other = self._summary()
        if natural == "taken" and self.natural_at is not None:
            text += f" | nat {clock(self.natural_at)}"
        elif natural == "empty":
            text += " | no nat"
        if self.cfg.report_new_only:  # what the last report said: "| new 9:39: Infestation Pit"
            if self.news is not None:
                at, bases, types = self.news
                items = [f"+{bases} base{'s' if bases > 1 else ''}"] if bases else []
                items += [self.label_of(t) for t in types[:3]]
                items += ["..."] if len(types) > 3 else []
                text += f" | new {clock(at)}: {', '.join(items)}"
        else:
            if gas:
                text += f" | gas {gas}"
            for name, n in other[:3]:
                text += f" | {n} {self.label_of(name)}"
        if self.rush_at is not None:
            text += " | RUSH?"
        return text
