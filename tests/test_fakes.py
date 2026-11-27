"""The tests' helpers live in fakes.py and fakes_bot.py (test audit 11, 2026-11-27): no test file
imports from another test file, and the shared config is read once a session but each test gets
its own copy."""

from __future__ import annotations

import ast
from pathlib import Path

from fakes import config

TESTS = Path(__file__).resolve().parent


def test_no_test_file_imports_another() -> None:
    found = []
    for path in sorted(TESTS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            found += [f"{path.name}:{node.lineno} {n}" for n in names if n.startswith("test_")]
    assert found == [], "a helper another test file needs goes in fakes.py or fakes_bot.py"


def test_each_config_is_a_copy_of_the_one_read() -> None:
    a, b = config(), config()
    assert a == b and a is not b
    a.races["zerg"].hotkeys["HATCHERY"] = "changed"  # a test that changes its own config
    assert config().races["zerg"].hotkeys.get("HATCHERY") != "changed"
    zerg = config({"game": {"race": "zerg"}})
    assert zerg.game.race == "zerg" and config().game.race == "terran"
    assert config({"game": {"race": "zerg"}}) == zerg
