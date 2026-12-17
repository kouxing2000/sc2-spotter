"""far_1v3: you alone against three on the 6- and 8-player maps (Steven, 2026-12-17: why are
the maps for 1v3 all 4-player maps, why not 6- or 8-player ones too; deviation 358).

A 1v3 made from a map with more start locations than players has every start location on the
far side (copilot/team_maps.py far_side_starts; a 6-start map gets one more at a far natural)
and its script moves us alone to our side's start farthest from the Computers (place_funcs,
`mate` off). One game per map (MAPS: Slowdive and Riptide, eight start locations; Voracity,
six), random-race Medium Macro Computers, not in real time, END_S game seconds; the map
revealed at REVEAL_S to see the enemies' town halls.

Checked per map:
  sampled      the hooks ran through the game
  far          our town hall farther than FAR from every enemy town hall (S10z's 2v4: 166 to 176)
  moved        our town hall at one of our side's mains (MOVED of a start the far side has not)
  enemies_play each Computer at the end: WORKERS_MIN workers, BUILDINGS_MIN buildings
  enemy_across the copilot's enemy main, and every enemy start it keeps, farther than FAR
  no_error
About 45 s of wall time a game, three games in one command (limits.max_wall_s); each game's
verdict in its scenario.json, all three in the last `all` line.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.map_preview import start_points
from copilot.runner import run_copilot_game, write_json
from copilot.team_maps import far_alone_sides
from copilot.teams import TOWNHALLS, enemy_main_start
from copilot.telemetry.runlog import RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MODE = "1v3"
MAPS = ("Slowdive", "Riptide", "Voracity")
COMPUTER = {"race": "random", "difficulty": "Medium", "ai_build": "Macro"}
START_S = 2.0
SAMPLE_S = 5.0
REVEAL_S = 56.0
END_S = 64
FAR = 120.0  # the far side: Slowdive's sides 179 or more apart, Riptide's 137, Voracity's 162
MOVED = 3.0  # our town hall this close to a start location of our side: the map moved us
WORKERS_MIN = 14  # of 12 at the start; S10z's Computers had 15-17 at 60 s
BUILDINGS_MIN = 1  # its town hall: at 64 s one Computer on Slowdive had built nothing else yet
ENEMY = 4  # Unit.alliance of an enemy (s2clientprotocol Alliance.Enemy)
WORKERS = frozenset({"SCV", "PROBE", "DRONE"})


def _gap(a: Any, b: Any) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _p(u: Any) -> tuple[float, float]:
    return (round(float(u.position.x), 1), round(float(u.position.y), 1))


def _name(u: Any) -> str:
    try:
        return str(u.type_id.name)
    except ValueError:  # a type burnysc2 does not know
        return ""


class Watch:
    """The scenario's hooks: samples, then the enemies once the map is revealed."""

    def __init__(self) -> None:
        self.start: list[tuple[float, float]] = []
        self.samples = 0
        self.next_sample = START_S
        self.revealed = False
        self.end: dict[str, Any] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        return None

    async def on_step(self, bot: CopilotBot) -> None:
        if bot.time < self.next_sample:
            return
        self.next_sample += SAMPLE_S
        if not self.start:
            self.start = [_p(u) for u in bot.townhalls]
        self.samples += 1
        if not self.revealed and bot.time >= REVEAL_S:
            self.revealed = True
            self.next_sample = bot.time + 1.0  # the enemies' town halls show on the next look
            await bot.client.debug_show_map()
        elif self.revealed and not self.end:
            self._end(bot)

    def _end(self, bot: CopilotBot) -> None:
        enemies: dict[int, list[Any]] = {}
        for u in bot.all_units:
            if u.alliance == ENEMY:
                enemies.setdefault(int(u.owner_id), []).append(u)
        main = enemy_main_start(bot)
        self.end = {
            "t": round(bot.time, 1),
            "ours": [_p(u) for u in bot.townhalls],
            "enemy_halls": {
                str(p): [_p(u) for u in units if _name(u) in TOWNHALLS]
                for p, units in sorted(enemies.items())
            },
            "workers": {
                str(p): sum(1 for u in units if _name(u) in WORKERS)
                for p, units in sorted(enemies.items())
            },
            "hall_types": {
                str(p): sorted({_name(u) for u in units if _name(u) in TOWNHALLS})
                for p, units in sorted(enemies.items())
            },
            "buildings": {
                str(p): sum(1 for u in units if u.is_structure)
                for p, units in sorted(enemies.items())
            },
            "enemy_main": None if main is None else (round(main.x, 1), round(main.y, 1)),
            "enemy_starts": [(round(s.x, 1), round(s.y, 1)) for s in bot.enemy_start_locations],
        }


