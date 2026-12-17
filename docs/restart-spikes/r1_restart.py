"""Spike R1 (Steven, 2026-12-16): restart a game without closing SC2.

Steven chose Restart in SC2's own game menu during `copilot play` (runs/20261216-104423 in the
main checkout): SC2 closed the API connection ("Cannot receive: Connection already closed"),
burnysc2 then raised ClientConnectionResetError and its kill switch closed SC2. Leave instead
(runs/20261216-092116): status in_game -> launched, then "A game has not been started yet".
He asked whether a seamless restart is possible ("先做 spike").

One SC2 process (windowed, as every unattended game), one game created as `copilot play` does,
then GAMES games in a row. Each plays PLAY game seconds; then the bot raises RestartRequested
from on_step (how a `!restart` chat command would end burnysc2's loop for this game) and the
next game is made by METHOD:
  api        RequestRestartGame ("Single player only. Reinitializes the game with the same
             player setup", sc2api.proto) on the same connection; a fresh bot then runs in
             burnysc2's _play_game_ai with the same client and player id
  new        RequestLeaveGame, RequestCreateGame, RequestJoinGame on the same SC2 process
             (burnysc2's run_multiple_games keeps SC2 between Computer games this way)
  reconnect  our websocket closed and a new one opened to the same SC2 (what the copilot could
             try after the menu's Restart, whose only sign is a closed connection): its status,
             whether it observes and commands the running game; then RequestRestartGame on it
  kill       SC2 killed (taskkill /F, our own SC2 only): what burnysc2 says when SC2 is gone,
             to compare with the menu Restart's closed connection (--games 2: one game, then
             the kill)
  menu       attended (Steven at the keyboard; no time limit): a realtime game with a bot that
             commands nothing. He chooses Restart or Leave in SC2's own menu, or types
             !restart in the chat (the API restart above), --games times in all; after each,
             what burnysc2 saw and a probe: SC2 alive 2 s later, the connection's status, else
             a new connection's status and observation. A game still there gets a fresh bot;
             after a Leave a new game is made on the same SC2
Each game's bot:
  --copilot  the real CopilotBot (non-interactive: no voice, no hotkeys) with the config
             `copilot play PLAY_ARGS` would use; its own folder game-N/ with events.jsonl and
             summary.json, as a run folder per game
  else       a Watcher: the town halls (ours, the teammate's), the bank markers and whether
             they follow the teammate's minerals (the map's triggers run), our worker rally,
             and a new worker's order 2 s after it appears (spike S10v's check), the races
             SC2 reports, our start location
Measured: each step's wall time (game 0 from launching SC2; later games from the request),
SC2's pid, its main window (handle, rect; polled every 0.2 s in a thread), game loops per wall
second (realtime: about 22.4).
Answers (docs/restart-spikes/README.md): RequestRestartGame works for our games, 1v1 and
Slowdive_2v3 with four Computers: about 5 s (Simple64) and 7-8.5 s (Slowdive_2v3) from the
request, against 15-17 s and 19.5-23.4 s for a fresh launch; SC2 and its window stay; the seed
is kept; a fresh CopilotBot per game on the same client runs as in a first game; the team map's
script runs again. `new` takes the same time. A closed connection can be reconnected mid-game.
Not verified: what SC2 does after its menu's Restart (`menu`, attended).
Run from the worktree (each unattended run well under 4 minutes):
  .venv\\Scripts\\python.exe docs\\restart-spikes\\r1_restart.py METHOD [--map MAP]
      [--realtime] [--games N] [--play S] [--seed N] [--replay] [--self-test]
      [--copilot -- PLAY_ARGS...]
Evidence: runs/spikes/r1-restart-<method>-<time>/result.json (and game-N/ for --copilot).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import aiohttp

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from s2clientprotocol import sc2api_pb2 as sc_pb  # noqa: E402
from sc2 import maps  # noqa: E402
from sc2.bot_ai import BotAI  # noqa: E402
from sc2.client import Client  # noqa: E402
from sc2.data import AIBuild, Difficulty, Race, Result  # noqa: E402
from sc2.ids.unit_typeid import UnitTypeId  # noqa: E402
from sc2.main import _play_game_ai, _setup_host_game  # noqa: E402
from sc2.player import Bot, Computer  # noqa: E402
from sc2.protocol import ProtocolError  # noqa: E402
from sc2.sc2process import SC2Process  # noqa: E402

from copilot.bot import CopilotBot  # noqa: E402
from copilot.game_lock import GameLockHeld, game_lock  # noqa: E402

TOWNHALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY", "ORBITALCOMMAND", "LAIR", "HIVE"}
WORKERS = {Race.Protoss: UnitTypeId.PROBE, Race.Terran: UnitTypeId.SCV, Race.Zerg: UnitTypeId.DRONE}
HOME = 12.0  # a main's mineral fields are 6-9 cells from its town hall (S10v)
BANK_LIFE = 100000  # copilot/team_maps.py: a bank marker's life max is this + 1, 2 or 3


class RestartRequested(Exception):
    """Raised from on_step: this game's loop ends here (a `!restart` would do the same)."""


