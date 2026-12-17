"""team_3v3: the two 3v3 lineups on Slowdive (Steven, 2026-12-17, "Both 3v3s first";
deviation 357).

  teammate   you, the copilot's Terran teammate (player 2) and a Computer ally (player 3)
             against three Computers, on Slowdive_3v3_teammate
  computers  you and two Computer allies (players 2, 3) against three, on Slowdive_3v3

A Computer cannot be moved (spikes S10s, S10y): SC2's seed puts the Computer allies on one side
of the map and the enemies on the other (game.team_seeds, spike S10ab); the teammate's map moves
us and the teammate next to the Computer ally. One game per lineup, its first checked seed with
random-race Medium Macro Computers, not in real time, END_S game seconds; the map revealed at
REVEAL_S to see the enemies' town halls.

Checked per lineup:
  seeded       a checked seed was there to play
  sides_ok     our town hall, the teammate's and the Computer allies' within SIDE of ours, every
               enemy's farther
  pair_ok      (teammate) ours and the teammate's town hall next to each other (PAIR_NEAR)
  allies_play  each Computer ally at the end: WORKERS_MIN workers, BUILDINGS_MIN buildings
  mate_plays   (teammate) the same for the teammate
  mate_its_own (teammate) the teammate's units (its lease domain) never one of the Computer
               ally's, in any sample
  enemy_across the copilot's enemy main, and every enemy start it keeps, farther than SIDE
  no_error
About 50 s of wall time a game; the verdict in each game's scenario.json and the last one's
`both` line.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.team_maps import PAIR_NEAR, TEAMMATE_PLAYER
from copilot.teams import ALLY, TOWNHALLS, enemy_main_start, team_seed, teammate_map
from copilot.telemetry.runlog import RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MODE = "3v3"
COMPUTER = {"race": "random", "difficulty": "Medium", "ai_build": "Macro"}
MATE = {"race": "terran", "controller": "teammate"}
LINEUPS = ("teammate", "computers")
START_S = 2.0
SAMPLE_S = 5.0
REVEAL_S = 72.0
END_S = 80
SIDE = 80.0  # Slowdive: one side's mains 21-53 apart, the two sides 150 or more
WORKERS_MIN = 14  # of 12 at the start; S10z's Computers had 15-17 at 60 s
BUILDINGS_MIN = 2
ENEMY = 4  # Unit.alliance of an enemy (s2clientprotocol Alliance.Enemy)
WORKERS = frozenset({"SCV", "PROBE", "DRONE"})


def _gap(a: Any, b: Any) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _p(u: Any) -> tuple[float, float]:
    return (round(float(u.position.x), 1), round(float(u.position.y), 1))


def _name(u: Any) -> str:
    try:
        return str(u.type_id.name)
    except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
        return ""


class Watch:
    """The scenario's hooks: who stands where, samples, the enemies once the map is revealed."""

    def __init__(self, with_mate: bool) -> None:
        self.with_mate = with_mate
        self.start: dict[str, Any] = {}
        self.foreign: list[dict[str, Any]] = []  # a Computer ally's unit in the teammate's tags
        self.samples = 0
        self.next_sample = START_S
        self.revealed = False
        self.end: dict[str, Any] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        return None

    def _players(self, bot: CopilotBot) -> dict[int, list[Any]]:
        """Each allied player's units (ours under 1)."""
        out: dict[int, list[Any]] = {1: list(bot.all_units.filter(lambda u: u.is_mine))}
        for u in bot.all_units:
            if u.alliance == ALLY:
                out.setdefault(int(u.owner_id), []).append(u)
        return out

    def _computers(self, players: dict[int, list[Any]]) -> list[int]:
        return sorted(p for p in players if p != 1 and (p != TEAMMATE_PLAYER or not self.with_mate))

    async def on_step(self, bot: CopilotBot) -> None:
        if bot.time < self.next_sample:
            return
        self.next_sample += SAMPLE_S
        players = self._players(bot)
        if not self.start:
            self.start = {
                str(p): [_p(u) for u in units if _name(u) in TOWNHALLS]
                for p, units in sorted(players.items())
            }
        self.samples += 1
        mate = bot.teammate
        if self.with_mate and mate is not None:
            for p in self._computers(players):
                theirs = {u.tag for u in players[p]} & set(mate.tags)
                if theirs:
                    self.foreign.append({"t": round(bot.time, 1), "player": p, "n": len(theirs)})
        if not self.revealed and bot.time >= REVEAL_S:
            self.revealed = True
            self.next_sample = bot.time + 1.0  # the enemies' town halls show on the next look
            await bot.client.debug_show_map()
        elif self.revealed and not self.end:
            self._end(bot, players)

    def _end(self, bot: CopilotBot, players: dict[int, list[Any]]) -> None:
        ours = [_p(u) for u in players[1] if _name(u) in TOWNHALLS]
        enemies = [_p(u) for u in bot.all_units if u.alliance == ENEMY and _name(u) in TOWNHALLS]
        main = enemy_main_start(bot)
        self.end = {
            "t": round(bot.time, 1),
            "halls": {
                str(p): [_p(u) for u in units if _name(u) in TOWNHALLS]
                for p, units in sorted(players.items())
            },
            "enemy_halls": enemies,
            "workers": {
                str(p): sum(1 for u in units if _name(u) in WORKERS)
                for p, units in sorted(players.items())
            },
            "buildings": {
                str(p): sum(1 for u in units if u.is_structure)
                for p, units in sorted(players.items())
            },
            "computers": self._computers(players),
            "ours": ours[0] if ours else None,
            "enemy_main": None if main is None else (round(main.x, 1), round(main.y, 1)),
            "enemy_starts": [(round(s.x, 1), round(s.y, 1)) for s in bot.enemy_start_locations],
        }


