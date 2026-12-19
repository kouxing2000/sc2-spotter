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
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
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
# in_replay (倒回, if SC2 offers it in an API game: not seen). Any other (launched: he has left
# the game, its score screen, which an API game does not draw) ends the end's wait (deviation 370).
STILL_IN_GAME = frozenset({"in_game", "in_replay", "ended"})

# why the end's wait (linger) ended
LINGER_TIME = "time"  # its seconds ran out
LINGER_CLOSED = "closed"  # SC2 was closed
LINGER_LEFT = "left"  # the player left the game (the score screen) or SC2 answered an error
LINGER_LOST = "lost"  # the connection is gone, or SC2 gave no answer, while SC2 still runs


async def game_status(client: Any) -> str:
    """One ping on the game's connection after its result (deviation 370): SC2's status name
    (STILL_IN_GAME), "error" when SC2 answered with an error, "gone" when the connection is
    gone (SC2 closing or crashed)."""
    from sc2.data import Status
    from sc2.protocol import ConnectionAlreadyClosedError, ProtocolError

    try:
        answer = await client.ping()
    except (ConnectionAlreadyClosedError, OSError):
        return "gone"
    except ProtocolError:
        return "error"
    try:
        return str(Status(answer.status).name)
    except ValueError:
        return "unknown"


async def linger(
    server: Any,
    seconds: float,
    client: Any = None,
    every_s: float = 0.25,
    ask_every_s: float = 0.5,
) -> str:
    """SC2 left open `seconds` after a person's game, its replay saved (the game's own end
    screen; deviation 364). SC2's process is polled every `every_s`: closed, the wait ends at
    once (LINGER_CLOSED). With `client` (game.end_close_on_leave; deviation 370) SC2 is also
    pinged on the game's connection every `ask_every_s`: once the player has left the game
    (he clicked the score screen: an API game has no menu screens, SC2's window goes black)
    it ends at once too (LINGER_LEFT). Otherwise LINGER_TIME. One ping at a time, never
    cancelled (burnysc2 waits for a cancelled request's answer): one still out when the time
    runs out has a second more, then LINGER_LOST (nothing more is sent; SC2Process closes
    the connection and SC2)."""
    import asyncio
    import time

    process = sc2_process(server)
    end = time.monotonic() + seconds
    asking: asyncio.Task[str] | None = None
    next_ask = time.monotonic()
    while True:
        if process is not None and process.poll() is not None:
            return LINGER_CLOSED
        if asking is not None and asking.done():
            status, asking = asking.result(), None
            if status == "gone":  # SC2 closing (its process goes), or the connection alone
                running = await sc2_still_running(server, wait_s=1.0, every_s=every_s)
                return LINGER_LOST if running else LINGER_CLOSED
            if status not in STILL_IN_GAME:
                return LINGER_LEFT
        now = time.monotonic()
        if now >= end:
            if asking is None:
                return LINGER_TIME
            await asyncio.wait({asking}, timeout=1.0)  # its answer, then judged as any
            if not asking.done():
                return LINGER_LOST
            continue
        if client is not None and asking is None and now >= next_ask:
            asking = asyncio.create_task(game_status(client))
            next_ask = now + ask_every_s
        pause = min(every_s, end - now)
        if asking is None:
            await asyncio.sleep(pause)
        else:
            await asyncio.wait({asking}, timeout=pause)  # its answer as soon as it comes


def forget_exited(server: Any) -> None:
    """SC2 closed by the player during the end's wait (linger): burnysc2's kill switch then
    leaves it alone, where it would kill the exited process and log `KILLED` as an error
    (sc2process.py _clean). Its websocket, temporary folder and port are cleaned as always."""
    sc2 = getattr(server, "_process", None)
    process = getattr(sc2, "_process", None)
    if process is not None and process.poll() is not None:
        sc2._process = None  # type: ignore[union-attr]
