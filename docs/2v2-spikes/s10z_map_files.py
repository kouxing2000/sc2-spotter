"""Spike S10z (d), from the map files only (no SC2): the seven 4v4 ladder maps' start locations
(Objects' StartLoc), how they split into two sides, how far apart they are, and the bases (the
mineral fields of Objects in clusters; a geyser count per base). Straight distances; the ground
distances and ramps need the game (s10z_map_game.py).

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_map_files.py
Evidence: runs/spikes/s10z-map-files-<time>.json.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd()))

from copilot import mpq
from copilot.map_preview import playable_area, player_slots, start_points

MAPS = Path("C:/Program Files (x86)/StarCraft II/Maps/Ladder2026-4v4")
UNIT = re.compile(r'<ObjectUnit[^>]*Position="([-\d.]+),([-\d.]+)[^>]*UnitType="([^"]+)"')
NEAR = 9.0  # one base's fields: within this of another field of it


def clusters(points: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    groups: list[list[tuple[float, float]]] = []
    for p in points:
        joined = [g for g in groups if any(math.dist(p, q) < NEAR for q in g)]
        merged = [p] + [q for g in joined for q in g]
        groups = [g for g in groups if g not in joined] + [merged]
    return groups


def two_sides(starts: list[tuple[float, float]]) -> tuple[list[Any], list[Any]]:
    """Split by the farthest pair: each start to the nearer of the two."""
    a, b = max(((p, q) for p in starts for q in starts), key=lambda pq: math.dist(*pq))
    side_a = [p for p in starts if math.dist(p, a) <= math.dist(p, b)]
    return side_a, [p for p in starts if p not in side_a]


def survey(path: Path) -> dict[str, Any]:
    files = mpq.read_all(path)
    objects = files["Objects"].decode("utf-8")
    starts = start_points(files["Objects"])
    units = [(float(x), float(y), t) for x, y, t in UNIT.findall(objects)]
    fields = [(x, y) for x, y, t in units if "MineralField" in t]
    geysers = [(x, y) for x, y, t in units if "Geyser" in t]
    bases = []
    for g in clusters(fields):
        cx, cy = sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g)
        bases.append(
            {
                "at": [round(cx, 1), round(cy, 1)],
                "fields": len(g),
                "geysers": sum(math.dist((cx, cy), q) < 12 for q in geysers),
                "rich": any(
                    "Rich" in t and math.dist((x, y), (cx, cy)) < NEAR for x, y, t in units
                ),
            }
        )
    a, b = two_sides(starts)

    def inside(side: list[Any]) -> list[float]:
        return sorted(round(math.dist(p, q), 1) for i, p in enumerate(side) for q in side[i + 1 :])

    cross = sorted(round(math.dist(p, q), 1) for p in a for q in b)
    out_bases = [bb for bb in bases if all(math.dist(bb["at"], s) > 14 for s in starts)]
    naturals = {
        f"{s[0]},{s[1]}": round(min(math.dist(s, bb["at"]) for bb in out_bases), 1) for s in starts
    }
    area = playable_area(files["MapInfo"])
    return {
        "map": path.stem,
        "playable": area,
        "slots": player_slots(files["MapInfo"]),
        "starts": len(starts),
        "side_a": a,
        "side_b": b,
        "within_side": {"a": inside(a), "b": inside(b)},
        "across_min": cross[0],
        "across_max": cross[-1],
        "bases": len(bases),
        "bases_besides_mains": len(out_bases),
        "fields_per_base": sorted({bb["fields"] for bb in bases}),
        "rich_bases": sum(bb["rich"] for bb in bases),
        "natural_from_main": naturals,
        "geysers": len(geysers),
    }


def main() -> int:
    rows = [survey(p) for p in sorted(MAPS.glob("*.SC2Map"))]
    out = Path.cwd() / "runs" / "spikes" / time.strftime("s10z-map-files-%Y%m%d-%H%M%S.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    for r in rows:
        nat = sorted(r["natural_from_main"].values())
        print(
            f"{r['map']:13} starts {r['starts']} sides {len(r['side_a'])}+{len(r['side_b'])} "
            f"within a {r['within_side']['a'][0]}-{r['within_side']['a'][-1]} "
            f"b {r['within_side']['b'][0]}-{r['within_side']['b'][-1]} "
            f"across {r['across_min']}-{r['across_max']} bases {r['bases']} "
            f"(+{r['bases_besides_mains']} besides mains, rich {r['rich_bases']}) "
            f"natural {nat[0]}-{nat[-1]} playable {r['playable']}"
        )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
