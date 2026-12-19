"""The build library (Steven, 2026-11-22: "how to select different 战术"): every build file under
`builds/`, one folder per race (`builds/terran/`, `builds/protoss/`, `builds/zerg/`), found by
its short `key`.

  copilot builds                 lists them
  copilot play --build 3rax      by key (or a file path); --build none: no build
  copilot play                   the matchup's default (config/races/<race>.yaml default_builds;
                                 a team mode's own first: `2v2: onebase`)
  !build list / !build 3rax / !build off      in game (copilot/pipeline.py)

A file that does not load is reported and left out, so one broken file does not stop a game;
so is a file in a race's folder that is for another race. `builds/TEMPLATE.yaml`, the
commented example a new build starts from (CONTRIBUTING.md, "Adding a build"), is no build to
play: never listed. `copilot builds --check` checks it with the rest (copilot/coach/
build_check.py, deviation 372).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from copilot.coach.build_tracker import BuildOrder, load_build, resolve_path
from copilot.config import RACE_NAMES, RANDOM, REPO_ROOT, TEAM_MODES

BUILDS_DIR = REPO_ROOT / "builds"
NO_BUILD = "none"
TEMPLATE = "TEMPLATE.yaml"  # builds/TEMPLATE.yaml: the example to copy, never played


@dataclass
class Library:
    builds: list[BuildOrder] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # files that did not load

    def for_race(self, race: str) -> list[BuildOrder]:
        return [b for b in self.builds if b.race == race]

    def find(self, query: str, race: str | None = None) -> BuildOrder | None:
        """By key (case does not matter), for `race` when given; None when there is no match."""
        q = query.strip().lower()
        pool = self.for_race(race) if race else self.builds
        return next((b for b in pool if b.key == q), None)

    def keys(self, race: str) -> list[str]:
        return [b.key for b in self.for_race(race)]

    def localized(self, language: str) -> Library:
        """Every build speaking `language` (BuildOrder.localized; zh: as they are)."""
        if language == "zh":
            return self
        from copilot.coach.messages import load_messages

        ordinals = load_messages(language=language).ordinals
        return Library(
            builds=[b.localized(language, ordinals) for b in self.builds],
            problems=list(self.problems),
        )


_CACHE: dict[Path, tuple[tuple[tuple[str, int, int], ...], Library]] = {}


def load_library(folder: Path = BUILDS_DIR) -> Library:
    """Every build under `folder`. Read again only when a file changed (name, size or time):
    every Copilot loads it, and reading 27 files took 0.5 s (tests build hundreds; Steven,
    2026-11-23: no test run longer than 3 min). A copy each time: callers may change it."""
    files = sorted(p for p in folder.rglob("*.yaml") if p.name != TEMPLATE)
    signature = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    cached = _CACHE.get(folder)
    if cached is None or cached[0] != signature:
        cached = (signature, _read_library(folder, files))
        _CACHE[folder] = cached
    library = cached[1]
    return Library(builds=list(library.builds), problems=list(library.problems))


def _read_library(folder: Path, files: list[Path]) -> Library:
    library = Library()
    seen: dict[tuple[str, str], str] = {}
    for path in files:
        name = path.relative_to(folder).as_posix()
        try:
            build = load_build(path)
        except (ValueError, OSError) as e:
            library.problems.append(f"{name}: {e}")
            continue
        race_folder = path.parent.name if path.parent != folder else None
        if race_folder in RACE_NAMES and build.race != race_folder:
            library.problems.append(f"{name}: a {build.race} build in builds/{race_folder}/")
            continue
        other = seen.get((build.race, build.key))
        if other is not None:
            library.problems.append(f"{name}: key {build.key!r} is also used by {other}")
            continue
        seen[(build.race, build.key)] = name
        library.builds.append(build)
    return library


def default_key(
    defaults: Mapping[str, Mapping[str, str]], race: str, opponent: str, mode: str = "1v1"
) -> str | None:
    """The default build key: in a team mode the race's entry for it (`2v2: onebase`, Steven
    2026-11-25: "when 2 v 2, and small map, should avoid create new base"), else the
    opponent race's, else random's; None when there is none. 1v1 looks only by race."""
    table = defaults.get(race, {})
    by_mode = table.get(mode) if mode in TEAM_MODES else None
    return by_mode or table.get(opponent) or table.get(RANDOM)


def choose_build(
    choice: str | None,
    race: str,
    opponent: str,
    defaults: Mapping[str, Mapping[str, str]],
    mode: str = "1v1",
) -> BuildOrder | None:
    """What `play` follows: `choice` (a key or a file path; "none": nothing), else the
    default (`default_key`: race -> team mode or opponent -> key, `Config.default_builds()`,
    from each config/races/<race>.yaml), else nothing. Raises ValueError for a choice that
    names no build."""
    if choice is not None and choice.strip().lower() == NO_BUILD:
        return None
    if choice:
        path = resolve_path(choice)
        if choice.endswith((".yaml", ".yml")) or path.is_file():
            return load_build(choice)
        library = load_library()
        build = library.find(choice, race)
        if build is None:
            keys = ", ".join(library.keys(race)) or "none"
            raise ValueError(f"no {race} build with key {choice!r} (there are: {keys})")
        return build
    key = default_key(defaults, race, opponent, mode)
    if not key:
        return None
    build = load_library().find(key, race)
    if build is None:
        raise ValueError(f"config/races/{race}.yaml default_builds: no {race} build {key!r}")
    return build
