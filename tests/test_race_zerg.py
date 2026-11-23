"""Zerg's own tests (owned by the Zerg session, docs/progress.md "Per-race files").

Zerg is not supported yet: this only pins down that it says so. The Zerg session replaces it
with tests of copilot/races/zerg.py; tests/test_races.py then checks Zerg against the shared
contract by itself. Run: uv run pytest tests/test_race_zerg.py tests/test_races.py
"""

from __future__ import annotations

import pytest

from copilot.races import RaceNotSupported, get_race


def test_zerg_is_not_supported_yet() -> None:
    with pytest.raises(RaceNotSupported, match="zerg is not supported yet"):
        get_race("zerg")
