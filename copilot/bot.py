"""CopilotBot(BotAI): builds the Snapshot, runs the pipeline, draws the overlay (section 3).

Nothing here decides anything; copilot/pipeline.py does. A scenario (scenarios/) can hook in to
lay out a test fight: its on_step runs before the pipeline and is not counted in on_step time.
"""

from __future__ import annotations

import time
from typing import Protocol

from sc2.bot_ai import BotAI
from sc2.data import Result

from copilot.config import Config
from copilot.lease.ledger import BurnySink
from copilot.overlay.draw import draw
from copilot.pipeline import Copilot
from copilot.snapshot import GridTerrain, SnapshotBuilder
from copilot.telemetry.log import NullTelemetry, Telemetry


class ScenarioHooks(Protocol):
    async def on_start(self, bot: CopilotBot) -> None: ...

    async def on_step(self, bot: CopilotBot) -> None: ...


class CopilotBot(BotAI):
    # burnysc2 7.3 copies this onto the client once, before join_game (deviation 2), so it must
    # be set on the class; the bot's raw commands then leave the human's selection alone.
    raw_affects_selection = False

    def __init__(
        self,
        cfg: Config,
        telemetry: Telemetry | None = None,
        scenario: ScenarioHooks | None = None,
    ) -> None:
        super().__init__()
        self.cfg = cfg
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.scenario = scenario
        self.sink = BurnySink(self)
        self.copilot = Copilot(cfg, self.sink, self.telemetry)
        self._builder = SnapshotBuilder()
        self._terrain = GridTerrain(self)
        self.result: Result | None = None
        self.steps = 0

    async def on_start(self) -> None:
        self.client.game_step = self.cfg.game.game_step
        self.telemetry.emit(
            "start",
            map=self.game_info.map_name,
            player_id=self.player_id,
            base_build=self.base_build,
            game_step=self.client.game_step,
            raw_affects_selection=self.client.raw_affects_selection,
            realtime=self.realtime,
        )
        if self.scenario is not None:
            await self.scenario.on_start(self)

    async def on_step(self, iteration: int) -> None:
        self.steps += 1
        if self.scenario is not None:
            await self.scenario.on_step(self)
        started = time.perf_counter()
        snap = self._builder.take(self, iteration, self._terrain)
        self.sink.begin_frame()
        self.copilot.step(snap)
        if self.cfg.overlay.enabled:
            draw(self.client, snap, self.copilot, self.cfg.overlay)
        self.copilot.record_step_ms((time.perf_counter() - started) * 1000, snap.loop)

    async def on_end(self, game_result: Result) -> None:
        self.result = game_result
        self.telemetry.emit(
            "end", result=game_result.name, game_time=round(self.time, 2), steps=self.steps
        )