def now() -> float:
    return time.perf_counter()


class Marks:
    """When a bot got its first observation, finished on_start, made its first step; the game
    loops per wall second it saw."""

    def _marks_init(self, restart_at: float) -> None:
        self.restart_at = restart_at
        self.t_observed: float | None = None
        self.t_on_start: float | None = None
        self.t_first_step: float | None = None
        self.first_loop: int | None = None
        self.first_wall: float | None = None
        self.last: tuple[int, float] | None = None

    def _step_mark(self, loop: int) -> None:
        t = now()
        if self.t_first_step is None:
            self.t_first_step, self.first_loop, self.first_wall = t, loop, t
        self.last = (loop, t)

    def marks(self, since: float) -> dict[str, Any]:
        def rel(t: float | None) -> float | None:
            return None if t is None else round(t - since, 2)

        rate = None
        if self.last and self.first_wall is not None and self.first_loop is not None:
            wall = self.last[1] - self.first_wall
            rate = round((self.last[0] - self.first_loop) / wall, 1) if wall > 0.5 else None
        return {
            "observed_s": rel(self.t_observed),
            "on_start_done_s": rel(self.t_on_start),
            "first_step_s": rel(self.t_first_step),
            "first_loop": self.first_loop,
            "last_loop": self.last[0] if self.last else None,
            "loops_per_wall_s": rate,
        }


