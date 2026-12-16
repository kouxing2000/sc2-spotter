"""!restart (Steven, 2026-12-16: "做 !restart"; deviation 347; spike R1): the chat word, the bot
ending its game for it, the runner's own hosting loop playing the next games on the same SC2
(state reset, run folders, the fallback), and the closed connection of SC2's own menu Restart.
No SC2: SC2Process, the game's creation and burnysc2's game loop are faked."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import ClientConnectionResetError
from fakes import Game, config
from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.data import Result

from copilot import compat, runner
from copilot.bot import ConnectionLost, CopilotBot, RestartGame
from copilot.coach.messages import load_messages
from copilot.coach.voice import RecordingSpeaker
from copilot.control.chat import RESTART, ControlAction, parse_chat
from copilot.control.listing import help_chat

ZH, EN = load_messages(language="zh"), load_messages(language="en")
WINDOWED = {"game": {"display_mode": "windowed"}}  # never the machine's own SC2 settings


# ---------------------------------------------------------------- the chat word


def test_the_word() -> None:
    assert parse_chat("!restart") == ControlAction(RESTART)
    assert parse_chat("  !RESTART ") == ControlAction(RESTART)
    assert parse_chat("!restart now") == ControlAction("unknown", text="!restart now")


def test_unattended_runs_ignore_it() -> None:
    """Scenarios, simtests, autotests, suites (and the sandbox, the drill): the runner cannot
    restart them, so the word asks for nothing; "这局不能重开" (nobody hears it unattended)."""
    g = Game(config())
    assert g.copilot.controls.restart_allowed is False  # the bot sets it for copilot play
    g.chat = ["!restart"]
    g.tick()
    assert g.copilot.controls.restart_wanted is False
    assert (ZH.reminder("restart_not_here"), True) in g.speaker.lines
    (event,) = [e for e in g.telemetry.of("control") if e["action"] == RESTART]
    assert event["on"] is False and event["source"] == "chat"


def test_a_person_s_game_asks_once_and_says_so() -> None:
    g = Game(config())
    g.copilot.controls.restart_allowed = True
    g.chat = ["!restart"]
    g.tick()
    assert g.copilot.controls.restart_wanted is True
    assert g.speaker.lines[-1] == (ZH.reminder("restart"), True) == ("重新开始", True)
    g.chat = ["!restart"]  # typed again before the game restarted: nothing more
    g.tick()
    assert [line for line in g.speaker.lines if line[0] == "重新开始"] == [("重新开始", True)]
    events = [e["on"] for e in g.telemetry.of("control") if e["action"] == RESTART]
    assert events == [True, None]


def test_help_lists_it_and_says_unattended_runs_ignore_it() -> None:
    g = Game(config())
    for messages, ignored in ((ZH, "无人值守"), (EN, "unattended runs ignore it")):
        lines = help_chat(messages, g.copilot.switch_list())
        (line,) = [x for x in lines if "!restart" in x]
        assert ignored in line and messages.reminder("help_restart") in line
    for messages in (ZH, EN):  # each line the runner and the bot say
        for key in ("restart", "restart_not_here", "menu_restart", "help_restart"):
            assert messages.reminder(key), key


# ---------------------------------------------------------------- the bot


def a_bot(interactive: bool = False, restartable: bool = True) -> CopilotBot:
    bot = CopilotBot(config(WINDOWED), interactive=interactive, restartable=restartable)
    bot.state = SimpleNamespace(game_loop=448)  # type: ignore[assignment]
    return bot


class ClosingSpeaker(RecordingSpeaker):
    def __init__(self) -> None:
        super().__init__()
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def test_the_next_step_ends_the_game_and_on_end_lets_the_line_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from copilot import bot as bot_module

    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(bot_module.asyncio, "sleep", sleep)
    bot = a_bot(interactive=True)
    speaker = ClosingSpeaker()
    bot.copilot.speaker = speaker
    bot.copilot.controls.restart_wanted = True
    with pytest.raises(RestartGame):
        asyncio.run(bot.on_step(7))
    assert bot.restart_asked_at is not None and bot.steps == 0  # before anything of the step
    assert not isinstance(RestartGame(), Exception)  # past burnysc2's `except Exception`
    bot.client = SimpleNamespace(_game_result={1: Result.Victory})  # type: ignore[assignment]
    asyncio.run(bot.on_end(Result.Undecided))
    assert speaker.closed == 0 and slept == []  # "重新开始" plays on; no end-screen wait
    played = a_bot(interactive=True)
    played.copilot.speaker = (other := ClosingSpeaker())
    played.client = SimpleNamespace(_game_result={1: Result.Victory})  # type: ignore[assignment]
    asyncio.run(played.on_end(Result.Victory))
    assert other.closed == 1 and slept == [5.0]  # an ordinary end: as before


def test_a_closed_connection_in_a_step_passes_burnysc2_as_connection_lost() -> None:
    bot = a_bot()

    async def step(iteration: int) -> None:
        raise ClientConnectionResetError("Cannot write to closing transport")

    bot._step = step  # type: ignore[method-assign]
    with pytest.raises(ConnectionLost) as lost:
        asyncio.run(bot.on_step(1))
    assert isinstance(lost.value.__cause__, ClientConnectionResetError)
    assert not isinstance(lost.value, Exception)


# ---------------------------------------------------------------- the hosting loop (faked SC2)


class FakePopen:
    def __init__(self) -> None:
        self.exit_code: int | None = None  # None: SC2 running

    def poll(self) -> int | None:
        return self.exit_code


class FakeServer:
    def __init__(self) -> None:
        self._process = SimpleNamespace(_process=FakePopen())
        self.pings = 0

    async def ping(self) -> None:
        self.pings += 1


class FakeClient:
    """burnysc2's Client as the runner and compat use it."""

    def __init__(self, sc2: FakeSC2) -> None:
        self.sc2 = sc2
        self.save_replay_path: str | None = None
        self.raw_affects_selection = False
        self.in_game = True
        self.left = 0
        self.quit_ = 0
        self.joined: list[Any] = []
        self.saved: list[str] = []
        self._game_result: dict[int, Result] | None = None
        self._debug_hash_tuple_last_iteration = (1, 2, 3, 4)
        self._debug_draw_last_frame = True
        self._debug_texts: list[Any] = ["drawn"]
        self._debug_lines: list[Any] = []
        self._debug_boxes: list[Any] = []
        self._debug_spheres: list[Any] = []

    async def join_game(self, name: Any = None, race: Any = None) -> int:
        self.joined.append(race)
        return 1

    async def save_replay(self, path: str) -> None:
        Path(path).write_bytes(b"replay")
        self.saved.append(path)

    async def leave(self) -> None:
        self.left += 1
        self.in_game = False

    async def quit(self) -> None:
        self.quit_ += 1

    async def _execute(self, **request: Any) -> Any:
        assert list(request) == ["restart_game"]
        self.sc2.restart_requests += 1
        answer = self.sc2.answers.pop(0) if self.sc2.answers else sc_pb.ResponseRestartGame()
        return sc_pb.Response(restart_game=answer)


