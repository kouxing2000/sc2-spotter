"""Source checks for the project rules that reading the code can enforce.

Rule 3: every SC2 enum name the code and config use exists in the installed burnysc2.
Rule 4: only copilot/lease/ledger.py builds or sends unit commands.
Rule 5: nothing under copilot/ blocks (sleep, synchronous subprocess or network calls), and the
        modules on the on_step path do not write files.
UTF-8 (CLAUDE.md): every text-mode file call in copilot/, scenarios/ and spikes/ names its
        encoding; this Windows defaults to cp1252 and Chinese text raises UnicodeEncodeError
        (S5's summary.json).
Rule 7: every behavior a race's game builds has its config entry, an ASCII overlay label and a
        color of its own, a scenario that a lean item runs and names in its `covers`, and a
        unit test.
"""

from __future__ import annotations

import ast
import functools
import io
import re
import tokenize
from pathlib import Path

import pytest
from sc2.ids.ability_id import AbilityId
from sc2.ids.effect_id import EffectId
from sc2.ids.unit_typeid import UnitTypeId

from copilot import lease as lease_package
from copilot.assists import macro_path
from copilot.bot import CopilotBot
from copilot.config import (
    RACE_NAMES,
    BehaviorConfig,
    MacroBehaviorConfig,
    load_config,
    with_overrides,
)
from copilot.lease import models
from copilot.micro.base import ModedBehavior
from copilot.micro.registry import build_behaviors
from copilot.races import get_race
from copilot.snapshot import NON_ARMY_TYPES
from scenarios import SCENARIOS

PACKAGE = Path(lease_package.__file__).resolve().parents[1]  # copilot/
LEDGER = PACKAGE / "lease" / "ledger.py"


def sources() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def code_lines(path: Path) -> list[tuple[int, str]]:
    """The lines of code, with comments cut off and strings that stand alone as a statement
    (docstrings) dropped. Parsed: ast finds the string statements, tokenize the comments.
    Counting quotes at line starts, as before, missed a docstring closed at the end of a line
    of text and then skipped the code after it: 5897 of copilot/'s lines went unchecked
    (2026-11-25; a new docstring in bot.py flipped the count and showed it)."""
    return list(_code_lines(path))


@functools.cache
def _code_lines(path: Path) -> tuple[tuple[int, str], ...]:
    """Each file is parsed once a session: four rules read all of copilot/ (2026-11-27: about
    4 s of pytest's time)."""
    text = path.read_text(encoding="utf-8")
    strings: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            strings.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    comment_at = {
        tok.start[0]: tok.start[1]
        for tok in tokenize.generate_tokens(io.StringIO(text).readline)
        if tok.type == tokenize.COMMENT
    }
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        if number in strings:
            continue
        code = line[: comment_at[number]] if number in comment_at else line
        if code.strip():
            out.append((number, code))
    return tuple(out)


def test_code_lines_sees_code_after_a_docstring_closed_at_a_line_end(tmp_path: Path) -> None:
    source = tmp_path / "sample.py"
    source.write_text(
        "def f(unit):\n"
        '    """Two lines of doc,\n'
        '    closed at the end of this one."""\n'
        "    unit.move(p)  # a command\n"
        '    label = "not  # a comment"\n'
        "    # a comment line\n"
        "    '''a string statement'''\n"
        "    return 1\n",
        encoding="utf-8",
    )
    lines = dict(code_lines(source))
    assert sorted(lines) == [1, 4, 5, 8]
    assert lines[4].rstrip() == "    unit.move(p)"
    assert lines[5] == '    label = "not  # a comment"'
    assert COMMAND_CALLS.search(lines[4])


# ---------------------------------------------------------------- rule 3


def test_rule3_config_unit_names_exist() -> None:
    cfg = load_config()
    split = {n for names in cfg.behaviors.baneling_split.units.values() for n in names}
    names = split | set(cfg.threats.banelings) | NON_ARMY_TYPES
    assert names <= set(UnitTypeId.__members__)
    assert set(cfg.threats.effects) <= set(EffectId.__members__)


