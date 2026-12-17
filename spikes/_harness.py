"""Shared plumbing for the Phase 0 spikes: preflight, run folder, JSONL events, run_game."""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
import json
import os
import platform
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from google.protobuf.json_format import MessageToDict
from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import Difficulty, Race, Result
from sc2.main import run_game
from sc2.player import Bot, Computer, Human

from copilot.game_lock import EXIT_BUSY, GameLockHeld, game_lock
from copilot.no_sc2 import refuse_if_set
from copilot.preflight import EXIT_PREFLIGHT_FAILED, require

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = REPO_ROOT / "runs" / "spikes"
MAP_NAME = "Simple64"
LOOPS_PER_SECOND = 22.4

# On-screen prompts (SpikeBot.banner): screen fractions and font size.
BANNER_X, BANNER_Y = 0.01, 0.08
BANNER_LINE_GAP = 0.045
BANNER_SIZE = 22
BANNER_SHADOW_OFFSET = (0.0015, 0.002)

VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_HUMAN = "NEEDS HUMAN CONFIRMATION"


class EventLog:
    """One JSON object per line; line-buffered so a crash keeps everything up to it."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._fh = path.open("a", buffering=1, encoding="utf-8") if path else None

    def emit(self, event: str, **fields: Any) -> None:
        if self._fh is None:
            return
        record = {"wall": round(time.time(), 3), "event": event, **fields}
        self._fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


class SpikeBot(BotAI):
    """Base for spike bots.

    Subclasses set ``spike_id`` and implement ``spike_step`` and ``summary``.
    """

    spike_id: ClassVar[str] = "s?"
    # sc2/main.py copies this onto the client before join_game; setting it later has no effect.
    raw_affects_selection = False

    def __init__(self) -> None:
        super().__init__()
        self.log = EventLog(None)
        self.result: Result | None = None
        self.steps = 0

    async def on_start(self) -> None:
        self.log.emit(
            "start",
            player_id=self.player_id,
            map=self.game_info.map_name,
            base_build=self.base_build,
            raw_affects_selection=self.client.raw_affects_selection,
            game_step=self.client.game_step,
            realtime=self.realtime,
        )

    async def on_step(self, iteration: int) -> None:
        self.steps += 1
        await self.spike_step(iteration)

    async def spike_step(self, iteration: int) -> None:
        raise NotImplementedError

    async def on_end(self, game_result: Result) -> None:
        self.result = game_result
        self.log.emit(
            "end", result=game_result.name, game_time=round(self.time, 2), steps=self.steps
        )

    def summary(self) -> dict[str, Any]:
        raise NotImplementedError

    def cleanup(self) -> None:
        """Release threads/processes the spike started; called once the game is over."""

    # Helpers -------------------------------------------------------------

    def banner(self, lines: Iterable[str], color: tuple[int, int, int] = (255, 255, 0)) -> None:
        """Draw lines of text near the top-left of the game window.

        Each line is drawn twice: a black copy offset down-right first, then the colored text,
        so it stays readable over bright terrain (size 14 without a shadow was hard to read).
        """
        for i, line in enumerate(lines):
            x, y = BANNER_X, BANNER_Y + BANNER_LINE_GAP * i
            shadow = (x + BANNER_SHADOW_OFFSET[0], y + BANNER_SHADOW_OFFSET[1])
            self.client.debug_text_screen(line, shadow, color=(0, 0, 0), size=BANNER_SIZE)
            self.client.debug_text_screen(line, (x, y), color=color, size=BANNER_SIZE)

    def selected_tags(self) -> set[int]:
        return {u.tag for u in self.all_own_units if u.is_selected}


def raw_actions(bot: BotAI) -> Iterator[dict[str, Any]]:
    """Every action proto in this observation (and the skipped one burnysc2 merged), as dicts.

    Unlike ``self.state.actions``, which keeps only ``action_raw``, this includes
    ``action_ui``, ``action_feature_layer``, ``action_render`` and ``action_chat``.
    """
    state = bot.state
    sources = []
    if state.previous_observation is not None:
        sources.append(state.previous_observation.actions)
    sources.append(state.response_observation.actions)
    for actions in sources:
        for action in actions:
            yield MessageToDict(action, preserving_proto_field_name=True)


def percentiles(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def pick(q: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3)

    return {"n": len(ordered), "p50": pick(0.50), "p95": pick(0.95), "max": round(ordered[-1], 3)}


_PE_MACHINES = {0x8664: "x86_64", 0x014C: "i386", 0xAA64: "arm64"}


def _pe_machine(binary: Path) -> str:
    """CPU type from a Windows executable's PE header (what `lipo -archs` gives on macOS)."""
    try:
        with binary.open("rb") as f:
            f.seek(0x3C)
            pe_offset = int.from_bytes(f.read(4), "little")
            f.seek(pe_offset)
            if f.read(4) != b"PE\0\0":
                return "not a PE file"
            machine = int.from_bytes(f.read(2), "little")
    except OSError as e:
        return f"unreadable: {e}"
    return _PE_MACHINES.get(machine, f"machine 0x{machine:04x}")