class FakeSC2:
    """SC2Process, the game's creation and burnysc2's game loop, faked. `plan`: how each game
    ends, in turn: "restart" (the bot's next step after !restart), "victory", "drop" (the
    connection closes in burnysc2's loop), "lost" (it closes in the bot's step)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, plan: list[str]) -> None:
        self.plan = list(plan)
        self.answers: list[sc_pb.ResponseRestartGame] = []
        self.server = FakeServer()
        self.clients: list[FakeClient] = []
        self.bots: list[CopilotBot] = []
        self.speakers: list[RecordingSpeaker] = []
        self.restart_requests = 0
        self.reset_seen: list[Any] = []
        fake = self

        class Process:
            def __init__(self, fullscreen: bool = False, **_: Any) -> None:
                pass

            async def __aenter__(self) -> FakeServer:
                return fake.server

            async def __aexit__(self, *_: Any) -> None:
                pass

        async def create_game(server: Any, map_settings: Any, *_: Any) -> FakeClient:
            client = FakeClient(fake)
            fake.clients.append(client)
            return client

        async def still_running(server: Any, wait_s: float = 2.0, every_s: float = 0.25) -> bool:
            return compat.sc2_process(server).poll() is None

        monkeypatch.setattr("sc2.sc2process.SC2Process", Process)
        monkeypatch.setattr(compat, "create_game", create_game)
        monkeypatch.setattr(compat, "play_game", self.play_game)
        monkeypatch.setattr(compat, "sc2_still_running", still_running)
        monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
        monkeypatch.setattr("sc2.maps.get", lambda name: name)

    async def play_game(
        self, client: FakeClient, player_id: int, bot: CopilotBot, realtime: bool, limit: Any
    ) -> Result:
        self.bots.append(bot)
        # what the last game left on the client is gone (compat.reset_after_restart)
        self.reset_seen.append((client._game_result, client._debug_texts))
        bot.client = client  # type: ignore[assignment]
        bot.state = SimpleNamespace(game_loop=224 * len(self.bots))  # type: ignore[assignment]
        bot.copilot.speaker = speaker = RecordingSpeaker()
        self.speakers.append(speaker)
        bot.steps, bot.first_step_at = 3, time.perf_counter()
        client._debug_texts, client._game_result = ["drawn"], None
        how = self.plan.pop(0)
        if how == "restart":
            bot.copilot.controls.restart_wanted = True  # !restart typed last step
            await bot.on_step(4)  # raises RestartGame
        if how == "drop":
            raise ClientConnectionResetError("Cannot write to closing transport")
        if how == "lost":

            async def step(iteration: int) -> None:
                raise ConnectionResetError("the connection is gone")

            bot._step = step  # type: ignore[method-assign]
            await bot.on_step(4)  # raises ConnectionLost
        client._game_result = {1: Result.Victory}
        await bot.on_end(Result.Victory)
        return Result.Victory


def play(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, plan: list[str], **kw: Any
) -> tuple[FakeSC2, runner.GameOutcome]:
    sc2 = FakeSC2(monkeypatch, plan)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    outcome = runner.run_copilot_game(
        config(WINDOWED), realtime=False, print_summary=False, restartable=True, **kw
    )
    return sc2, outcome


def summary_of(outcome: runner.GameOutcome) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((outcome.run_dir / "summary.json").read_text("utf-8"))
    return data


def events_of(outcome: runner.GameOutcome) -> list[dict[str, Any]]:
    text = (outcome.run_dir / "events.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_two_restarts_then_the_game_s_end(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The first restart through RequestRestartGame; SC2 refuses the second (LaunchError), so
    the game is left and a new one created and joined on the same SC2. Each game: a new bot
    and run folder with its replay and summary; the client's state of the last game reset."""
    refused = sc_pb.ResponseRestartGame(error=sc_pb.ResponseRestartGame.LaunchError)
    sc2 = FakeSC2(monkeypatch, ["restart", "restart", "victory"])
    sc2.answers = [sc_pb.ResponseRestartGame(), refused]
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    last = runner.run_copilot_game(
        config(WINDOWED), realtime=False, print_summary=False, restartable=True
    )
    games = [*last.earlier, last]
    assert [g.result for g in games] == ["Restarted", "Restarted", "Victory"]
    assert [g.error for g in games] == [None, None, None]
    assert len({g.run_dir for g in games}) == 3 and len(set(map(id, sc2.bots))) == 3
    assert all(bot.restartable for bot in sc2.bots)
    for game in games:
        assert (game.run_dir / runner.REPLAY_NAME).read_bytes() == b"replay"
        assert (game.run_dir / "config.snapshot.yaml").is_file()
        assert summary_of(game)["result"] == game.result
    first, second, third = (summary_of(g) for g in games)
    assert "restart" not in first
    assert second["restart"]["from"] == games[0].run_dir.name
    assert second["restart"]["method"] == "api" and second["restart"]["restart"] == 1
    assert third["restart"]["method"] == "new_game"
    assert third["restart"]["api"] == {"error": "LaunchError"}
    for began in (second["restart"], third["restart"]):
        assert 0 <= began["response_s"] <= began["first_step_s"]
    # RequestRestartGame twice on the first client; the fallback: left, a new client joined
    assert sc2.restart_requests == 2 and len(sc2.clients) == 2
    old, new = sc2.clients
    assert old.left == 1 and new.left == 1 and new.quit_ == 1 and old.quit_ == 0
    assert sc2.server.pings == 2  # SC2 started, then before the new game
    # the API restart reset the client: no result, no drawings of the last game left
    assert sc2.reset_seen[1] == (None, [])
    assert old._debug_hash_tuple_last_iteration == (0, 0, 0, 0)
    # the restart said in the new game's events; the old game's end says it was restarted
    (restart_event,) = [e for e in events_of(games[1]) if e["kind"] == "restart"]
    assert restart_event["method"] == "api"
    (end,) = [e for e in events_of(games[0]) if e["kind"] == "end"]
    assert end["restarted"] is True and end["result"] == "Undecided"


