"""The tests' helpers live in fakes.py and fakes_bot.py (test audit 11, 2026-11-27): no test file
imports from another test file, and the shared config is read once a session but each test gets
its own copy."""

from __future__ import annotations

import re
from pathlib import Path

from fakes import config

TESTS = Path(__file__).resolve().parent


# `from test_x import ...`, `import test_x` (or `import os, test_x`), at any indent: read as
# text, not parsed (ast.parse of every test file took 2.7 s)
FROM_TEST = re.compile(r"^[ \t]*from[ \t]+(test_\w+)", re.M)
IMPORT = re.compile(r"^[ \t]*import[ \t]+([\w., \t]+)", re.M)


def test_no_test_file_imports_another() -> None:
    found = []
    for path in sorted(TESTS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        hits = [(m.start(), m.group(1)) for m in FROM_TEST.finditer(text)]
        for m in IMPORT.finditer(text):
            names = (n.strip().split(" ")[0] for n in m.group(1).split(","))
            hits += [(m.start(), n) for n in names if n.startswith("test_")]
        found += [f"{path.name}:{text.count(chr(10), 0, at) + 1} {name}" for at, name in hits]
    assert found == [], (
        "a helper another test file needs goes in fakes.py, fakes_bot.py or fakes_gui.py"
    )


def test_each_config_is_a_copy_of_the_one_read() -> None:
    a, b = config(), config()
    assert a == b and a is not b
    a.races["zerg"].hotkeys["HATCHERY"] = "changed"  # a test that changes its own config
    assert config().races["zerg"].hotkeys.get("HATCHERY") != "changed"
    zerg = config({"game": {"race": "zerg"}})
    assert zerg.game.race == "zerg" and config().game.race == "terran"
    assert config({"game": {"race": "zerg"}}) == zerg
