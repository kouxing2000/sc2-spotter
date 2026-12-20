"""The exit code for a bad command or config, defined once for main.py and runner.py.

The others stay with what they mean: EXIT_PREFLIGHT_FAILED 3 (copilot/preflight.py), EXIT_NO_SC2
3 (copilot/no_sc2.py), EXIT_BUSY 4 (copilot/game_lock.py).
"""

from __future__ import annotations

EXIT_CONFIG_ERROR = 2  # a bad option, config or build; or a game that does not fit its map
