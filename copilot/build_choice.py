"""The coach's build for the race played (code audit, 2026-11-26): "build X is for zerg, you play
terran" was written three times (main.py twice, pipeline.py once).

`resolve_build` is what `copilot play`, `autotest` and `simtest` follow: the build chosen, or the
matchup's (the team mode's) default. `require_race` is the check alone, for a build already
loaded (the pipeline's; its call is the common logic session's to switch over).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from copilot.coach.build_tracker import BuildOrder
    from copilot.config import Config


def require_race(build: BuildOrder | None, race: str) -> BuildOrder | None:
    """`build`, if it is `race`'s (or None); ValueError for another race's."""
    if build is not None and build.race != race:
        raise ValueError(f"build {build.name!r} is for {build.race}, you play {race}")
    return build


def resolve_build(
    cfg: Config, choice: str | None, *, matchup_default: bool = True
) -> BuildOrder | None:
    """The build `choice` names (a key, a file, "none": none; copilot/coach/library.py
    choose_build) for cfg.game.race. No choice: with `matchup_default`, the default for the
    matchup or the team mode (config/races/<race>.yaml), else none. ValueError for a choice
    that names no build, or a build of another race."""
    from copilot.coach.library import choose_build

    defaults = cfg.default_builds() if matchup_default else {}
    game = cfg.game
    build = choose_build(choice, game.race, game.opponent.race, defaults, game.mode)
    return require_race(build, game.race)
