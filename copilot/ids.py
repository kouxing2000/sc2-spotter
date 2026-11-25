"""burnysc2's ids against the game's own list (Steven, 2026-11-24: "Yes, add it"; deviation 168).

burnysc2 7.3.0's enums (`sc2.ids`) were generated for 4.11.4.78285. The game writes its own
list for the installed build, `stableid.json`, on every start, next to Battle.net's
ExecuteInfo.txt (burnysc2's `IdGenerator.DATA_JSON`: Documents/StarCraft II/ on Windows,
Library/Application Support/Blizzard/StarCraft II/ on macOS). Parsed with burnysc2's own
`IdGenerator.parse_data`, so the names are the enum names it would generate.

SC2 5.0.17 against burnysc2 7.3.0 (2026-11-24): 7 abilities moved +3 (MORPHTOBANELING_BANELING
4121 -> 4124 among them: the baneling morph, deviation 167), 6 rock unit types +3, 8 buffs +2
(TAKENDAMAGE 299 -> 301, BATTERYOVERCHARGE 301 -> 303...), a few new ones (4115, the warp
gate's free morph: copilot/compat.py); upgrades and effects the same. None of the moved ones
is used by the copilot.

  diff(stable)        per kind: moved (same name, another id), renamed (same id, another name),
                      gone, new
  used_names()        the names the copilot uses, by kind: `AbilityId.X` and `UnitTypeId["X"]`
                      in copilot/, and upper-case names in its string literals, config/ and
                      builds/ that are members of an enum (a static scan, cached); and the
                      train / build abilities it takes from burnysc2's TRAIN_INFO (workers,
                      townhalls, larva, each race's `suggest` buildings: `table_abilities`)
  problems(stable, used)  the used ones whose id or name is not the game's

A name that matches is not proof the command works: stableid.json still lists ids the game no
longer carries out (80 MorphZerglingToBaneling, 4107 BatteryOvercharge). Rule 3's check is now
burnysc2, stableid.json, and for anything new the abilities the game lists as available.

The game writes stableid.json from the last game's data, not only from the build: after a game
on Blizzard's 2010 maps (Wings of Liberty data) it held 3887 abilities instead of 4137, 2002
units, 296 upgrades, and burnysc2's parser failed on it (KeyError 'friendlyname': an ability
with no button name and a remap id but no friendly name). So the repo keeps the list of a
Legacy of the Void game for each build it was checked on (`reference_path`, data/), and the
preflight checks against that one (copilot/preflight.py `ids_check`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from functools import cache
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT

# stableid.json's sections -> burnysc2's enums (IdGenerator.ENUM_TRANSLATE)
KINDS = {
    "Abilities": "AbilityId",
    "Units": "UnitTypeId",
    "Upgrades": "UpgradeId",
    "Buffs": "BuffId",
    "Effects": "EffectId",
}
LABELS = {
    "Abilities": "abilities",
    "Units": "units",
    "Upgrades": "upgrades",
    "Buffs": "buffs",
    "Effects": "effects",
}
FILE_NAME = "stableid.json"
DATA_DIR = REPO_ROOT / "data"  # stableid-<build>.json: a Legacy of the Void game's list

PACKAGE = Path(__file__).resolve().parent
_ENUM_NAMES = "|".join(KINDS.values())
_ATTRIBUTE = re.compile(rf"\b({_ENUM_NAMES})\.([A-Z_][A-Z0-9_]*)\b")
_INDEX = re.compile(rf"\b({_ENUM_NAMES})\[\s*[\"']([A-Z0-9_]+)[\"']\s*\]")
_LITERAL = re.compile(r"[\"']([A-Z][A-Z0-9_]{2,})[\"']")
_TOKEN = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\b")


def enums() -> dict[str, type[Enum]]:
    from sc2.ids.ability_id import AbilityId
    from sc2.ids.buff_id import BuffId
    from sc2.ids.effect_id import EffectId
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId

    return {
        "Abilities": AbilityId,
        "Units": UnitTypeId,
        "Upgrades": UpgradeId,
        "Buffs": BuffId,
        "Effects": EffectId,
    }


def installed() -> dict[str, dict[str, int]]:
    """burnysc2's names and ids, by kind (aliases included)."""
    return {
        kind: {name: int(m.value) for name, m in enum.__members__.items()}
        for kind, enum in enums().items()
    }