def test_a_scenario_can_try_the_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    hooks = SimpleNamespace(new_game_restarts=frozenset({1}))

    async def nothing(bot: Any) -> None:
        return None

    hooks.on_start = hooks.on_step = nothing
    sc2, last = play(monkeypatch, tmp_path, ["restart", "victory"], scenario=hooks)
    assert sc2.restart_requests == 0 and len(sc2.clients) == 2
    assert summary_of(last)["restart"]["method"] == "new_game"


def test_the_menu_restart_ends_with_one_line_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC2's own menu Restart: the connection closes, SC2 runs on (R1). One line that points to
    !restart, the voice says it, the run folder's summary and events kept."""
    sc2, outcome = play(monkeypatch, tmp_path, ["drop"])
    out = capsys.readouterr()
    assert outcome.error == runner.MENU_RESTART
    assert out.out.count(runner.MENU_RESTART) == 1 and "!restart" in runner.MENU_RESTART
    assert "Traceback" not in out.out + out.err
    summary = summary_of(outcome)
    assert summary["ended"] == "menu_restart" and summary["error"] == runner.MENU_RESTART
    assert sc2.speakers[0].lines == [(ZH.reminder("menu_restart"), True)]
    (lost,) = [e for e in events_of(outcome) if e["kind"] == "connection_lost"]
    assert lost["sc2_running"] is True and lost["text"] == runner.MENU_RESTART


