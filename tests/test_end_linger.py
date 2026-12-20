"""The end of a game (copilot/runner.py Session._end): the replay is saved the moment SC2's result
comes, then a game you play stays open game.end_linger_s (60 s), its summary printed first, then
the game is left and SC2 quit (Steven 2026-12-13, deviation 255; 2026-12-17, deviation 364: "游戏
结束是不是可以停在得分画面啊不要急于结束啊", after his 3v3 runs/20261217-210744 lost its replay:
he clicked the score screen in the old 5 s wait, which came before the replay). He may leave the
game in SC2 during the wait (score screen) or close SC2: either ends the wait at once (leaving
since 2026-12-18, deviation 370: an API game has no score screen, SC2's window went black; SC2 is
checked every 0.5 s, game.end_close_on_leave; deviation 371: after the real click SC2 answers
the ping but never the observation, so a check unanswered in game.end_check_within_s means he
left). No SC2: SC2Process, the game's creation and burnysc2's game loop are faked; the wait is
compat.linger."""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import ClientConnectionResetError
from fakes import config
from sc2.data import Result, Status
from sc2.protocol import ConnectionAlreadyClosedError, ProtocolError

from copilot import compat, runner
from copilot.bot import CopilotBot

WINDOWED = {"display_mode": "windowed"}  # never the machine's own SC2 settings
NOT_INITIALIZED = "['Game not initialized.']"  # SC2's answer once he left the game (his 3v3)
QUERY_ENDED = "['Not supported if game has already ended']"  # the empty query, after the result
CHECK = ["ping", "query", "observation", "game_info"]  # one check, in its order


class FakePopen:
    """SC2's process: running until `exit_after` polls (None: never exits) or terminated (not
    when `stubborn`)."""

    def __init__(self, exit_after: int | None = None, stubborn: bool = False) -> None:
        self.exit_after = exit_after
        self.stubborn = stubborn
        self.polls = 0
        self.terminated = False

    def poll(self) -> int | None:
        self.polls += 1
        if self.terminated and not self.stubborn:
            return 1
        if self.exit_after is not None and self.polls > self.exit_after:
            return 0
        return None

    def terminate(self) -> None:
        self.terminated = True


class Answers:
    """SC2 answering the end's wait's checks (compat.check_game) on the game's connection: the
    status it says (`ended`: its end screen; `launched` from `left_after_s`), the empty query's
    known error, an error of `errors` for a request, the connection gone (`gone`), a request
    slower by `slow` seconds, or a request `hang` never answered (from `hang_after_s`: his click
    on the score screen). Every request into `asked` (request, seconds after the start);
    `out_max`: the most out at once."""

    def __init__(
        self,
        status: Status = Status.ended,
        left_after_s: float | None = None,
        errors: dict[str, Exception] | None = None,
        gone: Exception | None = None,
        hang: str | None = None,
        hang_after_s: float = 0.0,
        slow: dict[str, float] | None = None,
    ) -> None:
        self.status = status
        self.left_after_s = left_after_s
        self.errors = errors or {}
        self.gone = gone
        self.hang = hang
        self.hang_after_s = hang_after_s
        self.slow = slow or {}
        self.began = time.monotonic()
        self.asked: list[tuple[str, float]] = []
        self.out = self.out_max = 0

    def of(self, request: str) -> list[float]:
        return [at for name, at in self.asked if name == request]

    async def answer(self, request: str) -> Any:
        now = time.monotonic() - self.began
        self.asked.append((request, now))
        self.out += 1
        self.out_max = max(self.out_max, self.out)
        try:
            if self.hang == request and now >= self.hang_after_s:
                await asyncio.Event().wait()  # never: the connection closes, or the test ends
            if request in self.slow:
                await asyncio.sleep(self.slow[request])
            if self.gone is not None:
                raise self.gone
            if request in self.errors:
                raise self.errors[request]
            left = self.left_after_s is not None and now >= self.left_after_s
            if request == "query" and not left:
                raise ProtocolError(QUERY_ENDED)
            return SimpleNamespace(status=(Status.launched if left else self.status).value)
        finally:
            self.out -= 1

    async def ping(self) -> Any:
        return await self.answer("ping")

    async def _execute(self, **request: Any) -> Any:
        (name,) = request
        return await self.answer(name)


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

    async def ping(self) -> Any:
        """The end's wait asks SC2 whether he is still in the game (deviations 370, 371)."""
        self.sc2.pings += 1
        return await self.sc2.answers.answer("ping")

    async def _execute(self, **request: Any) -> Any:
        """The check's other requests: the empty query, the observation, the game info."""
        return await self.sc2.answers.answer(*request)


