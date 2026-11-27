"""banelings_workers: the race's workers mining in its main, banelings rolling down the mineral
line (baneling_split for workers; Steven 2026-11-26, every race where it applies). One game per
command: `--race terran|zerg|protoss` (default terran). See scenarios/banelings.py."""

from __future__ import annotations

from copilot.config import Config
from scenarios import banelings


def run(
    cfg: Config,
    *,
    compare: bool,
    trials: int,
    race: str | None = None,
    gap: float | None = None,
    **_: object,
) -> int:
    return banelings.run(cfg, compare=compare, trials=trials, gap=gap, race=race, workers=True)
