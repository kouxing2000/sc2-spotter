"""`copilot builds --check`: a build file checked without a game, for whoever writes one (Steven,
2026-12-18: the project goes open source; can other developers add a coach build, and is a build
easy to check? Deviation 372).

First what `load_build` refuses when a game loads the file (unknown keys, names, supply or time,
the words, chrono, the plan and scouting sections; YAML that does not parse), then what a game
would trip over later:

  tech      each step's maker (one of them), its tech requirement, the add-on its maker needs
            and the upgrade level before it are made by an earlier step or there at the start (a
            town hall, workers; Zerg's larva and overlord). The requirements are the coach's own
            (copilot/coach/requirements.py `static_needs`: burnysc2's TRAIN_INFO and
            RESEARCH_INFO, as the build_prereq rule reads them before a game's data is there),
            the upgrade levels RESEARCH_INFO's required_upgrade. A tech lab or reactor is made
            by its building; an archon by two templar (MERGED: burnysc2 has no row for it)
  race      every step item, army and armies unit, plan unit and scouting `who` is of the
            build's race (`unit_race`: what the race's workers and town hall make, and what that
            makes, in the same tables; a unit's other forms and tech aliases go with it)
  made      every step item is something a unit or building makes (WARPGATE, SIEGETANKSIEGED
            are forms of another: the step names that one); every army unit too
  order     supply never goes down from one supply step to the next, and time never goes back
            (the coach goes down the list: a lower one later is due at once); supply over 200
  plan      a phase waits only for units and upgrades the build makes (its steps, its army
            mixes); a squad takes units the build makes
  words     every unit and upgrade the plan and the armies name has words in
            config/races/<race>.<language>.yaml or config/messages.<language>.yaml, in both
            languages (the coach says them; tests/test_plan_names.py)
  yaml      a key given twice in one mapping (YAML keeps the last without a word)
  library   the race's folder, keys unique per race, and each race's default_builds
            (config/races/<race>.yaml) names a build that loads

An error means a game would not follow the build as written (or it would not load); a warning
is allowed but looks wrong. Each names the file and the step and says what to fix. The template
(builds/TEMPLATE.yaml) is checked with the rest; the library leaves it out of games.
"""

from __future__ import annotations

import io
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml

from copilot.coach.build_tracker import RACES, BuildOrder, BuildStep, load_build, resolve_path
from copilot.coach.library import BUILDS_DIR, TEMPLATE, load_library
from copilot.coach.requirements import ADDON_MAKERS, static_needs
from copilot.config import LANGUAGES, REPO_ROOT

Level = Literal["error", "warning"]
MAX_SUPPLY = 200
# What a melee game starts with: never "missing" (a larva is always there; the overlord is the
# one Zerg starts with)
START: dict[str, frozenset[str]] = {
    "terran": frozenset({"COMMANDCENTER", "SCV"}),
    "protoss": frozenset({"NEXUS", "PROBE"}),
    "zerg": frozenset({"HATCHERY", "DRONE", "LARVA", "OVERLORD"}),
}
# Units no ability trains: two of these merge into one (burnysc2's tables have no row for them)
MERGED: dict[str, tuple[str, ...]] = {"ARCHON": ("HIGHTEMPLAR", "DARKTEMPLAR")}
# scout `who` (copilot/coach/scout.py WHO) that only one race has
WHO_RACE = {
    "reaper": "terran",
    "scan": "terran",
    "overlord": "zerg",
    "zergling": "zerg",
    "changeling": "zerg",
    "hallucination": "protoss",
    "observer": "protoss",
    "adept": "protoss",
    "oracle": "protoss",
}


@dataclass(frozen=True)
class Finding:
    level: Level
    where: str  # "step 12 (BLINKTECH)", "army", "plan phase 2"; "" for the file as a whole
    text: str  # what is wrong and what to do about it

    def line(self, file: str) -> str:
        at = f" {self.where}:" if self.where else ""
        return f"{file}:{at} {self.level}: {self.text}"


@dataclass
class Report:
    path: Path
    build: BuildOrder | None  # None: it did not load (or not a build: a race's defaults)
    findings: list[Finding] = field(default_factory=list)
    loads: bool = True

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "warning"]


# ---------------------------------------------------------------- burnysc2's tables


