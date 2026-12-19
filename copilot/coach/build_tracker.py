"""Build orders (`builds/*.yaml`) and where the human is in one (section 8).

A build is a list of steps; each fires at a supply (`supply: 16`) or a game time
(`time: "1:45"`), names an `item` (a UnitTypeId or UpgradeId name, checked when the file loads)
and the words to say (`say`, Mandarin). `label` is the ASCII text for the screen (S4); the item
name when left out. An optional `army:` maps unit names to their share of the army (Steven, G3
game: "it didn't tell me which army I should build"): an idle production building is told to
make the unit furthest below its share. Optional `armies:` holds other named mixes (bio, mech)
to switch to in game (`!army mech`). Optional `plan:` says what the army is for, phase by phase:
defend, harass or attack, when, and how to split it (copilot/coach/plan.py, deviation 178).
A Protoss step may say `chrono: true` where the build's source chrono boosts it: auto_chrono
boosts the building making it first (copilot/coach/key_path.py, deviation 340).

Choosing builds (Steven, 2026-11-22: "how to select different 战术"): `key` is the short
name typed in `--build` and `!build` (ASCII, the file name by default), `vs` the opponent
races it is for (terran, protoss, zerg, random; all when left out), `description` one ASCII
line for `copilot builds`. copilot/coach/library.py finds builds by key.

Two languages (game.language; Steven, 2026-11-27): `name` and `description` are a mapping
`{zh: ..., en: ...}` (a plain string: the same in both; the start window shows the one of
their language; `description.en` is ASCII, the one on screen). The words to say: `say` in
Chinese, `say_en` in English. A step without say_en says its label ("Barracks"), with the
English ordinal when the Chinese counts ("第二个补给站": "second Supply Depot"); a plan phase
without one says its label; a squad or scout step without one, the made-up English words.
`localized(language)` is the build that speaks a language; zh is the build as it is.

A step is done when the human has as many of the item as the steps up to it ask for, on top of
what the game started with: finished ones, plus those on the way (section 8: count +
already_pending). "On the way" follows burnysc2's `already_pending`: orders with the item's
creation ability (an SCV walking to build it or building it, a barracks training it, a CC
morphing into it), and unfinished structures; the larger of the two, so an SCV building a depot
is one depot, not two. An order that one of the finished ones answers already is not on the way
(its tag or spot, the refinery's geyser, the add-on spot, the unit itself after a morph).
2026-11-27, tvtstd: the SCV that built the natural kept its build order for a few game loops
after the command center finished, so the natural counted twice and the third base's step was
done with two bases all game. An upgrade is done when researched or being researched. Done is
sticky once there is a unit (or the upgrade): a destroyed building does not reopen its step.
Done on orders alone is not: when, for `order_grace_s`, neither the units nor the orders add up
to it again (the game refused the order, or it was cancelled), the step is open again.
2026-11-27, zvtbane: the game refused the drone's Baneling Nest (CantBuildLocationInvalid) and
the step stayed done, 28/29 with no nest all game. Steps are done in any order; the current step is
the first one neither done nor skipped. The coach skips a step left behind (`skip`; Steven,
2026-11-27, copilot/coach/rules_skip.py): it is never the current step again, and counts as done
if it is done later. The later steps skipped with it for want of its building (`skipped_for`)
are in the build again once that building is there (`unskip`; deviation 207).
A unit a step made still counts for it once it has morphed on (MORPHED_INTO: a roach into a
ravager, a hydralisk into a lurker, as a lair is still a hatchery). 2026-12-04, the ravager
practice build: two roaches became ravagers while the last two roach eggs hatched, so "six
roaches", done on orders, counted four roaches, opened again, and the coach said the roaches
were behind and skipped them. Only here: the army shares still count a ravager as no roach.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import yaml
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.coach.facts import GameFacts
from copilot.coach.key_path import BOOSTABLE, made_by
from copilot.coach.plan import Phase, parse_plan
from copilot.coach.scout import ScoutStep, parse_scouts
from copilot.config import LANGUAGES, REPO_ROOT, safe_load
from copilot.snapshot import OrderView, Point, Snapshot, UnitView

RACES = ("terran", "protoss", "zerg")
ORDER_GRACE_S = 2.0  # a step done on orders alone, with neither the order nor the unit: open again
# A unit and what it morphs into, one for one (the cocoon or egg keeps its tag; docs/races/zerg.md
# Z27): the step that made the unit counts these too. The names are burnysc2's (rule 3,
# tests/test_build_tracker_orders.py).
MORPHED_INTO: dict[str, tuple[str, ...]] = {
    "ZERGLING": ("BANELINGCOCOON", "BANELING", "BANELINGBURROWED"),
    "ROACH": ("RAVAGERCOCOON", "RAVAGER", "RAVAGERBURROWED"),
    "HYDRALISK": ("LURKERMPEGG", "LURKERMP", "LURKERMPBURROWED"),
    "CORRUPTOR": ("BROODLORDCOCOON", "BROODLORD"),
}
SAME_SPOT = 0.5  # an order's target and a structure this close: the order is for that structure
ADD_ON_OFFSET = (2.5, -0.5)  # burnysc2's Unit.add_on_position: from a barracks to its add-on
OPPONENTS = (*RACES, "random")
TOP_KEYS = {
    "name",
    "key",
    "race",
    "vs",
    "description",
    "steps",
    "army",
    "armies",
    "plan",
    "scout",
}


@dataclass(frozen=True)
class BuildStep:
    index: int
    item: str
    kind: Literal["unit", "upgrade"]
    say: str
    label: str  # ASCII
    supply: int | None = None
    time_s: float | None = None
    count: int = 1  # how many of `item` the steps up to and including this one ask for
    say_en: str = ""  # its English words (game.language en); else made from the label
    # the build's source chrono boosts it: auto_chrono's key path ranks it first (deviation 340)
    chrono: bool = False

    def english(self, ordinals: Mapping[int, str]) -> str:
        """The English words: say_en, else the label, with an ordinal where the Chinese counts
        ("第二个补给站" -> "second Supply Depot")."""
        if self.say_en:
            return self.say_en
        ordinal = ordinals.get(self.count) if self.say.startswith("第") else None
        return f"{ordinal} {self.label}" if ordinal else self.label

    def when(self) -> str:
        """ASCII: "@16" or "@1:45"."""
        if self.supply is not None:
            return f"@{self.supply}"
        seconds = round(self.time_s or 0.0)
        return f"@{seconds // 60}:{seconds % 60:02d}"


@dataclass(frozen=True)
class BuildOrder:
    name: str
    race: str
    steps: tuple[BuildStep, ...]
    army: tuple[tuple[str, float], ...] = ()  # unit name -> share (any positive weights)
    key: str = ""  # short ASCII name for --build and !build
    vs: tuple[str, ...] = OPPONENTS  # opponent races it is meant for
    description: str = ""  # ASCII, for `copilot builds`
    armies: tuple[tuple[str, tuple[tuple[str, float], ...]], ...] = ()  # other named mixes
    path: str = ""
    # what the army is for, phase by phase (copilot/coach/plan.py, deviation 178)
    plan: tuple[Phase, ...] = ()
    # when to scout, with what, what to look at (copilot/coach/scout.py, deviation 186)
    scout: tuple[ScoutStep, ...] = ()
    # (language, text) of each language given; `name` is the Chinese, `description` the English
    names: tuple[tuple[str, str], ...] = ()
    descriptions: tuple[tuple[str, str], ...] = ()
    language: str = "zh"  # what `localized` made it speak

    def title(self, language: str) -> str:
        """The name in `language` (the window's and the menu's build list)."""
        return dict(self.names).get(language) or self.name

    def blurb(self, language: str) -> str:
        """The one-line description in `language`; English (ASCII) is the one on screen."""
        return dict(self.descriptions).get(language) or self.description

    def localized(self, language: str, ordinals: Mapping[int, str] | None = None) -> BuildOrder:
        """This build speaking `language`: its say words, its plan's and scouting's, and its
        name in that language (the description stays the English: it is shown on screen).
        zh: the build as it is. `ordinals`: the English ones (messages.en.yaml) when known."""
        if language not in LANGUAGES:
            raise ValueError(f"language must be one of {LANGUAGES}, got {language!r}")
        if language == self.language or language == "zh":
            return self
        if ordinals is None:
            from copilot.coach.messages import load_messages

            ordinals = load_messages(language=language).ordinals
        steps = tuple(replace(s, say=s.english(ordinals)) for s in self.steps)
        plan = tuple(
            replace(
                p,
                say=p.say_en or p.label,
                squads=tuple(replace(q, say=q.say_en) for q in p.squads),
            )
            for p in self.plan
        )
        scout = tuple(replace(s, say=s.say_en) for s in self.scout)
        return replace(
            self,
            name=self.title(language),
            steps=steps,
            plan=plan,
            scout=scout,
            language=language,
        )

    def army_mix(self, name: str) -> tuple[tuple[str, float], ...] | None:
        return next((mix for key, mix in self.armies if key == name), None)

    def unit_items(self) -> set[str]:
        return {s.item for s in self.steps if s.kind == "unit"}

    def upgrade_items(self) -> set[str]:
        return {s.item for s in self.steps if s.kind == "upgrade"}


def parse_time(value: Any) -> float:
    """ "1:45" or 105 -> 105.0 game seconds."""
    if isinstance(value, bool):
        raise ValueError(f"not a game time: {value!r}")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str) and ":" in value:
        minutes, seconds = value.split(":", 1)
        if minutes.strip().isdigit() and seconds.strip().isdigit():
            return int(minutes) * 60.0 + int(seconds)
    raise ValueError(f'not a game time (use "m:ss" or seconds): {value!r}')


def resolve_path(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() or p.exists() else REPO_ROOT / p


def load_build(path: str | Path) -> BuildOrder:
    """Read and check a build file; every problem names the file and the step."""
    file = resolve_path(path)
    try:
        data = safe_load(file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:  # a ValueError: the library leaves the file out (deviation 372)
        raise ValueError(f"{file}: not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{file}: the top level must be a mapping")
    unknown_top = sorted(set(data) - TOP_KEYS)
    if unknown_top:
        raise ValueError(f"{file}: unknown keys {unknown_top}")
    race = str(data.get("race", "")).lower()
    if race not in RACES:
        raise ValueError(f"{file}: race must be one of {RACES}, got {data.get('race')!r}")
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError(f"{file}: steps must be a non-empty list")
    seen: Counter[str] = Counter()
    steps = []
    for i, raw in enumerate(raw_steps):
        where = f"{file}: step {i + 1}"
        if not isinstance(raw, dict):
            raise ValueError(f"{where}: must be a mapping")
        unknown = sorted(set(raw) - {"supply", "time", "item", "say", "say_en", "label", "chrono"})
        if unknown:
            raise ValueError(f"{where}: unknown keys {unknown}")
        item = str(raw.get("item", ""))
        if item in UnitTypeId.__members__:
            kind: Literal["unit", "upgrade"] = "unit"
        elif item in UpgradeId.__members__:
            kind = "upgrade"
        else:
            raise ValueError(f"{where}: item {item!r} is not a UnitTypeId or UpgradeId name")
        if ("supply" in raw) == ("time" in raw):
            raise ValueError(f"{where}: give exactly one of supply or time")
        supply = raw.get("supply")
        if supply is not None and (isinstance(supply, bool) or not isinstance(supply, int)):
            raise ValueError(f"{where}: supply must be a whole number, got {supply!r}")
        time_s = parse_time(raw["time"]) if "time" in raw else None
        say = str(raw.get("say", "")).strip()
        if not say:
            raise ValueError(f"{where}: say (the words to speak) is missing")
        label = str(raw.get("label", item))
        if not label.isascii():
            raise ValueError(f"{where}: label must be ASCII (S4), got {label!r}")
        say_en = str(raw.get("say_en", "")).strip()
        if not say_en.isascii():
            raise ValueError(f"{where}: say_en must be English (ASCII), got {say_en!r}")
        chrono = _chrono(raw.get("chrono", False), item, race, where)
        seen[item] += 1
        steps.append(
            BuildStep(i, item, kind, say, label, supply, time_s, seen[item], say_en, chrono)
        )
    shares = _shares(data.get("army") or {}, f"{file}: army")
    armies_raw = data.get("armies") or {}
    if not isinstance(armies_raw, dict):
        raise ValueError(f"{file}: armies must map a name to an army")
    armies = tuple(
        (_ascii(str(name), f"{file}: armies"), _shares(mix, f"{file}: armies: {name}"))
        for name, mix in armies_raw.items()
    )
    key = _ascii(str(data.get("key", file.stem)).lower(), f"{file}: key")
    if not key or " " in key:
        raise ValueError(f"{file}: key must be one word, got {key!r}")
    vs_raw = data.get("vs", list(OPPONENTS))
    vs = tuple(str(v).lower() for v in (vs_raw if isinstance(vs_raw, list) else [vs_raw]))
    if not vs or any(v not in OPPONENTS for v in vs):
        raise ValueError(f"{file}: vs must list races from {OPPONENTS}, got {vs_raw!r}")
    names = _languages(data.get("name", file.stem), f"{file}: name")
    descriptions = _languages(data.get("description", ""), f"{file}: description")
    description = _ascii(dict(descriptions)["en"], f"{file}: description (en)")
    plan = parse_plan(data.get("plan"), str(file))
    scout = parse_scouts(data.get("scout"), str(file))
    return BuildOrder(
        dict(names)["zh"],
        race,
        tuple(steps),
        shares,
        key=key,
        vs=vs,
        description=description,
        armies=armies,
        path=str(file),
        plan=plan,
        scout=scout,
        names=names,
        descriptions=descriptions,
    )


def _chrono(raw: Any, item: str, race: str, where: str) -> bool:
    """A step's `chrono:` (deviation 340): true or false; true only in a Protoss build, on a
    unit or an upgrade a building Chrono Boost speeds makes (key_path.BOOSTABLE)."""
    if not isinstance(raw, bool):
        raise ValueError(f"{where}: chrono must be true or false, got {raw!r}")
    if raw and race != "protoss":
        raise ValueError(f"{where}: chrono: true is for Protoss builds (a nexus casts it)")
    if raw and not made_by(item) & BOOSTABLE:
        raise ValueError(
            f"{where}: chrono: true needs a unit or an upgrade a building makes "
            f"({sorted(BOOSTABLE)}), not {item}"
        )
    return raw


def _languages(raw: Any, where: str) -> tuple[tuple[str, str], ...]:
    """name / description: `{zh: ..., en: ...}`, or one string for both languages. A missing
    language takes the other's (a build of your own may give one)."""
    if isinstance(raw, dict):
        unknown = sorted(set(map(str, raw)) - set(LANGUAGES))
        if unknown:
            raise ValueError(f"{where}: languages are {LANGUAGES}, got {unknown}")
        given = {str(k): str(v).strip() for k, v in raw.items() if str(v).strip()}
        if not given:
            raise ValueError(f"{where}: give zh, en or both")
    else:
        given = {language: str(raw).strip() for language in LANGUAGES}
    fallback = given.get("zh") or given.get("en", "")
    return tuple((language, given.get(language, fallback)) for language in LANGUAGES)