def test_sc2_gone_is_the_game_s_error_as_before(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The same closed connection with SC2 closed or crashed: the error itself, as before
    (copilot/gui.py says "StarCraft II was closed"); from a step too (ConnectionLost)."""
    for plan, error in (
        ("drop", "ClientConnectionResetError: Cannot write to closing transport"),
        ("lost", "ConnectionResetError: the connection is gone"),
    ):
        sc2 = FakeSC2(monkeypatch, [plan])
        sc2.server._process._process.exit_code = 1
        monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / plan)
        outcome = runner.run_copilot_game(config(WINDOWED), realtime=False, print_summary=False)
        assert outcome.error == error, plan
        assert "ended" not in summary_of(outcome)


def test_the_closed_connection_from_a_step_when_sc2_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, outcome = play(monkeypatch, tmp_path, ["lost"])
    assert outcome.error == runner.MENU_RESTART


def test_whether_sc2_still_runs() -> None:
    running, gone = FakePopen(), FakePopen()
    gone.exit_code = 0

    def server(process: Any) -> Any:
        return SimpleNamespace(_process=SimpleNamespace(_process=process))

    def check(s: Any) -> bool:
        return asyncio.run(compat.sc2_still_running(s, wait_s=0.02, every_s=0.01))

    assert check(server(running)) is True
    assert check(server(gone)) is False
    assert check(SimpleNamespace()) is False  # no process at all


def test_the_window_says_the_menu_restart(tmp_path: Path) -> None:
    from copilot.gui import outcome_of

    summary = {"result": None, "race": "protoss", "game_seconds": 148.9}
    summary.update(error=runner.MENU_RESTART, ended=runner.ENDED_MENU_RESTART)
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    zh = outcome_of(1, tmp_path, "zh").headline
    en = outcome_of(1, tmp_path, "en").headline
    assert "!restart" in zh and "重新开始" in zh and "出错" not in zh and "2:28" in zh
    assert "!restart" in en and "menu Restart" in en and "error" not in en
