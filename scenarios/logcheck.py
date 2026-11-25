"""logcheck: a run's logs, end to end in a real game (Steven, 2026-11-24: "make sure we have a
mechanism which have good logging for future improve opportunity and debug troubleshoot").
Fast (not realtime), Terran vs a very easy Zerg, about 6 game seconds:

  MARK_AT_S    the bot types `!bug <note>` in the game chat, as Steven would: it comes back in
               the observation's chat and the copilot marks the moment (Copilot.mark)
  BREAK_AT_S   idle_worker raises once (injected): the copilot switches it off for the game
               (game.behavior_errors: isolate) and logs the traceback
  then         once both happened (or at GIVE_UP_S), the scenario's own on_step raises:
               burnysc2 logs it (loguru) and the game ends with that error, which the runner
               catches and logs too, as a crash in a real game would

Then it checks the run folder: copilot.log has the console's lines, burnysc2's, both tracebacks
and the mark; summary.json lists the mark; events.jsonl has the mark with its state and at
least one `state` sample; runs/index.jsonl's last line is this run, with the mark and the error.

copilot.log exists only when run as a command (`uv run copilot scenario logcheck`), not when a
test calls the scenario (copilot/telemetry/runlog.py).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.runlog import LOG_NAME, RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MARK_AT_S = 1.0
BREAK_AT_S = 2.0
GIVE_UP_S = 8.0  # game seconds: crash anyway, the checks then say what was missing
TIME_LIMIT_S = 20
NOTE = "logcheck 气矿 note"
INJECTED = "logcheck: injected error"
BROKEN = "idle_worker"


class LogCheck:
    def __init__(self) -> None:
        self.typed_at: float | None = None
        self.broke_at: float | None = None
        self.marked_at: float | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        behavior = bot.copilot.behaviors[BROKEN]
        real = behavior.find_triggers
        scenario = self

        def find_triggers(snap: Any) -> Any:
            if scenario.broke_at is None and snap.time >= BREAK_AT_S:
                scenario.broke_at = snap.time
                raise RuntimeError(f"{INJECTED} in {BROKEN}")
            return real(snap)

        behavior.find_triggers = find_triggers  # type: ignore[method-assign]

    async def on_step(self, bot: CopilotBot) -> None:
        now = bot.time
        if self.typed_at is None and now >= MARK_AT_S:
            self.typed_at = now
            await bot.chat_send(f"!bug {NOTE}")
        if self.marked_at is None and bot.copilot.marks:
            self.marked_at = now
        done = self.marked_at is not None and self.broke_at is not None
        if done or now >= GIVE_UP_S:
            raise RuntimeError(f"{INJECTED} in the scenario's on_step")


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {
                "race": "terran",
                "behavior_errors": "isolate",
                "opponent": {"race": "zerg", "difficulty": "VeryEasy"},
            },
        },
    )
    scenario = LogCheck()
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-logcheck",
        scenario=scenario,
        game_time_limit=TIME_LIMIT_S,
    )
    RUN_LOG.flush()
    checks = check(outcome.run_dir, outcome.error)
    checks["typed_at"], checks["marked_at"] = scenario.typed_at, scenario.marked_at
    verdict = judge(checks)
    write_json(
        outcome.run_dir / "scenario.json", {"scenario": "logcheck", "verdict": verdict, **checks}
    )
    print("\n[logcheck] " + ", ".join(f"{k} {v}" for k, v in checks.items()))
    print(f"[logcheck] {verdict}", flush=True)
    return 0 if verdict == "PASS" else 1


def judge(checks: dict[str, Any]) -> str:
    """PASS, or FAIL and the checks that came out False (None: not checked). Written to
    scenario.json like the other scenarios' verdicts (test audit, 2026-11-25)."""
    failed = [k for k, v in checks.items() if v is False]
    return "FAIL: " + ", ".join(failed) if failed else "PASS"


def check(run_dir: Any, error: str | None) -> dict[str, Any]:
    from copilot.runner import RUNS_DIR
    from copilot.telemetry.runs import INDEX_NAME, load_runs

    out: dict[str, Any] = {"game_error_is_ours": bool(error and INJECTED in error)}
    log_path = run_dir / LOG_NAME
    log = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    out["log_written"] = bool(log)
    if not RUN_LOG.installed:  # a test or a script called run(): no copilot.log on purpose
        out["log_written"] = None
    else:
        out["log_console_lines"] = "out | [copilot] run folder:" in log
        out["log_sc2_lines"] = " sc2 | INFO" in log
        out["log_behavior_traceback"] = f"{INJECTED} in {BROKEN}" in log and "Traceback" in log
        out["log_game_traceback"] = log.count(f"{INJECTED} in the scenario's on_step") >= 2
        out["log_mark"] = "[mark #1]" in log and NOTE in log
        out["log_game_time"] = any(
            line[13:18].strip() not in ("", "-") for line in log.splitlines() if " | " in line
        )
    summary_path = run_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    marks = summary.get("marks") or []
    out["summary_mark"] = [m.get("note") for m in marks] == [NOTE]
    out["summary_behavior_error"] = (summary.get("behavior_errors") or {}).get(BROKEN) == 1
    events = []
    events_path = run_dir / "events.jsonl"
    if events_path.is_file():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            events.append(json.loads(line))
    mark_events = [e for e in events if e.get("kind") == "mark"]
    out["event_mark_state"] = bool(
        mark_events
        and mark_events[0].get("state", {}).get("supply")
        and "commands" in mark_events[0]
    )
    out["event_state_samples"] = sum(1 for e in events if e.get("kind") == "state")
    out["event_state"] = out["event_state_samples"] >= 1
    records = load_runs(RUNS_DIR / INDEX_NAME)
    last = records[-1] if records else {}
    out["index_line"] = bool(last) and str(last.get("run", "")).endswith(run_dir.name)
    out["index_mark_and_error"] = bool(
        last.get("marks") and last.get("error") and INJECTED in str(last.get("error"))
    )
    return out
