"""The end of a game (copilot/runner.py Session._end): the replay is saved the moment SC2's result
comes, then a game you play stays open game.end_linger_s (60 s), its summary printed first, then
the game is left and SC2 quit (Steven 2026-12-13, deviation 255; 2026-12-17, deviation 364: "游戏
结束是不是可以停在得分画面啊不要急于结束啊", after his 3v3 runs/20261217-210744 lost its replay:
he clicked the score screen in the old 5 s wait, which came before the replay). He may leave the
game in SC2 during the wait (score screen) or close SC2 (the wait ends at once). No SC2:
SC2Process, the game's creation and burnysc2's game loop are faked; the wait is compat.linger."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import ClientConnectionResetError
from fakes import config
from sc2.data import Result
from sc2.protocol import ProtocolError

from copilot import compat, runner
from copilot.bot import CopilotBot

WINDOWED = {"display_mode": "windowed"}  # never the machine's own SC2 settings
NOT_INITIALIZED = "['Game not initialized.']"  # SC2's answer once he left the game (his 3v3)


class FakePopen:
    """SC2's process: running until `exit_after` polls (None: never exits)."""

    def __init__(self, exit_after: int | None = None) -> None:
        self.exit_after = exit_after
        self.polls = 0

    def poll(self) -> int | None:
        self.polls += 1
        if self.exit_after is not None and self.polls > self.exit_after:
            return 0
        return None


class FakeClient:
    """burnysc2's Client as the runner uses it; every call goes into `sc2.calls`, in order."""

    def __init__(self, sc2: FakeSC2) -> None:
        self.sc2 = sc2
        self.save_replay_path: str | None = None
        self.raw_affects_selection = False
        self._game_result: dict[int, Result] | None = None

    async def join_game(self, name: Any = None, race: Any = None) -> int:
        return 1

    async def save_replay(self, path: str) -> None:
        self.sc2.calls.append("save_replay")
        if self.sc2.save_error is not None:
            raise self.sc2.save_error
        Path(path).write_bytes(b"replay")

    async def leave(self) -> None:
        self.sc2.calls.append("leave")
        if self.sc2.left_in_sc2:  # SC2 left the game on his click: the request fails
            raise ProtocolError(NOT_INITIALIZED)

    async def quit(self) -> None:
        self.sc2.calls.append("quit")
        if self.sc2.left_in_sc2:
            raise ClientConnectionResetError("Cannot write to closing transport")


