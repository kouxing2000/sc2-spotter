"""CopilotBot(BotAI): builds the Snapshot, runs the pipeline, draws the overlay (section 3).

Nothing here decides anything; copilot/pipeline.py does. A scenario (scenarios/) can hook in to
lay out a test fight: its on_step runs before the pipeline and is not counted in on_step time.

`game.race: random`: the game is created with Race.Random, so the race is not known until SC2
starts it. Until then `copilot` is a placeholder that plays nothing (micro only, a silent coach,
never stepped); on_start replaces it, first thing, with the copilot of the race SC2 gave.
"""

from __future__ import annotations

import gc
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Protocol

from sc2.bot_ai import BotAI
from sc2.data import Attribute, Result
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2
from sc2.protocol import ConnectionAlreadyClosedError

from copilot import compat, wall_limit
from copilot.coach.facts import read_game_facts, unit_values
from copilot.coach.plan import read_map_points
from copilot.coach.voice import Voice, for_language
from copilot.config import RACE_NAMES, RANDOM, Config
from copilot.control.hotkeys import HotkeyListener
from copilot.lease.ledger import BurnySink, restore_for
from copilot.macro import placement
from copilot.macro.auto_supply import AutoSupply
from copilot.map_terrain import open_for_alone
from copilot.overlay.draw import draw
from copilot.pipeline import Copilot
from copilot.races import assigned
from copilot.snapshot import BaseInfo, GridTerrain, ObservedError, Point, SnapshotBuilder
from copilot.telemetry.log import NullTelemetry, Telemetry
from copilot.telemetry.runlog import RUN_LOG

ALLY = 2  # Unit.alliance of an ally (copilot.teams.ALLY)
MATE_LINE_AT = (0.005, 0.60)  # the teammate's status line on the screen (fractions)
# what burnysc2 raises when the connection to SC2 has closed: its own on a receive, aiohttp's
# ClientConnectionResetError (a ConnectionResetError) on a send (runs/20261216-104423)
CONNECTION_CLOSED = (ConnectionAlreadyClosedError, ConnectionError)


class RestartGame(BaseException):
    """!restart (deviation 347): raised from on_step, it ends burnysc2's loop for this game
    (_play_game_ai) and copilot/runner.py starts the game again. A BaseException: burnysc2's
    `except Exception` around on_step (run_bot_iteration) would log it with a traceback."""


class ConnectionLost(BaseException):
    """The connection to SC2 closed during a step (its menu Restart, or SC2 gone): past
    burnysc2's `except Exception` as RestartGame, so its traceback is not logged; the runner
    looks whether SC2 still runs and says which (deviation 347). The error is its __cause__."""


if TYPE_CHECKING:
    from sc2.unit_command import UnitCommand

    from copilot.start_pins import Pins
    from copilot.teammate.teammate import Teammate


class ScenarioHooks(Protocol):
    """A scenario may also set `micro_only = True`: the copilot runs only its micro behaviors
    (no macro, a silent coach), e.g. to test blink_back as Protoss before Protoss is supported;
    `reinforce = True`: the Computer's reinforcements work (copilot/reinforce.py), as in a
    game a person plays (scenario reinforce); `new_game_restarts`: the numbers of the restarts
    (1 the first) that skip RequestRestartGame and take the runner's fallback, a new game on the
    same SC2 (scenario restart; deviation 347)."""

    async def on_start(self, bot: CopilotBot) -> None: ...

    async def on_step(self, bot: CopilotBot) -> None: ...


