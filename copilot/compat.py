"""burnysc2 7.3.0 against SC2 5.0.17: ids newer than burnysc2's enums (2026-11-23, deviation 77),
and every place the copilot reaches into burnysc2's private parts (code audit, 2026-11-26).

The private parts, so a burnysc2 update has one file to check (the tests' fake clients have the
same attributes):

  feature_layer_interface  wraps sc2.client's InterfaceOptions while the game starts
                           (auto_group needs the feature layer; deviation 66)
  display_mode             wraps SC2Process.__init__ while the game starts and sets its
                           `_arguments["-displayMode"]` (copilot/display.py: 2 is not a bool),
                           and a chosen monitor's -windowx -windowy -windowwidth -windowheight
                           (copilot/screens.py: burnysc2 sends them only when windowed)
  on_launch                wraps SC2Process._launch while the game starts and hands the
                           process it started (a Popen: its PID) to copilot/sc2_window.py, which
                           moves SC2's window onto the chosen monitor (deviation 215)
  clear_debug_draws       Client._debug_* : the queued draws and the last-frame flag
  game_results             Client._game_result : SC2's result for every player
  raw_request              Client._execute : a RequestAction with UI actions (control groups)
  observation_in_range     wraps Client.observation (install): a game loop past a uint32 is
                           not asked for (an ended game's 2**32 - 1, below; deviation 216)
  create_game, play_game   sc2.main's _setup_host_game and _play_game_ai: the runner hosts SC2
                           itself in place of run_game, several games on one SC2 (!restart,
                           deviation 347; spike R1)
  restart_game             Client._execute(restart_game) and, when SC2 restarted it, the
                           Client's state of the last game reset (_game_result, _debug_*)
  sc2_still_running        SC2Process._process (a Popen) after the connection closed: SC2's
                           menu Restart, or SC2 gone
  ask_sc2, check_game      Client._execute (an empty query, the observation, the game info) and
                           Client.ping in the end's wait (deviations 370, 371)
  close_sc2, forget_exited SC2Process._process: SC2 terminated, or closed by the player, in the
                           end's wait; burnysc2's kill switch then leaves it alone

The unit protos (`unit._proto`) are read in several modules; they are not wrapped here.

The ids. The Protoss session's scenario died at 48 s when a gateway auto-morphed into a warpgate:
the gateway's order had ability 4115, which burnysc2 does not know, and `Unit.orders` looks every
order up in `game_data.abilities[...]` (KeyError). The snapshot now reads orders from the raw
protos (copilot/snapshot.py). What burnysc2 itself parses every step, before our code runs, is
made safe here:

  UpgradeId   GameState builds `{UpgradeId(id) for id in upgrade_ids}` every step: an unknown
              research would raise ValueError and stop the bot
  EffectId    `EffectData.id` converts the raw effect id
  UnitTypeId  `Unit.type_id` is `UnitTypeId(proto.unit_type)`, and burnysc2 reads it for every
              own unit every step (`_prepare_units`, its unit-created and type-changed events),
              before our code runs; ours and the rig's code read it too. SC2 5.0.17 has types
              burnysc2 7.3.0 lacks: spike S8 died on a Battle.net map with "2009 is not a valid
              UnitTypeId" (XELNAGATOWERRANGEINDICATORDUMMY; INFESTORWEAPON 2008 and others in
              Phase 1's id diff). Deviation 107.
  Unit._type_data  `game_data.units[unit_type]`; burnysc2 keeps only the game's "available"
              types there, so a dummy type may be missing too (KeyError in is_structure, also
              in burnysc2's `_prepare_units`)

`install()` gives UpgradeId and EffectId a `_missing_` that records the raw value and returns
NULL (as burnysc2 already does for AbilityId and BuffId). UnitTypeId's `_missing_` returns a
pseudo-member that keeps the number, named UNKNOWN_<id> (one per id, so `is` and == hold), and a
unit type the game data lacks gets an inert stand-in (no attributes, weapons or speed: not a
structure, cannot attack, does not move). The snapshot leaves such units out (`unknown_unit`), so
no behavior counts, leases or targets them. The ids seen are reported once each
(`drain_unknown`, telemetry `unknown_ids`), id only.

The end of a realtime game (Steven's game 20261208-204719, deviation 216). burnysc2 7.3's
realtime loop (sc2/main.py _play_game_ai) asks for the observation at the next step; when the
answer's game_loop is past it, it asks again for that game_loop + 1. Once the game has ended,
SC2 answered with game_loop 4294967295 (2**32 - 1), so the loop asked for 2**32, which the
proto's uint32 field refuses: "ValueError: Value out of range: 4294967296", the game over
with no result. `install()` also wraps Client.observation: a game loop past 2**32 - 1 is not
asked for, the observation is taken as it is now; burnysc2 then reads SC2's player_result as
usual (Client.observation sets `_game_result`) and the game ends with SC2's result.
"""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