def test_rule3_coach_names_exist() -> None:
    """Coach config is checked when it loads; the messages file's unit keys are checked here."""
    from sc2.ids.upgrade_id import UpgradeId

    from copilot.coach.messages import load_messages

    cfg = load_config()
    known = set(UnitTypeId.__members__) | set(UpgradeId.__members__)
    for race, settings in cfg.races.items():  # config/races/<race>.yaml and <race>.zh.yaml
        messages = load_messages(race=race)
        assert set(messages.energy) | set(messages.unit_names) <= set(UnitTypeId.__members__)
        assert set(settings.hotkeys) <= known
        assert set(settings.casters) <= set(messages.energy)  # every caster has a line
        assert set(settings.suggest) <= set(messages.unit_names)


def test_rule3_ability_constants_are_the_named_abilities() -> None:
    assert models.MOVE_MOVE == AbilityId.MOVE_MOVE.value == 16
    assert AbilityId.STOP_STOP.value == models.STOP_STOP
    assert AbilityId.HOLDPOSITION_HOLD.value == models.HOLDPOSITION_HOLD
    assert AbilityId.ATTACK_ATTACK.value == models.ATTACK_ATTACK
    assert AbilityId.SMART.value == 1  # what a human right-click is (S3)


def test_rule3_no_raw_enum_lookups_by_string_literal_outside_config() -> None:
    """Enum names come from the config (validated) or from attribute access (checked by import)."""
    pattern = re.compile(r"(UnitTypeId|AbilityId|EffectId|UpgradeId|BuffId)\[\s*[\"']")
    hits = [
        f"{p.relative_to(PACKAGE)}:{n}"
        for p in sources()
        for n, line in code_lines(p)
        if pattern.search(line)
    ]
    assert hits == []


# ---------------------------------------------------------------- rule 4

COMMAND_CALLS = re.compile(
    r"\.(move|attack|stop|hold_position|smart|patrol|gather|return_resource|build|train|"
    r"research|repair|warp_in|build_gas|do|actions|synchronous_do|_do_actions)\(|"
    r"\bUnitCommand\(|\bActionRawUnitCommand\(|\bunit\(\s*AbilityId"
)


# Lines that match the pattern but are not unit commands, by file (kept short on purpose).
NOT_UNIT_COMMANDS = {
    "control/hotkeys.py": {"listener.stop()"},  # pynput listener thread
    # burnysc2's own sender, overridden to keep SC2's answer to each action: it sends what the
    # ledger queued (BurnySink -> bot.actions), nothing of its own
    "bot.py": {"results = await self.client.actions(actions, return_successes=True)"},
}


def test_rule4_only_the_ledger_issues_unit_commands() -> None:
    offenders = [
        f"{p.relative_to(PACKAGE)}:{n}: {line.strip()}"
        for p in sources()
        if p != LEDGER
        for n, line in code_lines(p)
        if COMMAND_CALLS.search(line)
        and line.strip() not in NOT_UNIT_COMMANDS.get(p.relative_to(PACKAGE).as_posix(), set())
    ]
    assert offenders == []


def test_rule4_grep_does_catch_commands() -> None:
    for line in ["unit.move(p)", "self.do(cmd)", "UnitCommand(AbilityId.STOP, u)", "m.attack(t)"]:
        assert COMMAND_CALLS.search(line), line
    ledger_hits = [line for _, line in code_lines(LEDGER) if COMMAND_CALLS.search(line)]
    assert ledger_hits, "the ledger is where the one UnitCommand is built"


# ---------------------------------------------------------------- rule 5

