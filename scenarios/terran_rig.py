"""What the Terran skill scenarios (terran_mule, terran_scan, terran_stim, terran_siege,
terran_deploy) share beyond scenarios/trials.py: their spec's settings (TerranSpec) and the
natural, where their orbital goes.

They are specs of scenarios/trials.py's rig (the code audit's first batch, docs/code-audit.md,
2026-11-26): the trials on and off, the run, scenario.json and the exit code are its. This
module's other tools (the game's own list of abilities, refusals, the on/off plan, the mode
switch, weapon ranges, effect radii, leases) went to scenarios/common.py, which every race's
scenarios use. Test rig only: the specs order the opponent's units (under debug_control_enemy),
never ours (the synthetic human does, as the human would).

The arena (Steven, 2026-11-26: fights straight away, units made and two armies set up, not
from mining at the base each time: "these have nothing to do with the buildings"): scan, stim,
siege and deploy are played on the shared field (scenarios/arena.py); mule on the usual map,
where the SCVs mine. scan, stim and siege are not `micro_only`: those skills are Terran's macro
behaviors (its RaceProfile), and micro_only builds none; terran_deploy is micro_only (auto_deploy
runs there too: deviation 185).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from scenarios.trials import Spec

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot


class TerranSpec(Spec):
    """The Terran scenarios' settings, as their own rig had them: Terran; auto_group's feature
    layer off (nothing selects by the screen; terran_deploy's F2 turns it on); the skill's mode
    for the trial set at the setup (both the settle and the run have it); no settle and no gap
    of the rig's own: each spec's ready() and begin() wait for what it needs, and the next trial
    is set up the step after the last one's cleanup."""

    race = "terran"
    feature_layer: bool | None = False
    switch_at = "setup"
    settle_s = 0.0
    cleanup_s = 0.0


def natural(bot: CopilotBot) -> Point2:
    """The expansion nearest our start that is not the main."""
    start = bot.start_location
    spots: list[Point2] = sorted(bot.expansion_locations_list, key=lambda p: p.distance_to(start))
    return spots[1]
