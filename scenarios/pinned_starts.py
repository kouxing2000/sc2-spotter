"""pinned_starts: every team lineup on start locations pinned at launch (deviation 359; Steven,
2026-12-17: set the start locations at each launch, drawn at random first; "Fresh each launch").

Each launch draws every player's start location (copilot/start_pins.py: our side on one side of
the map, every enemy on the other) and writes the team map with those pins into the run folder;
the game is made from that copy (spike S10ad). One short game per lineup, not in real time,
END_S game seconds, the map revealed at once, random-race Medium Macro Computers, seed SEED.
Three groups, one command each (under 4 minutes): `--matchup alone` (the default), `teams`,
`3v3`. Maps with start groups in MapInfo (AugustineFallLE, ConcordLE, TuonelaLE: spike S10ad,
the pins override them) and without.

Checked per game:
  pinned        every player's first town hall on its pin (within ON_PIN)
  sides         our players' pins on our side, the enemies' on the other (a 1v3 on four start
                locations: one on ours, as the map can only)
  enemy_starts  the copilot's enemy starts are the enemies' pins, no more (keep_enemy_starts)
  enemy_main    the copilot's enemy main is an enemy pin nearest ours
  all_play      each other player at the end: a town hall and WORKERS_MIN workers
  copy_fast     the launch copy written in under COPY_S
  copy_kept     the copy in the run folder, beside the replay
  mate_its_own  (with the teammate) its units (its lease domain) never a Computer ally's, in a
                look every SAMPLE_S (team_3v3's check, deviation 357)
  no_error
Each game's verdict in its scenario.json, the group's in the last `all` line.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.team_maps import TEAMMATE_PLAYER
from copilot.teams import ALLY, TOWNHALLS, enemy_main_start
from copilot.telemetry.runlog import RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

COMPUTER = {"race": "random", "difficulty": "Medium", "ai_build": "Macro"}
MATE = {"race": "terran", "controller": "teammate"}
ALLIES: dict[str, list[dict[str, str]]] = {
    "alone": [],
    "computer": [COMPUTER],
    "teammate": [MATE],
    "teammate+computer": [MATE, COMPUTER],
    "computers": [COMPUTER, COMPUTER],
}
# group: (mode, map, allies)
GAMES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "alone": (
        ("1v2", "FearandFaithLE_1v2", "alone"),
        ("1v3", "FearandFaithLE_1v3", "alone"),  # four start locations: one Computer on ours
        ("1v3", "AugustineFallLE_1v3", "alone"),  # six, start groups
    ),
    "teams": (
        ("2v2", "Flat64_2v2", "computer"),
        ("2v3", "AugustineFallLE_2v3", "teammate"),
        ("2v4", "ConcordLE_2v4", "teammate"),  # eight, start groups
    ),
    "3v3": (
        ("3v3", "TropicShores_3v3_teammate", "teammate+computer"),
        ("3v3", "TuonelaLE_3v3", "computers"),  # eight, start groups
    ),
}
SEED = 1
REVEAL_S = 1.0
LOOK_S = 3.0  # every town hall is up by then
SAMPLE_S = 5.0
END_S = 40
WORKERS_MIN = 13  # of 12 at the start (S10ac: 16-17 at 60 s)
ON_PIN = 3.0
COPY_S = 2.0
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
    """The scenario's hooks: the map revealed, each player's town hall, then the end."""

    def __init__(self) -> None:
        self.revealed = False
        self.halls: dict[int, tuple[float, float]] = {}
        self.end: dict[str, Any] = {}
        self.pins: dict[str, Any] = {}
        self.with_mate = False
        self.foreign: list[dict[str, Any]] = []  # a Computer ally's unit in the teammate's tags
        self.next_sample = LOOK_S

    async def on_start(self, bot: CopilotBot) -> None:
        if bot.start_pins is not None:
            pins = bot.start_pins
            self.pins = {**pins.record(), "ours": pins.ours, "starts": pins.starts}
        return None

    def _units(self, bot: CopilotBot) -> dict[int, list[Any]]:
        out: dict[int, list[Any]] = {}
        for u in bot.all_units:
            if 1 <= int(u.owner_id) <= 8:
                out.setdefault(int(u.owner_id), []).append(u)
        return out

    async def on_step(self, bot: CopilotBot) -> None:
        if not self.revealed and bot.time >= REVEAL_S:
            self.revealed = True
            await bot.client.debug_show_map()
        if self.revealed and not self.halls and bot.time >= LOOK_S:
            for owner, mine in self._units(bot).items():
                halls = [_p(u) for u in mine if _name(u) in TOWNHALLS]
                if halls:
                    self.halls[owner] = halls[0]
        mate = bot.teammate
        if mate is not None and bot.time >= self.next_sample:
            self.with_mate = True
            self.next_sample += SAMPLE_S
            for p, owned in self._units(bot).items():
                if p == TEAMMATE_PLAYER or not owned or owned[0].alliance != ALLY:
                    continue
                theirs = {u.tag for u in owned} & set(mate.tags)
                if theirs:
                    self.foreign.append({"t": round(bot.time, 1), "player": p, "n": len(theirs)})
        if not self.end and bot.time >= END_S - 2:
            units = self._units(bot)
            main = enemy_main_start(bot)
            self.end = {
                "t": round(bot.time, 1),
                "halls": {
                    str(p): sum(_name(u) in TOWNHALLS for u in us) for p, us in units.items()
                },
                "workers": {
                    str(p): sum(_name(u) in WORKERS for u in us) for p, us in units.items()
                },
                "enemy_main": None if main is None else (round(main.x, 1), round(main.y, 1)),
                "enemy_starts": [(round(s.x, 1), round(s.y, 1)) for s in bot.enemy_start_locations],
            }


def lineup(cfg: Config, mode: str, map_name: str, allies: str) -> Config:
    game: dict[str, Any] = {
        "race": "protoss",
        "behavior_errors": "isolate",
        "mode": mode,
        "opponents": [COMPUTER] * int(mode.split("v")[1]),
        "allies": ALLIES[allies],
        "map": map_name,
    }
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, realtime: bool = False, matchup: str | None = None, **_: object) -> int:
    group = matchup or "alone"
    if group not in GAMES:
        print(f"[pinned_starts] --matchup: one of {', '.join(GAMES)}, not {group!r}", flush=True)
        return 2
    verdicts = {}
    for mode, map_name, allies in GAMES[group]:
        key = f"{mode} {map_name}"
        verdicts[key] = play(lineup(cfg, mode, map_name, allies), key, realtime)
    every = "PASS" if all(v == "PASS" for v in verdicts.values()) else "FAIL"
    print(f"[pinned_starts] {group}: all {every}: {verdicts}", flush=True)
    return 0 if every == "PASS" else 1


def play(cfg: Config, key: str, realtime: bool) -> str:
    hooks = Watch()
    game = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix=f"scenario-pinned_starts-{cfg.game.mode}",
        scenario=hooks,
        game_time_limit=END_S,
        random_seed=SEED,
    )
    RUN_LOG.flush()
    checks = check(hooks, game.run_dir, cfg.game.map)
    verdict = judge(checks)
    report = {"scenario": "pinned_starts", "map": cfg.game.map, "verdict": verdict, **checks}
    write_json(game.run_dir / "scenario.json", report)
    shown = ("end", "pins", "halls")
    print(
        f"[pinned_starts] {key}: "
        + ", ".join(f"{k} {v}" for k, v in checks.items() if k not in shown),
        flush=True,
    )
    print(f"[pinned_starts] {key} {verdict}", flush=True)
    return verdict


def check(hooks: Watch, folder: Path, map_name: str) -> dict[str, Any]:
    summary = read_json(folder / "summary.json")
    pins, end = hooks.pins, hooks.end
    out: dict[str, Any] = {"pins": pins, "halls": hooks.halls, "end": end}
    out["result"] = summary.get("result")
    players = {int(k): tuple(v) for k, v in pins.get("players", {}).items()}
    out["pinned"] = bool(players) and all(
        p in hooks.halls and _gap(hooks.halls[p], spot) <= ON_PIN for p, spot in players.items()
    )
    ours_n = int(pins.get("ours") or 0)
    side = [tuple(s) for s in pins.get("our_side", [])]
    on_side = {p: any(_gap(spot, s) <= ON_PIN for s in side) for p, spot in players.items()}
    enemies = [p for p in players if p > ours_n]
    room = int(pins.get("starts") or 0) - len(side)  # the far side's start locations
    out["sides"] = (
        bool(players)
        and all(on_side[p] for p in players if p <= ours_n)
        and sum(on_side[p] for p in enemies) == max(0, len(enemies) - room)
    )
    enemy_pins = [players[p] for p in enemies]
    kept = [tuple(s) for s in end.get("enemy_starts", [])]
    out["enemy_starts"] = len(kept) == len(enemy_pins) and all(
        any(_gap(k, e) <= ON_PIN for e in enemy_pins) for k in kept
    )
    ours = players.get(1)
    main = end.get("enemy_main")
    if ours and enemy_pins and main:
        # any enemy at the nearest distance (FearandFaithLE's square: 125 to the one next door
        # and to the one across)
        best = min(_gap(e, ours) for e in enemy_pins)
        nearest = [e for e in enemy_pins if _gap(e, ours) <= best + ON_PIN]
        out["enemy_main"] = any(_gap(main, e) <= ON_PIN for e in nearest)
    else:
        out["enemy_main"] = False
    halls, workers = end.get("halls", {}), end.get("workers", {})
    others = [str(p) for p in players if p != 1]
    out["all_play"] = bool(others) and all(
        halls.get(p, 0) >= 1 and workers.get(p, 0) >= WORKERS_MIN for p in others
    )
    out["copy_s"] = pins.get("seconds")
    out["copy_fast"] = pins.get("seconds") is not None and float(pins["seconds"]) < COPY_S
    copy = folder / str(pins.get("map_copy", ""))
    out["copy_kept"] = copy.is_file() and (folder / "replay.SC2Replay").is_file()
    if hooks.with_mate:
        out["foreign"] = hooks.foreign
        out["mate_its_own"] = not hooks.foreign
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
