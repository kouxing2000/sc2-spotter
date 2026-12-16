"""Print spike R1's result.json files as one line per game (docs/restart-spikes/README.md).

.venv\\Scripts\\python.exe docs\\restart-spikes\\r1_table.py runs\\spikes\\r1-restart-*
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def line(game: dict, realtime: bool) -> str:
    t = game.get("times_s", {})
    tr = game.get("transition", {})
    parts = [f"  game {game['game']}: {game.get('ended', '-')}"]
    if tr:
        keys = [k for k in tr if k.endswith("_s") or k in ("status", "status_after_leave")]
        parts.append(" ".join(f"{k}={tr[k]}" for k in keys))
        extra = {k: v for k, v in tr.items() if k not in keys and v not in (None, False)}
        if extra:
            parts.append(json.dumps(extra))
    if t:
        parts.append(
            f"first_step_s={t.get('first_step_s')} first_loop={t.get('first_loop')} "
            f"loops/s={t.get('loops_per_wall_s')}"
        )
    start = game.get("start", {})
    if start:
        parts.append(f"start={start.get('start_location')} workers={start.get('workers')}")
    if "halls_1s" in game:
        parts.append(f"halls={game['halls_1s']}")
    if game.get("markers_1s"):
        late = [m["life"] for m in game.get("markers_late", [])]
        parts.append(f"markers_1s={[m['life'] for m in game['markers_1s']]} late={late}")
    if "mate_hall_orders_1s" in game and game["mate_hall_orders_1s"] is not None:
        parts.append(f"mate_orders={game['mate_hall_orders_1s']}")
    if "rally_from_hall" in game:
        parts.append(f"rally={game['rally_from_hall']}")
    if "new_worker" in game:
        w = game["new_worker"]
        parts.append(f"new_worker={w['order']}@{w['target_from_hall']}")
    if "copilot" in game:
        c = game["copilot"]
        parts.append(
            f"copilot steps={c.get('steps')} ledger={c.get('ledger')} "
            f"behavior_errors={c.get('behavior_errors')} ui_errors={c.get('ui_errors')}"
        )
    for key in ("error", "copilot_error"):
        if key in game:
            parts.append(f"{key}={game[key]}")
    return " | ".join(parts)


def main() -> int:
    for arg in sys.argv[1:]:
        for folder in sorted(Path().glob(arg)) if "*" in arg else [Path(arg)]:
            path = folder / "result.json"
            if not path.exists():
                continue
            d = json.loads(path.read_text(encoding="utf-8"))
            print(
                f"{folder.name}: {d['method']} {d['map']} realtime={d['realtime']} "
                f"seed={d['seed']} copilot={d['copilot']} launched={d.get('launched_s')} "
                f"joined={d.get('joined_s')} wall={d.get('wall_s')}"
            )
            for game in d["games"]:
                print(line(game, d["realtime"]))
            handles = {w.get("handle") for w in d.get("window", [])}
            print(f"  window events: {len(d.get('window', []))}, handles {handles}")
            for w in d.get("window", []):
                print(f"    {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
