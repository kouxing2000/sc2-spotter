"""S11a's table: for each replay probe, the Computer's last minutes and how the game ended.

usage: .venv\\Scripts\\python.exe docs\\reinforce-spikes\\s11a_table.py runs\\spikes\\s11a-surrender-*
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in (path / "samples.jsonl").read_text(encoding="utf-8").splitlines()]


def main() -> None:
    for arg in sys.argv[1:]:
        d = Path(arg)
        if not (d / "result.json").exists():
            continue
        r = json.loads((d / "result.json").read_text(encoding="utf-8"))
        samples = rows(d)
        if not samples:
            continue
        last = samples[-1]
        c, h = last["computer"], last["human"]
        chat = [m for m in r["chat"] if m["player"] != 1]
        print(f"== {r['run']} {r['game_result']} {r['game_seconds']} s; replay end {r['replay_end']}")
        print(
            f"   at the end the Computer had: workers {c['workers']}, army {c['army_n']} "
            f"({c['army_value']}), halls {c['halls']}, production {c['production']}, "
            f"structures {c['structures']}; peak {r['computer_peak']}"
        )
        print(f"   Steven had: army {h['army_n']} ({h['army_value']}, {h['army_supply']} supply), workers {h['workers']}")
        print(f"   Computer chat: {chat}")
        # the last time the Computer's army was at least 1/3 of Steven's; when it fell under 10%
        even = [s for s in samples if s["computer"]["army_value"] >= s["human"]["army_value"] / 3]
        low = [
            s
            for s in samples
            if s["t"] > (even[-1]["t"] if even else 0) and s["computer"]["army_value"] <= 0.1 * s["human"]["army_value"]
        ]
        if even:
            e = even[-1]
            print(
                f"   last army >= 1/3 of his: {e['t']} s ({e['computer']['army_value']} vs {e['human']['army_value']}); "
                f"under 10% from {low[0]['t'] if low else '-'} s; end {last['t']} s"
            )
        for s in samples:
            if s["t"] >= last["t"] - 150 and (int(s["t"]) % 15 == 0 or s is last):
                c, h = s["computer"], s["human"]
                print(
                    f"   {s['t']:6.1f}  C w{c['workers']:3d} army {c['army_n']:3d} {c['army_value']:5d} "
                    f"halls {c['halls']} prod {c['production']} str {c['structures']:2d} lost {s['score']['lost_army']:6d} | "
                    f"H army {h['army_value']:5d} w {h['workers']}"
                )


if __name__ == "__main__":
    main()
