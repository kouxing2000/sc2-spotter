"""The game's refusals of the copilot's commands, against what is expected (test audit,
2026-11-25: 68 refusals in 27 games, none reported; the checks only read the ledger's own
no-lease refusals).

The ledger counts them by behavior and SC2's result (`refused_by_game`, "behavior/Result").
config/refusals.yaml lists the expected ones, each with why and optionally `only` some runs.
`unexpected` is what the scenarios' checks, simtest's `refused` detector and `copilot suite`
fail on.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT, safe_load

ALLOWLIST = REPO_ROOT / "config" / "refusals.yaml"


@dataclass(frozen=True)
class Allowed:
    behavior: str
    result: str
    why: str
    only: tuple[str, ...] = ()  # run-name prefixes; empty: everywhere


def key(behavior: str, result: str) -> str:
    return f"{behavior}/{result}"


@cache
def load_allowlist(path: Path = ALLOWLIST) -> tuple[Allowed, ...]:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for item in data.get("allowed") or []:
        out.append(
            Allowed(
                str(item["behavior"]),
                str(item["result"]),
                str(item.get("why", "")),
                tuple(str(o) for o in item.get("only") or ()),
            )
        )
    return tuple(out)


def allowed(name: str, run: str = "", allow: tuple[Allowed, ...] | None = None) -> bool:
    """Is this "behavior/Result" expected in this run (its folder name: scenario-gas_plan-zerg,
    simtest-terran...; a scenario passes "scenario-<name>")?"""
    behavior, _, result = name.partition("/")
    for a in load_allowlist() if allow is None else allow:
        here = not a.only or any(run.startswith(o) for o in a.only)
        if a.behavior == behavior and a.result == result and here:
            return True
    return False


def unexpected(
    ledger: Mapping[str, Any], run: str = "", allow: tuple[Allowed, ...] | None = None
) -> dict[str, int]:
    """The refusals in a ledger's stats (as_dict) that are not on the allowlist."""
    by = ledger.get("refused_by_game") or {}
    return {k: int(n) for k, n in sorted(by.items()) if n and not allowed(k, run, allow)}
