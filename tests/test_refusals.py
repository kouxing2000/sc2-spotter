"""The game's refusals against config/refusals.yaml (test audit, 2026-11-25), without SC2."""

from __future__ import annotations

import re

from sc2.data import ActionResult

from copilot.config import REPO_ROOT
from copilot.telemetry.refusals import Allowed, allowed, load_allowlist, unexpected

ALLOW = (
    Allowed("blink_back", "Cooldown", "no cooldown read"),
    Allowed("auto_queens", "NotEnoughMinerals", "the human spends it", ("scenario-gas_plan",)),
)


def test_allowed_matches_behavior_and_result_and_scopes_only() -> None:
    assert allowed("blink_back/Cooldown", "", ALLOW)
    assert allowed("blink_back/Cooldown", "simtest-terran-1", ALLOW)
    assert not allowed("blink_back/Error", "", ALLOW)
    assert not allowed("kite/Cooldown", "", ALLOW)
    assert allowed("auto_queens/NotEnoughMinerals", "scenario-gas_plan-zerg-2026", ALLOW)
    assert not allowed("auto_queens/NotEnoughMinerals", "scenario-zerg_queens-1", ALLOW)
    assert not allowed("auto_queens/NotEnoughMinerals", "", ALLOW)


def test_unexpected_keeps_what_is_not_allowed() -> None:
    ledger = {
        "refused_by_game": {
            "blink_back/Cooldown": 4,
            "auto_join/NotSupported": 2,
            "auto_queens/NotEnoughMinerals": 1,
            "kite/Error": 0,
        }
    }
    assert unexpected(ledger, "scenario-gas_plan", ALLOW) == {"auto_join/NotSupported": 2}
    assert unexpected(ledger, "scenario-zerg_money", ALLOW) == {
        "auto_join/NotSupported": 2,
        "auto_queens/NotEnoughMinerals": 1,
    }
    assert unexpected({}, "", ALLOW) == {}


def test_the_repo_allowlist_names_real_behaviors_and_results() -> None:
    entries = load_allowlist()
    assert entries
    results = set(ActionResult.__members__)
    source = "\n".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "copilot").rglob("*.py"))
    ids = set(re.findall(r'^\s+id = "(\w+)"', source, re.M))
    for a in entries:
        assert a.result in results, a  # SC2's ActionResult name, checked in burnysc2 (rule 3)
        assert a.behavior in ids, a  # a behavior's id
        assert a.why.strip(), a  # every allowed refusal says why