class FakeSC2:
    """One game that ends with SC2's result (Victory). `linger`: what happens in the wait
    ("wait": the time runs out; "leave": he clicks the score screen, then the time runs out);
    None: compat.linger itself runs, on `popen` (he closes SC2 when it exits)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, linger: str | None = "wait") -> None:
        self.how = linger
        self.calls: list[str] = []
        self.save_error: Exception | None = None
        self.left_in_sc2 = False
        self.popen = FakePopen()
        self.server = SimpleNamespace(_process=SimpleNamespace(_process=self.popen))
        self.bots: list[CopilotBot] = []
        self.summary_at_wait: dict[str, Any] | None = None
        self.replay_at_wait: bool | None = None
        fake = self

        class Process:
            def __init__(self, fullscreen: bool = False, **_: Any) -> None:
                pass

            async def __aenter__(self) -> Any:
                async def ping() -> None:
                    return None

                fake.server.ping = ping
                return fake.server

            async def __aexit__(self, *_: Any) -> None:
                fake.calls.append("sc2 closed")

        async def create_game(server: Any, map_settings: Any, *_: Any) -> FakeClient:
            return FakeClient(fake)

        real_linger = compat.linger

        async def linger(server: Any, seconds: float, every_s: float = 0.25) -> bool:
            fake.calls.append(f"wait {seconds:g}")
            run_dir = fake.bots[-1].telemetry.path.parent  # type: ignore[attr-defined]
            summary = run_dir / "summary.json"
            if summary.is_file():
                fake.summary_at_wait = json.loads(summary.read_text(encoding="utf-8"))
            fake.replay_at_wait = (run_dir / runner.REPLAY_NAME).is_file()
            if fake.how is None:
                return await real_linger(server, seconds, every_s=0.01)
            fake.left_in_sc2 = fake.how == "leave"
            return False

        monkeypatch.setattr("sc2.sc2process.SC2Process", Process)
        monkeypatch.setattr(compat, "create_game", create_game)
        monkeypatch.setattr(compat, "play_game", self.play_game)
        monkeypatch.setattr(compat, "linger", linger)
        monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
        monkeypatch.setattr("sc2.maps.get", lambda name: name)

    async def play_game(
        self, client: FakeClient, player_id: int, bot: CopilotBot, realtime: bool, limit: Any
    ) -> Result:
        """burnysc2's _play_game_ai at SC2's result: the result on the client, then on_end."""
        self.bots.append(bot)
        bot.client = client  # type: ignore[assignment]
        bot.state = SimpleNamespace(game_loop=4000)  # type: ignore[assignment]
        bot.steps = 3
        client._game_result = {1: Result.Victory}
        await bot.on_end(Result.Victory)
        self.calls.append("on_end")
        return Result.Victory


def play(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sc2: FakeSC2,
    changes: dict[str, Any] | None = None,
    interactive: bool = True,
) -> runner.GameOutcome:
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    cfg = config({"game": {**WINDOWED, **(changes or {})}})
    return runner.run_copilot_game(
        cfg, realtime=interactive, interactive=interactive, print_summary=True
    )


def summary_of(outcome: runner.GameOutcome) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((outcome.run_dir / "summary.json").read_text("utf-8"))
    return data


def events_of(outcome: runner.GameOutcome, kind: str) -> list[dict[str, Any]]:
    text = (outcome.run_dir / "events.jsonl").read_text(encoding="utf-8")
    return [e for e in map(json.loads, text.splitlines()) if e["kind"] == kind]


def test_the_replay_first_then_the_summary_then_60_s_then_sc2_closes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """The shipped default (60 s), as `copilot play` starts a game: the replay is in the run
    folder and the summary printed and written before the wait; then the game left, SC2 quit."""
    assert config().game.end_linger_s == 60.0
    sc2 = FakeSC2(monkeypatch)
    outcome = play(monkeypatch, tmp_path, sc2)
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "leave", "quit", "sc2 closed"]
    assert sc2.replay_at_wait is True
    assert sc2.summary_at_wait is not None and sc2.summary_at_wait["result"] == "Victory"
    assert outcome.result == "Victory" and outcome.error is None
    assert (outcome.run_dir / runner.REPLAY_NAME).read_bytes() == b"replay"
    out = capsys.readouterr().out
    said = "[copilot] Victory: the replay is saved; SC2 stays open 60 s (game.end_linger_s)"
    assert said in out and "close it to finish sooner" in out
    assert out.index("result: Victory") < out.index(said) < out.index("60 s are up: SC2 closes")
    assert "Traceback" not in out and "replay_error" not in summary_of(outcome)
    (end,) = events_of(outcome, "end")
    (replay,) = events_of(outcome, "replay")
    assert end["linger_s"] == 60.0 and replay["saved"] is True
    assert replay["file"] == runner.REPLAY_NAME and replay["seconds"] < 1.0
    assert not private_game_lock.exists()  # the game lock released


def test_a_failed_replay_still_leaves_and_quits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The replay request fails (SC2 already left the game, or the connection closed): one
    line, an event and summary.json's replay_error; the game's own result stands, no error;
    the wait, the leave and the quit go on. Unattended (no wait) too."""
    for interactive, expected in (
        (True, ["on_end", "save_replay", "wait 60", "leave", "quit", "sc2 closed"]),
        (False, ["on_end", "save_replay", "leave", "quit", "sc2 closed"]),
    ):
        sc2 = FakeSC2(monkeypatch)
        sc2.save_error = ProtocolError(NOT_INITIALIZED)
        outcome = play(monkeypatch, tmp_path / str(interactive), sc2, interactive=interactive)
        assert sc2.calls == expected, interactive
        assert outcome.result == "Victory" and outcome.error is None
        summary = summary_of(outcome)
        assert summary["error"] is None
        assert summary["replay_error"] == f"ProtocolError: {NOT_INITIALIZED}"
        (replay,) = events_of(outcome, "replay")
        assert replay["saved"] is False and NOT_INITIALIZED in replay["error"]
        assert not (outcome.run_dir / runner.REPLAY_NAME).exists()
        out = capsys.readouterr().out
        assert out.count("[copilot] replay not saved: ProtocolError") == 1
        assert "Traceback" not in out
        assert ("Victory: no replay; SC2 stays open 60 s" in out) is interactive


def test_he_leaves_the_game_during_the_wait(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """He clicks the score screen (or returns to the game and leaves): SC2 stays open until the
    time is up; leaving then fails ("Game not initialized") and so may the quit, quietly."""
    sc2 = FakeSC2(monkeypatch, linger="leave")
    outcome = play(monkeypatch, tmp_path, sc2)
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "leave", "quit", "sc2 closed"]
    assert outcome.result == "Victory" and outcome.error is None
    assert summary_of(outcome)["error"] is None
    assert (outcome.run_dir / runner.REPLAY_NAME).is_file()
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert "Game not initialized" not in captured.out
    assert not private_game_lock.exists()