@cache
def _races() -> tuple[dict[str, str], dict[str, str]]:
    """(unit or structure name -> race, upgrade name -> race): from each race's START, what
    burnysc2's TRAIN_INFO says they make and RESEARCH_INFO they research, again until nothing
    new; a tech lab or reactor goes with its building, a form or tech alias with its unit."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.unit_tech_alias import UNIT_TECH_ALIAS
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.dicts.unit_unit_alias import UNIT_UNIT_ALIAS

    units = {name: race for race, names in START.items() for name in names}
    upgrades: dict[str, str] = {}
    aliases: list[tuple[str, str]] = [(f.name, b.name) for f, b in UNIT_UNIT_ALIAS.items()]
    aliases += [(f.name, t.name) for f, ts in UNIT_TECH_ALIAS.items() for t in ts]
    aliases += [(merged, a) for merged, makers in MERGED.items() for a in makers]
    grown = True
    while grown:
        before = len(units) + len(upgrades)
        for maker, products in TRAIN_INFO.items():
            race = units.get(maker.name)
            for product in products if race else ():
                units.setdefault(product.name, race)  # type: ignore[arg-type]
        for building, researched in RESEARCH_INFO.items():
            race = units.get(building.name)
            for upgrade in researched if race else ():
                upgrades.setdefault(upgrade.name, race)  # type: ignore[arg-type]
        for prefix in ADDON_MAKERS:
            if prefix in units:
                for addon in (f"{prefix}TECHLAB", f"{prefix}REACTOR"):
                    units.setdefault(addon, units[prefix])
        for name, other in aliases:
            if other in units:
                units.setdefault(name, units[other])
        grown = len(units) + len(upgrades) > before
    return units, upgrades


def unit_race(name: str) -> str | None:
    """The race of a UnitTypeId name (a structure too); None: no race's (a mineral field)."""
    return _races()[0].get(name)


def upgrade_race(name: str) -> str | None:
    return _races()[1].get(name)


@cache
def _tech_aliases() -> dict[str, frozenset[str]]:
    """What a unit also counts as for a requirement (burnysc2's UNIT_TECH_ALIAS): a lair is a
    hatchery, an orbital command a command center, a greater spire a spire."""
    from sc2.dicts.unit_tech_alias import UNIT_TECH_ALIAS

    return {f.name: frozenset(t.name for t in ts) for f, ts in UNIT_TECH_ALIAS.items()}


