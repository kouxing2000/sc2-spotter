"""Launch a game with CopilotBot: preflight, run folder, telemetry, SC2 hosted, summary.

Run folder (section 10): `runs/<YYYYMMDD-HHMMSS>/` for `play`, `runs/scenario-<name>-<time>/`
for scenarios, each with events.jsonl, replay.SC2Replay, config.snapshot.yaml, summary.json
and copilot.log (the console's lines and every traceback: copilot/telemetry/runlog.py). Each
game also adds a line to runs/index.jsonl (`copilot runs`: copilot/telemetry/runs.py). As each
launch opens its first game's folder, before SC2 starts, old replays and map copies go from
runs/ (runs.prune; copilot/telemetry/prune.py, deviation 360), and test runs older than a week
whole, for at most half a second (deviation 361).

How SC2 opens (copilot/display.py): a person's game (`interactive`: play, the sandbox, the drill)
as game.display_mode says, on the monitor game.screen names (copilot/screens.py), and the
console says which, with the arguments sent; once SC2's window shows it is moved onto that
monitor (copilot/sc2_window.py: SC2 ignores the arguments in borderless). Every other game
windowed where SC2 keeps it.

Hosting (deviation 347; spike R1, docs/restart-spikes/README.md): the runner hosts SC2 itself,
as burnysc2's run_game does for one game (its _host_game: SC2 started, the game created and
joined, the bot's loop, the replay saved, left, SC2 quit), so that `!restart` (a request with
`restartable`: copilot play, the start window's games, scenario restart) can play the game again
on the same SC2: the game's replay and summary as at its end, then RequestRestartGame on the
same connection (or, when SC2 refuses it, the game left and a new one created and joined on the
same SC2), and a new CopilotBot with a run folder of its own. SC2 and its window stay; about
5 s on a 1v1 map. When the connection closes while SC2 still runs (its own menu's Restart,
which the copilot cannot follow), the game ends with one line that says so and points to
`!restart`, not a traceback; SC2 then closes as before.

The end (Session._end; deviation 364): the replay is saved the moment the result comes. A game a
person plays then has its summary printed and SC2 stays open game.end_linger_s (60 s): the
game's own end screen. Closing SC2 ends the wait at once, and so does leaving the game (its
score screen, which an API game does not draw: a black window; game.end_close_on_leave,
deviations 370, 371); after it the game is left and SC2 quit, quietly when he has left the game.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import time
import traceback
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot import compat, sc2_window, wall_limit
from copilot.bot import CONNECTION_CLOSED, ConnectionLost, CopilotBot, RestartGame, ScenarioHooks
from copilot.compat import display_mode, feature_layer_interface, game_results, on_launch
from copilot.config import REPO_ROOT, TEAM_SIDES, Config, dump_yaml, players_in
from copilot.display import for_game, screen_for_game
from copilot.exit_codes import EXIT_CONFIG_ERROR
from copilot.game_lock import game_lock
from copilot.no_sc2 import refuse_if_set
from copilot.preflight import require, team_map_file
from copilot.start_pins import Pins
from copilot.telemetry import prune
from copilot.telemetry.log import JsonlTelemetry
from copilot.telemetry.runlog import RUN_LOG
from copilot.telemetry.summary import format_summary

RUNS_DIR = REPO_ROOT / "runs"
RUN_FOLDER_LINE = "[copilot] run folder: "  # + the path; the window (copilot/gui.py) reads it
REPLAY_NAME = "replay.SC2Replay"
RESTARTED = "Restarted"  # a restarted game's result (summary.json, runs/index.jsonl)
# SC2's own menu Restart closes the connection while SC2 runs on (R1; Steven's
# runs/20261216-104423): the one line said instead of a traceback, the game's error
MENU_RESTART = "SC2's menu Restart can't be followed; type !restart in the game chat next time"
ENDED_MENU_RESTART = "menu_restart"  # summary.json `ended` (copilot/gui.py says it)


@dataclass(frozen=True)
class GameRequest:
    """One game to run: run_copilot_game's arguments, handed on as one (code audit, 2026-11-26:
    _run_locked took eight positional arguments). `restartable`: `!restart` plays it again on
    the same SC2 (deviation 347); unattended runs leave it off and ignore the word."""

    cfg: Config
    realtime: bool
    run_prefix: str = ""
    scenario: ScenarioHooks | None = None
    game_time_limit: int | None = None
    print_summary: bool = True
    interactive: bool = False
    random_seed: int | None = None
    restartable: bool = False


@dataclass
class GameOutcome:
    run_dir: Path
    result: str | None
    error: str | None
    steps: int
    game_seconds: float
    wall_seconds: float
    summary: dict[str, Any] = field(default_factory=dict)
    # the games this one came after by !restart, first first (the last game's outcome has them)
    earlier: list[GameOutcome] = field(default_factory=list)


def write_json(path: Path, data: Any) -> None:
    # Always UTF-8: this Windows defaults to cp1252 (S5's summary.json broke on Chinese text).
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )


def new_run_dir(prefix: str = "") -> Path:
    """runs/<prefix>-<time>; a second run in the same second gets -2, -3, ... (a game refused
    for the time limit right after the one that reached it)."""
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    base = RUNS_DIR / (f"{prefix}-{stamp}" if prefix else stamp)
    run_dir, n = base, 1
    while True:
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
            return run_dir
        except FileExistsError:
            n += 1
            run_dir = base.with_name(f"{base.name}-{n}")


def console_safe() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        # Piped output on Windows is cp1252: escape what it cannot encode instead of crashing.
        sys.stdout.reconfigure(errors="backslashreplace")


def run_copilot_game(
    cfg: Config,
    *,
    realtime: bool,
    run_prefix: str = "",
    scenario: ScenarioHooks | None = None,
    game_time_limit: int | None = None,
    print_summary: bool = True,
    interactive: bool = False,
    random_seed: int | None = None,
    restartable: bool = False,
) -> GameOutcome:
    """Preflight (exit code 3 when SC2 or the map is missing; 2 when the map does not fit
    game.mode: copilot/teams.py), the machine-wide game lock (copilot/game_lock.py), then one
    game against the configured Computers (1v1: the opponent; 2v2: an ally and two; 1v2, 1v3:
    two or three), and each game `!restart` starts after it when `restartable` (the last
    game's outcome, the others in its `earlier`)."""
    from copilot.teams import map_problem

    if players_in(cfg.game.mode) > 6:
        # 4v4: not played yet, whatever the map (deviation 357: 3v3 first)
        problem = map_problem(cfg.game.mode, cfg.game.map, None)
    else:
        report = require(cfg.game.map)
        problem = map_problem(
            cfg.game.mode,
            cfg.game.map,
            getattr(report, "map_path", None),
            teammate=cfg.game.has_teammate,
        )
    if problem is not None:
        print(f"[copilot] {problem}; not started", flush=True)
        raise SystemExit(EXIT_CONFIG_ERROR)
    refuse_if_set("the game")  # a test run, child processes too (copilot/no_sc2.py)
    console_safe()
    # GameLockHeld: no game slot free on this machine; SC2 is not started. A person's game or
    # a realtime one (it measures step time) runs alone; unattended fast tests share slots.
    exclusive = interactive or realtime
    request = GameRequest(
        cfg,
        realtime,
        run_prefix=run_prefix,
        scenario=scenario,
        game_time_limit=game_time_limit,
        print_summary=print_summary,
        interactive=interactive,
        random_seed=random_seed,
        restartable=restartable,
    )
    with game_lock(exclusive=exclusive, slots=cfg.limits.game_slots):
        return _run_locked(request)


@dataclass
class Game:
    """One game of a session: its run folder, log, telemetry and bot. A restarted game is a new
    one (R1: a new CopilotBot per game on the same client runs as in a first game)."""

    run_dir: Path
    telemetry: JsonlTelemetry
    bot: CopilotBot
    log_path: Path | None
    started: float  # perf_counter: wall_seconds counts from here
    # how it began after !restart: the previous game's folder, the method, the times (the
    # request: the previous bot's restart_asked_at)
    restart: dict[str, Any] | None = None
    asked_at: float | None = None
    replay_error: str | None = None  # the replay was asked for and not saved: why


class Session:
    """The games of one runner call on one SC2: the first, and each `!restart` starts. `game`
    is the one being played (None once finished); `done` the finished games' outcomes."""

    def __init__(self, request: GameRequest) -> None:
        self.request = request
        self.cfg = request.cfg
        self.done: list[GameOutcome] = []
        self.game: Game | None = None
        self.restarts = 0
        self.dropped: str | None = None  # MENU_RESTART when the connection closed, SC2 running
        self.pins: Pins | None = None  # a team game's start locations (deviation 359)

    # ------------------------------------------------------------ a game's folder

    def open_game(self) -> Game | None:
        """The next game's run folder, copilot.log, telemetry and bot; None when a test is out
        of time (wall_limit.py): its folder then holds only the summary that says so."""
        request, cfg = self.request, self.cfg
        run_dir = new_run_dir(request.run_prefix)
        if not request.interactive and wall_limit.over():  # a test out of time: no more games
            text = wall_limit.over_text()
            print(f"[copilot] {text}; not started", flush=True)
            stub: dict[str, Any] = {"error": text, "result": None, "steps": 0}
            write_json(run_dir / "summary.json", stub)
            self.done.append(GameOutcome(run_dir, None, text, 0, 0.0, 0.0, stub))
            return None
        (run_dir / "config.snapshot.yaml").write_text(dump_yaml(cfg), encoding="utf-8")
        log_path = RUN_LOG.open_run(run_dir, cfg.telemetry.log_level)  # None: not a command
        telemetry = JsonlTelemetry(run_dir / "events.jsonl")
        bot = CopilotBot(
            cfg,
            telemetry,
            request.scenario,
            interactive=request.interactive,
            restartable=request.restartable,
        )
        print(f"\n{RUN_FOLDER_LINE}{run_dir}", flush=True)
        if request.random_seed is not None:
            print(f"[copilot] SC2 seed {request.random_seed}", flush=True)
        self.game = Game(run_dir, telemetry, bot, log_path, time.perf_counter())
        return self.game

    def current(self) -> Game:
        if self.game is None:
            raise RuntimeError("no game is being played")
        return self.game

    def players(self) -> list[Any]:
        """[us, allies..., opponents...] for the game being played (copilot/teams.py)."""
        from copilot.teams import player_list

        return player_list(self.cfg.game, self.current().bot)

    def replay_path(self) -> str | None:
        if not self.cfg.game.save_replays:
            return None
        return str(self.current().run_dir / REPLAY_NAME)

    def finish(self, error: str | None) -> GameOutcome:
        """The game's summary: summary.json, its `summary` event, runs/index.jsonl, the printed
        summary; at its end, at !restart (result Restarted) and after an error alike."""
        game, cfg, request = self.current(), self.cfg, self.request
        bot, telemetry, run_dir = game.bot, game.telemetry, game.run_dir
        if bot.wall_capped:  # the limit is why (burnysc2 then says "Not in a game")
            error = wall_limit.over_text()
        restarted = bot.restart_asked_at is not None
        summary = bot.copilot.summary()
        result = RESTARTED if restarted else bot.result.name if bot.result else None
        outcome = GameOutcome(
            run_dir=run_dir,
            result=result,
            error=error,
            steps=bot.steps,
            game_seconds=round(bot.time, 1) if bot.steps else 0.0,
            wall_seconds=round(time.perf_counter() - game.started, 1),
            summary=summary,
        )
        if bot.cfg.game.race != cfg.game.race:  # random: the race SC2 gave
            summary["race_requested"] = cfg.game.race
        if cfg.game.mode != "1v1":  # who is who, and SC2's result for each (one per side)
            from copilot.teams import lineup_record

            summary.update(lineup_record(cfg.game))
            if self.pins is not None:  # where each player started (deviation 359)
                summary["start_pins"] = self.pins.record()
            results = game_results(getattr(bot, "client", None))
            if len(results) > 1 and not restarted:  # SC2's own (leaving: burnysc2 has ours)
                summary["results_by_player"] = {str(k): v.name for k, v in results.items()}
        if game.restart is not None:  # how it began: !restart (deviation 347)
            began = dict(game.restart)
            if bot.first_step_at is not None and game.asked_at is not None:
                began["first_step_s"] = round(bot.first_step_at - game.asked_at, 2)
            summary["restart"] = began
        if error == MENU_RESTART:
            summary["ended"] = ENDED_MENU_RESTART
        if game.replay_error is not None:  # the game ended well; only the replay is missing
            summary["replay_error"] = game.replay_error
        summary.update(
            race=bot.cfg.game.race,
            result=outcome.result,
            error=error,
            steps=outcome.steps,
            game_seconds=outcome.game_seconds,
            wall_seconds=outcome.wall_seconds,
            telemetry_dropped=telemetry.dropped,
        )
        telemetry.emit("summary", **summary)
        telemetry.close()
        write_json(run_dir / "summary.json", summary)
        if cfg.telemetry.run_index:
            add_to_index(summary, bot.cfg, run_dir)
        if request.print_summary:
            print()
            print(format_summary(summary))
            played = summary["race"] + (" (random)" if "race_requested" in summary else "")
            if cfg.game.mode != "1v1":
                from copilot.teams import describe

                played += f", {describe(cfg.game)}"
            print(
                f"  result: {outcome.result} as {played}  game {outcome.game_seconds}s  wall "
                f"{outcome.wall_seconds}s  steps {outcome.steps}  error: {error}"
            )
            print(f"  details: {run_dir / 'summary.json'}", flush=True)
            if game.log_path is not None:
                print(f"  log: {game.log_path} (all of the above, and every traceback)", flush=True)
        self.done.append(outcome)
        self.game = None
        RUN_LOG.game_time = None  # the next game's lines: no game time until it steps
        return outcome

    # ------------------------------------------------------------ SC2

    async def host(self) -> None:
        """SC2 started, the game created and joined, then each game's loop (burnysc2's
        _host_game, with !restart's next games on the same SC2 and connection)."""
        from sc2.sc2process import SC2Process

        players = self.players()
        async with SC2Process(fullscreen=players[0].fullscreen) as server:
            await server.ping()
            client, player_id = await self._create(server)
            while True:
                bot = self.current().bot
                try:
                    await compat.play_game(
                        client,
                        player_id,
                        bot,
                        self.request.realtime,
                        self.request.game_time_limit,
                    )
                except RestartGame:
                    joined = await self._restart(server, client, player_id)
                    if joined is None:
                        return
                    client, player_id = joined
                    continue
                except (*CONNECTION_CLOSED, ConnectionLost) as e:
                    if not await compat.sc2_still_running(server):
                        # SC2 closed or crashed: the game's error as before (the original)
                        if not isinstance(e, ConnectionLost):
                            raise
                        cause = e.__cause__
                        if not isinstance(cause, Exception):
                            cause = ConnectionError(str(e))
                        raise cause from None
                    self.dropped = MENU_RESTART
                    print(f"[copilot] {MENU_RESTART}", flush=True)
                    bot.connection_lost(MENU_RESTART)
                    return
                await self._end(server, client)
                return

    async def _create(self, server: Any) -> tuple[Any, int]:
        """The game created on this SC2 and joined (as burnysc2's _host_game and _play_game)."""
        from sc2 import maps

        request, bot = self.request, self.current().bot
        players = self.players()
        if players_in(self.cfg.game.mode) > 2:  # a team game: every start pinned (deviation 359)
            game_map = maps.Map(self._pin(team_map_file(self.cfg.game.map)))
        else:
            game_map = maps.get(self.cfg.game.map)
        client = await compat.create_game(
            server, game_map, players, request.realtime, request.random_seed
        )
        client.save_replay_path = self.replay_path()  # leaving mid-game saves it (burnysc2)
        client.raw_affects_selection = bot.raw_affects_selection
        player_id = await client.join_game(players[0].name, players[0].race)
        return client, player_id

    def _pin(self, team_map: Path) -> Path:
        """The team map with every player's start location pinned, drawn from the game's seed
        (a fresh one when none is given; a new game after !restart the next), written into the
        run folder: the game is made from that copy and its replay opens while it is there
        (copilot/start_pins.py, spike S10ad)."""
        from copilot import start_pins

        ours, theirs = TEAM_SIDES[self.cfg.game.mode]
        seed = self.request.random_seed
        seed = start_pins.new_seed() if seed is None else seed + self.restarts
        self.pins = start_pins.launch(team_map, ours, theirs, self.current().run_dir, seed)
        self._tell_pins()
        return self.pins.copy

    def _tell_pins(self) -> None:
        """The pins to the game's bot (the enemies' starts: keep_enemy_starts), its events and
        the console."""
        if self.pins is None:
            return
        game = self.current()
        game.bot.start_pins = self.pins
        game.telemetry.emit("start_pins", **self.pins.record())
        where = ", ".join(f"{k}: ({x:g}, {y:g})" for k, (x, y) in sorted(self.pins.players.items()))
        print(f"[copilot] start locations (seed {self.pins.seed}): {where}", flush=True)

    async def _end(self, server: Any, client: Any) -> None:
        """The game's end, as burnysc2's _host_game: the replay saved at once, the game left,
        SC2 quit. A person's game (bot.end_linger_s; deviation 364) has its summary printed
        and stays open game.end_linger_s in between: SC2's own end screen. Steven's 3v3
        (runs/20261217-210744): he clicked the score screen in
        the old 5 s wait, which came before the replay; the replay failed ("Game not
        initialized") and none was kept. Closing SC2 ends the wait at once, and so does leaving
        the game (game.end_close_on_leave; deviation 370): an API game has no score screen,
        SC2 showed a black window until the wait ran out (Steven's runs/20261218-200948).
        After the real click SC2 answers a ping but not the observation (deviation 371): the
        wait ends unanswered, nothing more is sent, SC2 is terminated. How the wait ended
        (which request went unanswered) goes into copilot.log."""
        from sc2.protocol import ConnectionAlreadyClosedError, ProtocolError

        game = self.current()
        linger = game.bot.end_linger_s()
        saved = await self._save_replay(client)
        if linger <= 0:
            try:
                await client.leave()
            except ConnectionAlreadyClosedError:
                print("[copilot] the connection closed before the game ended", flush=True)
            await client.quit()
            return
        result = game.bot.result.name if game.bot.result is not None else "The game ended"
        replay = {True: "the replay is saved; ", False: "no replay; ", None: ""}[saved]
        self.finish(None)  # the summary now, not after the wait
        print(
            f"[copilot] {result}: {replay}SC2 stays open {linger:g} s (game.end_linger_s); "
            "close it to finish sooner",
            flush=True,
        )
        game_cfg = self.cfg.game
        watch = client if game_cfg.end_close_on_leave else None  # deviations 370, 371
        within = game_cfg.end_check_within_s
        lingered = await compat.linger(server, linger, client=watch, within_s=within)
        RUN_LOG.note(f"end wait: {lingered.text()}")  # the next real click: what SC2 did
        ended = lingered.why
        if ended == compat.LINGER_UNANSWERED:  # out of the game, a request still out
            print("[copilot] you left the game: closing SC2", flush=True)
            await compat.close_sc2(server)  # nothing more is sent; SC2Process closes the rest
            return
        if ended in (compat.LINGER_CLOSED, compat.LINGER_LOST):
            compat.forget_exited(server)  # SC2Process closes the rest; nothing more is sent
            said = {compat.LINGER_CLOSED: "SC2 was closed"}.get(ended, "SC2 stopped answering")
            print(f"[copilot] {said}", flush=True)
            return
        if ended == compat.LINGER_LEFT:  # out of the game already: no leave
            print("[copilot] you left the game: closing SC2", flush=True)
        else:
            print(f"[copilot] {linger:g} s are up: SC2 closes", flush=True)
            # he may have left the game in SC2 (its score screen) with the watch off: SC2
            # then answers "Game not initialized", or the connection is gone; nothing to say
            with suppress(ProtocolError, OSError):
                await client.leave()
        with suppress(ProtocolError, OSError):
            await client.quit()

    async def _save_replay(self, client: Any) -> bool | None:
        """The game's replay (client.save_replay_path) saved now; burnysc2's leave then saves
        none again. True: saved; False: not saved, the end goes on with one line, an event and
        summary.json's replay_error; None: no replay asked for (game.save_replays off, or the
        game left itself and burnysc2 saved it then)."""
        from sc2.protocol import ProtocolError

        game = self.current()
        path, client.save_replay_path = client.save_replay_path, None
        if path is None:
            return None
        began = time.perf_counter()
        try:
            await client.save_replay(path)
        except (ProtocolError, OSError) as e:  # the end goes on
            game.replay_error = f"{type(e).__name__}: {e}"
            print(f"[copilot] replay not saved: {game.replay_error}", flush=True)
            game.telemetry.emit("replay", saved=False, error=game.replay_error)
            return False
        seconds = round(time.perf_counter() - began, 3)
        game.telemetry.emit("replay", saved=True, file=Path(path).name, seconds=seconds)
        return True

    async def _restart(self, server: Any, client: Any, player_id: int) -> tuple[Any, int] | None:
        """!restart: this game's replay (SC2 keeps no replay of a restarted game; 0.06 s, R1),
        on_end and summary, then the next game's folder and bot, and the game again. None:
        a test out of time, the game left (no next game)."""
        from sc2.data import Result
        from sc2.protocol import ProtocolError

        old = self.current()
        asked = old.bot.restart_asked_at or time.perf_counter()
        await self._save_replay(client)  # a failure: one line, the restart goes on
        await old.bot.on_end(Result.Undecided)  # hotkeys stopped; "重新开始" plays on
        self.finish(None)
        self.restarts += 1
        new = self.open_game()
        if new is None:
            with suppress(ProtocolError):
                await client.leave()
            await client.quit()
            return None
        print(f"[copilot] !restart: the game starts again (restart {self.restarts})", flush=True)
        new.asked_at = asked
        new.restart = {"from": old.run_dir.name, "restart": self.restarts}
        how: dict[str, Any] = {}
        if self.restarts in getattr(self.request.scenario, "new_game_restarts", ()):
            how["api"] = "skipped (scenario: the fallback tried)"
        else:
            try:
                answer = await compat.restart_game(client)
            except ProtocolError as e:
                answer = {"error": f"ProtocolError: {e}"}
            if answer:
                how["api"] = answer
        if "api" in how:  # SC2 refused it (or a test): a new game on the same SC2
            print(f"[copilot] RequestRestartGame: {how['api']}; a new game instead", flush=True)
            client, player_id = await self._new_game(server, client)
            how["method"] = "new_game"
        else:
            client.save_replay_path = self.replay_path()
            how["method"] = "api"
            self._tell_pins()  # the same map: the same start locations
        how["response_s"] = round(time.perf_counter() - asked, 2)
        new.restart.update(how)
        new.telemetry.emit("restart", **new.restart)
        said = "RequestRestartGame" if how["method"] == "api" else "a new game on the same SC2"
        print(f"[copilot] restarted in {how['response_s']:.1f} s ({said})", flush=True)
        return client, player_id

    async def _new_game(self, server: Any, client: Any) -> tuple[Any, int]:
        """The fallback (R1 `new`: the same time): this game left, a new one created and joined
        on the same SC2, as burnysc2's run_multiple_games keeps SC2 between games."""
        from sc2.protocol import ProtocolError

        if client.in_game:
            with suppress(ProtocolError):  # ConnectionAlreadyClosedError is one
                await client.leave()
        await server.ping()
        return await self._create(server)


def play_games(session: Session) -> None:
    """The session's games on SC2 (Session.host); tests replace it (no SC2 there)."""
    asyncio.run(session.host())


def _run_locked(request: GameRequest) -> GameOutcome:
    cfg = request.cfg
    session = Session(request)
    first = session.open_game()
    if first is None:  # a test out of time starts no further game
        return session.done[-1]
    # old replays and map copies out of runs/, and old test runs whole, before SC2 starts
    # (deviations 360, 361); this game's folder never touched
    prune.at_launch(cfg.runs, RUNS_DIR, first.run_dir, first.telemetry)
    display = for_game(cfg, request.interactive)  # unattended: windowed, nothing said
    screen = screen_for_game(cfg, request.interactive, display.mode)  # unattended: nothing sent
    # its window moved onto the chosen monitor once it shows, watched until the game has
    # started (the bot stepped; deviation 215); unattended: none. A restart keeps the window.
    mover = None
    if request.interactive:
        mover = sc2_window.for_game(cfg, screen, display.mode, started=lambda: first.bot.steps > 0)
    if request.interactive:
        said = f"{display.describe()}; screen: {screen.describe()}"
        print(f"[copilot] display: {said}", flush=True)

    error: str | None = None
    try:
        with (
            feature_layer_interface(cfg.auto_group.enabled),
            display_mode(display.number, screen.arguments),
            on_launch(mover.start if mover is not None else None),
        ):
            play_games(session)
    except KeyboardInterrupt:
        error = "interrupted with Ctrl+C"
        RUN_LOG.note(error, "err")
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        text = traceback.format_exc()
        if session.game is not None:
            session.game.telemetry.emit("error", error=error, traceback=text)
        RUN_LOG.note(f"the game ended with an error:\n{text}", "err")
    finally:
        if session.game is not None:  # the menu Restart's line plays on as SC2 closes
            session.game.bot.close(keep_voice=session.dropped is not None)
        RUN_LOG.game_time = None
    if session.game is not None:
        session.finish(error or session.dropped)
    last = session.done[-1]
    last.earlier = session.done[:-1]
    return last


def add_to_index(summary: dict[str, Any], cfg: Config, run_dir: Path) -> None:
    """One line in runs/index.jsonl (`copilot runs`), next to the run folders (RUNS_DIR: a
    test's own folder). A problem here never fails the game."""
    from copilot.telemetry.runs import INDEX_NAME, append_run, index_record

    try:
        from copilot.assists import differences

        assists = differences(cfg, str(summary.get("race") or cfg.game.race))
    except Exception as e:  # the index line still goes in, saying why
        assists = {"?": f"{type(e).__name__}: {e}"}
    try:
        record = index_record(summary, cfg, run_dir, RUN_LOG.command, assists)
        append_run(record, RUNS_DIR / INDEX_NAME)
    except Exception as e:
        print(f"[copilot] runs/index.jsonl not written: {type(e).__name__}: {e}", flush=True)
        RUN_LOG.note(traceback.format_exc(), "err")