def _binary_archs(binary: Path | None) -> str:
    if binary is None:
        return "unknown"
    if sys.platform == "win32":
        return _pe_machine(binary)
    try:
        out = subprocess.run(
            ["lipo", "-archs", str(binary)], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"lipo failed: {e}"
    return out.stdout.strip() or out.stderr.strip()


def write_json(path: Path, data: Any) -> None:
    """Write UTF-8 JSON. Path.write_text's default is the locale codec (cp1252 on this Windows),
    which raised UnicodeEncodeError on S5's Chinese chat and left summary.json empty."""
    text = json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n"
    path.write_text(text, encoding="utf-8")


def _new_run_dir(spike_id: str) -> Path:
    run_dir = RUNS_DIR / f"{spike_id}-{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


@contextlib.contextmanager
def _slot(take: bool, spike_id: str) -> Iterator[None]:
    if not take:
        yield
        return
    with game_lock(exclusive=False, label=f"spike {spike_id}"):
        yield


def run_spike(
    bot: SpikeBot,
    *,
    opponent: Computer | None = None,
    game_time_limit: int | None = None,
    extra_preflight: Callable[[], str | None] | None = None,
    map_name: str = MAP_NAME,
    players: Sequence[Human | Bot | Computer] | None = None,
    realtime: bool = True,
    game_slot: bool = False,
) -> int:
    """Preflight, launch the map (Simple64, realtime, our Terran bot against `opponent`, unless
    told otherwise), collect the bot's summary. Returns an exit code.

    `players`: the whole list, our Bot among them (S8: four players). `game_slot`: take one of
    the machine's game slots for the game (copilot/game_lock.py), as an unattended scenario
    does, for a spike that runs while other sessions test.

    0: ran and the verdict is not FAIL; 1: the game errored or the verdict is FAIL;
    3: the environment is missing something (nothing was launched); 4: no game slot free.
    """
    report = require(map_name)
    if isinstance(sys.stdout, io.TextIOWrapper):
        # Piped output on Windows is cp1252: escape what it can't encode (e.g. Chinese chat).
        sys.stdout.reconfigure(errors="backslashreplace")
    if extra_preflight is not None:
        problem = extra_preflight()
        if problem:
            print(f"Preflight for {bot.spike_id} failed:\n  {problem}", flush=True)
            return EXIT_PREFLIGHT_FAILED
    refuse_if_set(f"spike {bot.spike_id}")  # a test run (copilot/no_sc2.py)

    run_dir = _new_run_dir(bot.spike_id)
    bot.log = EventLog(run_dir / "events.jsonl")
    meta = {
        "spike": bot.spike_id,
        "started": datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "macos": platform.mac_ver()[0],
        "machine": platform.machine(),
        "burnysc2": importlib.metadata.version("burnysc2"),
        "pynput": importlib.metadata.version("pynput"),
        "sc2path": os.environ.get("SC2PATH"),
        "sc2_binary": str(report.binary),
        "sc2_binary_archs": _binary_archs(report.binary),
        "map": str(report.map_path),
    }
    write_json(run_dir / "meta.json", meta)
    print(f"\n[{bot.spike_id}] evidence folder: {run_dir}", flush=True)

    opponent = opponent or Computer(Race.Zerg, Difficulty.VeryEasy)
    lineup: list[Human | Bot | Computer] = (
        list(players) if players is not None else [Bot(Race.Terran, bot), opponent]
    )
    started = time.perf_counter()
    error: str | None = None
    try:
        with _slot(game_slot, bot.spike_id):
            run_game(
                # preflight's file: Maps/Teams/Pinned too (deviation 359), which maps.get misses
                maps.Map(report.map_path) if report.map_path else maps.get(map_name),
                lineup,
                realtime=realtime,
                save_replay_as=str(run_dir / "replay.SC2Replay"),
                game_time_limit=game_time_limit,
            )
    except GameLockHeld as e:
        print(f"[{bot.spike_id}] {e}", flush=True)
        bot.log.close()
        return EXIT_BUSY
    except KeyboardInterrupt:
        error = "interrupted with Ctrl+C"
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        bot.log.emit("error", error=error, traceback=traceback.format_exc())
    finally:
        bot.cleanup()

    summary: dict[str, Any] = {
        "spike": bot.spike_id,
        "result": bot.result.name if bot.result else None,
        "wall_seconds": round(time.perf_counter() - started, 1),
        "game_seconds": round(bot.time, 1) if bot.steps else 0.0,
        "steps": bot.steps,
        "error": error,
    }
    try:
        summary.update(bot.summary())
    except Exception as e:
        summary["summary_error"] = f"{type(e).__name__}: {e}"
    if error is None and bot.steps == 0:
        # burnysc2 catches an on_start exception, logs it to the terminal and ends the game.
        summary["error"] = "game ended before the first on_step (on_start raised? see terminal)"
    if summary["error"] or "summary_error" in summary:
        summary["verdict"] = VERDICT_FAIL
    bot.log.emit("summary", **summary)
    bot.log.close()
    write_json(run_dir / "summary.json", summary)

    print(f"\n[{bot.spike_id}] summary ({run_dir / 'summary.json'}):")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    print(
        f"\nRecord the outcome under {bot.spike_id.upper()} in docs/spike-results.md.", flush=True
    )
    return 1 if summary.get("verdict") == VERDICT_FAIL else 0
