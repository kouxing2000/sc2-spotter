"""restart: `!restart` in a game, unattended (Steven, 2026-12-16: "做 !restart"; deviation 347).

Terran against very easy Zerg on Simple64 (`--matchup 1v2|1v3|2v3`: that mode on its default
map, the Computers very easy), not in real time (`--realtime`: as Steven plays). One SC2:

  game 1   at TYPE_AT_S the bot types `!restart` in the game chat, as Steven would: it comes
           back in the observation's chat, the copilot says "重新开始", its next step ends the
           game, and the runner saves the replay and the summary and restarts the game through
           RequestRestartGame on the same SC2, with a new copilot and run folder
  game 2   the same; this second restart skips RequestRestartGame and takes the runner's
           fallback (the game left, a new one created and joined on the same SC2)
  game 3   plays to TIME_LIMIT_S (a Tie)

Then each game's run folder: its summary (Restarted, Restarted, Tie; no error), replay, events,
config and (run as a command) copilot.log; the copilot ran in it (steps, commands sent and
echoed, no behavior error); the `!restart` typed and taken (its `control` event) in games 1
and 2; games 2 and 3 began from the one before (summary `restart`: from, method api / new_game)
within MAX_RESTART_S of the request to the new copilot's first step (R1: about 5 s on
Simple64, 8 s on Slowdive_2v3). About 70 s of wall time; the verdict in the last folder's
scenario.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.runner import REPLAY_NAME, RESTARTED, GameOutcome, run_copilot_game, write_json
from copilot.telemetry.runlog import LOG_NAME, RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

GAMES = 3  # the first, then two restarts
TYPE_AT_S = 8.0  # game seconds into games 1 and 2: `!restart` typed
TIME_LIMIT_S = 12  # each game's limit: the last one ends here (a Tie)
MAX_RESTART_S = 25.0  # wall seconds, the request to the new copilot's first step
FALLBACK = frozenset({2})  # the second restart: the fallback (a new game on the same SC2)
ENEMY = {"race": "zerg", "difficulty": "VeryEasy"}
MODES = ("1v1", "1v2", "1v3", "2v3")


class Restarts:
    """Types `!restart` once a game in every game but the last (the scenario's hook, shared by
    the games' bots: the runner makes a new CopilotBot each game with the same hooks)."""

    new_game_restarts = FALLBACK  # read by copilot/runner.py

    def __init__(self, games: int = GAMES) -> None:
        self.games = games
        self.started = 0
        self.typed_at: list[float] = []

    async def on_start(self, bot: CopilotBot) -> None:
        self.started += 1

    async def on_step(self, bot: CopilotBot) -> None:
        if self.started >= self.games or len(self.typed_at) >= self.started:
            return
        if bot.time >= TYPE_AT_S:
            self.typed_at.append(round(bot.time, 1))
            await bot.chat_send("!restart")


def lineup(cfg: Config, mode: str) -> Config:
    """Terran against very easy Computers: 1v1 on the config's map, a team mode on its own."""
    game: dict[str, Any] = {"race": "terran", "behavior_errors": "isolate", "opponent": ENEMY}
    if mode != "1v1":
        from copilot.config import TEAMMATE_MODES, opponents_in
        from copilot.teams import teammate_map

        game.update(mode=mode, opponents=[{**ENEMY, "ai_build": "Macro"}] * opponents_in(mode))
        game["map"] = cfg.game.team_maps[mode]
        if mode in TEAMMATE_MODES:  # the ally is the copilot's teammate (deviation 330)
            game["allies"] = [{"race": "terran", "controller": "teammate"}]
            game["map"] = teammate_map(game["map"])
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, matchup: str | None = None, realtime: bool = False, **_: object) -> int:
    mode = matchup or "1v1"
    if mode not in MODES:
        print(f"[restart] --matchup: one of {', '.join(MODES)}, not {mode}", flush=True)
        return 2
    cfg = lineup(cfg, mode)
    hooks = Restarts()
    last = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix="scenario-restart",
        scenario=hooks,
        game_time_limit=TIME_LIMIT_S,
        restartable=True,
    )
    RUN_LOG.flush()
    games = [*last.earlier, last]
    checks = check(games, hooks.typed_at)
    verdict = judge(checks)
    report = {"scenario": "restart", "mode": mode, "realtime": realtime, "verdict": verdict}
    report.update(checks)
    write_json(last.run_dir / "scenario.json", report)
    for n, game in enumerate(checks["games"], 1):
        print(f"[restart] game {n}: " + ", ".join(f"{k} {v}" for k, v in game.items()))
    print(f"[restart] {verdict}", flush=True)
    return 0 if verdict == "PASS" else 1


def check(games: list[GameOutcome], typed_at: list[float]) -> dict[str, Any]:
    """Each game's folder and summary; `ok` False on what failed (None: not checked)."""
    out: dict[str, Any] = {"games_played": len(games), "typed_at": typed_at}
    out["all_games"] = len(games) == GAMES
    out["typed_twice"] = len(typed_at) == GAMES - 1
    out["folders_apart"] = len({g.run_dir for g in games}) == len(games)
    rows = []
    for n, game in enumerate(games):
        last = n == len(games) - 1
        rows.append(check_game(game, n, restarted=not last, began=n > 0))
    out["games"] = rows
    return out


def check_game(game: GameOutcome, n: int, *, restarted: bool, began: bool) -> dict[str, Any]:
    folder = game.run_dir
    summary = read_json(folder / "summary.json")
    events = read_events(folder / "events.jsonl")
    ledger = summary.get("ledger") or {}
    row: dict[str, Any] = {"folder": folder.name, "result": summary.get("result")}
    row["result_ok"] = summary.get("result") == (RESTARTED if restarted else "Tie")
    row["no_error"] = not summary.get("error") and not summary.get("behavior_errors")
    replay = folder / REPLAY_NAME
    row["replay_bytes"] = replay.stat().st_size if replay.is_file() else 0
    row["replay_ok"] = row["replay_bytes"] > 0
    row["files_ok"] = all((folder / f).is_file() for f in ("events.jsonl", "config.snapshot.yaml"))
    row["log_ok"] = (folder / LOG_NAME).is_file() if RUN_LOG.installed else None
    row["steps"] = summary.get("steps", 0)
    row["issued"], row["echoes"] = ledger.get("issued", 0), ledger.get("echoes", 0)
    started = any(e.get("kind") == "start" for e in events)  # its on_start ran
    row["copilot_ran"] = bool(started and row["steps"] and row["issued"] and row["echoes"])
    asked = [e for e in events if e.get("kind") == "control" and e.get("action") == "restart"]
    row["restart_taken"] = [e.get("on") for e in asked] == [True] if restarted else not asked
    if began:
        how = summary.get("restart") or {}
        row["method"] = how.get("method")
        row["response_s"], row["first_step_s"] = how.get("response_s"), how.get("first_step_s")
        row["method_ok"] = row["method"] == ("new_game" if n in FALLBACK else "api")
        first = row["first_step_s"]
        row["restart_fast"] = isinstance(first, (int, float)) and first <= MAX_RESTART_S
    return row


def judge(checks: dict[str, Any]) -> str:
    """PASS, or FAIL and the checks that came out False (None: not checked)."""
    failed = [k for k, v in checks.items() if v is False]
    for n, row in enumerate(checks.get("games", []), 1):
        failed += [f"game{n}.{k}" for k, v in row.items() if v is False]
    return "FAIL: " + ", ".join(failed) if failed else "PASS"


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def read_events(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