def on_map(cfg: Config, base: str) -> Config:
    game: dict[str, Any] = {
        "race": "protoss",
        "behavior_errors": "isolate",
        "mode": MODE,
        "opponents": [COMPUTER] * 3,
        "map": f"{base}_{MODE}",
    }
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, realtime: bool = False, **_: object) -> int:
    verdicts = {name: play(on_map(cfg, name), name, realtime) for name in MAPS}
    every = "PASS" if all(v == "PASS" for v in verdicts.values()) else "FAIL"
    print(f"[far_1v3] all {every}: {verdicts}", flush=True)
    return 0 if every == "PASS" else 1


def our_side(base: str) -> list[tuple[float, float]]:
    """Our side's start locations on the source map (where the map may move us)."""
    from copilot import mpq, preflight

    folder = preflight.maps_folder()
    found = [p for p in preflight.map_files(folder) if p.stem == base] if folder else []
    if not found:
        return []
    starts = start_points(mpq.read_all(found[0]).get("Objects", b""))
    sides = far_alone_sides(starts, base, 4)
    return sides[0] if sides else []


def play(cfg: Config, base: str, realtime: bool) -> str:
    hooks = Watch()
    game = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix=f"scenario-far_1v3-{base}",
        scenario=hooks,
        game_time_limit=END_S,
    )
    RUN_LOG.flush()
    checks = check(hooks, game.run_dir, our_side(base))
    verdict = judge(checks)
    report = {"scenario": "far_1v3", "map": cfg.game.map, "verdict": verdict, **checks}
    write_json(game.run_dir / "scenario.json", report)
    shown = ("end",)
    print(
        f"[far_1v3] {base}: " + ", ".join(f"{k} {v}" for k, v in checks.items() if k not in shown),
        flush=True,
    )
    print(f"[far_1v3] {base} {verdict}", flush=True)
    return verdict


def check(hooks: Watch, folder: Path, ours_side: list[tuple[float, float]]) -> dict[str, Any]:
    summary = read_json(folder / "summary.json")
    end = hooks.end
    out: dict[str, Any] = {"end": end, "result": summary.get("result")}
    out["sampled"] = hooks.samples >= (END_S - START_S) / SAMPLE_S - 3 and bool(end)
    ours = hooks.start[0] if hooks.start else None
    out["start"] = ours
    halls = [h for hs in end.get("enemy_halls", {}).values() for h in hs]
    out["enemy_gap_min"] = (
        min((round(_gap(h, ours), 1) for h in halls), default=None) if ours else None
    )
    out["far"] = bool(ours and halls and all(_gap(h, ours) > FAR for h in halls))
    out["moved"] = bool(ours and any(_gap(ours, s) <= MOVED for s in ours_side))
    workers, buildings = end.get("workers", {}), end.get("buildings", {})
    out["enemies_play"] = len(workers) == 3 and all(
        workers.get(p, 0) >= WORKERS_MIN and buildings.get(p, 0) >= BUILDINGS_MIN for p in workers
    )
    main = end.get("enemy_main")
    starts = end.get("enemy_starts", [])
    out["enemy_across"] = bool(
        ours and main and _gap(main, ours) > FAR and all(_gap(s, ours) > FAR for s in starts)
    )
    out["no_error"] = not summary.get("error") and not summary.get("behavior_errors")
    return out


def judge(checks: dict[str, Any]) -> str:
    failed = [k for k, v in checks.items() if v is False]
    return "FAIL: " + ", ".join(failed) if failed else "PASS"


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data
