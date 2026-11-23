"""Protoss's own tests (owned by the Protoss session, docs/progress.md "Per-race files").

Protoss is not supported yet: this only pins down that it says so. The Protoss session replaces
it with tests of copilot/races/protoss.py; tests/test_races.py then checks Protoss against the
shared contract by itself. Run: uv run pytest tests/test_race_protoss.py tests/test_races.py
"""

from __future__ import annotations

import pytest

from copilot.races import RaceNotSupported, get_race


def test_protoss_is_not_supported_yet() -> None:
    with pytest.raises(RaceNotSupported, match="protoss is not supported yet"):
        get_race("protoss")