def burnysc2_version() -> str:
    try:
        from sc2.ids.id_version import ID_VERSION_STRING  # type: ignore[import-not-found]
    except ImportError:  # burnysc2 7.3.0 ships no id_version: generate_ids' own default
        from sc2.generate_ids import ID_VERSION_STRING
    return str(ID_VERSION_STRING)


def stableid_path(home: Path, execute_info: Path) -> Path:
    """Next to Battle.net's ExecuteInfo.txt (the layout's, relative to the home folder): the
    same place burnysc2's IdGenerator reads."""
    return home / execute_info.parent / FILE_NAME


@dataclass(frozen=True)
class StableIds:
    path: Path
    raw: dict[str, list[dict[str, Any]]]  # the file as it is
    names: dict[str, dict[str, int]]  # parsed: kind -> enum name -> id


def reference_path(build: int) -> Path:
    """The repo's copy of the game's list for this build (Base<build>), from a Legacy of the
    Void game."""
    return DATA_DIR / f"stableid-{build}.json"


def counts(raw: dict[str, Any]) -> dict[str, int]:
    """Entries per section, as the file lists them (before parsing)."""
    return {kind: len(raw.get(kind) or []) for kind in KINDS}


def counts_text(c: dict[str, int]) -> str:
    return ", ".join(f"{n} {LABELS[k]}" for k, n in c.items())


def read_raw(path: Path) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def load(path: Path) -> StableIds:
    """Read and parse stableid.json with burnysc2's parser (its INFO lines about duplicate
    names are not printed). Raises ValueError (not JSON), and KeyError or SystemExit (a list
    burnysc2's parser does not know: another data set)."""
    return parse(path, read_raw(path))


def parse(path: Path, raw: dict[str, list[dict[str, Any]]]) -> StableIds:
    from loguru import logger
    from sc2.generate_ids import IdGenerator

    logger.disable("sc2.generate_ids")
    try:
        names = IdGenerator().parse_data(raw)
    finally:
        logger.enable("sc2.generate_ids")
    return StableIds(path, raw, {kind: dict(names.get(kind, {})) for kind in KINDS})


@dataclass
class KindDiff:
    moved: list[tuple[str, int, int]] = field(default_factory=list)  # (name, burnysc2, game)
    renamed: list[tuple[int, str, str]] = field(default_factory=list)  # (id, burnysc2, game)
    gone: list[tuple[str, int]] = field(default_factory=list)  # in burnysc2 only
    new: list[tuple[str, int]] = field(default_factory=list)  # in the game only

    @property
    def changed(self) -> bool:
        return bool(self.moved or self.renamed or self.gone)


def diff_kind(ours: dict[str, int], game: dict[str, int]) -> KindDiff:
    only_ours = {n: v for n, v in ours.items() if n not in game}
    only_game = {n: v for n, v in game.items() if n not in ours}
    by_id: dict[int, str] = {}
    for name, value in sorted(only_game.items()):
        by_id.setdefault(value, name)
    out = KindDiff()
    out.moved = sorted((n, v, game[n]) for n, v in ours.items() if n in game and game[n] != v)
    out.renamed = sorted((v, n, by_id[v]) for n, v in only_ours.items() if v in by_id)
    taken = {new for _, _, new in out.renamed}
    out.gone = sorted((n, v) for n, v in only_ours.items() if v not in by_id)
    out.new = sorted((n, v) for n, v in only_game.items() if n not in taken)
    return out


def diff(stable: StableIds, ours: dict[str, dict[str, int]] | None = None) -> dict[str, KindDiff]:
    ours = installed() if ours is None else ours
    return {kind: diff_kind(ours[kind], stable.names.get(kind, {})) for kind in KINDS}