@cache
def required_upgrade(upgrade: str) -> str | None:
    """The level before it (+2 needs +1), from burnysc2's RESEARCH_INFO."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.ids.upgrade_id import UpgradeId

    if upgrade not in UpgradeId.__members__:
        return None
    for researched in RESEARCH_INFO.values():
        info = researched.get(UpgradeId[upgrade])
        if info is not None and info.get("required_upgrade") is not None:
            return info["required_upgrade"].name  # type: ignore[union-attr]
    return None


def made(item: str) -> bool:
    """Something trains, builds, morphs or merges it (a form like SIEGETANKSIEGED: no)."""
    needs = static_needs(item)
    return bool(needs.makers or needs.by or item in MERGED)


def form_of(item: str) -> str | None:
    """The unit a form or an alias stands for (WARPGATE: GATEWAY), when that one is made."""
    from copilot.unit_forms import base_form

    base = base_form(item)
    if base != item and made(base):
        return base
    aliases = sorted(a for a in _tech_aliases().get(item, ()) if made(a))
    return aliases[0] if aliases else None


# ---------------------------------------------------------------- one file


def check_file(path: str | Path) -> Report:
    """Load the file as a game does, then check what the loader does not."""
    file = resolve_path(path)
    report = Report(file, None)
    try:
        report.findings += duplicate_keys(file.read_text(encoding="utf-8"))
        report.build = load_build(file)
    except (ValueError, OSError, yaml.YAMLError) as e:
        text = str(e).removeprefix(f"{file}: ").removeprefix(f"{file}:")
        report.findings.append(Finding("error", "", f"does not load: {text.strip()}"))
        report.loads = False
        return report
    report.findings += check_build(report.build)
    return report


def check_build(build: BuildOrder) -> list[Finding]:
    """The checks after a build loaded (the module docstring)."""
    out: list[Finding] = []
    out += _steps(build)
    out += _order(build.steps)
    out += _armies(build)
    out += _plan(build)
    out += _scouts(build)
    out += _words(build)
    return out


def where(step: BuildStep) -> str:
    return f"step {step.index + 1} ({step.item})"


def _forms(name: str) -> set[str]:
    """`name` and what it counts as for a requirement."""
    return {name, *_tech_aliases().get(name, ())}


def _steps(build: BuildOrder) -> list[Finding]:
    """Race, made, and tech order, step by step."""
    from copilot.races import get_race

    out: list[Finding] = []
    race = build.race
    supply_item = get_race(race).supply_item
    army = {u for u, _ in build.army} | {u for _, mix in build.armies for u, _ in mix}
    have: set[str] = set()
    for name in START[race]:
        have |= _forms(name)
    researched: set[str] = set()
    for step in build.steps:
        at = where(step)
        if step.kind == "upgrade":
            out += _upgrade(step, race, have, researched)
            if step.item in researched:
                out.append(
                    Finding(
                        "warning",
                        at,
                        f"{step.item} is researched in an earlier step already; this step is "
                        "done with it at once. Remove one of them",
                    )
                )
            researched.add(step.item)
            continue
        owner = unit_race(step.item)
        if owner != race:
            out.append(
                Finding(
                    "error",
                    at,
                    f"{step.item} is {_whose(owner)}, not {race}: name a {race} unit or building",
                )
            )
        elif not made(step.item):
            base = form_of(step.item)
            fix = f"name {base} instead" if base else "name the unit or building that is made"
            out.append(Finding("error", at, f"nothing makes {step.item} (a form of a unit): {fix}"))
        else:
            out += _unit_needs(step, have, army, supply_item)
        have |= _forms(step.item)
    return out


def _whose(race: str | None, noun: str = "name") -> str:
    return f"a {race} {noun}" if race else f"no race's {noun}"


def _upgrade(step: BuildStep, race: str, have: set[str], researched: set[str]) -> list[Finding]:
    at = where(step)
    owner = upgrade_race(step.item)
    if owner != race:
        return [
            Finding(
                "error",
                at,
                f"{step.item} is {_whose(owner, 'upgrade')}, not {race}: name a {race} upgrade",
            )
        ]
    out: list[Finding] = []
    needs = static_needs(step.item)
    if needs.makers and not have & set(needs.makers):
        out.append(_missing(step, _one_of(needs.makers), "where it is researched"))
    if needs.building and needs.building not in have:
        out.append(_missing(step, needs.building, "its tech requirement"))
    level = required_upgrade(step.item)
    if level is not None and level not in researched:
        out.append(
            Finding(
                "error",
                at,
                f"needs {level} researched first, and no step before it researches it: add a "
                f"{level} step before step {step.index + 1}",
            )
        )
    return out


def _unit_needs(step: BuildStep, have: set[str], army: set[str], supply_item: str) -> list[Finding]:
    out: list[Finding] = []
    needs = static_needs(step.item)
    makers = needs.makers or MERGED.get(step.item, ())
    if makers and not have & set(makers):
        if set(makers) & army:
            # a morph from a unit the army mix makes between the steps (a baneling, a ravager)
            out.append(
                Finding(
                    "warning",
                    where(step),
                    f"needs a {_one_of(makers)} to morph from; no step before it makes one, "
                    "only the army mix. Add a step for it if the build needs it by then",
                )
            )
        else:
            out.append(_missing(step, _one_of(makers), "what makes it"))
    for required, what in ((needs.addon, "the add-on its maker needs"), (needs.building, None)):
        if required is None or required in have:
            continue
        if required == supply_item:
            out.append(
                Finding(
                    "warning",
                    where(step),
                    f"needs a {required} first and no step before it makes one: auto_supply "
                    f"places it when it is on auto; add a {required} step before step "
                    f"{step.index + 1} for the other modes",
                )
            )
        else:
            out.append(_missing(step, required, what or "its tech requirement"))
    return out


def _one_of(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else " or ".join(names)


def _missing(step: BuildStep, name: str, what: str) -> Finding:
    first = name.split(" or ")[0]
    return Finding(
        "error",
        where(step),
        f"needs {name} first ({what}), and no step before it makes one: add a {first} step "
        f"before step {step.index + 1}, or move this step after the one that makes it",
    )


def _order(steps: Sequence[BuildStep]) -> list[Finding]:
    """Supply steps never go down, time steps never go back; supply at most 200. A drone that
    becomes a building takes its supply with it: Zerg's 18 gas, 17 pool is one drone less, not
    a step back (hgp, roach, pool12's 12 pool, 11 gas)."""
    out: list[Finding] = []
    last_supply: BuildStep | None = None
    last_time: BuildStep | None = None
    drones = 0  # drone-made buildings from last_supply on: each one supply less
    for step in steps:
        if step.supply is not None:
            if step.supply > MAX_SUPPLY:
                out.append(
                    Finding("error", where(step), f"supply {step.supply} is over {MAX_SUPPLY}")
                )
            if last_supply is not None and step.supply < (last_supply.supply or 0) - drones:
                out.append(_back(step, last_supply, f"supply {step.supply}"))
            last_supply, drones = step, 0
        else:
            if last_time is not None and (step.time_s or 0) < (last_time.time_s or 0):
                out.append(_back(step, last_time, f"time {step.when()[1:]}"))
            last_time = step
        if "DRONE" in static_needs(step.item).by:
            drones += 1
    return out


def _back(step: BuildStep, earlier: BuildStep, now: str) -> Finding:
    return Finding(
        "warning",
        where(step),
        f"{now} is before step {earlier.index + 1} ({earlier.item} {earlier.when()}): the coach "
        "goes down the list, so this step is due as soon as it is next. Fix the number, or "
        "move the step up",
    )


def _armies(build: BuildOrder) -> list[Finding]:
    out: list[Finding] = []
    mixes = [("army", build.army)] + [(f"armies: {name}", mix) for name, mix in build.armies]
    for label, mix in mixes:
        for unit, _share in mix:
            owner = unit_race(unit)
            if owner != build.race:
                out.append(
                    Finding(
                        "error",
                        label,
                        f"{unit} is {_whose(owner)}, not {build.race}: name a {build.race} unit",
                    )
                )
            elif not made(unit):
                base = form_of(unit)
                fix = f"name {base} instead" if base else "name a unit that is trained"
                out.append(Finding("error", label, f"nothing makes {unit}: {fix}"))
    return out


def _made_by_build(build: BuildOrder) -> tuple[set[str], set[str]]:
    """(units, upgrades) the build makes: its steps, its army mixes, what it starts with; a
    unit with its other forms."""
    from copilot.unit_forms import forms

    units: set[str] = set(START[build.race])
    units |= {s.item for s in build.steps if s.kind == "unit"}
    units |= {u for u, _ in build.army} | {u for _, mix in build.armies for u, _ in mix}
    units |= {f for u in list(units) for f in forms(u)}
    units |= {a for u in list(units) for a in _tech_aliases().get(u, ())}
    return units, {s.item for s in build.steps if s.kind == "upgrade"}


def _plan(build: BuildOrder) -> list[Finding]:
    out: list[Finding] = []
    units, upgrades = _made_by_build(build)
    for phase in build.plan:
        at = f"plan phase {phase.index + 1} ({phase.label})"
        for need in phase.when:
            if need.kind == "unit":
                out += _plan_unit(build, at, need.item, units, "waits for")
            elif need.kind == "upgrade":
                if upgrade_race(need.item) != build.race:
                    out.append(
                        Finding(
                            "error",
                            at,
                            f"when {need.item}: {_whose(upgrade_race(need.item), 'upgrade')}, "
                            f"not {build.race}'s",
                        )
                    )
                elif need.item not in upgrades:
                    out.append(
                        Finding(
                            "warning",
                            at,
                            f"waits for {need.item}, which no step researches: the phase may "
                            f"never begin. Add a {need.item} step, or drop it from `when`",
                        )
                    )
        for squad in phase.squads:
            for unit, _count in squad.units:
                out += _plan_unit(build, f"{at} squad {squad.name}", unit, units, "takes")
    return out


def _plan_unit(build: BuildOrder, at: str, unit: str, units: set[str], verb: str) -> list[Finding]:
    owner = unit_race(unit)
    if owner != build.race:
        return [
            Finding(
                "error",
                at,
                f"{unit} is {_whose(owner)}, not {build.race}: name a {build.race} unit",
            )
        ]
    if unit not in units:
        return [
            Finding(
                "warning",
                at,
                f"{verb} {unit}, which no step and no army mix makes: add it to a step or to "
                "`army`",
            )
        ]
    return []


def _scouts(build: BuildOrder) -> list[Finding]:
    out: list[Finding] = []
    for scout in build.scout:
        at = f"scout {scout.index + 1}"
        owner = WHO_RACE.get(scout.who)
        if owner is not None and owner != build.race:
            own = ", ".join(w for w, r in WHO_RACE.items() if r == build.race)
            out.append(
                Finding(
                    "error",
                    at,
                    f"who: {scout.who} is {owner}'s, not {build.race}'s: use worker, unit or one "
                    f"of {build.race}'s ({own})",
                )
            )
        for need in scout.when:
            if need.kind == "unit" and unit_race(need.item) != build.race:
                out.append(
                    Finding("error", at, f"when {need.item}: not a {build.race} unit or building")
                )
    return out


def plan_and_army_items(build: BuildOrder) -> set[str]:
    """The units and upgrades the coach names by unit_names / upgrade_names: the plan's (its
    `when` and squads) and the army mixes' (tests/test_plan_names.py)."""
    items = {u for u, _ in build.army} | {u for _, mix in build.armies for u, _ in mix}
    for phase in build.plan:
        items |= {n.item for n in phase.when if n.kind in ("unit", "upgrade")}
        items |= {u for squad in phase.squads for u, _ in squad.units}
    return items


def _words(build: BuildOrder) -> list[Finding]:
    out: list[Finding] = []
    for language in LANGUAGES:
        messages = _messages(build.race, language)
        missing = sorted(i for i in plan_and_army_items(build) if not messages.known_name(i))
        if missing:
            out.append(
                Finding(
                    "error",
                    "plan/army",
                    f"no {language} words for {', '.join(missing)}: add them to unit_names "
                    f"(upgrade_names) in config/races/{build.race}.{language}.yaml",
                )
            )
    return out


@cache
def _messages(race: str, language: str) -> Any:
    from copilot.coach.messages import load_messages

    return load_messages(race=race, language=language)


class _KeyCounter(yaml.SafeLoader):
    """A SafeLoader that notes each mapping key given twice (line and key)."""

    twice: list[tuple[int, str]]

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)  # type: ignore[no-untyped-call]
            if isinstance(key, str | int) and key in seen:
                self.twice.append((key_node.start_mark.line + 1, str(key)))
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def duplicate_keys(text: str) -> list[Finding]:
    """A key given twice in one mapping (a second `army:`, an item twice in a mix): YAML keeps
    the last and says nothing. A file that does not parse: nothing here (the loader says)."""
    loader = _KeyCounter(text)
    loader.twice = []
    try:
        loader.get_single_data()
    except yaml.YAMLError:
        return []
    finally:
        loader.dispose()  # type: ignore[no-untyped-call]
    return [
        Finding("error", f"line {line}", f"{key!r} is given twice here; YAML keeps only the last")
        for line, key in loader.twice
    ]