class FakeSC2:
    """One game that ends with SC2's result (Victory). `linger`: what happens in the wait
    ("wait": the time runs out; "leave": he clicks the score screen unseen, then the time runs
    out); None: compat.linger itself runs, on `popen` (he closes SC2 when it exits) and the
    client's checks (`answers`: SC2's status, errors, a request never answered)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, linger: str | None = "wait") -> None:
        self.how = linger
        self.calls: list[str] = []
        self.save_error: Exception | None = None
        self.left_in_sc2 = False
        self.answers = Answers()  # the game's result in: its end screen
        self.pings = 0
        self.watched: list[Any] = []  # the client each wait was given (None: not watched)
        self.within: list[Any] = []  # each wait's within_s (game.end_check_within_s)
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

        async def linger(
            server: Any, seconds: float, client: Any = None, **kw: Any
        ) -> compat.Lingered:
            fake.calls.append(f"wait {seconds:g}")
            fake.watched.append(client)
            run_dir = fake.bots[-1].telemetry.path.parent  # type: ignore[attr-defined]
            summary = run_dir / "summary.json"
            if summary.is_file():
                fake.summary_at_wait = json.loads(summary.read_text(encoding="utf-8"))
            fake.replay_at_wait = (run_dir / runner.REPLAY_NAME).is_file()
            fake.within.append(kw.get("within_s"))
            if fake.how is None:
                return await real_linger(
                    server, seconds, client, every_s=0.01, ask_every_s=0.01, **kw
                )
            fake.left_in_sc2 = fake.how == "leave"
            return compat.Lingered(compat.LINGER_TIME, seconds)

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
    assert config().game.end_close_on_leave is True
    assert len(sc2.watched) == 1 and sc2.watched[0] is not None  # SC2 asked in the wait
    assert config().game.end_check_within_s == compat.CHECK_WITHIN_S == 1.5
    assert sc2.within == [1.5]  # the config's, to the wait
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


def test_he_leaves_the_game_unwatched(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """game.end_close_on_leave false (deviation 364's behavior): he clicks the score screen,
    SC2 stays open (a black window) until the time is up, nothing asked; leaving then fails
    ("Game not initialized") and so may the quit, quietly."""
    sc2 = FakeSC2(monkeypatch, linger="leave")
    outcome = play(monkeypatch, tmp_path, sc2, {"end_close_on_leave": False})
    assert sc2.watched == [None]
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
    assert sc2.pings == 0  # SC2 gone before anything was asked
    assert sc2.server._process._process is None  # compat.forget_exited
    assert outcome.result == "Victory" and outcome.error is None
    assert summary_of(outcome)["error"] is None
    out = capsys.readouterr().out
    assert out.rstrip().endswith("[copilot] SC2 was closed")
    assert not private_game_lock.exists()


def test_he_leaves_the_game_and_sc2_closes_at_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """SC2 says he left the game (launched: deviation 370's stand-in, the API's leave): the
    wait ends at the next check's ping, no leave (he left), SC2 quit; the result and the replay
    as at the end, no error, the lock released."""
    sc2 = FakeSC2(monkeypatch, linger=None)
    sc2.answers.status = Status.launched
    began = time.perf_counter()
    outcome = play(monkeypatch, tmp_path, sc2)
    assert time.perf_counter() - began < 10  # not the 60 s
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "quit", "sc2 closed"]
    assert sc2.pings == 1 and [r for r, _ in sc2.answers.asked] == ["ping"]
    assert outcome.result == "Victory" and outcome.error is None
    assert summary_of(outcome)["error"] is None
    assert (outcome.run_dir / runner.REPLAY_NAME).is_file()
    captured = capsys.readouterr()
    assert captured.out.rstrip().endswith("[copilot] you left the game: closing SC2")
    assert "s are up" not in captured.out and "Traceback" not in captured.out + captured.err
    assert not private_game_lock.exists()


def test_the_score_screen_sc2_never_answers_and_is_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """His real click on the score screen (deviation 371; runs/endleave-check-20261218-212242):
    SC2 answers the ping `ended`, the query its known error, never the observation. The wait
    ends game.end_check_within_s into that check (0.2 s here), nothing more is sent (no leave,
    no quit, no game info), SC2 is terminated and forgotten (no `KILLED`); "you left the game";
    copilot.log says which request went unanswered; no error, the replay kept, the lock
    released."""
    notes: list[str] = []
    monkeypatch.setattr(runner.RUN_LOG, "note", lambda text, source="log": notes.append(text))
    sc2 = FakeSC2(monkeypatch, linger=None)
    sc2.answers.hang = "observation"
    began = time.perf_counter()
    outcome = play(monkeypatch, tmp_path, sc2, {"end_check_within_s": 0.2})
    assert time.perf_counter() - began < 10  # not the 60 s
    assert sc2.within == [0.2]
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "sc2 closed"]
    assert [r for r, _ in sc2.answers.asked] == ["ping", "query", "observation"]
    assert sc2.popen.terminated and sc2.server._process._process is None
    assert outcome.result == "Victory" and outcome.error is None
    assert summary_of(outcome)["error"] is None
    assert (outcome.run_dir / runner.REPLAY_NAME).is_file()
    captured = capsys.readouterr()
    assert captured.out.rstrip().endswith("[copilot] you left the game: closing SC2")
    assert "Traceback" not in captured.out + captured.err
    (note,) = [n for n in notes if n.startswith("end wait: ")]
    assert note.startswith("end wait: unanswered after ") and "no answer to observation" in note
    assert "ping ended" in note and "query error" in note
    assert not private_game_lock.exists()


def test_a_connection_gone_with_sc2_running_sends_nothing_more(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    private_game_lock: Path,
) -> None:
    """The ping finds the connection closed and SC2 still runs a second later: the wait ends,
    nothing more is sent (SC2Process closes SC2), one line, no error."""
    sc2 = FakeSC2(monkeypatch, linger=None)
    sc2.answers.gone = ConnectionAlreadyClosedError("Connection already closed.")
    outcome = play(monkeypatch, tmp_path, sc2)
    assert sc2.calls == ["on_end", "save_replay", "wait 60", "sc2 closed"]
    assert [r for r, _ in sc2.answers.asked] == ["ping"]
    assert outcome.result == "Victory" and outcome.error is None
    captured = capsys.readouterr()
    assert captured.out.rstrip().endswith("[copilot] SC2 stopped answering")
    assert "Traceback" not in captured.out + captured.err
    assert not private_game_lock.exists()


def server_of(process: Any) -> Any:
    return SimpleNamespace(_process=SimpleNamespace(_process=process))


def lingered(
    s: Any, seconds: float, client: Answers | None = None, **kw: float
) -> tuple[compat.Lingered, float]:
    if client is not None:
        client.began = time.monotonic()
    began = time.perf_counter()
    ended = asyncio.run(compat.linger(s, seconds, client, **kw))
    return ended, time.perf_counter() - began


FAST = {"every_s": 0.01, "ask_every_s": 0.01}


def test_linger_waits_and_ends_when_sc2_closes() -> None:
    """compat.linger, nothing asked (game.end_close_on_leave false): the whole time while SC2
    runs; at once (the next poll) when it closes; no process (none to watch): the whole time."""
    ended, took = lingered(server_of(FakePopen()), 0.1, every_s=0.01)
    assert ended.why == compat.LINGER_TIME and 0.09 <= took < 1.0 and ended.checks == 0
    closing = FakePopen(exit_after=3)
    ended, took = lingered(server_of(closing), 5.0, every_s=0.01)
    assert ended.why == compat.LINGER_CLOSED and took < 1.0 and closing.polls == 4
    ended, took = lingered(SimpleNamespace(), 0.05, every_s=0.01)
    assert ended.why == compat.LINGER_TIME and took >= 0.04


def test_linger_each_check_in_order_one_request_at_a_time() -> None:
    """He stays on the end screen: every check is a ping, the empty query (its known error,
    "Not supported if game has already ended": still in the game), the observation and the
    game info, one after another, never two out at once, the next check after the last one's
    answers; the time runs out (LINGER_TIME) with every check answered."""
    answers = Answers()
    ended, took = lingered(server_of(FakePopen()), 0.3, answers, every_s=0.01, ask_every_s=0.05)
    assert ended.why == compat.LINGER_TIME and 0.29 <= took < 1.0
    names = [r for r, _ in answers.asked]
    assert names == CHECK * (len(names) // 4) and 4 <= len(names) // 4 <= 8
    assert answers.out_max == 1
    assert ended.checks == len(names) // 4 and 0 <= ended.slowest_s < 0.05
    pings = answers.of("ping")
    assert all(b - a >= 0.045 for a, b in itertools.pairwise(pings))
    assert "time after 0.3" in ended.text() and f"{ended.checks} checks answered" in ended.text()


def test_linger_a_slow_check_in_time_is_still_in_the_game() -> None:
    """A check slower than usual but done within `within_s` (the observation 0.15 s, within
    0.4 s): still in the game, the time runs out; its time is the slowest."""
    answers = Answers(slow={"observation": 0.15})
    ended, _ = lingered(server_of(FakePopen()), 0.5, answers, within_s=0.4, **FAST)
    assert ended.why == compat.LINGER_TIME and ended.checks >= 1
    assert 0.14 <= ended.slowest_s < 0.4


def test_linger_ends_within_two_seconds_of_the_score_screen() -> None:
    """The shipped intervals (SC2 polled every 0.25 s, checked every 0.5 s, 1.5 s to answer):
    he clicks the score screen 0.3 s in and SC2 never answers the observation again; the wait
    ends unanswered at most 0.5 s + 1.5 s later, naming the observation and when its check
    began; nothing was sent after it."""
    answers = Answers(hang="observation", hang_after_s=0.3)
    ended, took = lingered(server_of(FakePopen()), 60.0, answers)
    assert ended.why == compat.LINGER_UNANSWERED and ended.unanswered == "observation"
    # Slack for a loaded machine running the tests in parallel; still well under a second
    # check interval or a second `within_s`.
    assert ended.asked_at_s is not None and 0.3 <= ended.asked_at_s < 0.3 + 0.5 + 0.4
    # asked_at_s is rounded to the millisecond and on the linger's own clock: 10 ms of give.
    assert 1.5 - 0.01 <= took - ended.asked_at_s < 1.5 + 0.6
    assert took < 0.3 + 0.5 + 1.5 + 0.8
    assert answers.asked[-1][0] == "observation" and answers.out_max == 1
    assert ended.checks >= 1 and len(answers.of("ping")) == ended.checks + 1
    assert "no answer to observation in 1.5" in ended.text()


def test_linger_any_request_unanswered_counts_as_left() -> None:
    """Whichever request SC2 leaves unanswered (the ping, the query, the game info): left
    within `within_s` of its check, that request named."""
    for request in CHECK:
        answers = Answers(hang=request)
        ended, took = lingered(server_of(FakePopen()), 60.0, answers, within_s=0.1, **FAST)
        assert ended.why == compat.LINGER_UNANSWERED and ended.unanswered == request, request
        assert took < 1.0 and [r for r, _ in answers.asked] == CHECK[: CHECK.index(request) + 1]


def test_linger_errors_other_than_the_querys_count_as_left() -> None:
    """An error answer counts as left (recorded with the request), but the query's known one
    (matched loosely): the ping's "Game not initialized" (his 3v3), the observation's, a query
    error of another kind; the query's own in other words is still in the game."""
    error = ProtocolError(NOT_INITIALIZED)
    for request in CHECK:
        answers = Answers(errors={request: error})
        ended, took = lingered(server_of(FakePopen()), 60.0, answers, **FAST)
        assert ended.why == compat.LINGER_LEFT and took < 1.0, request
        assert ended.said == f"{request} answered an error: {NOT_INITIALIZED}"
        assert [r for r, _ in answers.asked] == CHECK[: CHECK.index(request) + 1]
        assert NOT_INITIALIZED in ended.text()
    loose = ProtocolError("['Query not supported: game has ALREADY ENDED.']")
    answers = Answers(errors={"query": loose})
    ended, _ = lingered(server_of(FakePopen()), 0.1, answers, **FAST)
    assert ended.why == compat.LINGER_TIME and ended.checks >= 1
    odd = RuntimeError("Concurrent call to receive() is not allowed")  # never raised out
    ended, _ = lingered(server_of(FakePopen()), 60.0, Answers(errors={"game_info": odd}), **FAST)
    assert ended.why == compat.LINGER_LEFT and "RuntimeError" in ended.said


def test_linger_the_status_counts_on_every_request() -> None:
    """A status not in the game (launched) on any request: left, at once."""
    ended, took = lingered(server_of(FakePopen()), 60.0, Answers(left_after_s=0.05), **FAST)
    assert ended.why == compat.LINGER_LEFT and ended.said == "ping: status launched"
    assert took < 1.0


def test_linger_a_failed_request_counts_as_left_or_closed() -> None:
    """The connection is gone: SC2 closed when its process goes within a second, else the
    connection lost; nothing more is sent after it."""
    gone = ConnectionAlreadyClosedError("Connection already closed.")
    closing = FakePopen(exit_after=2)
    answers = Answers(gone=gone)
    ended, took = lingered(server_of(closing), 60.0, answers, every_s=0.01)
    assert ended.why == compat.LINGER_CLOSED and took < 1.0 and len(answers.asked) == 1
    reset = ClientConnectionResetError("Cannot write to closing transport")
    ended, took = lingered(server_of(FakePopen()), 60.0, Answers(gone=reset), every_s=0.01)
    assert ended.why == compat.LINGER_LOST and 0.9 <= took < 3.0  # SC2 still runs a second later


def test_linger_closing_sc2_still_ends_it_and_the_cap_holds() -> None:
    """Checked all along (he stays on the end screen): SC2 closed ends it at once; a check still
    out when the time runs out has the rest of its `within_s`: answered, the time is up
    (LINGER_TIME); never answered, unanswered at most `within_s` after its check began, no
    other request sent meanwhile."""
    closing = FakePopen(exit_after=5)
    answers = Answers()
    ended, took = lingered(server_of(closing), 60.0, answers, **FAST)
    assert ended.why == compat.LINGER_CLOSED and took < 1.0 and answers.asked
    slow = Answers(slow={"game_info": 0.2})
    ended, took = lingered(server_of(FakePopen()), 0.1, slow, within_s=0.5, **FAST)
    # Upper bounds stay under twice `within_s`: loose enough for a loaded machine running the
    # tests in parallel, tight enough to catch a second wait.
    assert ended.why == compat.LINGER_TIME and 0.2 - 0.01 <= took < 0.95
    hung = Answers(hang="ping")
    ended, took = lingered(server_of(FakePopen()), 0.2, hung, within_s=1.0, **FAST)
    assert ended.why == compat.LINGER_UNANSWERED and 1.0 - 0.01 <= took < 1.9
    assert len(hung.asked) == 1


def test_ask_sc2_names() -> None:
    """burnysc2's Status names (sc2api.proto): the end screen and the game are still in it;
    launched (the API's leave) is not; an error answer is "error", the connection gone "gone"."""
    assert {"in_game", "in_replay", "ended", "launched"} <= {s.name for s in Status}
    assert {"in_game", "in_replay", "ended"} == compat.STILL_IN_GAME
    assert tuple(CHECK) == compat.CHECK_REQUESTS

    def ask(answers: Answers, request: str = "ping") -> tuple[str, str]:
        return asyncio.run(compat.ask_sc2(answers, request))

    assert ask(Answers()) == ("ok", "ended")
    assert ask(Answers(left_after_s=0.0)) == ("ok", "launched")
    assert ask(Answers(), "observation") == ("ok", "ended")
    assert ask(Answers(), "game_info") == ("ok", "ended")
    assert ask(Answers(), "query") == ("error", QUERY_ENDED)
    assert ask(Answers(errors={"ping": ProtocolError(NOT_INITIALIZED)})) == (
        "error",
        NOT_INITIALIZED,
    )
    assert ask(Answers(gone=ConnectionAlreadyClosedError("closed")))[0] == "gone"
    assert ask(Answers(gone=ConnectionResetError()))[0] == "gone"


def test_close_sc2_terminates_and_forgets() -> None:
    """After an unanswered check: SC2's process terminated, forgotten once gone (no `KILLED`
    from burnysc2's kill switch); one that will not go is left to the kill switch; no process:
    nothing to do."""
    popen = FakePopen()
    server = server_of(popen)
    assert asyncio.run(compat.close_sc2(server)) is True
    assert popen.terminated and server._process._process is None
    stubborn = FakePopen(stubborn=True)
    server = server_of(stubborn)
    began = time.perf_counter()
    assert asyncio.run(compat.close_sc2(server, wait_s=0.1, every_s=0.01)) is False
    assert stubborn.terminated and server._process._process is stubborn
    assert time.perf_counter() - began < 1.0
    assert asyncio.run(compat.close_sc2(SimpleNamespace())) is True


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