def scan(
    python: list[Path], data: list[Path], members: dict[str, dict[str, int]]
) -> dict[str, set[str]]:
    """The enum names these files use, by kind. Python: `Enum.NAME`, `Enum["NAME"]` (that
    enum), and upper-case string literals (each enum that has the name); data files (YAML):
    upper-case words that some enum has."""
    kind_of = {enum: kind for kind, enum in KINDS.items()}
    used: dict[str, set[str]] = {kind: set() for kind in KINDS}

    def anywhere(name: str) -> None:
        for kind, names in members.items():
            if name in names:
                used[kind].add(name)

    for path in python:
        text = path.read_text(encoding="utf-8")
        for enum, name in _ATTRIBUTE.findall(text) + _INDEX.findall(text):
            if name in members[kind_of[enum]]:
                used[kind_of[enum]].add(name)
        for name in _LITERAL.findall(text):
            anywhere(name)
    for path in data:
        for name in _TOKEN.findall(path.read_text(encoding="utf-8")):
            anywhere(name)
    return used


def table_abilities() -> set[str]:
    """The abilities the copilot sends from burnysc2's TRAIN_INFO rather than by name: what
    each race's worker builds (auto_supply, the coach's expansion), what its townhalls and
    larva train (auto_worker, Zerg's macro), and what its `suggest` buildings make (the
    coach's train table). Its other TRAIN_INFO / RESEARCH_INFO reads find makers, not ids."""
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.unit_typeid import UnitTypeId

    from copilot.config import load_config, with_overrides
    from copilot.races import get_race

    cfg = load_config()
    makers = {"LARVA"}
    for race in ("terran", "protoss", "zerg"):
        profile = get_race(race)
        makers |= {profile.worker, *profile.worker_trainers}
        makers |= set(with_overrides(cfg, {"game": {"race": race}}).for_race().race.suggest)
    names: set[str] = set()
    for maker in sorted(makers):
        for info in TRAIN_INFO.get(UnitTypeId[maker], {}).values():
            ability = info["ability"]
            assert isinstance(ability, Enum)
            names.add(ability.name)
    return names


@cache
def used_names() -> dict[str, frozenset[str]]:
    """What the copilot uses: copilot/**/*.py, config/**/*.yaml, builds/**/*.yaml, and the
    TRAIN_INFO abilities it sends (`table_abilities`)."""
    python = sorted(PACKAGE.rglob("*.py"))
    data = sorted((REPO_ROOT / "config").rglob("*.yaml")) + sorted(
        (REPO_ROOT / "builds").rglob("*.yaml")
    )
    found = scan(python, data, installed())
    found["Abilities"] |= table_abilities()
    return {kind: frozenset(names) for kind, names in found.items()}


def problems(
    stable: StableIds,
    used: dict[str, frozenset[str]] | dict[str, set[str]],
    ours: dict[str, dict[str, int]] | None = None,
) -> list[str]:
    """The used names whose id the game gives another name, or another id."""
    ours = installed() if ours is None else ours
    out = []
    for kind, names in used.items():
        game = stable.names.get(kind, {})
        game_by_id: dict[int, list[str]] = {}
        for n, v in game.items():
            game_by_id.setdefault(v, []).append(n)
        for name in sorted(names):
            mine = ours[kind].get(name)
            if mine is None:
                continue
            theirs = game.get(name)
            if theirs == mine:
                continue
            enum = KINDS[kind]
            if theirs is not None:
                out.append(f"{enum}.{name}: {mine} in burnysc2, {theirs} in the game")
            else:
                now = ", ".join(sorted(game_by_id.get(mine, []))) or "nothing"
                out.append(f"{enum}.{name}: not in the game's list ({mine} is {now} there)")
    return out


def summary(diffs: dict[str, KindDiff], what: str = "moved") -> str:
    """ "7 abilities, 6 units, 8 buffs" for `what` (moved, renamed, gone, new)."""
    parts = [f"{len(getattr(d, what))} {LABELS[k]}" for k, d in diffs.items() if getattr(d, what)]
    return ", ".join(parts)