def test_closing_sc2_ends_the_wait_and_the_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """He closes SC2 in the wait: it ends at once (compat.linger itself here, polling SC2's
    process), nothing more is sent to SC2, burnysc2's kill switch forgets the exited process (no
    `KILLED`); the summary as at the result, no error, the game lock released."""
    sc2 = FakeSC2(monkeypatch, linger=None)
    sc2.popen.exit_after = 0  # gone at the wait's first look
    began = time.perf_counter()
    outcome = play(monkeypatch, tmp_path, sc2)
    assert time.perf_counter() - began < 10  # not the 60 s
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "sc2 closed"]
    assert sc2.server._process._process is None  # compat.forget_exited
    assert outcome.result == "Victory" and outcome.error is None
    assert summary_of(outcome)["error"] is None
    out = capsys.readouterr().out
    assert out.rstrip().endswith("[copilot] SC2 was closed")
    assert not private_game_lock.exists()


def test_linger_waits_and_ends_when_sc2_closes() -> None:
    """compat.linger: the whole time while SC2 runs; at once (the next poll) when it closes; no
    process (none to watch): the whole time."""

    def server(process: Any) -> Any:
        return SimpleNamespace(_process=SimpleNamespace(_process=process))

    def timed(s: Any, seconds: float) -> tuple[bool, float]:
        began = time.perf_counter()
        closed = asyncio.run(compat.linger(s, seconds, every_s=0.01))
        return closed, time.perf_counter() - began

    closed, took = timed(server(FakePopen()), 0.1)
    assert closed is False and 0.09 <= took < 1.0
    closing = FakePopen(exit_after=3)
    closed, took = timed(server(closing), 5.0)
    assert closed is True and took < 1.0 and closing.polls == 4
    closed, took = timed(SimpleNamespace(), 0.05)
    assert closed is False and took >= 0.04


def test_forget_exited_only_when_sc2_is_gone() -> None:
    running, gone = FakePopen(), FakePopen(exit_after=0)
    for popen, kept in ((running, True), (gone, False)):
        s = SimpleNamespace(_process=SimpleNamespace(_process=popen))
        compat.forget_exited(s)
        assert (s._process._process is popen) is kept
    compat.forget_exited(SimpleNamespace())  # no process: nothing to do


def test_no_wait_unattended_on_an_error_or_when_off() -> None:
    """Unattended (autotest, scenario, simtest, suite: not `interactive`), a game burnysc2
    ended on a step's error (it calls on_end with Defeat, SC2 gave no result), game.end_linger_s
    0, a test left at the wall limit, or !restart: no wait."""

    def ended(bot: CopilotBot, results: dict[int, Result] | None) -> CopilotBot:
        bot.client = SimpleNamespace(_game_result=results)  # type: ignore[assignment]
        return bot

    def played(changes: dict[str, Any] | None = None) -> CopilotBot:
        return CopilotBot(config({"game": {**WINDOWED, **(changes or {})}}), interactive=True)

    capped, restarted = played(), played()
    capped.wall_capped = True
    restarted.restart_asked_at = 1.0
    assert ended(played(), {1: Result.Victory}).end_linger_s() == 60.0
    cases = {
        "unattended": ended(CopilotBot(config({"game": WINDOWED})), {1: Result.Victory}),
        "error": ended(played(), None),
        "off": ended(played({"end_linger_s": 0}), {1: Result.Defeat}),
        "wall limit": ended(capped, {1: Result.Victory}),
        "restart": ended(restarted, {1: Result.Victory}),
    }
    for name, bot in cases.items():
        assert bot.end_linger_s() == 0.0, name


def test_unattended_games_do_not_wait(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Through the runner as the autotest, the scenarios, simtest and the suites start a game
    (not interactive): the replay, the game left and SC2 quit, no wait."""
    sc2 = FakeSC2(monkeypatch)
    outcome = play(monkeypatch, tmp_path, sc2, interactive=False)
    assert sc2.calls == ["on_end", "save_replay", "leave", "quit", "sc2 closed"]
    assert outcome.result == "Victory" and outcome.error is None


def test_on_end_returns_at_once() -> None:
    """on_end no longer waits (the runner does, after the replay); its `end` event still says
    how long SC2 stays open."""
    bot = CopilotBot(config({"game": WINDOWED}), interactive=True)
    bot.client = SimpleNamespace(_game_result={1: Result.Victory})  # type: ignore[assignment]
    bot.state = SimpleNamespace(game_loop=4000)  # type: ignore[assignment]
    began = time.perf_counter()
    asyncio.run(bot.on_end(Result.Victory))
    assert time.perf_counter() - began < 1.0 and bot.result == Result.Victory
