"""The race registry (docs/progress.md, "Per-race files"): the shared code asks here for the race
it plays and never names a race's units itself.

  get_race(name)        the race's RaceProfile (copilot/races/<name>.py `PROFILE`); raises
                        RaceNotSupported for a race whose module has none yet, and for random
  settings_model(name)  the model of config/races/<name>.yaml (the module's `SETTINGS`, else
                        copilot.config.RaceConfig)
  supported()           the races with a PROFILE
  random_build(choice)  the coach build a game with game.race random may start with
  assigned(cfg, race)   a random game's config once SC2 has given the copilot its race

`game.race: random` (`copilot play --race random`): the game is created with Race.Random and
CopilotBot.on_start takes the race SC2 gave (burnysc2's `self.race`) before any behavior runs.

One module per race; a race session edits only its own module, config files, builds and tests.
"""

from __future__ import annotations

import importlib
from functools import cache
from types import ModuleType
from typing import TYPE_CHECKING

from copilot.config import RACE_NAMES, RANDOM, RaceConfig, with_overrides
from copilot.races.base import RaceNotSupported, RaceProfile

if TYPE_CHECKING:
    from copilot.config import Config

__all__ = [
    "RACE_NAMES",
    "RANDOM",
    "RaceNotSupported",
    "RaceProfile",
    "assigned",
    "get_race",
    "non_army_types",
    "random_build",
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


@cache
def canonical(type_name: str) -> str:
    """The type a unit of any race counts as (each race's RaceProfile.canonical): for the
    enemy's buildings, whose race the scout reads from them."""
    for name in RACE_NAMES:
        try:
            base = get_race(name).canonical(type_name)
        except RaceNotSupported:
            continue
        if base != type_name:
            return base
    return type_name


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


def random_build(choice: str | None) -> str | None:
    """The coach build a game with `game.race: random` starts with: None (the matchup's
    default, chosen in `assigned` once the race is known) or "none". A build key or file is one
    race's, and the race is not known before the game: ValueError."""
    from copilot.coach.library import NO_BUILD

    if choice is None or choice.strip().lower() == NO_BUILD:
        return choice
    raise ValueError(
        f"--race random: build {choice!r} is one race's and SC2 picks your race when the game "
        "starts; leave --build out (the matchup's build for the race you get) or use --build none"
    )


def assigned(cfg: Config, race: str) -> Config:
    """`cfg` (game.race random) for the race SC2 gave the copilot (one of RACE_NAMES): game.race
    is that race and coach.build the build for it (random_build: None -> the matchup's default,
    "none" -> none), as `copilot play --race <race>` would have chosen. RaceNotSupported for a
    race without a PROFILE."""
    from copilot.coach.library import choose_build

    if cfg.game.race != RANDOM:
        raise ValueError(f"game.race is {cfg.game.race!r}, not {RANDOM!r}")
    get_race(race)
    choice = random_build(cfg.coach.build)
    build = choose_build(choice, race, cfg.game.opponent.race, cfg.default_builds(), cfg.game.mode)
    return with_overrides(
        cfg, {"game": {"race": race}, "coach": {"build": build.path if build else None}}
    )
