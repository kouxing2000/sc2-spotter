"""Spike S10a (2v2 design, 2026-12-13): two bot clients on one team plus two Computers.

Questions, each answered from what the game gives (no assumptions):
  1. Can burnysc2 host [Bot A, Bot B, Computer, Computer] on a team map with two SC2 processes
     (burnysc2's own run_game drops the Computers when there are two bots, so host and join are
     called directly)?
  2. Is B an Ally of A (Flat64_2v2's script), and the Computers enemies?
  3. Does team chat from B reach A's state.chat (and A's reach B)?
  4. Do debug draws and debug_create_unit work in a multiplayer game (the overlay; scenarios)?
  5. Does A see B's units, and their orders?
  6. Load: both SC2 processes' CPU, memory, GPU; both bots' step times in one Python process.

Run from the repo:  .venv\\Scripts\\python.exe <this file> [--realtime] [--seconds N] [--guests N]
Evidence: runs/spikes/s10a-two-clients-<time>/result.json. Takes every game slot (exclusive) while it runs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

import psutil
from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Alliance, Difficulty, Race
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game, _join_game
from sc2.player import Bot, Computer
from sc2.portconfig import Portconfig
from sc2.sc2process import SC2Process

WALL_CAP_S = 225.0  # under the 240 s limit (CLAUDE.md)
T0 = time.perf_counter()
LAUNCHED: list[Any] = []  # the SC2 Popen objects, host first
GUEST_WINDOW = {"-windowwidth": "800", "-windowheight": "600", "-windowx": "40", "-windowy": "40"}


def wall() -> float:
    return round(time.perf_counter() - T0, 1)


class Probe(BotAI):
    def __init__(self, label: str, partner: str) -> None:
        super().__init__()
        self.label = label
        self.partner = partner
        self.log: dict[str, Any] = {
            "label": label,
            "chat_seen": [],
            "alliances": {},
            "ally_units_max": 0,
            "ally_units_with_orders_max": 0,
            "ally_types": {},
            "step_ms": [],
            "errors": [],
            "debug_unit": None,
            "steps": 0,
        }
        self.sent: list[float] = []
        self.created = False

    async def on_start(self) -> None:
        self.log["player_id"] = self.player_id
        self.log["start"] = [round(self.start_location.x, 1), round(self.start_location.y, 1)]
        self.log["wall_on_start"] = wall()

    async def on_step(self, iteration: int) -> None:
        t = time.perf_counter()
        try:
            await self._step(iteration)
        except Exception as e:  # recorded, the game goes on
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")
        self.log["step_ms"].append(round((time.perf_counter() - t) * 1000, 2))
        self.log["steps"] = iteration + 1

    async def _step(self, iteration: int) -> None:
        if iteration % 8 == 0:
            await self.distribute_workers()
        # who is who: alliance of every player's units, by owner
        by_owner: dict[str, str] = {}
        for u in self.all_units:
            by_owner[str(u.owner_id)] = Alliance(u.alliance).name
        self.log["alliances"].update(by_owner)
        allies = [u for u in self.all_units if u.alliance == Alliance.Ally.value]
        self.log["ally_units_max"] = max(self.log["ally_units_max"], len(allies))
        with_orders = [u for u in allies if u.orders]
        self.log["ally_units_with_orders_max"] = max(
            self.log["ally_units_with_orders_max"], len(with_orders)
        )
        if with_orders and "ally_order_sample" not in self.log:
            u = with_orders[0]
            self.log["ally_order_sample"] = f"{u.type_id.name}: {u.orders[0].ability.id.name}"
        if allies:
            self.log["ally_types"] = dict(Counter(u.type_id.name for u in allies))
        # chat both ways: every 6 s a team line, once an all-chat line
        whole = int(self.time // 6)
        if whole >= 1 and whole not in self.sent:
            self.sent.append(whole)
            team_only = whole != 3
            await self.chat_send(f"{self.label} says hi at {self.time:.0f}s", team_only=team_only)
        for c in self.state.chat:
            self.log["chat_seen"].append(
                {"t": round(self.time, 1), "player_id": c.player_id, "message": c.message}
            )
        # debug draws every step (the overlay); a debug unit once (scenarios)
        self.client.debug_text_screen(f"{self.label} step {iteration}", (0.02, 0.3), size=16)
        self.client.debug_sphere_out(self._p3(), 3)
        if self.time > 12 and not self.created:
            self.created = True
            p = self.start_location.towards(self.game_info.map_center, 6)
            await self.client.debug_create_unit([[UnitTypeId.MARINE, 1, p, self.player_id]])
            self.log["debug_unit"] = {"asked_at": round(self.time, 1), "seen_at": None}
        if self.created and self.log["debug_unit"]["seen_at"] is None:
            if self.units(UnitTypeId.MARINE):
                self.log["debug_unit"]["seen_at"] = round(self.time, 1)

    def _p3(self) -> Any:
        from sc2.position import Point3

        z = self.get_terrain_z_height(self.start_location)
        return Point3((self.start_location.x, self.start_location.y, z + 0.5))

    async def on_end(self, game_result: Any) -> None:
        self.log["result"] = str(game_result)
        self.log["wall_on_end"] = wall()


def patch_processes() -> None:
    """The first SC2 started (the host) keeps burnysc2's windowed start; the second (the
    guest, the AI teammate's) opens small at the top left. Every Popen is kept for the load
    sampler and the watchdog."""
    real_init = SC2Process.__init__
    real_launch = SC2Process._launch
    count = {"n": 0}

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        real_init(self, *args, **kwargs)
        count["n"] += 1
        if count["n"] == 2 and isinstance(getattr(self, "_arguments", None), dict):
            self._arguments.update(GUEST_WINDOW)

    def launch(self: Any) -> Any:
        p = real_launch(self)
        LAUNCHED.append(p)
        return p

    SC2Process.__init__ = init  # type: ignore[method-assign]
    SC2Process._launch = launch  # type: ignore[method-assign]


def gpu_by_pid() -> dict[int, float]:
    """3D engine utilisation per process (Windows performance counters)."""
    script = (
        "(Get-Counter '\\GPU Engine(*engtype_3D)\\Utilization Percentage' -ErrorAction "
        "SilentlyContinue).CounterSamples | ForEach-Object { $_.InstanceName + '=' + $_.CookedValue }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=20,
        ).stdout
    except Exception:
        return {}
    usage: dict[int, float] = {}
    for line in out.splitlines():
        if "pid_" not in line or "=" not in line:
            continue
        name, value = line.rsplit("=", 1)
        try:
            pid = int(name.split("pid_")[1].split("_")[0])
            usage[pid] = usage.get(pid, 0.0) + float(value)
        except ValueError:
            continue
    return usage


def sampler(samples: list[dict[str, Any]], stop: threading.Event) -> None:
    me = psutil.Process(os.getpid())
    me.cpu_percent(None)
    handles: dict[int, psutil.Process] = {}
    while not stop.wait(8.0):
        row: dict[str, Any] = {"wall": wall(), "python_cpu": me.cpu_percent(None)}
        gpu = gpu_by_pid()
        for i, p in enumerate(LAUNCHED):
            try:
                h = handles.setdefault(p.pid, psutil.Process(p.pid))
                row[f"sc2_{i}"] = {
                    "pid": p.pid,
                    "cpu": h.cpu_percent(None),
                    "rss_mb": round(h.memory_info().rss / 2**20),
                    "gpu3d": round(gpu.get(p.pid, 0.0), 1),
                }
            except psutil.Error:
                continue
        row["system_cpu"] = psutil.cpu_percent(None)
        row["ram_free_gb"] = round(psutil.virtual_memory().available / 2**30, 1)
        samples.append(row)


def watchdog(stop: threading.Event) -> None:
    if not stop.wait(WALL_CAP_S):
        print(f"[s10a] wall cap {WALL_CAP_S}s: killing SC2", flush=True)
        for p in LAUNCHED:
            try:
                p.kill()
            except Exception:
                pass


async def play(args: argparse.Namespace, a: Probe, b: Probe) -> list[Any]:
    pc = Portconfig(guests=args.guests)
    host = [
        Bot(Race.Terran, a, name="Steven"),
        Bot(Race.Protoss, b, name="Buddy"),
        Computer(Race.Zerg, Difficulty.Easy, AIBuild.Macro),
        Computer(Race.Terran, Difficulty.Easy, AIBuild.Macro),
    ]
    try:
        return await asyncio.gather(
            _host_game(maps.get(args.map), host, realtime=args.realtime, portconfig=pc,
                       game_time_limit=args.seconds),
            _join_game(host[:2], realtime=args.realtime, portconfig=pc,
                       game_time_limit=args.seconds),
            return_exceptions=True,
        )
    finally:
        pc.clean()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--realtime", action="store_true")
    ap.add_argument("--seconds", type=int, default=45, help="game seconds (burnysc2's limit)")
    ap.add_argument("--guests", type=int, default=1)
    ap.add_argument("--map", default="Flat64_2v2")
    args = ap.parse_args()

    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    require(args.map)  # SC2PATH set as the copilot does
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10a-two-clients-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    patch_processes()
    a, b = Probe("A(Steven)", "B"), Probe("B(Buddy)", "A")
    samples: list[dict[str, Any]] = []
    stop = threading.Event()
    threading.Thread(target=sampler, args=(samples, stop), daemon=True).start()
    threading.Thread(target=watchdog, args=(stop,), daemon=True).start()
    outcome: Any
    with game_lock(exclusive=True, label="s10a two-clients spike (2v2 design)"):
        try:
            outcome = asyncio.run(play(args, a, b))
        except Exception as e:
            outcome = f"{type(e).__name__}: {e}"
    stop.set()

    def summary(p: Probe) -> dict[str, Any]:
        log = dict(p.log)
        ms = sorted(log.pop("step_ms"))
        if ms:
            log["step_ms"] = {
                "n": len(ms), "p50": ms[len(ms) // 2], "p95": ms[int(len(ms) * 0.95)],
                "max": ms[-1],
            }
        log["chat_seen"] = log["chat_seen"][:12]
        return log

    result = {
        "args": vars(args),
        "outcome": [repr(x) for x in outcome] if isinstance(outcome, list) else repr(outcome),
        "wall_s": wall(),
        "A": summary(a),
        "B": summary(b),
        "load": samples,
    }
    (run_dir / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False),
                                         encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "load"}, indent=1,
                     ensure_ascii=False))
    print(f"[s10a] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