def _ascii(text: str, where: str) -> str:
    if not text.isascii():
        raise ValueError(f"{where} must be ASCII (typed in chat, shown on screen), got {text!r}")
    return text


def _shares(army: Any, where: str) -> tuple[tuple[str, float], ...]:
    if not isinstance(army, dict):
        raise ValueError(f"{where} must be a mapping of unit name to share")
    for unit, share in army.items():
        if unit not in UnitTypeId.__members__:
            raise ValueError(f"{where}: {unit!r} is not a UnitTypeId name")
        if isinstance(share, bool) or not isinstance(share, int | float) or share <= 0:
            raise ValueError(f"{where}: the share of {unit} must be a positive number")
    return tuple((str(u), float(s)) for u, s in army.items())


@dataclass(frozen=True)
class BuildStatus:
    current: BuildStep | None
    near: bool  # within the announce window (supply_ahead / time_ahead_s)
    due: bool  # its supply or time is reached
    due_for_s: float  # how long the current step has been due (0 when not due)
    completed: tuple[BuildStep, ...]  # done in this update


class BuildTracker:
    def __init__(
        self,
        order: BuildOrder,
        facts: GameFacts | None = None,
        aliases: Mapping[str, list[str]] | None = None,
        supply_ahead: int = 2,
        time_ahead_s: float = 10.0,
        start: Snapshot | None = None,
        order_grace_s: float = ORDER_GRACE_S,
    ) -> None:
        """`start`: the game's first snapshot, for a build switched to mid-game (what the
        game started with is counted from it, not from now). `order_grace_s`: how long a step
        done on orders alone may go without them before it is open again."""
        self.order = order
        self.facts = facts if facts is not None else GameFacts()
        self.aliases = aliases or {}
        self.supply_ahead = supply_ahead
        self.time_ahead_s = time_ahead_s
        self.done: set[int] = set()
        self.done_at: dict[int, float] = {}  # step index -> game seconds
        self.auto: set[int] = set()  # of done: left to auto_supply (`skip` in update)
        self.skipped: dict[int, float] = {}  # step index -> when it was skipped (not done)
        # of skipped: a later step that went with a skipped one for want of these items (the
        # coach's dependents; they come back once one is there, rules_skip.bring_back)
        self.skipped_for: dict[int, frozenset[str]] = {}
        self.order_grace_s = order_grace_s
        # of done: done on orders alone so far -> when the orders last added up to it
        self.on_order: dict[int, float] = {}
        self.reopened: list[tuple[int, float]] = []  # (step index, when): done, then open again
        self._start: dict[str, int] | None = None
        self._start_snap = start
        self._current: int | None = None
        self._due_since: float | None = None

    def have(self, item: str, snap: Snapshot, orders: bool = True) -> int:
        """Finished, plus on the way (see the module docstring). `orders` False: the units
        only, finished or not."""
        names = {item, *self.aliases.get(item, []), *MORPHED_INTO.get(item, ())}
        finished: list[UnitView] = []
        unfinished = 0
        for u in snap.own.values():
            if u.type_name in names:
                if u.build_progress >= 1.0:
                    finished.append(u)
                else:
                    unfinished += 1
        creation = self.facts.creation.get(item)
        if not orders or creation is None:
            return len(finished) + unfinished
        ordered = sum(
            1
            for u in snap.own.values()
            for o in u.orders
            if o.ability_id == creation and not answered(u, o, finished, snap.geysers)
        )
        return len(finished) + max(unfinished, ordered)

    def researched(self, item: str, snap: Snapshot) -> bool:
        if item in snap.upgrades:
            return True
        research = self.facts.research.get(item)
        return research is not None and any(
            o.ability_id == research for u in snap.own.values() for o in u.orders
        )

    def complete(
        self, step: BuildStep, snap: Snapshot, start: Mapping[str, int] | None = None
    ) -> bool:
        """`start`: what the game started with, when it is not known yet (`peek`)."""
        if step.kind == "upgrade":
            return self.researched(step.item, snap)
        begun = (self._start if start is None else start) or {}
        return self.have(step.item, snap) >= begun.get(step.item, 0) + step.count

    def built(self, step: BuildStep, snap: Snapshot) -> bool:
        """Done without counting orders: the units are there (finished or not), or the upgrade
        is researched."""
        if step.kind == "upgrade":
            return step.item in snap.upgrades
        start = (self._start or {}).get(step.item, 0)
        return self.have(step.item, snap, orders=False) >= start + step.count

    def _recheck(self, snap: Snapshot) -> None:
        """The steps done on orders alone: sticky once built; open again after order_grace_s
        with neither the units nor the orders for them."""
        by_index = {s.index: s for s in self.order.steps}
        for i, seen in list(self.on_order.items()):
            step = by_index[i]
            if self.built(step, snap):
                del self.on_order[i]
            elif self.complete(step, snap):
                self.on_order[i] = snap.time
            elif snap.time - seen >= self.order_grace_s:
                del self.on_order[i]
                self.done.discard(i)
                self.done_at.pop(i, None)
                self.reopened.append((i, snap.time))

    def reached(self, step: BuildStep, snap: Snapshot, ahead: bool) -> bool:
        if step.supply is not None:
            return snap.supply_used >= step.supply - (self.supply_ahead if ahead else 0)
        time_s = step.time_s or 0.0
        return snap.time >= time_s - (self.time_ahead_s if ahead else 0.0)

    def update(
        self, snap: Snapshot, skip: Callable[[BuildStep], bool] | None = None
    ) -> BuildStatus:
        if self._start is None:  # what the game started with (a CC, 12 SCVs)
            first = self._start_snap if self._start_snap is not None else snap
            self._start = {item: self.have(item, first) for item in self.order.unit_items()}
        self._recheck(snap)
        completed = []
        for step in self.order.steps:
            if step.index in self.done:
                continue
            auto = skip is not None and skip(step)
            if auto or self.complete(step, snap):
                self.done.add(step.index)
                self.done_at[step.index] = snap.time
                self.skipped.pop(step.index, None)
                self.skipped_for.pop(step.index, None)
                if auto:
                    self.auto.add(step.index)
                elif not self.built(step, snap):
                    self.on_order[step.index] = snap.time
                completed.append(step)
        current = next(
            (s for s in self.order.steps if s.index not in self.done | set(self.skipped)), None
        )
        if current is None:
            self._current, self._due_since = None, None
            return BuildStatus(None, False, False, 0.0, tuple(completed))
        if current.index != self._current:
            self._current, self._due_since = current.index, None
        due = self.reached(current, snap, ahead=False)
        if due and self._due_since is None:
            self._due_since = snap.time
        due_for = snap.time - self._due_since if self._due_since is not None else 0.0
        near = self.reached(current, snap, ahead=True)
        return BuildStatus(current, near, due, due_for, tuple(completed))

    def peek(self, snap: Snapshot, skip: Callable[[BuildStep], bool] | None = None) -> BuildStatus:
        """The status `update` would give in this snapshot, changing nothing (`completed`
        empty, nothing marked done). For the behaviors before the coach's first update of a
        game or of a new build: the coach looks after them in a step (copilot.pipeline
        `_build_step`; a 12 pool keeps its minerals from the first frame, docs/races/zerg.md
        Z46)."""
        start = self._start
        if start is None:
            first = self._start_snap if self._start_snap is not None else snap
            start = {item: self.have(item, first) for item in self.order.unit_items()}
        current = next(
            (
                s
                for s in self.order.steps
                if s.index not in self.done
                and s.index not in self.skipped
                and not (skip is not None and skip(s))
                and not self.complete(s, snap, start)
            ),
            None,
        )
        if current is None:
            return BuildStatus(None, False, False, 0.0, ())
        due = self.reached(current, snap, ahead=False)
        since = self._due_since if current.index == self._current else None
        due_for = snap.time - since if since is not None else 0.0
        near = self.reached(current, snap, ahead=True)
        return BuildStatus(current, near, due, due_for, ())

    def skip(
        self,
        indexes: Iterable[int],
        now: float,
        waiting_for: Mapping[int, frozenset[str]] | None = None,
    ) -> None:
        """Leave these steps (not done): never the current step again (done if done later).
        `waiting_for`: of them, the ones skipped for want of these items (`skipped_for`)."""
        for i in indexes:
            if i not in self.done:
                self.skipped.setdefault(i, now)
                if waiting_for is not None and i in waiting_for:
                    self.skipped_for[i] = waiting_for[i]
                else:
                    self.skipped_for.pop(i, None)  # skipped for itself

    def unskip(self, indexes: Iterable[int]) -> None:
        """These skipped steps are in the build again (the first one not done is current)."""
        for i in indexes:
            self.skipped.pop(i, None)
            self.skipped_for.pop(i, None)

    def passed(self, step: BuildStep) -> int:
        """How many steps after this one are done, but those left to auto_supply."""
        return sum(1 for i in self.done - self.auto if i > step.index)


def answered(
    unit: UnitView, order: OrderView, finished: list[UnitView], geysers: Mapping[int, Point]
) -> bool:
    """An order for one of the finished ones (it is counted already, not on the way): the unit
    itself is one (a morph done, its order not gone yet), the order's target is one, or one
    stands where the order points (its spot; a refinery's geyser; a building's add-on spot)."""
    if not finished:
        return False
    if any(f.tag in (unit.tag, order.target_tag) for f in finished):
        return True
    spot = order.target_point
    if spot is None and order.target_tag is not None:
        spot = geysers.get(order.target_tag)
    if spot is None and unit.is_structure:
        spot = (unit.position[0] + ADD_ON_OFFSET[0], unit.position[1] + ADD_ON_OFFSET[1])
    if spot is None:
        return False
    x, y = spot
    return any(
        f.is_structure and abs(f.position[0] - x) < SAME_SPOT and abs(f.position[1] - y) < SAME_SPOT
        for f in finished
    )
