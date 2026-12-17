"""Spike S10y, part 3 (2026-12-16): more SC2 seeds that start all four random Computers of a 2v4
on Slowdive across the map, for game.team_seeds (deviation 349).

Steven keeps SC2's random races ("保留随机种族"), so a 2v4 against random Computers needs seeds
from the "random" table, and only seed 16 (of 1-60, S10u) puts all four across. This searches
on from a seed with S10u's play() (3 game seconds a seed): each Computer's distance from our main
and from the teammate's. Good: every Computer more than FAR (80) from both (the sides of Slowdive
are 150 or more apart, one side's mains 21-53).

Unattended, only while Steven is not playing:
  - a run is one SC2 process for at most RUN_S (3.5 min, the 4-minute rule), then a PAUSE_S gap
    in which his `copilot play` finds the game slots free;
  - before each run: no SC2 running and no game slot held. A slot held by another session's test
    (its owner names no person's game): wait, up to WAIT_S. A person's game in a slot, or an SC2
    without a slot (Steven's own game?): stop;
  - between seeds: an SC2 other than ours (two or more SC2_x64.exe): end the run, and the next
    one waits as above (2026-12-16: another session's two simtests started next to ours);
  - stop at GOAL good seeds or BUDGET_S of SC2 time in all.
Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10y_seed_search.py [FIRST_SEED [SC2_S_SPENT]]
Evidence: runs/spikes/s10y-seed-search-<time>/result.json (written after every seed).
"""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

WT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WT / "docs" / "2v2-spikes"))
sys.path.insert(0, str(WT))

import s10u_seeds as u  # noqa: E402
from sc2.sc2process import SC2Process  # noqa: E402

from copilot.game_lock import (  # noqa: E402
    PERSON_WORDS,
    GameLockHeld,
    game_lock,
    owner_gone,
    read_lock,
    slot_paths,
)

MAP = "Slowdive_2v4"
FAR = 80.0
RUN_S = 210.0
PAUSE_S = 30.0
WAIT_S = 3600.0  # other sessions run long test series (2026-12-16: the lean)
GOAL = 4
BUDGET_S = 3600.0


def sc2_count() -> int:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq SC2_x64.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return sum(1 for line in out.splitlines() if line.startswith('"SC2_x64.exe"'))


def holders() -> list[dict[str, Any]]:
    held = []
    for path in slot_paths():
        record = read_lock(path)
        if record is not None and not owner_gone(record):
            held.append(record)
    return held


def a_person(record: dict[str, Any]) -> bool:
    """A person's game (play, the window, sandbox, the drill): its owner names it; an exclusive
    record without a name is taken for one too."""
    owner = f" {record.get('owner', '')}"
    return any(w in owner for w in PERSON_WORDS) or (
        bool(record.get("exclusive")) and not owner.strip()
    )


def free_to_run(log: dict[str, Any]) -> bool:
    """Wait for another session's tests; False if a person's game (Steven's) shows up."""
    waited = 0.0
    loose = 0.0  # an SC2 with no slot held: a test's SC2 closing, or Steven's own game
    while True:
        held = holders()
        if any(a_person(r) for r in held):
            log["stopped"] = f"a person's game holds the game slots: {held}"
            return False
        running = sc2_count()
        if not held and running == 0:
            return True
        if not held:
            loose += 30.0
            if loose > 120.0:
                log["stopped"] = "an SC2 runs without a game slot for 2 min (Steven's own game?)"
                return False
        if waited >= WAIT_S:
            log["stopped"] = f"other tests held the slots for {WAIT_S:.0f} s: {held}"
            return False
        time.sleep(30.0)
        waited += 30.0


def judge(game: dict[str, Any]) -> dict[str, Any]:
    halls = {int(k): v for k, v in game.get("halls", {}).items()}
    us, ally = halls.get(1), halls.get(2)
    computers = {p: h for p, h in halls.items() if p > 2}
    row: dict[str, Any] = {"seed": game["seed"], "us": us, "ally": ally, "error": game.get("error")}
    if us is None or ally is None or len(computers) < 4:
        row["good"] = False
        return row
    row["computers"] = {
        str(p): {
            "at": h,
            "from_us": round(math.dist(us, h), 1),
            "from_ally": round(math.dist(ally, h), 1),
        }
        for p, h in sorted(computers.items())
    }
    near = min(min(c["from_us"], c["from_ally"]) for c in row["computers"].values())
    row["nearest"] = near
    row["good"] = near > FAR
    return row


async def one_run(first: int, log: dict[str, Any], save: Any) -> int:
    """Seeds from `first` in one SC2 process for RUN_S; the next seed to try."""
    seed = first
    start = time.monotonic()
    async with SC2Process() as server:
        while time.monotonic() - start < RUN_S - 15.0:
            if sc2_count() > 1:  # another session's test or Steven: end this run, then see
                log.setdefault("yielded", []).append(seed)
                break
            game = await u.play(server, MAP, seed, u.RANDOM, 4)
            row = judge(game)
            log["seeds"].append(row)
            save()
            print(
                json.dumps({k: row.get(k) for k in ("seed", "good", "nearest", "error")}),
                flush=True,
            )
            seed += 1
    log["sc2_s"] = round(log["sc2_s"] + time.monotonic() - start, 1)
    return seed


def main() -> int:
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 61
    spent = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0  # SC2 seconds of earlier searches
    run_dir = WT / "runs" / "spikes" / time.strftime("s10y-seed-search-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log: dict[str, Any] = {"map": MAP, "far": FAR, "first": first, "seeds": [], "sc2_s": spent}

    def save() -> None:
        log["good"] = [r["seed"] for r in log["seeds"] if r.get("good")]
        (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")

    seed = first
    runs = 0
    while len(log.get("good", [])) < GOAL and log["sc2_s"] < BUDGET_S and "stopped" not in log:
        if runs:
            time.sleep(PAUSE_S)
        if not free_to_run(log):
            break
        try:
            with game_lock(exclusive=False, label="s10y seed search (2v4)"):
                seed = asyncio.run(one_run(seed, log, save))
        except GameLockHeld as e:
            print(f"[s10y-search] slots taken just now: {e}", flush=True)
            continue
        runs += 1
        save()
        print(
            f"[s10y-search] run {runs}: next seed {seed}, good {log['good']}, {log['sc2_s']} s",
            flush=True,
        )
    log["runs"] = runs
    save()
    stopped = log.get("stopped")
    print(f"[s10y-search] good={log['good']} sc2={log['sc2_s']}s stopped={stopped} {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
