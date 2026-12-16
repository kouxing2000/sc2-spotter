"""`copilot suite lean --changed [REF]`: only the lean items a change can affect (Steven,
2026-12-14, asking whether every merge needs the whole lean suite, about 16 minutes: "做吧").

What changed: REF's merge base with HEAD against the working tree (HEAD and what is not
committed yet, new files too); REF is `master` when not given. Local master, not
origin/master: the merges land there and wait for Steven to push, so origin/master is often
many merges behind and every diff against it would be the full lean. On a session's branch
that is the branch's own work; in `copilot integrate`'s worktree (detached at master, the
branches merged on top) the merged branches. `A..B`, `A...B` and `C^!` (one commit) are
commits only, no working tree.

How each file maps is config/changed.yaml (its header says it all): docs and unit-test-only
files run no game; a feature's files its lean items (`covers:` in config/suites.yaml) and the
smoke set; the shared core, or a file no rule matches, the full lean. A Python file whose code
did not change (comments, docstrings) or a YAML file whose data did not change runs nothing.

A group runs whole when any of its parts is picked: its parts play one after another in one
game, and a part's result can depend on the parts before it. t-arena with only join and
kite_amove (`--only join,kite_amove` plays that) failed kite_amove twice the same way, a trial
timed out at game 116.88 s; the whole group passed, game 108.04 s as in every lean run
(runs/suite-lean-changed-20261214-100233, scenario-together-t-arena-20261214-100623, -100633).
The other parts cost seconds; the game's start is most of a group's time. The commands are
spread over the two streams by their last wall times, longest first. The full lean runs as
`copilot suite lean`. The estimate is from the newest suite runs' summary.json (this checkout's
runs/ and the main checkout's): each item's last passing wall time, a group's game less its
parts.

It lives in scenarios/ (the test rig): git runs as a subprocess, which rule 5 keeps out of
copilot/.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import typing
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT, safe_load
from copilot.exit_codes import EXIT_CONFIG_ERROR
from scenarios.suite import STAGGER_S, Item, Suite, load_suites, parse_suites, run_suite, runs_of

CHANGED = REPO_ROOT / "config" / "changed.yaml"
POOL = "nightly"  # it includes lean: the smoke set may name one of its items (auto-terran)
DEFAULT_REF = "master"
NOTHING = ("docs", "unit")
KEYWORDS = frozenset({"docs", "unit", "core", "smoke"})
HANDLERS = frozenset(
    {"by-section", "by-section:races", "by-model", "by-symbol", "by-import", "suite-items"}
)
CONTENT = (".py", ".yaml", ".yml")  # read to tell a comment from a change
# The estimate's numbers when no earlier run has them
DEFAULT_ITEM_S = 40.0
DEFAULT_PART_S = 5.0
DEFAULT_GROUP_S = 25.0  # a group's game less its parts
HISTORY = 40  # the newest suite runs read for the wall times


class ChangedError(RuntimeError):
    pass


# --------------------------------------------------------------------------------- the rules


@dataclass(frozen=True)
class Rule:
    pattern: str
    regex: re.Pattern[str]
    targets: tuple[str, ...]


@dataclass(frozen=True)
class Rules:
    smoke: tuple[str, ...]
    paths: tuple[Rule, ...]
    sections: tuple[Rule, ...]
    symbols: dict[str, tuple[Rule, ...]]


def compile_pattern(pattern: str, sep: str) -> re.Pattern[str]:
    """A rule's pattern as a regex: * one part, ** any parts, {name} a part (or part of one).
    A path matches whole; a key (sep ".") also covers the keys under it."""
    part = f"[^{re.escape(sep)}]"
    out = []
    for token in re.split(r"(\{[a-z_]+\}|\*\*/|\*\*|\*|\?)", pattern):
        if token.startswith("{"):
            out.append(f"(?P<{token[1:-1]}>{part}+?)")
        elif token == "**/":
            out.append(f"(?:.*{re.escape(sep)})?")
        elif token == "**":
            out.append(".*")
        elif token == "*":
            out.append(f"{part}*")
        elif token == "?":
            out.append(part)
        elif token:
            out.append(re.escape(token))
    tail = "" if sep == "/" else f"(?:{re.escape(sep)}.*)?"
    return re.compile("^" + "".join(out) + tail + "$")


def _rules(raw: dict[str, Any] | None, sep: str) -> tuple[Rule, ...]:
    out = []
    for pattern, value in (raw or {}).items():
        targets = (value,) if isinstance(value, str) else tuple(str(v) for v in value)
        out.append(Rule(str(pattern), compile_pattern(str(pattern), sep), targets))
    return tuple(out)


def load_rules(path: Path = CHANGED) -> Rules:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    return Rules(
        smoke=tuple(str(s) for s in data.get("smoke") or ()),
        paths=_rules(data.get("paths"), "/"),
        sections=_rules(data.get("sections"), "."),
        symbols={f: _rules(r, ".") for f, r in (data.get("symbols") or {}).items()},
    )


@dataclass(frozen=True)
class Known:
    """What a target may name: ids (the code's and every suite's covers) and scenarios."""

    ids: frozenset[str]
    scenarios: frozenset[str]

    def valid(self, target: str) -> bool:
        if target in KEYWORDS or target in HANDLERS or target in self.ids:
            return True
        kind, _, name = target.partition(":")
        return (kind == "scenario" and name in self.scenarios) or (kind == "item" and bool(name))


def code_ids() -> set[str]:
    """Every behavior, assist and feature id the code has (tests/test_suite_covers.py's)."""
    from copilot.assists import catalog
    from copilot.config import load_config
    from copilot.control.switches import COACH_SWITCHES
    from copilot.micro.registry import BEHAVIOR_IDS, build_behaviors
    from copilot.races import get_race

    cfg = load_config()
    ids = {f"coach.{a.id}" if a.id in COACH_SWITCHES else a.id for a in catalog(cfg).assists}
    ids |= set(BEHAVIOR_IDS)
    for race in ("terran", "protoss", "zerg"):
        ids |= set(build_behaviors(cfg, get_race(race)))
    return ids


@cache
def known() -> Known:
    from scenarios import SCENARIOS

    covers = {c for s in load_suites().values() for st in s.streams for i in st for c in i.covers}
    return Known(frozenset(code_ids() | covers), frozenset(SCENARIOS))


def first_match(
    rules: Iterable[Rule], key: str, ok: Known | None = None
) -> tuple[Rule, tuple[str, ...]] | None:
    """The first rule matching `key` whose targets (with its {names} filled) are all known."""
    for rule in rules:
        m = rule.regex.match(key)
        if m is None:
            continue
        try:
            targets = tuple(t.format_map(m.groupdict()) for t in rule.targets)
        except (KeyError, ValueError):
            continue
        if ok is None or all(ok.valid(t) for t in targets):
            return rule, targets
    return None


# ------------------------------------------------------------------------- what changed inside


def _strip_docstrings(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]


def _names(targets: Iterable[ast.expr]) -> list[str] | None:
    names = [t.id for t in targets if isinstance(t, ast.Name)]
    return names if names and len(names) == len(list(targets)) else None


def py_symbols(text: str) -> dict[str, str] | None:
    """A module's top-level names -> their code (no docstrings, no comments): functions,
    classes (Class for its bases and decorators, Class.member for each field or method),
    assignments, NAME[key] for each entry of a dict literal with string keys; `<imports>` and
    `<module>` for the rest. None: it does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    _strip_docstrings(tree)
    out: dict[str, list[str]] = {}

    def put(key: str, *nodes: ast.AST | list[Any] | None) -> None:
        out.setdefault(key, []).append(
            "|".join(
                ast.dump(n) if isinstance(n, ast.AST) else repr([ast.dump(x) for x in n or ()])
                for n in nodes
            )
        )

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            put(stmt.name, stmt)
        elif isinstance(stmt, ast.ClassDef):
            put(stmt.name, stmt.bases, stmt.keywords, stmt.decorator_list)
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    put(f"{stmt.name}.{member.name}", member)
                elif isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name):
                    put(f"{stmt.name}.{member.target.id}", member)
                elif isinstance(member, ast.Assign) and (names := _names(member.targets)):
                    for name in names:
                        put(f"{stmt.name}.{name}", member)
                elif not isinstance(member, ast.Pass):
                    put(f"{stmt.name}.<body>", member)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            names = _names(targets)
            if names is None:
                put("<module>", stmt)
                continue
            value = stmt.value
            entries = isinstance(value, ast.Dict) and all(
                isinstance(k, ast.Constant) and isinstance(k.value, str) for k in value.keys
            )
            for name in names:
                if isinstance(value, ast.Dict) and entries:
                    put(name, getattr(stmt, "annotation", None))
                    for k, v in zip(value.keys, value.values, strict=True):
                        put(f"{name}[{typing.cast(ast.Constant, k).value!s}]", v)
                else:
                    put(name, stmt)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            put("<imports>", stmt)
        else:
            put("<module>", stmt)
    return {k: "\n".join(v) for k, v in out.items()}


def changed_symbols(old: str | None, new: str | None) -> set[str] | None:
    """The top-level names that differ (py_symbols); None: one side does not parse."""
    before = py_symbols(old) if old is not None else {}
    after = py_symbols(new) if new is not None else {}
    if before is None or after is None:
        return None
    return {k for k in set(before) | set(after) if before.get(k) != after.get(k)}


def changed_keys(old: Any, new: Any, prefix: str = "") -> set[str]:
    """The dotted keys whose value differs (a list counts whole); `<root>` for the file."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: set[str] = set()
        for key in set(old) | set(new):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in old or key not in new:
                out.add(path)
            else:
                out |= changed_keys(old[key], new[key], path)
        return out
    return set() if old == new else {prefix or "<root>"}


def _yaml(text: str | None) -> Any:
    return {} if text is None else safe_load(text)


def same_code(path: str, old: str | None, new: str | None) -> bool:
    """Only comments (or docstrings) changed: the code or the data is the same."""
    if old is None or new is None:
        return False
    if path.endswith(".py"):
        return changed_symbols(old, new) == set()
    if path.endswith((".yaml", ".yml")):
        try:
            return bool(_yaml(old) == _yaml(new))
        except Exception:  # a file that does not parse: a change
            return False
    return False


# ------------------------------------------------------------------------- the config models


@cache
def model_paths() -> tuple[tuple[type, frozenset[str]], ...]:
    """Each config model class and the config keys it is at (copilot/config.py's Config, each
    race's settings model at races)."""
    from pydantic import BaseModel

    from copilot.config import RACE_NAMES, Config
    from copilot.races import settings_model

    found: dict[type, set[str]] = {}

    def models(annotation: Any) -> list[type]:
        out, todo = [], [annotation]
        while todo:
            a = todo.pop()
            if isinstance(a, type) and issubclass(a, BaseModel):
                out.append(a)
            else:
                todo.extend(typing.get_args(a))
        return out

    def walk(model: type, path: str) -> None:
        if path in found.setdefault(model, set()):
            return
        found[model].add(path)
        for name, info in getattr(model, "model_fields", {}).items():
            for sub in models(info.annotation):
                walk(sub, f"{path}.{name}" if path else name)

    walk(Config, "")
    for race in RACE_NAMES:
        walk(settings_model(race), "races")
    return tuple((cls, frozenset(paths)) for cls, paths in found.items())


def model_keys(module: str, symbol: str) -> set[str] | None:
    """The config keys a changed symbol of `module` is at: a model's field, or the whole model
    (and every model built on it); None: no config model."""
    name, _, member = symbol.partition(".")
    out: set[str] = set()
    for cls, paths in model_paths():
        if not any(b.__module__ == module and b.__name__ == name for b in cls.__mro__):
            continue
        fields = getattr(cls, "model_fields", {})
        for path in paths:
            field = f"{path}.{member}" if path else member  # a field of Config itself: its key
            key = field if member in fields else path
            out.add(key or "<root>")
    return out or None


# ------------------------------------------------------------------------- the import graph


def module_of(path: str) -> str | None:
    if not path.endswith(".py"):
        return None
    parts = path[:-3].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def imports_of(text: str, modules: set[str]) -> set[str]:
    """The project modules a file imports (anywhere in it, not under `if TYPE_CHECKING:`)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and _type_checking(node.test):
            for stmt in node.body:
                skip.update(id(n) for n in ast.walk(stmt))
    found: set[str] = set()
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for a in node.names:
                full = f"{node.module}.{a.name}"
                found.add(full if full in modules else node.module)
    return found & modules


@cache
def import_graph() -> tuple[dict[str, str], dict[str, frozenset[str]]]:
    """module -> its file, and module -> the modules importing it (copilot/, scenarios/,
    spikes/ as they are on disk)."""
    files = {
        module_of(p.relative_to(REPO_ROOT).as_posix()): p
        for top in ("copilot", "scenarios", "spikes")
        for p in (REPO_ROOT / top).rglob("*.py")
        if "__pycache__" not in p.parts
    }
    paths = {m: p.relative_to(REPO_ROOT).as_posix() for m, p in files.items() if m}
    importers: dict[str, set[str]] = {}
    for module, file in files.items():
        if module is None:
            continue
        for imported in imports_of(file.read_text(encoding="utf-8"), set(paths)):
            if imported != module:
                importers.setdefault(imported, set()).add(module)
    return paths, {m: frozenset(i) for m, i in importers.items()}


def root_module(item: Item) -> str | None:
    """The module an item's command plays: its scenario's, the simtest's, the autotest's."""
    from scenarios import SCENARIOS

    if item.args[:1] == ("scenario",) and len(item.args) > 1 and item.args[1] in SCENARIOS:
        return SCENARIOS[item.args[1]][0]
    return {"simtest": "scenarios.simtest", "autotest": "copilot.autotest"}.get(item.args[0])


# ------------------------------------------------------------------------- mapping a file


@dataclass(frozen=True)
class Change:
    path: str
    old: str | None  # before (None: new, or not read)
    new: str | None  # after (None: deleted, or not read)
    exists: tuple[bool, bool] = (True, True)  # was it there before, is it there after


@dataclass
class Mapped:
    path: str
    targets: list[tuple[str, str]] = field(default_factory=list)  # (target, what in the file)
    note: str = ""  # comments only, which rule...


@dataclass
class Context:
    rules: Rules
    known: Known
    pool: list[Item]  # the lean items and the smoke set's
    lean: frozenset[str]

    def roots(self, module: str) -> list[Item]:
        return [i for i in self.pool if root_module(i) == module]


NO_RULE = "matched by no rule in config/changed.yaml: the full lean (fail safe)"


def unmatched(m: Mapped) -> bool:
    return m.note == NO_RULE


def map_change(change: Change, ctx: Context) -> Mapped:
    out = Mapped(change.path)
    hit = first_match(ctx.rules.paths, change.path, ctx.known)
    if hit is None:
        out.targets.append(("core", ""))
        out.note = NO_RULE
        return out
    rule, targets = hit
    out.note = f"rule {rule.pattern}"
    if all(t in NOTHING for t in targets):
        out.targets += [(t, "") for t in targets]
        return out
    if same_code(change.path, change.old, change.new):
        out.note = "comments or docstrings only: nothing to run"
        return out
    for target in targets:
        if target.startswith("by-section"):
            out.targets += by_section(change, ctx, "races." if target.endswith(":races") else "")
        elif target == "by-model":
            out.targets += by_model(change, ctx)
        elif target == "by-symbol":
            out.targets += by_symbol(change, ctx)
        elif target == "by-import":
            out.targets += by_import(change.path, ctx, set())
        elif target == "suite-items":
            out.targets += suite_items(change, ctx)
        else:
            out.targets.append((target, ""))
    return out


def section_targets(key: str, ctx: Context) -> list[tuple[str, str]]:
    hit = first_match(ctx.rules.sections, key, ctx.known)
    if hit is None:
        return [("core", f"{key} (no section rule)")]
    return [(t, key) for t in hit[1]]


def by_section(change: Change, ctx: Context, prefix: str) -> list[tuple[str, str]]:
    try:
        before, after = _yaml(change.old), _yaml(change.new)
    except Exception:  # YAML that does not parse: every game reads it
        return [("core", "does not parse")]
    keys = changed_keys(before, after)
    return [t for key in sorted(keys) for t in section_targets(prefix + key, ctx)]


def by_model(change: Change, ctx: Context) -> list[tuple[str, str]]:
    symbols = changed_symbols(change.old, change.new)
    if symbols is None:
        return [("core", "does not parse")]
    module = module_of(change.path) or ""
    out: list[tuple[str, str]] = []
    for symbol in sorted(symbols):
        keys = model_keys(module, symbol)
        if keys is None:
            out.append(("core", symbol))
            continue
        out += [t for key in sorted(keys) for t in section_targets(key, ctx)]
    return out


def by_symbol(change: Change, ctx: Context) -> list[tuple[str, str]]:
    symbols = changed_symbols(change.old, change.new)
    if symbols is None:
        return [("core", "does not parse")]
    rules = ctx.rules.symbols.get(change.path, ())
    out: list[tuple[str, str]] = []
    for symbol in sorted(symbols):
        hit = first_match(rules, symbol, ctx.known)
        out += [(t, symbol) for t in hit[1]] if hit else [("core", f"{symbol} (no symbol rule)")]
    return out


def by_import(path: str, ctx: Context, seen: set[str]) -> list[tuple[str, str]]:
    """The items whose command plays this module, and what each module importing it maps to
    (by its own rule; one looked into by content counts as core)."""
    module = module_of(path)
    if module is None:
        return [("core", "not a module")]
    out = [(f"item:{i.name}", f"plays {module}") for i in ctx.roots(module)]
    paths, importers = import_graph()
    for importer in sorted(importers.get(module, ())):
        if importer in seen:
            continue
        seen.add(importer)
        hit = first_match(ctx.rules.paths, paths[importer], ctx.known)
        targets = hit[1] if hit else ("core",)
        for target in targets:
            if target == "by-import":
                out += by_import(paths[importer], ctx, seen)
            elif target in HANDLERS:
                out.append(("core", f"imported by {importer}"))
            elif target not in NOTHING:
                out.append((target, f"imported by {importer}"))
    if not out:
        out.append(("unit", "no lean item plays it, nothing imports it"))
    return out


def suite_items(change: Change, ctx: Context) -> list[tuple[str, str]]:
    """config/suites.yaml: the lean (or smoke) items added or changed."""
    try:
        before = parse_suites(_yaml(change.old)) if change.old is not None else {}
        after = parse_suites(_yaml(change.new)) if change.new is not None else {}
    except Exception:  # an older file the loader no longer reads
        return [("core", "the earlier suites do not load")]

    def items(suites: dict[str, Suite]) -> dict[str, Item]:
        return {i.name: i for s in suites.values() for st in s.streams for i in st}

    old, new = items(before), items(after)
    names = {i.name for i in ctx.pool}
    changed = sorted(n for n, item in new.items() if old.get(n) != item)
    out = [(f"item:{n}", "added or changed") for n in changed if n in names]
    if not out:
        out.append(("unit", "no lean item added or changed"))
    return out


# ------------------------------------------------------------------------- the pick


@dataclass
class Selection:
    mapped: list[Mapped]
    full: list[str]  # why the full lean (empty: not): each file, and what in it
    why: dict[str, list[str]]  # item -> why, in the pool's order
    notes: list[str]  # targets that pick nothing


def items_for(target: str, ctx: Context) -> list[Item]:
    lean = [i for i in ctx.pool if i.name in ctx.lean]
    if target.startswith("item:"):
        return [i for i in ctx.pool if i.name == target[5:]]
    if target.startswith("scenario:"):
        return [i for i in lean if i.args[:2] == ("scenario", target[9:])]
    hits = [i for i in lean if any(c == target or c.startswith(target + ".") for c in i.covers)]
    if not hits and "." in target:  # a feature no lean item names: its id's items
        return items_for(target.rsplit(".", 1)[0], ctx)
    return hits


def select(changes: Iterable[Change], ctx: Context) -> Selection:
    """Each file mapped; any core: the full lean; else the items of every target, and the smoke
    set when anything runs a game."""
    mapped = [map_change(c, ctx) for c in changes]
    full: dict[str, list[str]] = {}
    why: dict[str, dict[str, list[str]]] = {}  # item -> target -> the files
    notes: list[str] = []
    smoke = False
    for m in mapped:
        for target, what in m.targets:
            if target in NOTHING:
                continue
            if target == "core":
                whats = full.setdefault(m.path, [])
                if what or unmatched(m):
                    whats.append(what or "no rule")
                continue
            smoke = True
            if target == "smoke":
                continue
            hits = items_for(target, ctx)
            if not hits:
                notes.append(f"{target} ({m.path}): no lean item names it, the smoke set only")
            for item in hits:
                files = why.setdefault(item.name, {}).setdefault(target.replace(":", " ", 1), [])
                if m.path not in files:
                    files.append(m.path)
    if smoke:
        for name in ctx.rules.smoke:
            why.setdefault(name, {})["smoke"] = []
    groups = {i.group for i in ctx.pool if i.name in why and i.group}
    for item in ctx.pool:  # a group plays whole (the module docstring)
        if item.group in groups and item.name not in why:
            why[item.name] = {f"in {item.group}'s game (a group plays whole)": []}
    order = {i.name: n for n, i in enumerate(ctx.pool)}
    shown = {
        name: [f"{t} ({', '.join(files)})" if files else t for t, files in targets.items()]
        for name, targets in sorted(why.items(), key=lambda kv: order.get(kv[0], len(order)))
    }
    reasons = [f"{p} ({', '.join(dict.fromkeys(w))})" if w else p for p, w in full.items()]
    return Selection(mapped, reasons, shown, list(dict.fromkeys(notes)))


# ------------------------------------------------------------------------- the time it takes


@dataclass
class Walls:
    items: dict[str, float] = field(default_factory=dict)
    groups: dict[str, float] = field(default_factory=dict)  # a group's game less its parts
    source: list[str] = field(default_factory=list)

    def of(self, run: list[Item]) -> float:
        if run[0].group:
            g = self.groups.get(run[0].group, DEFAULT_GROUP_S)
            return g + sum(self.items.get(p.name, DEFAULT_PART_S) for p in run)
        return self.items.get(run[0].name, DEFAULT_ITEM_S)


def runs_folders() -> list[Path]:
    """This checkout's runs/ and the main checkout's (a worktree has its own, mostly empty)."""
    folders = [REPO_ROOT / "runs"]
    try:
        common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        folders.append(common.parent / "runs")
    except ChangedError:
        pass
    return list(dict.fromkeys(f.resolve() for f in folders if f.is_dir()))


def load_walls(folders: list[Path] | None = None) -> Walls:
    stamp = re.compile(r"(\d{8}-\d{6})$")
    found = []
    for folder in runs_folders() if folders is None else folders:
        for run in folder.glob("suite-*"):
            m = stamp.search(run.name)
            if m and (run / "summary.json").is_file():
                found.append((m.group(1), run))
    walls = Walls()
    for _, run in sorted(found, reverse=True)[:HISTORY]:
        try:
            rows = json.loads((run / "summary.json").read_text(encoding="utf-8"))["items"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        used = False
        for row in rows:
            if row.get("verdict") != "PASS":
                continue
            name, wall = str(row.get("name")), float(row.get("wall_s") or 0.0)
            if row.get("parts"):
                parts = sum(float(r.get("wall_s") or 0) for r in rows if r.get("group") == name)
                if name not in walls.groups:
                    walls.groups[name], used = max(wall - parts, 0.0), True
            elif name not in walls.items and wall > 0:
                walls.items[name], used = wall, True
        if used:
            walls.source.append(run.name)
    return walls


def commands(pool: Suite, names: set[str]) -> list[list[Item]]:
    """The commands of these items: a lone item, or a group's chosen parts (in order)."""
    out: list[list[Item]] = []
    for stream in pool.streams:
        out += runs_of([i for i in stream if i.name in names])
    return out


def spread(runs: list[list[Item]], walls: Walls, n: int = 2) -> list[list[Item]]:
    """The commands over n streams, the longest first onto the stream that ends soonest."""
    lanes: list[list[Item]] = [[] for _ in range(n)]
    ends = [i * STAGGER_S for i in range(n)]
    for run in sorted(runs, key=lambda r: -walls.of(r)):
        k = ends.index(min(ends))
        lanes[k] += run
        ends[k] += walls.of(run)
    return [lane for lane in lanes if lane]


def evened(suite: Suite, walls: Walls, only: set[str] | None = None) -> list[list[Item]]:
    """A suite's run (test review, 2026-12-16): its commands (these items, when given) spread
    over as many streams as it has, the longest first. Its lists as written are where each item
    is listed, not the order it runs in: lean's two ended 190 s apart (1106 s and 916 s, the
    newest runs before this). A suite of one stream runs as written."""
    picked = [[i for i in s if only is None or i.name in only] for s in suite.streams]
    if len(picked) < 2:
        return picked
    return spread([r for s in picked for r in runs_of(s)], walls, n=len(picked))


def wall_s(streams: list[list[Item]], walls: Walls) -> float:
    """Start to end: the streams at once, the second STAGGER_S later."""
    ends = [i * STAGGER_S + sum(walls.of(r) for r in runs_of(s)) for i, s in enumerate(streams)]
    return max(ends, default=0.0)


# ------------------------------------------------------------------------- git


def git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
        errors="replace", stdin=subprocess.DEVNULL, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ChangedError(f"git {' '.join(args)}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


@dataclass(frozen=True)
class Span:
    base: str  # a commit
    head: str | None  # a commit; None: the working tree (HEAD and what is not committed)
    label: str


def parse_ref(ref: str) -> tuple[str, str, str]:
    """REF -> (kind, a, b): ("tree", REF, ""), ("range", A, B), ("merge", A, B), ("one", C, "")."""
    if ref.endswith("^!"):
        return "one", ref[:-2], ""
    if "..." in ref:
        a, _, b = ref.partition("...")
        return "merge", a or "HEAD", b or "HEAD"
    if ".." in ref:
        a, _, b = ref.partition("..")
        return "range", a or "HEAD", b or "HEAD"
    return "tree", ref or DEFAULT_REF, ""


def resolve(ref: str, run: Callable[..., str] = git) -> Span:
    def rev(r: str) -> str:
        try:
            return run("rev-parse", "--verify", "--quiet", f"{r}^{{commit}}").strip()
        except ChangedError:
            raise ChangedError(f"no commit {r!r}") from None

    def short(sha: str) -> str:
        return sha[:7]

    kind, a, b = parse_ref(ref)
    if kind == "one":
        c = rev(a)
        return Span(rev(f"{c}^"), c, f"the commit {short(c)} ({a}^!)")
    if kind == "range":
        base, head = rev(a), rev(b)
        return Span(base, head, f"{a}..{b} ({short(base)}..{short(head)})")
    if kind == "merge":
        head = rev(b)
        base = run("merge-base", rev(a), head).strip()
        return Span(base, head, f"{a}...{b} (merge base {short(base)}..{short(head)})")
    base = run("merge-base", rev(a), "HEAD").strip()
    if base == rev("HEAD"):
        where = (
            f"HEAD is {a} or behind it, so only what is not committed counts (commits already "
            f"in {a}: --changed HEAD~1, A..B or C^!)"
        )
    else:
        where = f"HEAD {short(rev('HEAD'))} and what is not committed"
    return Span(base, None, f"{a}: merge base {short(base)} .. the working tree ({where})")


def changes(span: Span, run: Callable[..., str] = git) -> list[Change]:
    """The files that differ (a rename is a deletion and a new file); the text of each .py and
    .yaml on both sides (None: not there)."""
    diff = ["diff", "--name-only", "--no-renames", "-z", span.base]
    names = run(*diff, *([span.head] if span.head else [])).split("\0")
    if span.head is None:
        names += run("ls-files", "--others", "--exclude-standard", "-z").split("\0")
    paths = sorted({n for n in names if n})
    old = blobs(span.base, paths)
    if span.head is not None:
        new = blobs(span.head, paths)
    else:
        new = {}
        for path in paths:
            file = REPO_ROOT / path
            if file.is_file():
                text = file.read_bytes().decode("utf-8", errors="replace")
                new[path] = text if path.endswith(CONTENT) else ""
    return [Change(p, old.get(p), new.get(p), (p in old, p in new)) for p in paths]


def blobs(commit: str, paths: list[str]) -> dict[str, str]:
    """path -> its text at the commit for the paths there (the text of .py and .yaml only; ""
    for the others): two `git cat-file` calls, not two per file."""
    specs = "".join(f"{commit}:{p}\n" for p in paths).encode("utf-8")
    check = _git_bytes(["cat-file", "--batch-check"], specs).decode("utf-8", errors="replace")
    there = [p for p, line in zip(paths, check.splitlines(), strict=True) if " missing" not in line]
    out = {p: "" for p in there}
    wanted = [p for p in there if p.endswith(CONTENT)]
    data = _git_bytes(["cat-file", "--batch"], "".join(f"{commit}:{p}\n" for p in wanted).encode())
    at = 0
    for path in wanted:
        header_end = data.index(b"\n", at)
        size = int(data[at:header_end].split()[2])
        out[path] = data[header_end + 1 : header_end + 1 + size].decode("utf-8", errors="replace")
        at = header_end + 1 + size + 1
    return out


def _git_bytes(args: list[str], stdin: bytes) -> bytes:
    done = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, input=stdin, capture_output=True, check=False
    )
    if done.returncode != 0:
        raise ChangedError(f"git {' '.join(args)}: {done.stderr.decode(errors='replace')}")
    return done.stdout


# ------------------------------------------------------------------------- the command


def context(suites: dict[str, Suite], rules: Rules) -> Context:
    pool_suite = suites[POOL]
    pool = [i for s in pool_suite.streams for i in s]
    lean = frozenset(i.name for s in suites["lean"].streams for i in s)
    names = {i.name for i in pool}
    missing = [s for s in rules.smoke if s not in names]
    if missing:
        raise ChangedError(f"config/changed.yaml smoke: no item {missing} in {POOL}")
    keep = lean | set(rules.smoke)
    return Context(rules, known(), [i for i in pool if i.name in keep], lean)


def describe(span: Span, picked: Selection) -> list[str]:
    """What changed and what each file maps to."""
    out = [f"[changed] since {span.label}"]
    if not picked.mapped:
        return [*out, "[changed] no file changed"]
    width = min(max(len(m.path) for m in picked.mapped), 46)
    out.append(f"[changed] {len(picked.mapped)} file(s), each mapped by config/changed.yaml:")
    for m in picked.mapped:
        out.append(f"  {m.path:{width}}  {summary(m)}")
    return out + [f"[changed] {n}" for n in picked.notes]


def summary(m: Mapped) -> str:
    """One file's mapping in a line: each target with what in the file led to it."""
    if not m.targets:
        return m.note
    by: dict[str, list[str]] = {}
    for target, what in m.targets:
        whats = by.setdefault(target, [])
        if what and what not in whats:
            whats.append(what)
    parts = []
    for target, whats in by.items():
        shown = target.replace(":", " ", 1) if target.startswith(("item:", "scenario:")) else target
        if whats:
            more = f" +{len(whats) - 3} more" if len(whats) > 3 else ""
            shown += f" ({'; '.join(whats[:3])}{more})"
        parts.append(shown)
    return ", ".join(parts) + ("  [no rule: fail safe]" if unmatched(m) else "")


def plan(
    picked: Selection, suites: dict[str, Suite], walls: Walls
) -> tuple[list[list[Item]], list[str]]:
    """The streams to run (none: nothing to run; the full lean: lean's, evened) and what to
    print."""
    lean = suites["lean"]
    source = f"wall times of {len(walls.source)} earlier suite run(s)" + (
        f", the newest {walls.source[0]}" if walls.source else ": none found, guessed"
    )
    if picked.full:
        streams = evened(lean, walls)
        return streams, [
            "[changed] the full lean, as `copilot suite lean`, for: " + "; ".join(picked.full),
            f"[changed] {sum(len(s) for s in streams)} items, "
            f"{sum(len(runs_of(s)) for s in streams)} commands, about "
            f"{wall_s(streams, walls):.0f} s start to end ({source})",
        ]
    if not picked.why:
        return [], ["[changed] nothing that changed is in a game: nothing to run"]
    streams = spread(commands(suites[POOL], set(picked.why)), walls)
    width = max(len(n) for n in picked.why)
    lines = [f"[changed] {len(picked.why)} item(s), and why:"]
    lines += [f"  {n:{width}}  {', '.join(w)}" for n, w in picked.why.items()]
    for k, stream in enumerate(streams, 1):
        shown = []
        for run in runs_of(stream):
            name = f"{run[0].group} ({len(run)} in 1 game)" if run[0].group else run[0].name
            shown.append(f"{name} {walls.of(run):.0f} s")
        lines.append(f"[changed] stream {k}: " + ", ".join(shown))
    lines.append(
        f"[changed] {sum(len(runs_of(s)) for s in streams)} command(s), about "
        f"{wall_s(streams, walls):.0f} s start to end ({source})"
    )
    return streams, lines


def run_changed(ref: str, dry_run: bool) -> int:
    """`copilot suite lean --changed [REF] [--dry-run]` (the module docstring)."""
    suites = load_suites()
    try:
        span = resolve(ref)
        found = changes(span)
        ctx = context(suites, load_rules())
    except ChangedError as e:
        print(f"[changed] {e}", flush=True)
        return EXIT_CONFIG_ERROR
    picked = select(found, ctx)
    streams, lines = plan(picked, suites, load_walls())
    text = "\n".join(describe(span, picked) + lines)
    print(text, flush=True)
    if dry_run or not streams:
        return 0
    from copilot.no_sc2 import refuse_if_set

    refuse_if_set("suite lean --changed")
    lean, pool = suites["lean"], suites[POOL]
    if picked.full:
        return run_suite(lean, streams=streams, preface=text)
    chosen = Suite("lean-changed", lean.about, pool.streams, pool.strict)
    return run_suite(chosen, streams=streams, preface=text)
