"""Protoss auto_supply: the shared AutoSupply (copilot/macro/auto_supply.py), plus the opening
pylon gets its minerals first (Steven, 2026-11-23: "supply block should be avoided as much as
possible"; he left the trade-off to the copilot session: "you decide for me").

Why: the shared Budget holds the pylon's 100 only once it can be paid. In the opening a nexus
with chrono'd probes spends every 50 first, so the first pylon went down at about 17-19 s and
was done at about 37 s; supply sat at 15/15 from about 21 s (autotests 2026-11-23: 15.1-15.5 s
blocked, all of it the opening).

So in the opening (supply cap below auto_supply's late_from_cap) once supply left is at most
`save_supply_left` (2: the second probe is the one that waits) and a pylon is wanted but not
affordable yet, this behavior holds every mineral there is (up to the pylon's cost) in the
shared Budget: auto_worker, which runs after it, trains nothing until the pylon is paid. It also
asks the bot for the spot meanwhile, so the probe goes the step the money is there. After the
opening the shared rule (keep ahead of the supply rate) decides alone.
"""

from __future__ import annotations

from copilot.config import AutoSupplyConfig
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_supply import AutoSupply
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot


class ProtossSupply(AutoSupply):
    def __init__(self, cfg: AutoSupplyConfig, race: RaceProfile, save_supply_left: int) -> None:
        super().__init__(cfg, race)
        self.save_supply_left = save_supply_left  # 0: never save

    def saving(self, snap: Snapshot) -> bool:
        """The opening, supply nearly out, a pylon wanted and not affordable yet."""
        s = self.supply
        return (
            self.save_supply_left > 0
            and snap.supply_cap < s.late_from_cap
            and snap.supply_left <= self.save_supply_left
            and self.budget.left(snap, self.id)[0] < s.min_minerals
            and self.needed(snap)
        )

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        found = super().find_triggers(snap)
        if not found and self.saving(snap):
            have = max(0, min(snap.minerals, self.supply.min_minerals))
            self.budget.take(snap, self.id, have)  # nothing left for a probe this step
            if self.placement is None:
                self.placement_wanted = True  # the spot is ready when the money is
        return found
