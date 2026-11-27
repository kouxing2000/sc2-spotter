"""The Terran casts on the shared cast base (code audit, refactor batch 2, 2026-11-27): auto_mule,
auto_scan and auto_stim are CastBehaviors (copilot/micro/cast.py). `choose` says who casts what
this step, `why` gives the lease's reason, `sent` keeps each one's own bookkeeping, and `report`
keeps the summary line each had.

Two things stay as they were when they were MacroBase behaviors (no behavior change):
  - their leases are macro leases (`macro`). For a macro lease the lease manager does not refuse
    a rooted unit (a marine under a fungal growth still stims), and the orbital's leases (a
    MULE, a scan) count against `lease.macro_max_concurrent` as before. The other flags stay
    each one's own: `structures` (an orbital), `cast_lease` (a stim).
  - a cast is out the moment it is sent: a stim, a scan and a MULE have no cast time, so there
    is no order to wait for. `landed` is True: each lease is done the step after its command,
    as before (deviations 180-182). CastBehavior's wait for the cast's order (`cast_id`) is
    for casts with a cast time (a queen's transfusion).
"""

from __future__ import annotations

from copilot.micro.cast import CastBehavior
from copilot.snapshot import Snapshot, UnitView

__all__ = ["InstantCast"]


class InstantCast(CastBehavior):
    """A cast with no cast time, on a macro lease (module docstring)."""

    macro = True

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        return True  # out once sent: done the step after the command
