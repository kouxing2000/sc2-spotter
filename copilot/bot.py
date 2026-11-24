"""CopilotBot(BotAI): builds the Snapshot, runs the pipeline, draws the overlay (section 3).

Nothing here decides anything; copilot/pipeline.py does. A scenario (scenarios/) can hook in to
lay out a test fight: its on_step runs before the pipeline and is not counted in on_step time.
"""

from __future__ import annotations

import time
from typing import Protocol

from sc2.bot_ai import BotAI
from sc2.data import Result

from copilot import compat
from copilot.coach.facts import read_game_facts
from copilot.coach.voice import Voice
from copilot.config import Config
from copilot.control.hotkeys import HotkeyListener
from copilot.lease.ledger import BurnySink
from copilot.macro.auto_supply import AutoSupply
from copilot.micro.geometry import add, normalize, scale, sub
from copilot.overlay.draw import draw
from copilot.pipeline import Copilot
from copilot.snapshot import BaseInfo, GridTerrain, Point, SnapshotBuilder
from copilot.telemetry.log import NullTelemetry, Telemetry

# Where to look for a depot spot when the nearest one is reserved for an SCV on its way.
PLACEMENT_TRIES = ((0.0, 0.0), (4.0, 0.0), (0.0, 4.0), (-4.0, 0.0), (0.0, -4.0), (4.0, 4.0))


