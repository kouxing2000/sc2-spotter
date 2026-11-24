"""Source checks for the section 13 rules that a grep can enforce.

Rule 3: every SC2 enum name the code and config use exists in the installed burnysc2.
Rule 4: only copilot/lease/ledger.py builds or sends unit commands.
Rule 5: nothing under copilot/ blocks (sleep, synchronous subprocess or network calls), and the
        modules on the on_step path do not write files.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sc2.ids.ability_id import AbilityId
from sc2.ids.effect_id import EffectId
from sc2.ids.unit_typeid import UnitTypeId

from copilot import lease as lease_package
from copilot.bot import CopilotBot
from copilot.config import load_config
from copilot.lease import models
from copilot.snapshot import NON_ARMY_TYPES

PACKAGE = Path(lease_package.__file__).resolve().parents[1]  # copilot/
LEDGER = PACKAGE / "lease" / "ledger.py"


def sources() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def code_lines(path: Path) -> list[tuple[int, str]]:
    """Lines with comments and docstring-only lines dropped (good enough for these greps)."""
    out = []
    in_doc = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith(('"""', "'''")):
            quotes = stripped[:3]
            if not (stripped.count(quotes) >= 2 and len(stripped) > 3):
                in_doc = not in_doc
            continue
        if in_doc or stripped.startswith("#"):
            continue
        out.append((number, line.split("  #")[0]))
    return out


# ---------------------------------------------------------------- rule 3


def test_rule3_config_unit_names_exist() -> None:
    cfg = load_config()
    names = set(cfg.behaviors.baneling_split.units) | set(cfg.threats.banelings) | NON_ARMY_TYPES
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
NOT_UNIT_COMMANDS = {"control/hotkeys.py": {"listener.stop()"}}  # pynput listener thread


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
