"""The race registry (docs/progress.md, "Per-race files"): the shared code asks here for the race
it plays and never names a race's units itself.

  get_race(name)        the race's RaceProfile (copilot/races/<name>.py `PROFILE`); raises
                        RaceNotSupported for a race whose module has none yet, and for random
  settings_model(name)  the model of config/races/<name>.yaml (the module's `SETTINGS`, else
                        copilot.config.RaceConfig)
  supported()           the races with a PROFILE

One module per race; a race session edits only its own module, config files, builds and tests.
"""

from __future__ import annotations

import importlib
from types import ModuleType

from copilot.config import RACE_NAMES, RaceConfig
from copilot.races.base import RaceNotSupported, RaceProfile

__all__ = [
    "RACE_NAMES",
    "RaceNotSupported",
    "RaceProfile",
    "get_race",
    "non_army_types",
    "settings_model",
]


def _module(name: str) -> ModuleType:
    if name not in RACE_NAMES:
        raise RaceNotSupported(f"race {name!r}: the copilot plays one of {', '.join(RACE_NAMES)}")
    return importlib.import_module(f"copilot.races.{name}")


def get_race(name: str) -> RaceProfile:
    profile = getattr(_module(name), "PROFILE", None)
    if not isinstance(profile, RaceProfile):
        raise RaceNotSupported(
            f"{name} is not supported yet: copilot/races/{name}.py has no PROFILE "
            "(docs/progress.md, 'Per-race files')"
        )
    return profile


def settings_model(name: str) -> type[RaceConfig]:
    model = getattr(_module(name), "SETTINGS", RaceConfig)
    if not (isinstance(model, type) and issubclass(model, RaceConfig)):
        raise TypeError(f"copilot/races/{name}.py: SETTINGS must be a RaceConfig subclass")
    return model


def supported() -> list[str]:
    return [n for n in RACE_NAMES if isinstance(getattr(_module(n), "PROFILE", None), RaceProfile)]


def non_army_types(name: str) -> frozenset[str]:
    """Units of `name` (a race, or "random": every race) that are never army: the shared
    workers / larva / eggs plus each race's RaceProfile.non_army (a race without a PROFILE
    yet adds nothing). For the units of the race played, and for the opponent's."""
    from copilot.snapshot import NON_ARMY_TYPES

    names = RACE_NAMES if name == "random" else (name,)
    out = set(NON_ARMY_TYPES)
    for race in names:
        profile = getattr(_module(race), "PROFILE", None)
        if isinstance(profile, RaceProfile):
            out |= profile.non_army
    return frozenset(out)
