"""Launch one game with CopilotBot: preflight, run folder, telemetry, run_game, summary.

Run folder (section 10): `runs/<YYYYMMDD-HHMMSS>/` for `play`, `runs/scenario-<name>-<time>/`
for scenarios, each with events.jsonl, replay.SC2Replay, config.snapshot.yaml, summary.json
and copilot.log (the console's lines and every traceback: copilot/telemetry/runlog.py). Each
game also adds a line to runs/index.jsonl (`copilot runs`: copilot/telemetry/runs.py).
"""

from __future__ import annotations

import io
import json
import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot import wall_limit
from copilot.bot import CopilotBot, ScenarioHooks
from copilot.config import REPO_ROOT, Config, dump_yaml
from copilot.game_lock import game_lock
from copilot.no_sc2 import refuse_if_set
from copilot.preflight import require
from copilot.telemetry.log import JsonlTelemetry
from copilot.telemetry.runlog import RUN_LOG
from copilot.telemetry.summary import format_summary

RUNS_DIR = REPO_ROOT / "runs"
EXIT_CONFIG_ERROR = 2  # main.py's: the game does not fit its map (nothing started)
RUN_FOLDER_LINE = "[copilot] run folder: "  # + the path; the window (copilot/gui.py) reads it
# auto_group's feature layer: as small as SC2 takes; only the UI part of it is used.
FEATURE_LAYER = {"width": 24, "screen": 24, "minimap": 16}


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


@dataclass
class GameOutcome:
    run_dir: Path
    result: str | None
    error: str | None
    steps: int
    game_seconds: float
    wall_seconds: float
    summary: dict[str, Any] = field(default_factory=dict)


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
) -> GameOutcome:
    """Preflight (exit code 3 when SC2 or the map is missing; 2 when the map does not fit
    game.mode: copilot/teams.py), the machine-wide game lock (copilot/game_lock.py), then one
    game against the configured Computers (1v1: the opponent; 2v2: an ally and two)."""
    from copilot.config import TEAM_SIZES
    from copilot.teams import map_problem

    if TEAM_SIZES[cfg.game.mode] > 2:  # 3v3, 4v4: no map for them yet, whatever the map
        problem = map_problem(cfg.game.mode, cfg.game.map, None)
    else:
        report = require(cfg.game.map)
        problem = map_problem(cfg.game.mode, cfg.game.map, getattr(report, "map_path", None))
    if problem is not None:
        print(f"[copilot] {problem}; not started", flush=True)
        raise SystemExit(EXIT_CONFIG_ERROR)
    refuse_if_set("the game")  # a test run, child processes too (copilot/no_sc2.py)
    console_safe()
    # GameLockHeld: no game slot free on this machine; SC2 is not started. A person's game or
    # a realtime one (it measures step time) runs alone; unattended fast tests share slots.
    exclusive = interactive or realtime
    with game_lock(exclusive=exclusive, slots=cfg.limits.game_slots):
        return _run_locked(
            cfg,
            realtime,
            run_prefix,
            scenario,
            game_time_limit,
            print_summary,
            interactive,
            random_seed,
        )


def _run_locked(
    cfg: Config,
    realtime: bool,
    run_prefix: str,
    scenario: ScenarioHooks | None,
    game_time_limit: int | None,
    print_summary: bool,
    interactive: bool,
    random_seed: int | None = None,
) -> GameOutcome:
    from sc2 import maps
    from sc2.main import run_game

    from copilot.teams import lineup_record, player_list

    run_dir = new_run_dir(run_prefix)
    if not interactive and wall_limit.over():  # a test out of time starts no further game
        text = wall_limit.over_text()
        print(f"[copilot] {text}; not started", flush=True)
        stub: dict[str, Any] = {"error": text, "result": None, "steps": 0}
        write_json(run_dir / "summary.json", stub)
        return GameOutcome(run_dir, None, text, 0, 0.0, 0.0, stub)
    (run_dir / "config.snapshot.yaml").write_text(dump_yaml(cfg), encoding="utf-8")
    log_path = RUN_LOG.open_run(run_dir, cfg.telemetry.log_level)  # None: not a command (tests)
    telemetry = JsonlTelemetry(run_dir / "events.jsonl")
    bot = CopilotBot(cfg, telemetry, scenario, interactive=interactive)
    print(f"\n{RUN_FOLDER_LINE}{run_dir}", flush=True)

    started = time.perf_counter()
    error: str | None = None
    try:
        with feature_layer_interface(cfg.auto_group.enabled):
            run_game(
                maps.get(cfg.game.map),
                # game.race random -> Race.Random: SC2 picks; the bot takes it at on_start.
                # [us, opponent]; 2v2: [us, ally, opponent, opponent] (copilot/teams.py)
                player_list(cfg.game, bot),
                realtime=realtime,
                save_replay_as=str(run_dir / "replay.SC2Replay") if cfg.game.save_replays else None,
                game_time_limit=game_time_limit,
                random_seed=random_seed,
            )
    except KeyboardInterrupt:
        error = "interrupted with Ctrl+C"
        RUN_LOG.note(error, "err")
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        text = traceback.format_exc()
        telemetry.emit("error", error=error, traceback=text)
        RUN_LOG.note(f"the game ended with an error:\n{text}", "err")
    finally:
        bot.close()
        RUN_LOG.game_time = None
    if bot.wall_capped:  # the limit is why (burnysc2 then says "Not in a game")
        error = wall_limit.over_text()

    summary = bot.copilot.summary()
    outcome = GameOutcome(
        run_dir=run_dir,
        result=bot.result.name if bot.result else None,
        error=error,
        steps=bot.steps,
        game_seconds=round(bot.time, 1) if bot.steps else 0.0,
        wall_seconds=round(time.perf_counter() - started, 1),
        summary=summary,
    )
    if bot.cfg.game.race != cfg.game.race:  # random: the race SC2 gave
        summary["race_requested"] = cfg.game.race
    if cfg.game.mode != "1v1":  # who is who, and SC2's result for each (one per side)
        summary.update(lineup_record(cfg.game))
        results = getattr(getattr(bot, "client", None), "_game_result", None) or {}
        if len(results) > 1:  # SC2's own result for each (leaving, burnysc2 writes only ours)
            summary["results_by_player"] = {str(k): v.name for k, v in results.items()}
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
    if print_summary:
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
        if log_path is not None:
            print(f"  log: {log_path} (all of the above, and every traceback)", flush=True)
    return outcome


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
