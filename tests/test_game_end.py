"""The end of a realtime game (deviation 216): Steven's game 20261208-204719 ended at 4:44, then
burnysc2's realtime loop asked SC2 for game loop 2**32 and stopped with "ValueError: Value out
of range: 4294967296", no result recorded. SC2 had answered the ended game's observation with
game_loop 2**32 - 1, and the loop asks again for that + 1 when the answer is past the step it
asked for. copilot.compat's Client.observation asks for no such game loop: the observation as
it is now, whose player_result burnysc2 reads as usual."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

import pytest
from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.client import Client
from sc2.data import Result

from copilot import compat

ENDED_LOOP = 0xFFFFFFFF  # what SC2 answered once the game had ended


class FakeClient:
    """burnysc2's Client as Client.observation uses it: `_execute` answers each request with
    the observation SC2 sent in Steven's game (game_loop 2**32 - 1, player 1 defeated), and
    the requests are kept; the game has ended (not in_game)."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.in_game = False
        self._renderer = None
        self._game_result: dict[int, Result] | None = None

    async def _execute(self, **request: Any) -> Any:
        self.requests.append(request["observation"])
        answer = sc_pb.ResponseObservation()
        answer.observation.game_loop = ENDED_LOOP
        answer.player_result.add(player_id=1, result=sc_pb.Defeat)
        answer.player_result.add(player_id=2, result=sc_pb.Victory)
        return sc_pb.Response(observation=answer, status=sc_pb.Status.ended)


def observe(client: FakeClient, game_loop: int | None) -> Any:
    compat.install()
    return asyncio.run(Client.observation(client, game_loop))  # type: ignore[arg-type]


def test_a_game_loop_past_a_uint32_is_the_observation_now() -> None:
    """What burnysc2's realtime loop did after the game ended: the step asked for, an answer
    past it (2**32 - 1), then that + 1. No ValueError; SC2's result is read."""
    client = FakeClient()
    requested_step = 6366 + 2
    state = observe(client, requested_step)
    assert state.observation.observation.game_loop > requested_step  # burnysc2: ask again
    state = observe(client, state.observation.observation.game_loop + 1)
    assert [r.HasField("game_loop") for r in client.requests] == [True, False]
    assert client.requests[0].game_loop == requested_step
    assert client._game_result == {1: Result.Defeat, 2: Result.Victory}
    assert compat.game_results(client) == {1: Result.Defeat, 2: Result.Victory}


def test_a_game_loop_in_range_is_asked_for_as_it_is() -> None:
    client = FakeClient()
    observe(client, ENDED_LOOP)  # the last one a uint32 holds
    observe(client, 22)
    assert [r.game_loop for r in client.requests] == [ENDED_LOOP, 22]
    observe(client, None)
    assert not client.requests[-1].HasField("game_loop")


def test_install_wraps_client_observation_once() -> None:
    compat.install()
    compat.install()  # idempotent: one wrapper, around burnysc2's own
    wrapped = Client.observation
    inner = getattr(wrapped, "__wrapped__", None)
    assert inner is not None and getattr(inner, "__wrapped__", None) is None
    assert inspect.iscoroutinefunction(wrapped) and wrapped.__name__ == "observation"


def test_burnysc2_still_asks_where_the_wrapper_expects() -> None:
    """compat.observation_in_range relies on these lines of burnysc2 7.3: a burnysc2 update
    that changes them fails here, not silently at the end of Steven's game."""
    import sc2.main

    loop = inspect.getsource(sc2.main._play_game_ai)
    assert "with suppress(ProtocolError):" in loop
    assert "requested_step = gs.game_loop + client.game_step" in loop
    assert "state = await client.observation(state.observation.observation.game_loop + 1)" in loop
    assert "if client._game_result:" in loop
    observation = inspect.getsource(inspect.unwrap(Client.observation))
    assert "if game_loop is not None:" in observation
    assert "if not self.in_game or result.observation.player_result:" in observation
    assert "self._game_result = player_id_to_result" in observation
    # the field the ValueError came from: a uint32
    field = sc_pb.RequestObservation.DESCRIPTOR.fields_by_name["game_loop"]
    assert field.type == field.TYPE_UINT32


def test_burnysc2_alone_fails_as_in_stevens_game() -> None:
    """Without the wrapper: the ValueError of 20261208-204719 (so the tests above test it)."""
    client = FakeClient()
    real = inspect.unwrap(Client.observation)
    with pytest.raises(ValueError, match="4294967296"):
        asyncio.run(real(client, ENDED_LOOP + 1))  # type: ignore[arg-type]
    assert client.requests == []