class CopilotBot(BotAI):
    # burnysc2 7.3 copies this onto the client once, before join_game (deviation 2; it reads
    # the instance, which __init__ sets): off, the bot's raw commands leave the human's
    # selection alone. On only for auto_group's buildings (spike S9; the sink then wraps every
    # step's commands to give the selection back: ledger SelectionWrap).
    raw_affects_selection = False

    def __init__(
        self,
        cfg: Config,
        telemetry: Telemetry | None = None,
        scenario: ScenarioHooks | None = None,
        interactive: bool = False,
        restartable: bool = False,
    ) -> None:
        """`interactive`: a human plays (play, the drill): voice and hotkeys are on.
        `restartable`: `!restart` works (the runner can play the game again on this SC2:
        copilot play, the start window's games, scenario restart; deviation 347)."""
        super().__init__()
        compat.install()  # ids newer than burnysc2's enums do not stop the game (deviation 77)
        self.interactive = interactive
        self.restartable = restartable
        # perf_counter: when !restart ended this game (RestartGame), and this bot's first step
        # (the runner times a restart from the one to the other's)
        self.restart_asked_at: float | None = None
        self.first_step_at: float | None = None
        # a team game's start locations, pinned at launch (the runner sets them; deviation 359)
        self.start_pins: Pins | None = None
        # the enemies the Computer's reinforcements go to (on_start: enemy_players)
        self._reinforce_enemies: dict[int, tuple[Point | None, str]] = {}
        self.hotkeys: HotkeyListener | None = None
        self.cfg = cfg
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.scenario = scenario
        group = cfg.auto_group
        wrap = group.temp_group if group.wraps_selection else None
        self.raw_affects_selection = wrap is not None
        self.sink = BurnySink(self, wrap_group=wrap)
        # the 2v2 teammate (player 2, game.allies[0].controller teammate; copilot/teammate/):
        # its own ledger and sink, run after the pipeline each step
        self.teammate: Teammate | None = None
        self._mate_sink: BurnySink | None = None
        if cfg.game.has_teammate:
            from copilot.teammate.teammate import Teammate

            self._mate_sink = BurnySink(self, ally=True)
            self.teammate = Teammate(cfg, self._mate_sink, emit=self.telemetry.emit)
        self._micro_only = bool(getattr(scenario, "micro_only", False))
        errors = cfg.game.behavior_errors  # play: isolate a behavior's error when a person plays
        self._isolate = errors == "isolate" or (errors == "play" and interactive)
        self.requested_race = cfg.game.race  # random: on_start takes the race SC2 gave
        self._builder = SnapshotBuilder()
        # random: a copilot for each race SC2 may give, made now, before SC2 starts (about
        # 0.2 s each: loading builds, behaviors), so on_start only picks one and a race that
        # cannot be set up fails here; until then `copilot` is the placeholder
        self._ready: dict[str, tuple[Config, Copilot]] = {}
        if cfg.game.race == RANDOM:
            for race in RACE_NAMES:
                race_cfg = assigned(cfg, race)
                self._ready[race] = (race_cfg, self._new_copilot(race_cfg))
        self._use(self._new_copilot(cfg, placeholder=cfg.game.race == RANDOM))
        self._terrain = GridTerrain(self)
        self.result: Result | None = None
        self.steps = 0
        self.wall_capped = False  # left the game: the test's wall-clock limit (wall_limit.py)
        # SC2's answer to the last step's actions: the ones it refused (see _do_actions)
        self._refused: list[ObservedError] = []

    def _new_copilot(self, cfg: Config, placeholder: bool = False) -> Copilot:
        return Copilot(
            cfg,
            self.sink,
            self.telemetry,
            micro_only=self._micro_only or placeholder,
            isolate_errors=self._isolate,
        )

    def _use(self, copilot: Copilot) -> None:
        self.copilot = copilot
        copilot.auto_group.wrapped = self.sink.wrapped  # for the game's summary
        self._builder.non_army = copilot.non_army  # the race's (RaceProfile.non_army)
        self._builder.enemy_non_army = copilot.enemy_non_army

    def take_assigned_race(self) -> None:
        """game.race random: the copilot of the race SC2 gave (burnysc2 sets `self.race` from
        game_info before on_start, never Race.Random), with that race's config and the
        matchup's build for it (copilot.races.assigned). on_start calls it before anything."""
        race = self.race.name.lower() if self.race is not None else ""
        if race not in self._ready:
            raise RuntimeError(f"game.race random: SC2 gave the spotter race {self.race!r}")
        self.cfg, copilot = self._ready.pop(race)
        self._ready.clear()  # the other races' copilots are not needed
        self._use(copilot)
        build = self.copilot.coach.build_summary()
        key = build["key"] if build else None
        print(f"[copilot] random race: SC2 gave you {race}; build: {key or 'none'}", flush=True)
        self.telemetry.emit("race_assigned", requested=RANDOM, race=race, build=key)

    async def on_start(self) -> None:
        if self.requested_race == RANDOM:
            self.take_assigned_race()
        if self.start_pins is not None:  # a team game: only the enemies' starts (deviation 359)
            from copilot.teams import keep_enemy_starts

            keep_enemy_starts(self, self.start_pins.enemies())
        self.client.game_step = self.cfg.game.game_step
        self._builder.base = self._base_info()
        self.telemetry.emit(
            "start",
            race=self.cfg.game.race,
            map=self.game_info.map_name,
            player_id=self.player_id,
            base_build=self.base_build,
            game_step=self.client.game_step,
            raw_affects_selection=self.client.raw_affects_selection,
            realtime=self.realtime,
        )
        coach = self.copilot.coach
        # every machine too: auto_repair waits for gas to repair one that cost gas (test audit)
        machines = {
            UnitTypeId(i).name
            for i, data in self.game_data.units.items()
            if i in UnitTypeId._value2member_map_ and Attribute.Mechanical in data.attributes
        }
        facts = read_game_facts(self, coach.wanted_units() | machines, coach.wanted_upgrades())
        facts = replace(facts, values=unit_values(self))  # auto_join weighs fights with them
        self.copilot.set_facts(facts)  # the pipeline holds it: the behaviors and the coach
        try:  # the build plan's targets on this map (deviation 178)
            coach.set_map(read_map_points(self))
        except Exception as error:  # an odd map: the plan is said, nothing marked
            print(f"[copilot] plan targets: {error}", flush=True)
        self.telemetry.emit(
            "plan_targets", points={k: list(v) for k, v in coach.map_points.items()}
        )
        coach.open_map_now = open_for_alone(self.cfg.game.mode, self.cfg.game.map)  # dev. 315
        self.telemetry.emit(
            "game_facts",
            creation=dict(facts.creation),
            research=dict(facts.research),
            costs={k: list(v) for k, v in facts.costs.items()},
        )
        if self.interactive:
            if self.cfg.voice.enabled:
                # game seconds: the queue's gaps and ages follow the game (pauses included)
                # game.language en: the English voice (main.py checked it is installed)
                voice = for_language(self.cfg.voice, self.cfg.game.language)
                self.copilot.speaker = Voice(voice, clock=lambda: self.time)
            if self.cfg.hotkeys.enabled:
                self.hotkeys = HotkeyListener(self.cfg.hotkeys)
                for problem in self.hotkeys.start():
                    print(f"[copilot] {problem}", flush=True)
                    self.telemetry.emit("hotkeys_problem", problem=problem)
                self.telemetry.emit("hotkeys", bindings=self.hotkeys.bindings)
        # reinforcements for the Computer: a person's game only, or a scenario that tests them
        # (deviation 264); never autotest, simtest or the suite
        self.copilot.reinforce.allowed = self.interactive or bool(
            getattr(self.scenario, "reinforce", False)
        )
        # who gets them: every enemy (a team game's too, deviation 368), never an ally
        self._reinforce_enemies = self.enemy_players()
        self.copilot.reinforce.set_enemies(self._reinforce_enemies)
        self.copilot.controls.restart_allowed = self.restartable  # !restart (deviation 347)
        if self.scenario is not None:
            await self.scenario.on_start(self)
        # Everything loaded so far (game data, config, builds) lives for the whole game: out of
        # the garbage collector's full passes, which otherwise walk it all again every few
        # seconds inside a step (deviation 85: the 30-50 ms single steps in Steven's game).
        gc.collect()
        gc.freeze()

    async def on_step(self, iteration: int) -> None:
        """!restart typed last step: RestartGame, before anything of this step. The connection
        to SC2 closed during the step: ConnectionLost (deviation 347)."""
        if self.copilot.controls.restart_wanted:
            self.restart_asked_at = time.perf_counter()
            raise RestartGame
        try:
            await self._step(iteration)
        except CONNECTION_CLOSED as e:
            raise ConnectionLost(f"{type(e).__name__}: {e}") from e

    async def _step(self, iteration: int) -> None:
        self.steps += 1
        if self.first_step_at is None:
            self.first_step_at = time.perf_counter()
        RUN_LOG.game_time = self.time  # copilot.log's lines carry the game time
        if not self.interactive and wall_limit.over():  # Steven: no test longer than 3 min
            if not self.wall_capped:
                self.wall_capped = True
                text = wall_limit.over_text()
                print(f"[copilot] {text}", flush=True)
                self.telemetry.emit("wall_limit", loop=self.state.game_loop, text=text)
                await self.client.leave()
                self._left_game()
            return
        if self.scenario is not None:
            hooked = time.perf_counter()
            await self.scenario.on_step(self)  # a scenario's or the simulated player's part
            self.copilot.add_part_ms("scenario", hooked)
            if not self.client.in_game:
                # the scenario left the game in its hook (its end): the copilot's half of the
                # step would send to a game already left (scenario zerg_macro, 2026-11-25:
                # auto_creep's tumor query, "A game has not been started yet"), as the wall
                # limit's leave above
                self._left_game()
                return
        started = time.perf_counter()
        refused, self._refused = self._refused, []
        if self.teammate is not None:  # its units' commands are its own (copilot/teammate/)
            self._builder.foreign_tags = frozenset(
                u.tag for u in self.all_units if u.alliance == ALLY
            )
        snap = self._builder.take(self, iteration, self._terrain, refused)
        self.copilot.add_part_ms("snapshot", started)
        for lap, ms in self._builder.laps.items():  # its sections, totals so far
            self.copilot.part_ms[f"snapshot:{lap}"] = ms
        for kind, ids in compat.drain_unknown().items():  # each id once, id only
            extra: dict[str, Any] = {}
            if kind == "unit":  # the game's own name, when its data has the type (deviation 107)
                data = self.game_data.units
                extra["names"] = {str(i): data[i].name for i in ids if i in data}
            self.telemetry.emit("unknown_ids", loop=snap.loop, kind=kind, ids=ids, **extra)
        self.sink.begin_frame(restore_for(snap.selection, snap.selected_other))
        if self.enemy_race is not None:  # random: burnysc2 has it once an enemy is seen
            self.copilot.reinforce.enemy_race = self.enemy_race.name.lower()
        self._find_enemy_races()
        pressed = self.hotkeys.drain() if self.hotkeys is not None else []
        self.copilot.step(snap, pressed)
        if self.teammate is not None and self._mate_sink is not None:
            mate = time.perf_counter()
            self._mate_sink.begin_frame()
            self.teammate.step(self)
            self.copilot.add_part_ms("teammate", mate)
        if self.cfg.overlay.enabled:
            drawn = time.perf_counter()
            draw(self.client, snap, self.copilot, self.cfg.overlay)
            if self.teammate is not None:  # its line, ASCII (S4)
                mate_cfg = self.cfg.teammate
                self.client.debug_text_screen(
                    self.teammate.status_text(),
                    MATE_LINE_AT,
                    color=mate_cfg.color,
                    size=self.cfg.overlay.label_size,
                )
            self.copilot.add_part_ms("overlay", drawn)
        self.copilot.record_step_ms((time.perf_counter() - started) * 1000, snap.loop)
        # Awaited requests, outside the timed pipeline and only when something is queued.
        # Their wall time goes to step_parts_ms too ("await:..."): a round trip to the game
        # each, not in on_step_ms
        awaits = [
            ("await:send", self.sink.flush),
            ("await:placement", self._answer_placement),
            ("await:queries", self._answer_queries),
            ("await:chat", self._send_chat),
            ("await:reinforce", self._send_reinforcements),
        ]
        if self.teammate is not None:
            awaits.append(("await:teammate", self._answer_teammate))
        for part, request in awaits:
            awaited = time.perf_counter()
            await request()
            self.copilot.add_part_ms(part, awaited)

    async def _answer_teammate(self) -> None:
        if self.teammate is not None:
            await self.teammate.answer(self)

    def _left_game(self) -> None:
        """After leaving the game in on_step: burnysc2's _after_step still runs, and when the
        overlay drew last step and not this one it sends a request to clear the drawing,
        which a game already left refuses, uncaught (zerg_cocontrol 2026-11-25: "Not in a
        game"). Nothing drawn is left to clear; queued debug draws and actions are dropped.
        """
        compat.clear_debug_draws(self.client)
        self.actions.clear()

    async def _do_actions(  # type: ignore[misc]  # burnysc2 marks it final
        self, actions: list[UnitCommand], prevent_double: bool = True
    ) -> Any:
        """burnysc2's own (after on_step), keeping SC2's answer to each action, which it drops.
        A command SC2 refuses on arrival never echoes and is not in the next observation's
        action_errors either; the ledger takes these as refused (deviation 84). Same filtering,
        combining and request as burnysc2. (Not every refusal shows here: zerg_build's larva
        morphs whose minerals the human spent in the same step were answered Success, then
        dropped silently; they stay "missing", named by behavior.)"""
        from sc2.action import combine_actions
        from sc2.data import ActionResult

        if not actions:
            return None
        if prevent_double:
            actions = list(filter(self.prevent_double_actions, actions))
        if self.sink.wraps:  # with the step's toggles and UI actions, selection given back
            raws, codes = await self.sink.send_wrapped(actions)
            results = [ActionResult(c) for c in codes]
        else:
            raws = list(combine_actions(actions))
            results = await self.client.actions(actions, return_successes=True)
        refused = []
        for raw, result in zip(raws, results, strict=False):
            if result == ActionResult.Success:
                continue
            refused.append(result)
            command = raw.unit_command
            for tag in command.unit_tags:
                error = ObservedError(tag, command.ability_id, result.name)
                if self.teammate is not None and self.teammate.owns(tag):
                    self.teammate.inbox.append(error)  # its own ledger's (copilot/teammate/)
                else:
                    self._refused.append(error)
        return refused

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

    # ------------------------------------------------------------ supply placement
    # copilot/macro/placement.py places; these are the bot's side of it, which the race hook
    # (ProtossSupply.find_spot) and scenarios (sandbox) call on the bot

    def depot_search_point(self, supply: AutoSupply) -> Point:
        """Where to look for a depot spot (placement.search_point)."""
        base = self._builder.base
        if base is None:  # before on_start
            return (self.start_location.x, self.start_location.y)
        center = self.game_info.map_center
        offset = supply.supply.base_offset
        return placement.search_point(base, (center.x, center.y), offset)

    async def _answer_placement(self) -> None:
        """auto_supply's spot, when it wants one (placement.answer_placement)."""
        await placement.answer_placement(self)

    async def default_supply_spot(self, supply: AutoSupply, near: Point) -> Point | None:
        """The shared placement (placement.default_supply_spot)."""
        return await placement.default_supply_spot(self, supply, near)

    async def _send_chat(self) -> None:
        """The copilot's lines to the game chat: the build steps (coach.chat_next), the lines
        the voice says that voice.chat sends (by default the build's steps and the plan's calls,
        deviation 344), !status and !help (the on-screen line can only be ASCII, S4). Team
        channel: only our side sees it."""
        for line in self.copilot.drain_chat():
            await self.chat_send(line, team_only=True)

    def enemy_players(self) -> dict[int, tuple[Point | None, str]]:
        """Each enemy's player id -> (its start, None when not known; its race, random while
        not known): a team game's from its pins (players past ours, deviation 359), a 1v1's the
        other player with the one enemy start; never us or an ally. Races: SC2's game info (a
        random Computer's comes from its units: _find_enemy_races)."""
        from sc2.data import Race

        def race(player: int) -> str:
            value = self.game_info.player_races.get(player, Race.Random.value)
            try:
                return Race(value).name.lower()
            except ValueError:
                return "random"

        pins = self.start_pins
        if pins is not None:
            return {p: (pins.players[p], race(p)) for p in sorted(pins.players) if p > pins.ours}
        allies, opponents = self.cfg.game.lineup()
        if not allies and len(opponents) == 1:  # a 1v1
            other = 2 if self.player_id == 1 else 1
            starts = list(self.enemy_start_locations)
            start = (float(starts[0].x), float(starts[0].y)) if len(starts) == 1 else None
            return {other: (start, race(other))}
        first = 2 + len(allies)  # [us, allies..., opponents...] (copilot.teams.player_list)
        return {p: (None, race(p)) for p in range(first, first + len(opponents))}

    def _find_enemy_races(self) -> None:
        """A random enemy's race, from the first unit or building of its seen (Unit.race: the
        game data's), for its reinforcements' mix. Nothing once every race is known."""
        reinforce = self.copilot.reinforce
        unknown = set(reinforce.unknown_races())
        if not unknown:
            return
        from sc2.data import Race

        for u in self.all_enemy_units:
            if u.owner_id not in unknown:
                continue
            try:
                found = Race(u.race)
            except Exception:  # a type burnysc2 has no data for (compat.py)
                continue
            if found in (Race.Terran, Race.Zerg, Race.Protoss):
                reinforce.set_race(u.owner_id, found.name.lower())
                unknown.discard(u.owner_id)
                if not unknown:
                    return

    async def _send_reinforcements(self) -> None:
        """The Computer's reinforcements the pipeline queued (copilot/reinforce.py, deviation
        264; team games, deviation 368): debug_create_unit for each spawn's enemy, at the spot
        it chose; never for us or an ally (only the ids enemy_players gave). Not the
        CommandLedger's: it orders nobody (the Computer's AI takes them, spike S11b)."""
        spawns = self.copilot.reinforce.drain()
        if not spawns:
            return
        for spawn in spawns:
            if spawn.player not in self._reinforce_enemies:
                print(f"[copilot] reinforce: player {spawn.player} is not an enemy", flush=True)
                continue
            at = Point2(spawn.at)
            orders = [
                (UnitTypeId[name], count, at, spawn.player)
                for name, count in spawn.units
                if name in UnitTypeId.__members__ and count > 0
            ]
            if orders:
                await self.client.debug_create_unit(orders)  # type: ignore[arg-type]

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

    def close(self, keep_voice: bool = False) -> None:
        """Stop the hotkey threads and any voice line; safe to call more than once.
        `keep_voice`: the line playing is let finish (its own process): "重新开始" as the
        game restarts, the menu Restart's line as SC2 closes (deviation 347)."""
        if self.hotkeys is not None:
            self.hotkeys.shutdown()
            self.hotkeys = None
        if not keep_voice:
            self.copilot.speaker.close()

    def connection_lost(self, text: str) -> None:
        """The connection closed while SC2 still runs (its menu Restart, deviation 347): the
        voice says why (menu_restart), an event says what the runner printed (`text`)."""
        self.copilot.speaker.say(self.copilot.messages.reminder("menu_restart"), urgent=True)
        loop = self.state.game_loop if self.steps else None
        self.telemetry.emit("connection_lost", loop=loop, sc2_running=True, text=text)

    def end_linger_s(self) -> float:
        """How long SC2 stays open after the game's result, its replay saved, before the runner
        leaves the game and quits SC2 (game.end_linger_s; Steven 2026-12-13, deviation 255; 60 s
        since deviation 364, copilot/runner.py Session._end): the game's own end screen and its
        score screen stay up. A person's game only (play, the sandbox, the drill), and only
        when SC2 gave the result: not a game left on an error (burnysc2 then calls on_end with
        Defeat, the game still on), the wall limit or !restart."""
        if not self.interactive or self.wall_capped or self.restart_asked_at is not None:
            return 0.0
        if not compat.game_results(getattr(self, "client", None)):
            return 0.0
        return self.cfg.game.end_linger_s

    async def on_end(self, game_result: Result) -> None:
        """burnysc2 calls it at the game's result; the runner at !restart (RestartGame, which
        burnysc2 does not end a game for): "重新开始" then plays on (close keep_voice). It
        returns at once: the runner saves the replay next, then waits `linger_s` (deviation
        364; until deviation 364 the wait was here, before the replay)."""
        self.result = game_result
        gc.unfreeze()  # the next game in this process (scenario --compare) frees this one's
        restarted = self.restart_asked_at is not None
        self.close(keep_voice=restarted)
        linger = self.end_linger_s()
        if self.teammate is not None:
            self.telemetry.emit("teammate_end", **self.teammate.summary())
        self.telemetry.emit(
            "end",
            result=game_result.name,
            game_time=round(self.time, 2),
            steps=self.steps,
            linger_s=linger,
            restarted=restarted,
        )
