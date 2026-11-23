"""auto_group: keep every army unit in control group 1 (Steven, 2026-11-22: auto control groups,
all army in group 1, new units added; his words are in docs/progress.md). Groups 4 (buildings)
and 0 (bases) were asked for too, but the API cannot select them (deviation 66).

How: the API sets a control group from the current selection only (ActionUI.control_group), and
the one selection it offers that fits is "all army" (select_army, the F2 key). So, when new army
units have appeared, in ONE request (one game loop, so the human cannot act in between):

  1. Set `temp_group` (9) to the human's selection   (save it)
  2. select_army
  3. Set `group` (1)                                  (all army, replaces what group 1 had)
  4. Recall `temp_group`                              (give the selection back)

Spike 2026-11-22 (unattended, runs/spike-group-fl-*): this works only with a feature-layer
interface on the bot's connection (raw only: every UI action returns Error and ui_data is empty);
group 1 then held the 4 marines, later 6 with 2 marauders, and the stand-in selection (an SCV)
was selected again afterwards. The runner turns the feature layer on when auto_group is enabled.

Not done when the selection cannot be saved and given back: nothing selected (step 4 would select
whatever `temp_group` held before) or a unit that is not ours (an enemy cannot go into a group).
At most once per `min_interval_s`. Only with the master switch on, like everything that acts.
"""

from __future__ import annotations

from copilot.config import AutoGroupConfig
from copilot.lease.models import GroupAction
from copilot.snapshot import NON_ARMY_TYPES, Snapshot

PLAYER_SELF = 1  # UnitInfo.player_relative


class AutoGroup:
    id = "auto_group"

    def __init__(self, cfg: AutoGroupConfig) -> None:
        self.cfg = cfg
        self.enabled = cfg.enabled
        # The feature layer is only there when the game started with auto_group enabled.
        self.available = cfg.enabled
        self.known: set[int] = set()
        self.pending = False
        self._last = float("-inf")
        self.done = 0
        self.skipped: dict[str, int] = {}

    def army(self, snap: Snapshot) -> set[int]:
        return {
            u.tag
            for u in snap.own.values()
            if not u.is_structure and u.type_name not in NON_ARMY_TYPES and snap.alive(u.tag)
        }

    def step(self, snap: Snapshot) -> tuple[list[GroupAction], dict[str, object] | None]:
        """The UI actions to send this step (empty: none), and a telemetry record when sent."""
        army = self.army(snap)
        new = army - self.known
        self.known = army
        if new:
            self.pending = True
        if not self.pending or not army:
            return [], None
        if snap.time - self._last < self.cfg.min_interval_s:
            return [], None
        reason = self._unsafe(snap)
        if reason is not None:
            self.skipped[reason] = self.skipped.get(reason, 0) + 1
            return [], None
        self.pending = False
        self._last = snap.time
        self.done += 1
        actions = [
            GroupAction("set", self.cfg.temp_group),
            GroupAction("select_army"),
            GroupAction("set", self.cfg.group),
            GroupAction("recall", self.cfg.temp_group),
        ]
        record: dict[str, object] = {
            "army": len(army),
            "new": len(new),
            "group_before": snap.ui_groups.get(self.cfg.group, 0),
            "selected": len(snap.selection),
        }
        return actions, record

    @staticmethod
    def _unsafe(snap: Snapshot) -> str | None:
        if not snap.selection:
            return "nothing selected"
        if any(owner != PLAYER_SELF for owner in snap.selection):
            return "not our unit selected"
        return None
