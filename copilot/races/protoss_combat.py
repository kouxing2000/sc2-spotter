"""What a Protoss caster (auto_shield; a battery caster later) reads about a fight, from the
Snapshot alone: who was hit recently, and which enemies count.

These are shared now (code audit, 2026-11-26): `DamageWatch`, `enemy_army`, `own_army` and
`near` are copilot/micro/damage.py's, `WORKERS` the snapshot's. This module passes them on until
each race's code imports them from there (the second half of refactor batch 2): Protoss's own
files do (2026-11-27); Terran's terran_stim.py is moving.
"""

from __future__ import annotations

from copilot.micro.damage import DROP_EPS, DamageWatch, enemy_army, near, own_army
from copilot.snapshot import WORKERS

__all__ = ["DROP_EPS", "WORKERS", "DamageWatch", "enemy_army", "near", "own_army"]
