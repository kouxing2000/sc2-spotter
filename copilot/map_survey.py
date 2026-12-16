"""`copilot maps survey`: each installed map's terrain read from the game, for choosing the maps
you can play alone against two or three computers (Steven, 2026-12-15, his words in
copilot/map_terrain.py: a choke to hold, rocks in the way, or an island; deviation 315).

One SC2 for all the maps (burnysc2's run_multiple_games), a game each against a Very Easy
computer: at its first step the bot writes what game_info and the first observation give
(`dump`): the pathing grid, the placement grid, the terrain height, every start location (ours
and the others: burnysc2 lists the others whoever plays there), the expansions, the destructible
rocks (position, radius) and the mineral fields (a wall of small ones blocks a path as rocks do),
and leaves. runs/map-survey/<map>.json. copilot/map_terrain.py measures them (no SC2), and
config/map_terrain.yaml keeps the result the copilot uses.

A tool, not a test: it plays no copilot (no CommandLedger, nothing sent) and only under the
machine's game lock (copilot/game_lock.py), as any other game.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sc2.bot_ai import BotAI

SURVEY_DIR = "map-survey"  # under runs/
LIMIT_S = 30  # game seconds: a map that never reaches its first step is ended


def grid(pixels: Any) -> dict[str, Any]:
    """A PixelMap as {"w", "h", "cells"}: one byte a cell, row y from the bottom, base64."""
    import numpy as np

    data = np.asarray(pixels.data_numpy)
    return {
        "w": int(data.shape[1]),
        "h": int(data.shape[0]),
        "cells": base64.b64encode(data.astype(np.uint8).tobytes()).decode("ascii"),
    }


def point(p: Any) -> list[float]:
    return [round(float(p.x), 2), round(float(p.y), 2)]


class SurveyBot(BotAI):
    """Writes the map's terrain at its first step, then leaves."""

    def __init__(self, name: str, out: Path) -> None:
        super().__init__()
        self.map_name = name
        self.out = out
        self.written = False

    def dump(self) -> dict[str, Any]:
        info = self.game_info
        area = info.playable_area
        expansions: list[Any] = list(self.expansion_locations_list)
        return {
            "map": self.map_name,
            "size": [int(info.map_size.width), int(info.map_size.height)],
            "playable": [int(area.x), int(area.y), int(area.width), int(area.height)],
            "pathing": grid(info.pathing_grid),
            "placement": grid(info.placement_grid),
            "height": grid(info.terrain_height),
            "start": point(self.start_location),
            "others": [point(p) for p in self.enemy_start_locations],
            "expansions": [point(e) for e in expansions],
            "rocks": [
                {
                    "name": u.type_id.name,
                    "at": point(u.position),
                    "radius": round(float(u.radius), 2),
                    "footprint": round(float(getattr(u, "footprint_radius", 0.0) or 0.0), 2),
                }
                for u in self.destructables
            ],
            "minerals": [
                {"at": point(u.position), "contents": int(u.mineral_contents)}
                for u in self.mineral_field
            ],
        }

    async def on_step(self, iteration: int) -> None:
        if not self.written:
            self.written = True
            self.out.write_text(json.dumps(self.dump()), encoding="utf-8")
            await self.client.leave()


def survey(names: Sequence[str], out_dir: Path, slots: int) -> list[Path]:
    """One dump per map, all in one SC2 under the game lock; the files written."""
    from sc2 import maps
    from sc2.data import Difficulty, Race
    from sc2.main import GameMatch, run_multiple_games
    from sc2.player import Bot, Computer

    from copilot import compat
    from copilot.game_lock import game_lock

    compat.install()  # ids newer than burnysc2's (deviation 107): a 2v2 map's tower dummy, 2009
    out_dir.mkdir(parents=True, exist_ok=True)
    matches = [
        GameMatch(
            maps.get(name),
            [
                Bot(Race.Protoss, SurveyBot(name, out_dir / f"{name}.json")),
                Computer(Race.Terran, Difficulty.VeryEasy),
            ],
            realtime=False,
            game_time_limit=LIMIT_S,
        )
        for name in names
    ]
    with game_lock(exclusive=False, slots=slots):
        run_multiple_games(matches)
    return [out_dir / f"{name}.json" for name in names if (out_dir / f"{name}.json").exists()]