# ---------------------------------------------------------------- several files


def all_files(folder: Path = BUILDS_DIR) -> list[Path]:
    """Every build file under `folder`, the template first."""
    files = sorted(folder.rglob("*.yaml"))
    return sorted(files, key=lambda p: (p.name != TEMPLATE, str(p)))


def find_files(targets: Sequence[str], folder: Path = BUILDS_DIR) -> tuple[list[Path], list[str]]:
    """Each target: a file, or a build key (every race's build with it; a file named so when
    none loads with it). (files, targets that name nothing)."""
    files: list[Path] = []
    unknown: list[str] = []
    library = None
    for target in targets:
        path = resolve_path(target)
        if path.is_file():
            files.append(path)
            continue
        if library is None:
            library = load_library(folder)
        key = target.strip().lower()
        hits = [Path(b.path) for b in library.builds if b.key == key]
        hits = hits or [p for p in all_files(folder) if p.stem.lower() == key]
        if hits:
            files += hits
        else:
            unknown.append(target)
    return list(dict.fromkeys(files)), unknown


def check_library(
    reports: Sequence[Report], folder: Path = BUILDS_DIR, defaults: bool = False
) -> list[Report]:
    """The checks across files (as copilot/coach/library.py reads them): the race's folder and a
    key used twice in a race, added to the reports; with `defaults` (the whole folder checked),
    also each race's default_builds naming a build that loads: a report for
    config/races/<race>.yaml when one does not."""
    from copilot.config import load_config

    seen: dict[tuple[str, str], Path] = {}
    keys: dict[str, set[str]] = {race: set() for race in RACES}
    for report in reports:
        build = report.build
        if build is None or report.path.name == TEMPLATE:
            continue
        race_folder = report.path.parent.name
        in_a_race = report.path.parent.parent == folder and race_folder in RACES
        if in_a_race and build.race != race_folder:
            report.findings.append(
                Finding(
                    "error",
                    "",
                    f"a {build.race} build in builds/{race_folder}/: move it to "
                    f"builds/{build.race}/",
                )
            )
            continue
        other = seen.get((build.race, build.key))
        if other is not None:
            report.findings.append(
                Finding(
                    "error",
                    "",
                    f"key {build.key!r} is also {_rel(other)}'s: give one of them another `key`",
                )
            )
            continue
        seen[(build.race, build.key)] = report.path
        keys[build.race].add(build.key)
    if not defaults:
        return []
    out: list[Report] = []
    for race, table in load_config().default_builds().items():
        missing = sorted({k for k in table.values() if k not in keys.get(race, set())})
        if missing:
            config = REPO_ROOT / "config" / "races" / f"{race}.yaml"
            text = f"no {race} build loads with key {', '.join(missing)}"
            out.append(Report(config, None, [Finding("error", "default_builds", text)]))
    return out


