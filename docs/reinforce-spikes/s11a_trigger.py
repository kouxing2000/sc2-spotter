"""S11a, the trigger checked on the replays: when would reinforce's "won fight" (ReinforceConfig
won_*, enemy_left_max) have fired in each of Steven's games, and how long before the end?

The replay was observed as the Computer with the fog off, so: what Steven killed = the
Computer's lost_army; what he lost = its killed_army; his army = human.army_value (every army
unit at full value; the copilot weighs by health); the Computer's army = computer.army_value,
all of it (the copilot sees only what is in sight: this is the best case for enemy_left_max).

usage: .venv\\Scripts\\python.exe docs\\reinforce-spikes\\s11a_trigger.py runs\\spikes\\s11a-surrender-*
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WINDOW_S, KILL_MIN, KILL_SHARE, TRADE, LEFT_MAX, MIN_ARMY = 60.0, 1500.0, 0.3, 0.6, 0.3, 2000.0


def main() -> None:
    latest: dict[str, Path] = {}
    for arg in sys.argv[1:]:
        d = Path(arg)
        if (d / "result.json").exists():
            run = json.loads((d / "result.json").read_text(encoding="utf-8"))["run"]
            latest[run] = d  # sorted by name: the last is the newest
    for run, d in sorted(latest.items()):
        rows = [json.loads(x) for x in (d / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
        end = rows[-1]["t"]
        fired: list[tuple[float, dict]] = []
        for i, r in enumerate(rows):
            then = next((x for x in rows[: i + 1] if r["t"] - x["t"] <= WINDOW_S), r)
            killed = r["score"]["lost_army"] - then["score"]["lost_army"]
            lost = r["score"]["killed_army"] - then["score"]["killed_army"]
            ours, theirs = r["human"]["army_value"], r["computer"]["army_value"]
            won = (
                ours >= MIN_ARMY
                and killed >= max(KILL_MIN, KILL_SHARE * ours)
                and lost <= TRADE * killed
                and theirs <= LEFT_MAX * ours
            )
            if won and (not fired or r["t"] - fired[-1][0] >= 90):
                fired.append((r["t"], {"killed": killed, "lost": lost, "ours": ours, "theirs": theirs, "c": r["computer"]}))
        print(f"{run}: end {end:.0f} s")
        for t, f in fired:
            c = f["c"]
            print(
                f"   fires {t:6.1f} s ({end - t:4.0f} s before the end): killed {f['killed']}, lost {f['lost']}, "
                f"his army {f['ours']}, its army {f['theirs']}; it still had halls {c['halls']}, production "
                f"{c['production']}, structures {c['structures']}, workers {c['workers']}"
            )
        if not fired:
            print("   never fires")


if __name__ == "__main__":
    main()