class ScenarioHooks(Protocol):
    """A scenario may also set `micro_only = True`: the copilot runs only its micro behaviors
    (no macro, a silent coach), e.g. to test blink_back as Protoss before Protoss is supported."""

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
        interactive: bool = False,
    ) -> None:
        """`interactive`: a human plays (play, the drill): voice and hotkeys are on."""
        super().__init__()
        compat.install()  # ids newer than burnysc2's enums do not stop the game (deviation 77)
        self.interactive = interactive
        self.hotkeys: HotkeyListener | None = None
        self.cfg = cfg
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.scenario = scenario
        self.sink = BurnySink(self)
        micro_only = bool(getattr(scenario, "micro_only", False))
        errors = cfg.game.behavior_errors  # play: isolate a behavior's error when a person plays
        isolate = errors == "isolate" or (errors == "play" and interactive)
        self.copilot = Copilot(
            cfg, self.sink, self.telemetry, micro_only=micro_only, isolate_errors=isolate
        )
        self._builder = SnapshotBuilder()
        self._builder.non_army = self.copilot.non_army  # the race's (RaceProfile.non_army)
        self._builder.enemy_non_army = self.copilot.enemy_non_army
        self._terrain = GridTerrain(self)
        self.result: Result | None = None
        self.steps = 0

    async def on_start(self) -> None:
        self.client.game_step = self.cfg.game.game_step
        self._builder.base = self._base_info()
        self.telemetry.emit(
            "start",
            map=self.game_info.map_name,
            player_id=self.player_id,
            base_build=self.base_build,
            game_step=self.client.game_step,
            raw_affects_selection=self.client.raw_affects_selection,
            realtime=self.realtime,
        )
        coach = self.copilot.coach
        facts = read_game_facts(self, coach.wanted_units(), coach.wanted_upgrades())
        coach.set_facts(facts)
        self.telemetry.emit(
            "game_facts",
            creation=dict(facts.creation),
            research=dict(facts.research),
            costs={k: list(v) for k, v in facts.costs.items()},
        )
        if self.interactive:
            if self.cfg.voice.enabled:
                # game seconds: the queue's gaps and ages follow the game (pauses included)
                self.copilot.speaker = Voice(self.cfg.voice, clock=lambda: self.time)
            if self.cfg.hotkeys.enabled:
                self.hotkeys = HotkeyListener(self.cfg.hotkeys)
                for problem in self.hotkeys.start():
                    print(f"[copilot] {problem}", flush=True)
                    self.telemetry.emit("hotkeys_problem", problem=problem)
                self.telemetry.emit("hotkeys", bindings=self.hotkeys.bindings)
        if self.scenario is not None:
            await self.scenario.on_start(self)

    async def on_step(self, iteration: int) -> None:
        self.steps += 1
        if self.scenario is not None:
            await self.scenario.on_step(self)
        started = time.perf_counter()
        snap = self._builder.take(self, iteration, self._terrain)
        for kind, ids in compat.drain_unknown().items():  # each id once, id only
            self.telemetry.emit("unknown_ids", loop=snap.loop, kind=kind, ids=ids)
        self.sink.begin_frame()
        pressed = self.hotkeys.drain() if self.hotkeys is not None else []
        self.copilot.step(snap, pressed)
        if self.cfg.overlay.enabled:
            draw(self.client, snap, self.copilot, self.cfg.overlay)
        self.copilot.record_step_ms((time.perf_counter() - started) * 1000, snap.loop)
        # Awaited requests, outside the timed pipeline and only when something is queued.
        await self.sink.flush()
        await self._answer_placement()
        await self._answer_queries()
        await self._send_chat()

    def _base_info(self) -> BaseInfo:
        start = self.start_location
        ramp: Point | None = None
        try:
            top = self.main_base_ramp.top_center
            ramp = (top.x, top.y)
        except Exception:  # some maps have no ramp burnysc2 can find
            ramp = None
        fields = [m.position for m in self.mineral_field if m.distance_to(start) < 12]
        minerals = (
            (sum(p.x for p in fields) / len(fields), sum(p.y for p in fields) / len(fields))
            if fields
            else None
        )
        return BaseInfo((start.x, start.y), ramp, minerals)

    def depot_search_point(self, supply: AutoSupply) -> Point:
        """Where to look for a depot spot: `base_offset` from the start location, away from the
        mineral line and the ramp (Steven: in the main, away from the ramp)."""
        base = self._builder.base
        if base is None:
            return (self.start_location.x, self.start_location.y)
        away = (0.0, 0.0)
        for p in (base.minerals, base.ramp):
            if p is not None:
                away = add(away, normalize(sub(base.start, p)) or (0.0, 0.0))
        direction = normalize(away)
        if direction is None:
            center = self.game_info.map_center
            direction = normalize(sub((center.x, center.y), base.start)) or (1.0, 0.0)
        return add(base.start, scale(direction, supply.supply.base_offset))

    async def _answer_placement(self) -> None:
        supply = self.copilot.behaviors.get("auto_supply")
        if not isinstance(supply, AutoSupply) or not supply.placement_wanted:
            return
        if supply.placement is not None:
            return
        from sc2.ids.unit_typeid import UnitTypeId
        from sc2.position import Point2

        near = self.depot_search_point(supply)
        started = time.perf_counter()
        reserved = supply.reserved()  # depots ordered but not started yet
        size = supply.race.supply_footprint  # a depot is 2x2
        spot = None
        for dx, dy in PLACEMENT_TRIES:
            found = await self.find_placement(
                UnitTypeId[supply.race.supply_item],
                near=Point2((near[0] + dx, near[1] + dy)),
                max_distance=supply.supply.placement_distance,
                random_alternative=False,
                placement_step=2,
            )
            if found is not None and all(
                abs(found.x - r[0]) >= size or abs(found.y - r[1]) >= size for r in reserved
            ):
                spot = found
                break
        supply.placement = (spot.x, spot.y) if spot is not None else None
        supply.placement_wanted = False
        self.telemetry.emit(
            "placement",
            loop=self.state.game_loop,
            near=near,
            spot=supply.placement,
            ms=round((time.perf_counter() - started) * 1000, 2),
        )

    async def _send_chat(self) -> None:
        """The coach's Chinese build steps to the game chat (coach.chat_next; the on-screen
        line can only be ASCII, S4). Team channel: only our side sees it."""
        for line in self.copilot.drain_chat():
            await self.chat_send(line, team_only=True)

    async def _answer_queries(self) -> None:
        """Race hook (docs/progress.md, "Per-race files"): a behavior, or the coach, with an
        async `bot_query(bot)` method gets the bot once per step, after the pipeline and outside
        its timing, for awaited read-only requests it needs (e.g. `get_available_abilities`: a
        warpgate's cooldown). It must return at once when it has nothing to ask, and never
        command (rule 4; tests/test_rules_static.py greps copilot/races/ too)."""
        for target in (*self.copilot.behaviors.values(), self.copilot.coach):
            query = getattr(target, "bot_query", None)
            if query is not None:
                await query(self)

    def close(self) -> None:
        """Stop the hotkey threads and any voice line; safe to call more than once."""
        if self.hotkeys is not None:
            self.hotkeys.shutdown()
            self.hotkeys = None
        self.copilot.speaker.close()

    async def on_end(self, game_result: Result) -> None:
        self.result = game_result
        self.close()
        self.telemetry.emit(
            "end", result=game_result.name, game_time=round(self.time, 2), steps=self.steps
        )