def lineup(cfg: Config, which: str) -> Config:
    with_mate = which == "teammate"
    allies = [MATE, COMPUTER] if with_mate else [COMPUTER, COMPUTER]
    map_name = cfg.game.team_maps[MODE]
    game: dict[str, Any] = {
        "race": "protoss",
        "behavior_errors": "isolate",
        "mode": MODE,
        "opponents": [COMPUTER] * 3,
        "allies": allies,
        "map": teammate_map(map_name) if with_mate else map_name,
    }
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, realtime: bool = False, **_: object) -> int:
    verdicts: dict[str, str] = {}
    for which in LINEUPS:
        verdicts[which] = play(lineup(cfg, which), which, realtime)
    both = "PASS" if all(v == "PASS" for v in verdicts.values()) else "FAIL"
    print(f"[team_3v3] both {both}: {verdicts}", flush=True)
    return 0 if both == "PASS" else 1


def play(cfg: Config, which: str, realtime: bool) -> str:
    seed = team_seed(cfg.game, 0)
    if seed is None:
        print(f"[team_3v3] {which}: no checked seed for {cfg.game.map}; FAIL", flush=True)
        return "FAIL: seeded"
    hooks = Watch(which == "teammate")
    game = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix=f"scenario-team_3v3-{which}",
        scenario=hooks,
        game_time_limit=END_S,
        random_seed=seed,
    )
    RUN_LOG.flush()
    checks = check(hooks, game.run_dir)
    verdict = judge(checks)
    report = {"scenario": "team_3v3", "lineup": which, "seed": seed, "verdict": verdict, **checks}
    write_json(game.run_dir / "scenario.json", report)
    shown = ("start", "end")
    print(
        f"[team_3v3] {which} (seed {seed}): "
        + ", ".join(f"{k} {v}" for k, v in checks.items() if k not in shown),
        flush=True,
    )
    print(f"[team_3v3] {which} {verdict}", flush=True)
    return verdict


def check(hooks: Watch, folder: Path) -> dict[str, Any]:
    summary = read_json(folder / "summary.json")
    end = hooks.end
    out: dict[str, Any] = {"start": hooks.start, "end": end, "result": summary.get("result")}
    out["seeded"] = True
    out["sampled"] = hooks.samples >= (END_S - START_S) / SAMPLE_S - 3 and bool(end)
    ours = end.get("ours")
    computers = [str(p) for p in end.get("computers", [])]
    halls = end.get("halls", {})
    friends = [h for p, hs in halls.items() for h in hs[:1]]
    enemies = end.get("enemy_halls", [])
    out["friend_gap_max"] = (
        max((round(_gap(h, ours), 1) for h in friends), default=None) if ours else None
    )
    out["enemy_gap_min"] = (
        min((round(_gap(h, ours), 1) for h in enemies), default=None) if ours else None
    )
    out["sides_ok"] = bool(
        ours
        and len(computers) == 2 - hooks.with_mate
        and enemies
        and all(_gap(h, ours) <= SIDE for h in friends)
        and all(_gap(h, ours) > SIDE for h in enemies)
    )
    workers, buildings = end.get("workers", {}), end.get("buildings", {})
    out["allies_play"] = bool(computers) and all(
        workers.get(p, 0) >= WORKERS_MIN and buildings.get(p, 0) >= BUILDINGS_MIN for p in computers
    )
    if hooks.with_mate:
        start = hooks.start
        first_ours = (start.get("1") or [None])[0]
        first_mate = (start.get(str(TEAMMATE_PLAYER)) or [None])[0]
        out["pair_gap"] = (
            round(_gap(first_ours, first_mate), 1) if first_ours and first_mate else None
        )
        out["pair_ok"] = out["pair_gap"] is not None and out["pair_gap"] <= PAIR_NEAR
        mate = str(TEAMMATE_PLAYER)
        out["mate_plays"] = (
            workers.get(mate, 0) >= WORKERS_MIN and buildings.get(mate, 0) >= BUILDINGS_MIN
        )
        out["foreign_seen"] = hooks.foreign[:5]
        out["mate_its_own"] = not hooks.foreign
    main = end.get("enemy_main")
    starts = end.get("enemy_starts", [])
    out["enemy_across"] = bool(
        ours and main and _gap(main, ours) > SIDE and all(_gap(s, ours) > SIDE for s in starts)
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