BLOCKING = re.compile(
    r"\btime\.sleep\(|\bsubprocess\.(run|call|check_call|check_output)\(|\brequests\.|"
    r"\burlopen\(|\.wait\(\)|\binput\("
)
ON_STEP_PATH = [
    "bot.py",
    "pipeline.py",
    "snapshot.py",
    "lease",
    "intent",
    "micro",
    "overlay",
    "control",
]
FILE_WRITES = re.compile(r"\bopen\(|\.write_text\(|\.write_bytes\(|\.open\(")


def test_rule5_nothing_in_copilot_blocks() -> None:
    hits = [
        f"{p.relative_to(PACKAGE)}:{n}: {line.strip()}"
        for p in sources()
        for n, line in code_lines(p)
        if BLOCKING.search(line)
    ]
    assert hits == []


@pytest.mark.parametrize("part", ON_STEP_PATH)
def test_rule5_on_step_path_writes_no_files(part: str) -> None:
    target = PACKAGE / part
    paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
    hits = [
        f"{p.relative_to(PACKAGE)}:{n}"
        for p in paths
        for n, line in code_lines(p)
        if FILE_WRITES.search(line)
    ]
    assert hits == []


def test_raw_affects_selection_is_set_on_the_class() -> None:
    """Deviation 2: burnysc2 reads it once before join_game."""
    assert CopilotBot.raw_affects_selection is False


def test_rule4_the_synthetic_human_is_the_one_test_only_exception() -> None:
    """scenarios/synthetic_human.py orders own units outside the ledger on purpose (it plays
    the human; deviation 72). The copilot itself never imports it, and it refuses to run
    outside an unattended scenario."""
    from types import SimpleNamespace

    from scenarios.synthetic_human import NotATestRun, SyntheticHuman

    importers = [
        f"{p.relative_to(PACKAGE)}"
        for p in sources()
        if "synthetic_human" in p.read_text(encoding="utf-8")
    ]
    assert importers == []
    for bot in (
        SimpleNamespace(scenario=None, interactive=False),  # copilot play has no scenario
        SimpleNamespace(scenario=object(), interactive=True),  # a human plays (sandbox, drill)
    ):
        with pytest.raises(NotATestRun):
            SyntheticHuman(bot)  # type: ignore[arg-type]
    rig = SyntheticHuman(SimpleNamespace(scenario=object(), interactive=False))  # type: ignore[arg-type]
    assert rig.sent == []


REPO = PACKAGE.parent

# ---------------------------------------------------------------- UTF-8

TEXT_IO = frozenset({"open", "fdopen", "read_text", "write_text"})
MODULES_TAKING_A_PATH = frozenset({"io", "codecs"})  # io.open(file, mode): mode is second


def _mode(call: ast.Call) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == "mode":
            return keyword.value
    func = call.func
    # Path.open(mode, ...) has it first; open(file, mode), os.fdopen(fd, mode) second
    first = (
        isinstance(func, ast.Attribute)
        and func.attr == "open"
        and not (isinstance(func.value, ast.Name) and func.value.id in MODULES_TAKING_A_PATH)
    )
    index = 0 if first else 1
    return call.args[index] if len(call.args) > index else None


def _binary(call: ast.Call) -> bool:
    mode = _mode(call)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value