class Watcher(Marks, BotAI):
    def __init__(self, race: Race, restart_at: float) -> None:
        super().__init__()
        self._marks_init(restart_at)
        self.worker = WORKERS.get(race, UnitTypeId.PROBE)
        self.look: dict[str, Any] = {}
        self.old: set[int] = set()
        self.new_at: float | None = None
        self.trained = False

    async def on_before_start(self) -> None:
        self.t_observed = now()

    async def on_start(self) -> None:
        self.t_on_start = now()

    def _halls(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for u in self.all_units:
            try:
                name = u.type_id.name
            except ValueError:
                continue
            if name in TOWNHALLS and str(u.owner_id) not in out:
                out[str(u.owner_id)] = [name, round(u.position.x, 1), round(u.position.y, 1)]
        return out

    def _markers(self) -> list[dict[str, Any]]:
        out = []
        for u in self.all_units:
            kind = round(u.health_max) - BANK_LIFE
            if u.owner_id == 2 and kind in (1, 2, 3):
                out.append({"kind": kind, "life": round(u.health, 1)})
        return sorted(out, key=lambda m: m["kind"])

    async def on_step(self, iteration: int) -> None:
        self._step_mark(self.state.game_loop)
        if self.time >= self.restart_at:
            raise RestartRequested
        if "start" not in self.look:
            ally = [u for u in self.all_units if u.owner_id == 2]
            self.look["start"] = {
                "loop": self.state.game_loop,
                "minerals": self.minerals,
                "workers": self.workers.amount,
                "start_location": [
                    round(self.start_location.x, 1),
                    round(self.start_location.y, 1),
                ],
                "player_races": {
                    str(k): Race(v).name for k, v in self.game_info.player_races.items()
                },
                "ally_units": len(ally),
                "ally_alliance": sorted({u.alliance for u in ally}),
            }
        hall = next((s for s in self.structures if s.type_id.name in TOWNHALLS), None)
        if hall is None:
            return
        if not self.trained and self.time >= 1.0:
            self.look["halls_1s"] = self._halls()
            self.look["markers_1s"] = self._markers()
            mate = next(
                (u for u in self.all_units if u.owner_id == 2 and u.type_id.name in TOWNHALLS), None
            )
            # the teammate's slot: a campaign AI (team_maps AIStart) builds nothing; a melee AI
            # would train a worker at once
            self.look["mate_hall_orders_1s"] = (
                [o.ability.id.name for o in mate.orders] if mate is not None else None
            )
            fields = {m.tag: m for m in self.mineral_field}
            rally = []
            for r in hall.rally_targets:
                field = fields.get(r.tag) if r.tag else None
                at = field.position if field is not None else r.point
                rally.append(round(at.distance_to(hall.position), 1))
            self.look["rally_from_hall"] = rally
            self.old = {u.tag for u in self.workers}
            self.train(self.worker)  # a spike's own command (not the copilot's: no ledger)
            self.trained = True
            return
        if not self.trained:
            return
        new = [u for u in self.workers if u.tag not in self.old]
        if new and self.new_at is None:
            self.new_at = self.time
        if (
            self.new_at is not None
            and self.time >= self.new_at + 2.0
            and "new_worker" not in self.look
        ):
            w = new[0]
            order = w.orders[0] if w.orders else None
            target = order.target if order is not None else None
            fields = {m.tag: m for m in self.mineral_field}
            if isinstance(target, int) and target in fields:
                at = fields[target].position
            elif target is not None and not isinstance(target, int):
                at = target
            else:
                at = w.position
            self.look["new_worker"] = {
                "at_s": round(self.time, 1),
                "order": order.ability.id.name if order is not None else None,
                "target_from_hall": round(at.distance_to(hall.position), 1),
            }
            # the teammate's minerals + 1 (its own mining): above 51 means the map's bank
            # trigger runs in this game
            self.look["markers_late"] = self._markers()


class RestartingCopilot(Marks, CopilotBot):
    """The real CopilotBot; only the restart request is added."""

    def __init__(self, cfg: Any, telemetry: Any, restart_at: float) -> None:
        super().__init__(cfg, telemetry, None, interactive=False)
        self._marks_init(restart_at)
        self.look: dict[str, Any] = {}

    async def on_before_start(self) -> None:
        self.t_observed = now()

    async def on_start(self) -> None:
        await super().on_start()
        self.t_on_start = now()

    async def on_step(self, iteration: int) -> None:
        self._step_mark(self.state.game_loop)
        if self.time >= self.restart_at:
            raise RestartRequested
        if "start" not in self.look:
            self.look["start"] = {
                "loop": self.state.game_loop,
                "minerals": self.minerals,
                "workers": self.workers.amount,
                "start_location": [
                    round(self.start_location.x, 1),
                    round(self.start_location.y, 1),
                ],
                # the join's interface options (auto_group's feature layer, deviation 66): a
                # restart keeps the join, so these must still come with each observation
                "feature_layer_data": self.state.observation.HasField("feature_layer_data"),
                "ui_data": self.state.observation.HasField("ui_data"),
            }
        await super().on_step(iteration)


class WindowWatch(threading.Thread):
    """SC2's main window every 0.2 s: a line each time its handle, rect, minimized or the
    number of its top-level windows changes."""

    def __init__(self, pid: int, since: float) -> None:
        super().__init__(name="r1-window", daemon=True)
        self.pid, self.since = pid, since
        self.events: list[dict[str, Any]] = []
        self.stop = threading.Event()

    def run(self) -> None:
        from copilot.sc2_window import Win32Windows, main_window

        api = Win32Windows()
        last: Any = object()
        while not self.stop.wait(0.2):
            try:
                found = api.windows(self.pid)
            except Exception as e:
                self.events.append({"t": round(now() - self.since, 2), "error": repr(e)})
                return
            w = main_window(found)
            key = (
                (w.handle, (w.rect.left, w.rect.top, w.rect.width, w.rect.height), w.minimized)
                if w is not None
                else None,
                len(found),
            )
            if key != last:
                last = key
                self.events.append(
                    {
                        "t": round(now() - self.since, 2),
                        "handle": key[0][0] if key[0] else None,
                        "rect": key[0][1] if key[0] else None,
                        "minimized": key[0][2] if key[0] else None,
                        "windows": key[1],
                    }
                )


def reset_client(client: Client) -> None:
    """What burnysc2's Client keeps from the last game: its result and the debug drawings'
    state (a drawing identical to the last one sent would not be sent again)."""
    client._game_result = None  # type: ignore[assignment]
    client._debug_hash_tuple_last_iteration = (0, 0, 0, 0)
    client._debug_draw_last_frame = False
    client._debug_texts.clear()
    client._debug_lines.clear()
    client._debug_boxes.clear()
    client._debug_spheres.clear()


async def restart_api(client: Client, t0: float) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        response = await client._execute(restart_game=sc_pb.RequestRestartGame())
    except ProtocolError as e:
        out["error"] = f"ProtocolError: {e}"
        out["status"] = client._status.name if client._status else None
        return out
    r = response.restart_game
    out["response_s"] = round(now() - t0, 2)
    out["status"] = client._status.name if client._status else None
    out["restart_error"] = r.error if r.HasField("error") else None
    out["error_details"] = r.error_details or None
    out["need_hard_reset"] = r.need_hard_reset
    reset_client(client)
    return out


async def new_game(
    server: Any, client: Client, setup: Any, bot: Any, t0: float
) -> tuple[Client, int, dict[str, Any]]:
    out: dict[str, Any] = {}
    if client._status is not None and client._status.name == "in_game":
        await client.leave()
        out["left_s"] = round(now() - t0, 2)
        out["status_after_leave"] = client._status.name if client._status else None
    await server.ping()
    client = await _setup_host_game(
        server, setup.map(), setup.players(bot), setup.realtime, setup.seed
    )
    out["created_s"] = round(now() - t0, 2)
    client.raw_affects_selection = bool(getattr(bot, "raw_affects_selection", False))
    with setup.join_context():
        player_id = await client.join_game(None, setup.race)
    out["joined_s"] = round(now() - t0, 2)
    out["status"] = client._status.name if client._status else None
    return client, player_id, out


async def reconnect(
    server: Any, client: Client, player_id: int, t0: float
) -> tuple[Client, dict[str, Any]]:
    proc = server._process
    out: dict[str, Any] = {}
    await client._ws.close()
    if proc._session is not None:
        await proc._session.close()
    out["closed_s"] = round(now() - t0, 2)
    await asyncio.sleep(1.0)
    out["sc2_alive_1s_after_close"] = proc._process is not None and proc._process.poll() is None
    new, more = await connect_again(server, client, player_id, t0)
    out.update(more)
    return new, out


async def connect_again(
    server: Any, client: Client, player_id: int, t0: float
) -> tuple[Client, dict[str, Any]]:
    """A new websocket to the same SC2 (burnysc2's SC2Process keeps the port): its status,
    an observation, a chat action."""
    proc = server._process
    out: dict[str, Any] = {}
    ws = None
    for attempt in range(40):  # up to about 20 s (SC2 may be loading the restarted game)
        session = aiohttp.ClientSession()
        try:
            ws = await session.ws_connect(proc.ws_url)
            proc._session, proc._ws = session, ws
            out["connect_attempts"] = attempt + 1
            break
        except aiohttp.ClientError as e:
            await session.close()
            out["connect_error"] = repr(e)
            await asyncio.sleep(0.5)
    if ws is None:
        raise RuntimeError(f"reconnect failed: {out}")
    out["reconnected_s"] = round(now() - t0, 2)
    server._ws = ws
    new = Client(ws)
    new._player_id = player_id
    new.raw_affects_selection = client.raw_affects_selection
    await new.ping()
    out["status_after_reconnect"] = new._status.name if new._status else None
    try:
        obs = await new._execute(observation=sc_pb.RequestObservation())
        out["observation_loop"] = obs.observation.observation.game_loop
    except ProtocolError as e:
        out["observation_error"] = str(e)
    try:  # a command on the reconnected connection: a no-op chat line is enough to see it taken
        await new._execute(
            action=sc_pb.RequestAction(
                actions=[
                    sc_pb.Action(
                        action_chat=sc_pb.ActionChat(
                            channel=sc_pb.ActionChat.Team, message="r1 reconnected"
                        )
                    )
                ]
            )
        )
        out["action_ok"] = True
    except ProtocolError as e:
        out["action_error"] = str(e)
    return new, out


class Setup:
    """The lineup and map of the game, for the first game and `new`."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.realtime = bool(args.realtime)
        self.seed = args.seed
        self.cfg: Any = None
        if args.copilot:
            from copilot.main import _load, build_parser

            parsed = build_parser().parse_args(["play", *args.play_args])
            self.cfg = _load(parsed)
            self.map_name = self.cfg.game.map
            self.race = Race[self.cfg.game.race.capitalize()]
            # 2v3, 2v4: the team_seeds table went in deviation 349 (every start on the far
            # side): SC2's own seed when none is given
        else:
            self.map_name = args.map
            self.race = Race.Protoss

    def map(self) -> Any:
        return maps.get(self.map_name)

    def players(self, bot: Any) -> list[Any]:
        if self.cfg is not None:
            from copilot.teams import player_list

            return player_list(self.cfg.game, bot)
        if self.map_name.startswith("Slowdive_2v"):
            enemies = int(self.map_name[-1])
            return [
                Bot(self.race, bot, name="us"),
                Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
                *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(enemies)],
            ]
        return [
            Bot(self.race, bot, name="us"),
            Computer(Race.Random, Difficulty.Medium, AIBuild.Macro),
        ]

    def join_context(self) -> Any:
        if self.cfg is not None:
            from copilot.compat import feature_layer_interface

            return feature_layer_interface(self.cfg.auto_group.enabled)
        return nullcontext()

    def bot(self, game: int, out: Path) -> Any:
        if self.cfg is not None:
            from copilot.telemetry.log import JsonlTelemetry

            folder = out / f"game-{game}"
            folder.mkdir(parents=True, exist_ok=True)
            bot = RestartingCopilot(
                self.cfg, JsonlTelemetry(folder / "events.jsonl"), self.args.play
            )
            bot.folder = folder  # type: ignore[attr-defined]
            return bot
        return Watcher(self.race, self.args.play)


async def finish_copilot(bot: Any) -> dict[str, Any]:
    """The game's end for a CopilotBot that was restarted: on_end (burnysc2 calls it only when
    the game ends), its summary.json, the telemetry closed."""
    from copilot.runner import write_json

    await bot.on_end(Result.Undecided)
    summary = bot.copilot.summary()
    summary.update(result="restarted", steps=bot.steps, game_seconds=round(bot.time, 1))
    bot.telemetry.emit("summary", **summary)
    bot.telemetry.close()
    write_json(bot.folder / "summary.json", summary)
    keep = ("ledger", "behavior_errors", "ui_errors", "on_step_ms", "steps", "game_seconds")
    out = {k: summary.get(k) for k in keep}
    if isinstance(out.get("ledger"), dict):
        led = out["ledger"]
        out["ledger"] = {
            k: led.get(k) for k in ("issued", "echoes", "echoes_missing", "refused", "send_failed")
        }
    return out


async def run(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    setup = Setup(args)
    log: dict[str, Any] = {
        "method": args.method,
        "map": setup.map_name,
        "realtime": setup.realtime,
        "seed": setup.seed,
        "copilot": bool(args.copilot),
        "play_s": args.play,
        "games": [],
    }
    t_launch = now()
    async with SC2Process() as server:
        proc = server._process
        pid = proc._process.pid
        log["pid"] = pid
        log["launched_s"] = round(now() - t_launch, 2)
        watch = WindowWatch(pid, t_launch)
        watch.start()
        try:
            await server.ping()
            bot = setup.bot(0, out)
            client = await _setup_host_game(
                server, setup.map(), setup.players(bot), setup.realtime, setup.seed
            )
            log["created_s"] = round(now() - t_launch, 2)
            client.raw_affects_selection = bool(getattr(bot, "raw_affects_selection", False))
            with setup.join_context():
                player_id = await client.join_game(None, setup.race)
            log["joined_s"] = round(now() - t_launch, 2)
            since = t_launch
            transition: dict[str, Any] = {}
            next_bot: Any = None
            for game in range(args.games):
                record: dict[str, Any] = {"game": game, "transition": transition}
                if game:
                    bot = next_bot if next_bot is not None else setup.bot(game, out)
                    next_bot = None
                try:
                    result = await _play_game_ai(client, player_id, bot, setup.realtime, None)
                    record["ended"] = result.name if isinstance(result, Result) else str(result)
                except RestartRequested:
                    record["ended"] = "restart_requested"
                except Exception as e:
                    record["ended"] = "error"
                    record["error"] = f"{type(e).__name__}: {e}"
                record["times_s"] = bot.marks(since)
                record["pid_alive"] = proc._process is not None and proc._process.poll() is None
                if args.replay and record["ended"] == "restart_requested":
                    # the game's replay, saved before it is restarted (the runner saves it at
                    # the end of the game; a restarted one has no end)
                    saved = now()
                    path = out / f"game-{game}.SC2Replay"
                    try:
                        await client.save_replay(str(path))
                        record["replay"] = {
                            "bytes": path.stat().st_size,
                            "save_s": round(now() - saved, 2),
                        }
                    except Exception as e:
                        record["replay"] = {"error": f"{type(e).__name__}: {e}"}
                record.update(bot.look)
                if args.copilot:
                    try:
                        record["copilot"] = await finish_copilot(bot)
                    except Exception as e:
                        record["copilot_error"] = f"{type(e).__name__}: {e}"
                log["games"].append(record)
                print("[r1]", json.dumps(record), flush=True)
                if record["ended"] != "restart_requested" or game == args.games - 1:
                    break
                since = now()
                if args.method == "api":
                    transition = await restart_api(client, since)
                    if "error" in transition:
                        log["games"].append({"game": game + 1, "transition": transition})
                        break
                elif args.method == "new":
                    next_bot = setup.bot(game + 1, out)
                    client, player_id, transition = await new_game(
                        server, client, setup, next_bot, since
                    )
                elif args.method == "reconnect":
                    client, transition = await reconnect(server, client, player_id, since)
                    transition.update(
                        {f"restart_{k}": v for k, v in (await restart_api(client, since)).items()}
                    )
                elif args.method == "kill":
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False
                    )
                    transition = {"killed_s": round(now() - since, 2)}
                    # as burnysc2's realtime loop: an observation, then game_info
                    for n, request in enumerate(("observation", "game_info")):
                        try:
                            if request == "observation":
                                await client._execute(observation=sc_pb.RequestObservation())
                            else:
                                await client._execute(game_info=sc_pb.RequestGameInfo())
                            transition[f"request_{n}_{request}"] = "answered"
                        except Exception as e:
                            transition[f"request_{n}_{request}"] = f"{type(e).__name__}: {e}"
                    transition["ws_closed"] = client._ws.closed
                    transition["ws_close_code"] = client._ws.close_code
                    await asyncio.sleep(0.5)
                    transition["sc2_alive"] = proc._process.poll() is None
                    log["games"].append({"game": game + 1, "transition": transition})
                    break
        finally:
            await asyncio.sleep(0.5)
            watch.stop.set()
            watch.join(timeout=2)
            log["window"] = watch.events
    log["wall_s"] = round(now() - t_launch, 1)
    return log


class Passive(Marks, BotAI):
    """menu: commands nothing; says when it is attached to a game (its first step)."""

    def __init__(self, self_test: str = "") -> None:
        super().__init__()
        self._marks_init(float("inf"))
        self.look: dict[str, Any] = {}
        # --self-test (unattended check of this mode's paths), at 5 game seconds: "chat" types
        # !restart itself, "leave" leaves through the API (status launched, as the menu's
        # Leave), "drop" closes our websocket (a closed connection, SC2 still in the game)
        self.self_test = self_test

    async def on_before_start(self) -> None:
        self.t_observed = now()

    async def on_start(self) -> None:
        self.t_on_start = now()

    async def on_step(self, iteration: int) -> None:
        first = self.t_first_step is None
        self._step_mark(self.state.game_loop)
        if first:
            print(f"[r1 menu] attached: game loop {self.state.game_loop}", flush=True)
        if self.self_test and self.time >= 5.0:
            test, self.self_test = self.self_test, ""
            if test == "chat":
                await self.chat_send("!restart")
            elif test == "leave":
                await self.client.leave()
                return
            elif test == "drop":
                await self.client._ws.close()
                return
        # the prototype of `!restart`: typed in the game chat, the game restarts through the API
        if any(m.message.strip().lower() == "!restart" for m in self.state.chat):
            raise RestartRequested


async def probe_after_drop(
    server: Any, client: Client, player_id: int, t0: float
) -> tuple[Client | None, dict[str, Any]]:
    """After the game's loop ended without a result: SC2 alive 2 s later? Our connection still
    open (then its status: Leave gave `launched`)? Else a new connection: its status, and an
    observation (the menu's Restart: is the restarted game there to attach to?)."""
    proc = server._process
    out: dict[str, Any] = {
        "ws_closed": client._ws.closed,
        "ws_close_code": client._ws.close_code,
        "status_before": client._status.name if client._status else None,
    }
    await asyncio.sleep(2.0)
    out["sc2_alive_2s"] = proc._process is not None and proc._process.poll() is None
    if not out["sc2_alive_2s"]:
        return None, out
    if not client._ws.closed:
        try:
            await client.ping()
            out["status_same_connection"] = client._status.name if client._status else None
        except Exception as e:
            out["ping_error"] = f"{type(e).__name__}: {e}"
        return client, out
    if proc._session is not None:
        await proc._session.close()
    try:
        new, more = await connect_again(server, client, player_id, t0)
    except RuntimeError as e:  # no connection taken in about 20 s
        out["reconnect_error"] = str(e)
        return None, out
    out.update(more)
    # still loading (not in_game, not launched)? its status every 0.5 s for up to 20 s
    statuses = []
    for _ in range(40):
        name = new._status.name if new._status else None
        if name in ("in_game", "launched", "ended", "quit"):
            break
        statuses.append([round(now() - t0, 1), name])
        await asyncio.sleep(0.5)
        try:
            await new.ping()
        except Exception as e:
            statuses.append([round(now() - t0, 1), f"{type(e).__name__}: {e}"])
            break
    if statuses:
        out["statuses_while_waiting"] = statuses
    out["status_final"] = new._status.name if new._status else None
    out["status_final_s"] = round(now() - t0, 2)
    if out["status_final"] == "in_game" and "observation_loop" not in out:
        try:
            obs = await new._execute(observation=sc_pb.RequestObservation())
            out["observation_loop_final"] = obs.observation.observation.game_loop
        except ProtocolError as e:
            out["observation_error_final"] = str(e)
    reset_client(new)
    return new, out


async def run_menu(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    """Attended (Steven at the keyboard): a realtime Simple64 game; he chooses Restart or Leave
    in SC2's own menu, `--games` times in all. After each: what burnysc2 saw, then the probe;
    a game still there (in_game) gets a fresh bot; after a Leave (launched) a new game is made
    on the same SC2, so the next choice can be tried."""
    setup = Setup(args)
    setup.realtime = True
    log: dict[str, Any] = {"method": "menu", "map": setup.map_name, "realtime": True}
    log.update(seed=setup.seed, copilot=False, events=[], games=[])
    t_launch = now()
    async with SC2Process() as server:
        proc = server._process
        log["pid"] = proc._process.pid
        watch = WindowWatch(proc._process.pid, t_launch)
        watch.start()
        try:
            await server.ping()
            tests = ["chat", "leave", "drop"] if args.self_test else []
            bot: Any = Passive(tests.pop(0) if tests else "")
            client: Client | None = await _setup_host_game(
                server, setup.map(), setup.players(bot), True, setup.seed
            )
            assert client is not None
            player_id = await client.join_game(None, setup.race)
            print(
                f"[r1 menu] in the game: choose Restart or Leave in SC2's menu (F10), or type "
                f"!restart in the chat; {args.games} times in all",
                flush=True,
            )
            for n in range(args.games):
                since = now()
                event: dict[str, Any] = {"n": n}
                try:
                    result = await _play_game_ai(client, player_id, bot, True, None)
                    event["ended"] = result.name if isinstance(result, Result) else str(result)
                except RestartRequested:
                    event["ended"] = "chat !restart"
                except Exception as e:
                    event["ended"] = "error"
                    event["error"] = f"{type(e).__name__}: {e}"
                event["dropped_at_loop"] = bot.last[0] if bot.last else None
                t_drop = now()
                event["played_s"] = round(t_drop - since, 1)
                if event["ended"] == "chat !restart":
                    event["restart"] = await restart_api(client, t_drop)
                    log["events"].append(event)
                    print("[r1 menu]", json.dumps(event), flush=True)
                    if "error" in event["restart"]:
                        break
                    bot = Passive(tests.pop(0) if tests else "")
                    continue
                client, probe = await probe_after_drop(server, client, player_id, t_drop)
                event["probe"] = probe
                log["events"].append(event)
                print("[r1 menu]", json.dumps(event), flush=True)
                if client is None:
                    break
                bot = Passive(tests.pop(0) if tests else "")
                if client._status is not None and client._status.name == "launched":
                    client, player_id, made = await new_game(server, client, setup, bot, now())
                    event["new_game"] = made
                    print("[r1 menu] new game made after the Leave", flush=True)
                elif client._status is None or client._status.name != "in_game":
                    break
        finally:
            await asyncio.sleep(0.5)
            watch.stop.set()
            watch.join(timeout=2)
            log["window"] = watch.events
    log["wall_s"] = round(now() - t_launch, 1)
    return log


def wait_for_lock(label: str, wait_s: float = 900.0, exclusive: bool = False) -> Any:
    """game_lock, waiting while other sessions' games hold the slots (spike only)."""
    deadline = time.monotonic() + wait_s
    waited = 0
    while True:
        try:
            lock = game_lock(label=label, exclusive=exclusive)
            lock.__enter__()
            return lock
        except GameLockHeld as held:
            if time.monotonic() > deadline:
                raise
            waited += 1
            if waited % 30 == 1:
                print("waiting for the game lock:", str(held)[:140], flush=True)
            time.sleep(2)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("method", choices=("api", "new", "reconnect", "kill", "menu"))
    parser.add_argument("--map", default="Simple64")
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument("--games", type=int, default=3)
    parser.add_argument("--play", type=float, default=16.0, help="game seconds per game")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--copilot", action="store_true")
    parser.add_argument("--replay", action="store_true", help="save each game's replay")
    parser.add_argument("--self-test", action="store_true", help="menu: unattended check")
    parser.add_argument("play_args", nargs="*", help="after --: copilot play's options")
    args = parser.parse_args()
    out = REPO / "runs" / "spikes" / time.strftime(f"r1-restart-{args.method}-%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    # menu: a person plays (a game lock of its own, no other game next to it)
    menu = args.method == "menu"
    attended = menu and not args.self_test
    lock = wait_for_lock(f"r1 restart spike ({args.method})", exclusive=attended)
    try:
        log = asyncio.run(run_menu(args, out) if menu else run(args, out))
    finally:
        lock.__exit__(None, None, None)
    (out / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[r1] {args.method} wall={log['wall_s']}s {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