def check_files(
    files: Iterable[Path], folder: Path = BUILDS_DIR, whole: bool = False
) -> list[Report]:
    """Each file, then across them (`whole`: every file of the folder, the defaults too)."""
    reports = [check_file(f) for f in files]
    return reports + check_library(reports, folder, defaults=whole)


# ---------------------------------------------------------------- the output


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def timeline(build: BuildOrder, ordinals: Mapping[int, str]) -> list[str]:
    """The build step by step: when, item, the words in Chinese and English, C: chrono."""
    vs = "any" if len(build.vs) >= 4 else ",".join(build.vs)
    head = f"{build.key} ({build.race}, vs {vs}): {len(build.steps)} steps, {build.blurb('en')}"
    rows = [head]
    for s in build.steps:
        mark = "C" if s.chrono else " "
        rows.append(
            f"  {s.index + 1:3} {s.when():>6} {mark} {s.item:30} {s.say} / {s.english(ordinals)}"
        )
    return rows


def verdict(report: Report) -> str:
    if not report.loads:
        return "does not load"
    if report.findings:
        return f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)"
    return "ok"


def run_check(targets: Sequence[str], show_timelines: bool = False) -> int:
    """`copilot builds --check [FILE_OR_KEY ...]`: the findings, a timeline of each build named
    (of every build with `show_timelines`), a line a file (no targets: only those with
    findings), the totals. 1 when there is an error, 2 when a target names no file or build,
    else 0."""
    _console_safe()
    files, unknown = find_files(targets) if targets else (all_files(), [])
    for target in unknown:
        print(f"{target}: no such file, and no build has this key (copilot builds lists them)")
    reports = check_files(files, whole=not targets)
    errors = sum(len(r.errors) for r in reports)
    warnings = sum(len(r.warnings) for r in reports)
    for report in reports:
        for finding in report.findings:
            print(finding.line(_rel(report.path)))
    if targets or show_timelines:
        from copilot.coach.messages import load_messages

        ordinals = load_messages(language="en").ordinals
        for report in reports:
            if report.build is not None:
                print()
                print("\n".join(timeline(report.build, ordinals)))
        print()
    listed = [r for r in reports if targets or r.findings]
    width = max((len(_rel(r.path)) for r in listed), default=0)
    for report in listed:
        print(f"{_rel(report.path):{width}}  {verdict(report)}")
    print(
        f"checked {len(files)} file(s): {errors} error(s), {warnings} warning(s)"
        + ("" if errors or unknown else "; in a game: copilot builds --check KEY --game")
    )
    if unknown:
        return 2
    return 1 if errors else 0


def _console_safe() -> None:
    """Piped output on Windows is cp1252: escape the Chinese words instead of failing on them
    (as copilot/runner.py's console_safe)."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