def without_encoding(source: str) -> list[int]:
    """Lines of read_text / write_text / open / fdopen calls that name no `encoding=`; binary
    modes ("rb", "wb", "ab") are exempt, and so is os.open (flags and a file descriptor)."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if name not in TEXT_IO:
            continue
        if (
            name == "open"
            and isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
        ):
            continue
        if any(k.arg == "encoding" for k in node.keywords):
            continue
        if name in ("open", "fdopen") and _binary(node):
            continue
        lines.append(node.lineno)
    return sorted(lines)


SAMPLE = """\
p.read_text()
p.write_text(
    text,
    errors="replace",
)
open(name, "w")
p.open("a")
os.fdopen(fd, "w")
open(name)
p.read_text(encoding="utf-8")
p.write_text(
    text,
    encoding="utf-8",
)
open(name, "rb")
p.open("wb")
p.open(mode="ab")
io.open(name, "rb")
os.open(name, os.O_CREAT)
"""


def test_utf8_check_catches_what_it_should() -> None:
    """Multi-line calls are caught; binary modes, os.open and named encodings pass."""
    assert without_encoding(SAMPLE) == [1, 2, 6, 7, 8, 9]


UTF8_FOLDERS = ("copilot", "scenarios", "spikes")  # the rig writes summaries too (code audit)


def test_utf8_every_text_file_call_names_its_encoding() -> None:
    paths = [p for folder in UTF8_FOLDERS for p in sorted((REPO / folder).rglob("*.py"))]
    assert len({p.parent.relative_to(REPO).parts[0] for p in paths}) == len(UTF8_FOLDERS)
    offenders = [
        f"{path.relative_to(REPO).as_posix()}:{line}"
        for path in paths
        for line in without_encoding(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


# ---------------------------------------------------------------- rule 7

# The fallbacks BehaviorConfig had until the code audit (2026-11-26; now label and color are
# required, from the yaml): a behavior with these would still have no label or color of its own
FALLBACK_LABEL = "AI"
FALLBACK_COLOR = (255, 255, 255)
assert BehaviorConfig.model_fields["label"].is_required()


def _word(behavior_id: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(behavior_id)}(?![A-Za-z0-9_])")


def _lean_scenarios() -> dict[str, list[str]]:
    """id -> the lean items that run a scenario and name it in their `covers` (code audit,
    2026-11-26: before, the id anywhere in a scenario's source passed, run or not)."""
    from scenarios.suite import load_suites

    out: dict[str, list[str]] = {}
    for stream in load_suites()["lean"].streams:
        for item in stream:
            if item.args[0] == "scenario" and item.args[1] in SCENARIOS:
                for name in item.covers:
                    out.setdefault(name, []).append(item.name)
    return out


def _test_text() -> str:
    """Every unit test file but this one."""
    here = Path(__file__).resolve()
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((REPO / "tests").glob("*.py"))
        if p.resolve() != here
    )


@pytest.mark.parametrize("race", RACE_NAMES)
def test_rule7_every_behavior_has_config_label_color_scenario_and_test(race: str) -> None:
    """Built the way copilot/assists.py catalog() builds a race's game. Its scenario: a lean
    item that runs a scenario (`copilot scenario NAME`) and has the id in its `covers`."""
    cfg = with_overrides(load_config(), {"game": {"race": race}}).for_race()
    behaviors = build_behaviors(cfg, get_race(race))
    scenarios, tests = _lean_scenarios(), _test_text()
    problems = []
    for behavior_id, b in behaviors.items():
        if isinstance(b, ModedBehavior):
            has_config = macro_path(cfg, race, behavior_id) is not None and isinstance(
                b.macro_cfg, MacroBehaviorConfig
            )
        else:
            has_config = behavior_id in cfg.behaviors.by_id()
        if not has_config:
            problems.append(f"{behavior_id}: no config entry where copilot/assists.py looks")
        if not (b.label and b.label.isascii() and b.label != FALLBACK_LABEL):
            problems.append(f"{behavior_id}: label {b.label!r} (its own, ASCII only: S4)")
        color = tuple(b.color)
        if len(color) != 3 or not all(0 <= c <= 255 for c in color) or color == FALLBACK_COLOR:
            problems.append(f"{behavior_id}: color {color} (its own, RGB 0-255)")
        if behavior_id not in scenarios:
            problems.append(
                f"{behavior_id}: in no lean scenario item's covers (config/suites.yaml lean)"
            )
        if not _word(behavior_id).search(tests):
            problems.append(f"{behavior_id}: in no unit test (tests/*.py)")
    labels = [b.label for b in behaviors.values()]
    if len(set(labels)) != len(labels):
        problems.append(f"two behaviors share an overlay label: {sorted(labels)}")
    assert problems == []