UNKNOWN: dict[str, set[int]] = {"upgrade": set(), "effect": set(), "unit": set()}
# auto_group's feature layer: as small as SC2 takes; only the UI part of it is used.
FEATURE_LAYER = {"width": 24, "screen": 24, "minimap": 16}
_reported: dict[str, set[int]] = {kind: set() for kind in UNKNOWN}
_installed = False
UNKNOWN_UNIT = "UNKNOWN_"  # the name of a unit type burnysc2 does not know: UNKNOWN_2009


def unknown_unit(type_name: str) -> bool:
    """A unit type burnysc2 does not know (its name from `UnitTypeId._missing_` below)."""
    return type_name.startswith(UNKNOWN_UNIT)


def _unit_missing(cls: type[Enum], value: object) -> Enum:
    """A UnitTypeId for a number burnysc2 lacks: one pseudo-member per number, kept in the
    value map (not in the members, so names in config still have to be real ones)."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{value!r} is not a valid {cls.__name__}")
    UNKNOWN.setdefault("unit", set()).add(value)
    member = cls._value2member_map_.get(value)
    if member is None:
        member = object.__new__(cls)
        member._name_ = f"{UNKNOWN_UNIT}{value}"
        member._value_ = value
        cls._value2member_map_[value] = member
    return member


def _stand_in_type_data(game_data: Any, unit_type: int) -> Any:
    """burnysc2 UnitTypeData for a type the game data lacks: no attributes, weapons, speed
    or cost (so not a structure, cannot attack, does not move)."""
    from s2clientprotocol import data_pb2
    from sc2.game_data import UnitTypeData

    proto = data_pb2.UnitTypeData(unit_id=unit_type, name=f"{UNKNOWN_UNIT}{unit_type}")
    return UnitTypeData(game_data, proto)


def _safe_type_data(self: Any) -> Any:
    """Unit._type_data that does not raise KeyError for a type the game data lacks."""
    game_data = self._bot_object.game_data
    unit_type = self._proto.unit_type
    data = game_data.units.get(unit_type)
    if data is None:
        UNKNOWN.setdefault("unit", set()).add(unit_type)
        data = game_data.units[unit_type] = _stand_in_type_data(game_data, unit_type)
    return data


def _fallback(kind: str) -> Any:
    def missing(cls: type[Enum], value: object) -> Enum:
        if isinstance(value, int):
            UNKNOWN[kind].add(value)
            return cls["NULL"]
        raise ValueError(f"{value!r} is not a valid {cls.__name__}")

    return classmethod(missing)


GAME_LOOP_MAX = 0xFFFFFFFF  # RequestObservation.game_loop is a uint32


def observation_in_range(real: Callable[..., Any]) -> Callable[..., Any]:
    """burnysc2's Client.observation (`real`) that never asks for a game loop past
    GAME_LOOP_MAX: such a request is the observation as it is now (module docstring)."""

    @functools.wraps(real)
    async def observation(self: Any, game_loop: int | None = None) -> Any:
        if game_loop is not None and game_loop > GAME_LOOP_MAX:
            game_loop = None
        return await real(self, game_loop)

    return observation


def install() -> None:
    """Idempotent; called by CopilotBot before the game starts."""
    global _installed
    if _installed:
        return
    from functools import cached_property

    from sc2.client import Client
    from sc2.ids.effect_id import EffectId
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId
    from sc2.unit import Unit

    UpgradeId._missing_ = _fallback("upgrade")  # type: ignore[assignment,method-assign]
    EffectId._missing_ = _fallback("effect")  # type: ignore[assignment,method-assign]
    UnitTypeId._missing_ = classmethod(_unit_missing)  # type: ignore[assignment,method-assign]
    safe = cached_property(_safe_type_data)
    safe.__set_name__(Unit, "_type_data")
    Unit._type_data = safe  # type: ignore[method-assign,assignment]
    Client.observation = observation_in_range(Client.observation)  # type: ignore[method-assign]
    _installed = True


def note(kind: str, value: int) -> None:
    """An unknown id met elsewhere (the snapshot: abilities in orders, buffs)."""
    UNKNOWN.setdefault(kind, set()).add(value)
    _reported.setdefault(kind, set())


def drain_unknown() -> dict[str, list[int]]:
    """Unknown ids not reported yet, by kind (each id once per process)."""
    out: dict[str, list[int]] = {}
    for kind, ids in UNKNOWN.items():
        reported = _reported.setdefault(kind, set())
        new = ids - reported
        if new:
            out[kind] = sorted(new)
            reported |= new
    return out


# ---------------------------------------------------------------- burnysc2's private parts


@contextmanager
def feature_layer_interface(enabled: bool) -> Iterator[None]:
    """auto_group needs the feature-layer interface: with raw only, SC2 answers every UI
    action (select_army, control groups) with Error and sends no ui_data (spike 2026-11-22).
    burnysc2 7.3 builds the InterfaceOptions inside Client.join_game with no option for it,
    so the constructor it calls is wrapped while the game starts (deviation 66)."""
    if not enabled:
        yield
        return
    import sc2.client as client_module

    proto = client_module.sc_pb
    real = proto.InterfaceOptions

    def with_feature_layer(*args: Any, **kwargs: Any) -> Any:
        opts = real(*args, **kwargs)
        layer = opts.feature_layer
        layer.width = FEATURE_LAYER["width"]
        layer.resolution.x = layer.resolution.y = FEATURE_LAYER["screen"]
        layer.minimap_resolution.x = layer.minimap_resolution.y = FEATURE_LAYER["minimap"]
        return opts

    setattr(proto, "InterfaceOptions", with_feature_layer)  # noqa: B010 (mypy: a proto class)
    try:
        yield
    finally:
        setattr(proto, "InterfaceOptions", real)  # noqa: B010


DISPLAY_ARGUMENT = "-displayMode"  # SC2's command line: 0 windowed (copilot/display.py)


@contextmanager
def display_mode(number: int, window: Mapping[str, str] | None = None) -> Iterator[None]:
    """SC2 started inside opens with `-displayMode number` (copilot/display.py), and on the
    monitor `window` names: SC2's -windowx -windowy -windowwidth -windowheight (copilot/screens.py
    window_arguments; none: SC2's own position). burnysc2 7.3 builds SC2's arguments in
    SC2Process.__init__ from the first player's `fullscreen` bool, `str(int(fullscreen))`: 0 or
    1, never 2; the window ones only when not fullscreen and given a resolution and a placement,
    which the copilot never gives. Its constructor is wrapped while the game starts and the
    arguments set after it ran; SC2Process._launch puts every `_arguments` item on the command
    line. 0 and no window: nothing wrapped (burnysc2's own windowed start). A burnysc2 without
    `_arguments`: the console says so and SC2 opens as burnysc2 starts it (tests/test_display.py
    checks burnysc2's source)."""
    extra = dict(window or {})
    if number == 0 and not extra:
        yield
        return
    from sc2.sc2process import SC2Process

    real = SC2Process.__init__

    def with_display_mode(self: Any, *args: Any, **kwargs: Any) -> None:
        real(self, *args, **kwargs)
        arguments = getattr(self, "_arguments", None)
        if isinstance(arguments, dict):
            arguments[DISPLAY_ARGUMENT] = str(number)
            arguments.update(extra)
        else:
            wanted = " ".join(
                [DISPLAY_ARGUMENT, str(number), *(f"{k} {v}" for k, v in extra.items())]
            )
            missing = f"burnysc2 has no SC2Process._arguments: {wanted} not set"
            print(f"[copilot] display: {missing}", flush=True)

    setattr(SC2Process, "__init__", with_display_mode)  # noqa: B010 (mypy: assigning a method)
    try:
        yield
    finally:
        setattr(SC2Process, "__init__", real)  # noqa: B010


@contextmanager
def on_launch(callback: Callable[[Any], object] | None) -> Iterator[None]:
    """`callback(process)` right after SC2Process._launch started SC2 (burnysc2 7.3: it returns
    the subprocess.Popen, `self._process = self._launch()` in __aenter__), while the game
    starts; copilot/sc2_window.py moves SC2's window from it. None: nothing wrapped. The
    callback's error is said on the console, never the game's (tests/test_sc2_window.py checks
    burnysc2's source)."""
    if callback is None:
        yield
        return
    from sc2.sc2process import SC2Process

    real = SC2Process._launch

    def launched(self: Any) -> Any:
        process = real(self)
        try:
            callback(process)
        except Exception as e:
            print(f"[copilot] screen: {type(e).__name__}: {e}", flush=True)
        return process

    setattr(SC2Process, "_launch", launched)  # noqa: B010 (mypy: assigning a method)
    try:
        yield
    finally:
        setattr(SC2Process, "_launch", real)  # noqa: B010


def clear_debug_draws(client: Any) -> None:
    """burnysc2's queued debug draws dropped, and its flag that the last step drew cleared, so
    its _after_step sends no request to clear the drawing (after leaving the game: bot.py)."""
    client._debug_draw_last_frame = False
    for queued in (
        client._debug_texts,
        client._debug_lines,
        client._debug_boxes,
        client._debug_spheres,
    ):
        queued.clear()


def game_results(client: Any) -> dict[Any, Any]:
    """SC2's result for each player as burnysc2 got it (its public result is ours only);
    empty with no client or no result yet."""
    return getattr(client, "_game_result", None) or {}


async def raw_request(client: Any, **request: Any) -> Any:
    """One request sent as it is and SC2's response: burnysc2 has no public call for a
    RequestAction of UI actions (the ledger's control groups)."""
    return await client._execute(**request)


# ---------------------------------------------------------------- hosting (copilot/runner.py)
# burnysc2's run_game hosts one game and closes SC2 (sc2/main.py _host_game). The runner hosts
# SC2 itself, as _host_game does, so that `!restart` can play the next game on the same SC2
# (deviation 347; spike R1, docs/restart-spikes/README.md): these are _host_game's own steps.


async def create_game(
    server: Any, map_settings: Any, players: list[Any], realtime: bool, seed: int | None
) -> Any:
    """The game created on this SC2 (burnysc2's _setup_host_game): a Client to join it with.
    RuntimeError when SC2 refuses it."""
    from sc2.main import _setup_host_game

    return await _setup_host_game(server, map_settings, players, realtime, seed)


async def play_game(
    client: Any, player_id: int, bot: Any, realtime: bool, game_time_limit: int | None
) -> Any:
    """One game's loop for `bot` on a joined client (burnysc2's _play_game_ai): on_start, every
    step, on_end at the game's result. A restarted game runs a new bot through it again on
    the same client (R1: as in a first game)."""
    from sc2.main import _play_game_ai

    return await _play_game_ai(client, player_id, bot, realtime, game_time_limit)


async def restart_game(client: Any) -> dict[str, Any]:
    """RequestRestartGame (sc2api.proto: "Single player only. Reinitializes the game with the
    same player setup"; one API client and Computers count as single player, R1). Empty when
    SC2 restarted it, and the Client's state of the last game is reset (reset_after_restart);
    else what SC2 said: `error` (a ResponseRestartGame.Error name), `details`,
    `need_hard_reset`. ProtocolError (burnysc2) when the response has an error of its own."""
    from s2clientprotocol import sc2api_pb2 as sc_pb

    response = await client._execute(restart_game=sc_pb.RequestRestartGame())
    answer = response.restart_game
    out: dict[str, Any] = {}
    if answer.HasField("error"):
        out["error"] = sc_pb.ResponseRestartGame.Error.Name(answer.error)
    if answer.error_details:
        out["details"] = answer.error_details
    if answer.need_hard_reset:
        out["need_hard_reset"] = True
    if not out:
        reset_after_restart(client)
    return out


def reset_after_restart(client: Any) -> None:
    """What burnysc2's Client keeps from the last game (R1's reset_client): its result (set,
    the next game would end at its first observation) and the debug drawings' state (a drawing
    the same as the last one sent is not sent again)."""
    client._game_result = None
    client._debug_hash_tuple_last_iteration = (0, 0, 0, 0)
    clear_debug_draws(client)


def sc2_process(server: Any) -> Any:
    """The SC2 process burnysc2 started for `server` (its Controller): a Popen, or None."""
    return getattr(getattr(server, "_process", None), "_process", None)


async def sc2_still_running(server: Any, wait_s: float = 2.0, every_s: float = 0.25) -> bool:
    """After the connection to SC2 closed: is SC2 still running `wait_s` later? Yes after its
    menu's Restart (Steven's runs/20261216-104423: no KILLED in the log); no when it was
    closed or crashed (R1 `kill`: the same errors, the process gone)."""
    import asyncio

    process = sc2_process(server)
    if process is None:
        return False
    waited = 0.0
    while True:
        if process.poll() is not None:
            return False
        if waited >= wait_s:
            return True
        await asyncio.sleep(every_s)
        waited += every_s


# SC2's status (burnysc2's sc2.data.Status, sc2api.proto's names) while the player is still in
# the game after its result: ended (its end screen, or back in the game with 返回游戏), in_game,
# in_replay (倒回, if SC2 offers it in an API game: not seen). Any other (launched: the game left
# through the API, deviation 370's stand-in for the score screen) ends the end's wait.
STILL_IN_GAME = frozenset({"in_game", "in_replay", "ended"})

# One check of the end's wait (deviation 371): these requests, one after another on the game's
# connection. Deviation 370 sent the ping alone, but after Steven's real click on the score
# screen SC2 went on answering it `ended` (runs/endleave-check-20261218-210433) while a request
# after it got no answer (runs/endleave-check-20261218-212242: the observation, until the
# connection was closed 56 s later).
CHECK_REQUESTS = ("ping", "query", "observation", "game_info")
# A check not finished in this time: the player has left the game (game.end_check_within_s).
# Before the click SC2 answered every request within 16 ms (one tick of Windows' clock), a whole
# check within about 50 ms: 1.5 s is 30 times that, room for SC2 drawing a few frames a second;
# with a check every 0.5 s the wait ends at most 2 s after SC2 stops answering.
CHECK_WITHIN_S = 1.5
# the empty query's answer once the game has its result, every check while he is still in it
# (sc2api: "Not supported if game has already ended"; burnysc2's is_game_over_error): matched
# loosely, for the query alone
QUERY_ENDED = "already ended"

# why the end's wait (linger) ended
LINGER_TIME = "time"  # its seconds ran out
LINGER_CLOSED = "closed"  # SC2 was closed
LINGER_LEFT = "left"  # the player left the game: SC2 said so (a status, an error answer)
# the player left the game: a check got no answer within CHECK_WITHIN_S (the score screen,
# deviation 371); its request is still out, so nothing more may be sent on the connection
LINGER_UNANSWERED = "unanswered"
LINGER_LOST = "lost"  # the connection is gone while SC2 still runs


@dataclass
class GameCheck:
    """One check of the end's wait (check_game): when it began and finished, the request out now,
    every answer (request, "ok" / "error" / "gone", SC2's status or error, seconds) and the
    verdict: "in" (still in the game), "left", or "gone" (the connection closed), and what said
    so."""

    began: float = field(default_factory=time.monotonic)
    finished: float | None = None
    asking: str | None = None
    answers: list[tuple[str, str, str, float]] = field(default_factory=list)
    verdict: str = "in"
    said: str = ""


async def ask_sc2(client: Any, request: str) -> tuple[str, str]:
    """One request of a check (CHECK_REQUESTS) on the game's connection: ("ok", SC2's status
    name), ("error", SC2's error answer) or ("gone", why: the connection closed; SC2 closing or
    crashed). Nothing raises: anything else unexpected is an "error"."""
    from s2clientprotocol import query_pb2
    from s2clientprotocol import sc2api_pb2 as sc_pb
    from sc2.data import Status
    from sc2.protocol import ConnectionAlreadyClosedError, ProtocolError

    try:
        if request == "ping":
            answer = await client.ping()
        elif request == "query":
            answer = await client._execute(query=query_pb2.RequestQuery())
        elif request == "observation":
            answer = await client._execute(observation=sc_pb.RequestObservation())
        else:
            answer = await client._execute(game_info=sc_pb.RequestGameInfo())
    except (ConnectionAlreadyClosedError, OSError) as e:
        return "gone", f"{type(e).__name__}: {e}"
    except ProtocolError as e:
        return "error", str(e)
    except Exception as e:  # the end's wait raises nothing
        return "error", f"{type(e).__name__}: {e}"
    try:
        return "ok", str(Status(answer.status).name)
    except ValueError:
        return "ok", "unknown"


async def check_game(client: Any, check: GameCheck) -> None:
    """One check of the end's wait: CHECK_REQUESTS one at a time (never two out on the
    connection, never cancelled: burnysc2 waits for a cancelled request's answer, and exits on a
    second cancel), each answer into `check`. It stops at the first that says he has left (a
    status not in STILL_IN_GAME; an error answer, but the query's QUERY_ENDED) or that the
    connection is gone."""
    try:
        for request in CHECK_REQUESTS:
            check.asking = request
            began = time.monotonic()
            kind, text = await ask_sc2(client, request)
            check.answers.append((request, kind, text, round(time.monotonic() - began, 3)))
            check.asking = None
            if kind == "gone":
                check.verdict, check.said = "gone", f"{request}: {text}"
            elif kind == "error" and not (request == "query" and QUERY_ENDED in text.lower()):
                check.verdict, check.said = "left", f"{request} answered an error: {text}"
            elif kind == "ok" and text not in STILL_IN_GAME:
                check.verdict, check.said = "left", f"{request}: status {text}"
            if check.verdict != "in":
                return
    finally:
        check.finished = time.monotonic()


@dataclass
class Lingered:
    """How the end's wait (linger) ended: why (LINGER_*), after how many seconds, the checks SC2
    answered in full and the slowest of them, what said he left or that the connection went,
    the last check's answers, and with LINGER_UNANSWERED the request SC2 never answered and when
    its check began (seconds into the wait). Into the run's copilot.log (deviation 371)."""

    why: str
    seconds: float = 0.0
    checks: int = 0
    slowest_s: float = 0.0
    said: str = ""
    unanswered: str | None = None
    asked_at_s: float | None = None
    answers: list[tuple[str, str, str, float]] = field(default_factory=list)

    def text(self) -> str:
        """One line, as "unanswered after 12.03 s: no answer to observation in 1.50 s, its
        check began at 10.52 s (ping ended 0.000 s, query error ['Not supported if game has
        already ended'] 0.016 s); 21 checks answered, the slowest 0.031 s"."""
        line = f"{self.why} after {self.seconds:.2f} s"
        if self.unanswered is not None and self.asked_at_s is not None:
            waited = self.seconds - self.asked_at_s
            line += f": no answer to {self.unanswered} in {waited:.2f} s, its check began at "
            line += f"{self.asked_at_s:.2f} s"
        elif self.said:
            line += f": {self.said}"
        if self.answers:
            told = (
                f"{r} {t if k == 'ok' else f'{k} {t}'} {s:.3f} s" for r, k, t, s in self.answers
            )
            line += f" ({', '.join(told)})"
        return f"{line}; {self.checks} checks answered, the slowest {self.slowest_s:.3f} s"


async def linger(
    server: Any,
    seconds: float,
    client: Any = None,
    every_s: float = 0.25,
    ask_every_s: float = 0.5,
    within_s: float = CHECK_WITHIN_S,
) -> Lingered:
    """SC2 left open `seconds` after a person's game, its replay saved (the game's own end
    screen; deviation 364). SC2's process is polled every `every_s`: closed, the wait ends at
    once (LINGER_CLOSED). With `client` (game.end_close_on_leave; deviations 370, 371) SC2 is
    also checked on the game's connection every `ask_every_s` (check_game: a ping, the empty
    query, the observation, the game info): once the player has left the game (he clicked the
    score screen: an API game has no menu screens, SC2's window goes black) it ends at once
    too: LINGER_LEFT when SC2 said so, LINGER_UNANSWERED when a check has not finished within
    `within_s` (after the real click SC2 answers the ping, never the observation). Otherwise
    LINGER_TIME; a check still out when the time runs out has the rest of its `within_s`. One
    check at a time, never cancelled; after LINGER_UNANSWERED nothing more is sent (close_sc2).
    The connection gone: LINGER_CLOSED when SC2's process goes within a second, else
    LINGER_LOST."""
    import asyncio

    process = sc2_process(server)
    start = time.monotonic()
    end = start + seconds
    check: GameCheck | None = None
    checking: asyncio.Task[None] | None = None
    next_ask = start
    checks, slowest = 0, 0.0

    def ended(why: str, **seen: Any) -> Lingered:
        took = round(time.monotonic() - start, 3)
        return Lingered(why, took, checks, round(slowest, 3), **seen)

    while True:
        if process is not None and process.poll() is not None:
            return ended(LINGER_CLOSED)
        now = time.monotonic()
        if check is not None and checking is not None:
            seen = {"said": check.said, "answers": check.answers}
            if checking.done():
                if check.verdict == "gone":  # SC2 closing (its process goes), or the connection
                    running = await sc2_still_running(server, wait_s=1.0, every_s=every_s)
                    return ended(LINGER_LOST if running else LINGER_CLOSED, **seen)
                if check.verdict == "left":
                    return ended(LINGER_LEFT, **seen)
                checks += 1
                slowest = max(slowest, (check.finished or now) - check.began)
                check = checking = None
            elif now - check.began >= within_s:
                out = check.asking or "none (between requests)"
                began = round(check.began - start, 3)
                return ended(LINGER_UNANSWERED, unanswered=out, asked_at_s=began, **seen)
        if now >= end:
            if checking is None or check is None:
                return ended(LINGER_TIME)
            await asyncio.wait({checking}, timeout=max(0.0, check.began + within_s - now))
            continue  # its answers judged as any, or unanswered
        if client is not None and check is None and now >= next_ask:
            check = GameCheck()
            checking = asyncio.create_task(check_game(client, check))
            next_ask = now + ask_every_s
        pause = min(every_s, end - now)
        if checking is None or check is None:
            await asyncio.sleep(pause)
        else:  # its answer as soon as it comes, its time up at the latest
            pause = min(pause, max(0.0, check.began + within_s - now))
            await asyncio.wait({checking}, timeout=pause)


async def close_sc2(server: Any, wait_s: float = 2.0, every_s: float = 0.05) -> bool:
    """SC2 ended now, after LINGER_UNANSWERED (deviation 371): a request is still out on the
    game's connection, so nothing more is sent (no quit), and closing the connection first
    would wait for SC2's own close frame. Its process is terminated, as burnysc2's kill switch
    does; True once it has gone (forgotten, so the kill switch logs no `KILLED`; SC2Process
    still closes the connection, which ends the request still out, the temporary folder and
    the port). False when it still runs `wait_s` later: the kill switch tries again."""
    import asyncio

    process = sc2_process(server)
    if process is None:
        return True
    with suppress(OSError):  # gone already
        process.terminate()
    waited = 0.0
    while process.poll() is None:
        if waited >= wait_s:
            return False
        await asyncio.sleep(every_s)
        waited += every_s
    forget_exited(server)
    return True


def forget_exited(server: Any) -> None:
    """SC2 closed by the player during the end's wait (linger): burnysc2's kill switch then
    leaves it alone, where it would kill the exited process and log `KILLED` as an error
    (sc2process.py _clean). Its websocket, temporary folder and port are cleaned as always."""
    sc2 = getattr(server, "_process", None)
    process = getattr(sc2, "_process", None)
    if process is not None and process.poll() is not None:
        sc2._process = None  # type: ignore[union-attr]
