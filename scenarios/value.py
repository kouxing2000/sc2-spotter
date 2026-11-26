"""The copilot's value: the same seeded simulated player with the copilot on and off (Steven,
2026-11-25: "我觉得如果我们 2V2 加上了 Copilot 还打不过电脑，这个会很有问题啊").

`copilot suite value` plays the games (config/suites.yaml `value`: each race, 2 seeds, 1v1
and 2v2 against Medium, copilot on and `--assist all=off`); this reads its folder and puts on
next to off:

  python -m scenarios.value runs/suite-value-<time>

Per game: the result (Victory, Defeat; Tie at the time limit), and how it stood at the end
(simtest.json `end`): army value and supply, bases, workers, the value we killed and the army
value we lost (the game's score). Per race and mode: wins / ties / losses and the means, on and
off. Written to value.json and value.txt in the folder too.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from scenarios.suite import run_folders

NAME = re.compile(r"^v-(?P<race>[tpz])-(?P<mode>\dv\d)-(?P<state>on|off)-s(?P<seed>\d+)$")
RACES = {"t": "terran", "p": "protoss", "z": "zerg"}
NUMBERS = ("army_value", "army_supply", "bases", "workers", "killed_value", "lost_army_value")


@dataclass
class Game:
    name: str
    race: str
    mode: str
    copilot: str  # on / off
    seed: int
    result: str
    end: dict[str, float]
    army_supply_peak: float
    attacks: int
    retreats: int
    marks: int
    run: str


def read_game(name: str, log: Path) -> Game | None:
    found = NAME.match(name)
    if found is None or not log.is_file():
        return None
    folders = run_folders(log.read_text(encoding="utf-8", errors="replace"))
    if not folders:
        return None
    run = folders[-1]
    try:
        sim = json.loads((run / "simtest.json").read_text(encoding="utf-8"))
        summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return Game(
        name,
        RACES[found["race"]],
        found["mode"],
        found["state"],
        int(found["seed"]),
        str(summary.get("result") or "?"),
        {k: float(v) for k, v in (sim.get("end") or {}).items()},
        float(sim.get("army_supply_peak") or 0.0),
        int(sim.get("attacks") or 0),
        int(sim.get("retreats") or 0),
        len(sim.get("marks") or []),
        str(run),
    )


def read_folder(folder: Path) -> list[Game]:
    report = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    games = [read_game(i["name"], Path(i["log"])) for i in report.get("items", [])]
    return [g for g in games if g is not None]


def tally(games: list[Game]) -> dict[str, Any]:
    """Wins, ties, losses and the means of the end numbers."""
    out: dict[str, Any] = {
        "games": len(games),
        "wins": sum(g.result == "Victory" for g in games),
        "ties": sum(g.result == "Tie" for g in games),
        "losses": sum(g.result == "Defeat" for g in games),
        "army_supply_peak": round(mean(g.army_supply_peak for g in games), 1) if games else 0.0,
    }
    for key in NUMBERS:
        values = [g.end[key] for g in games if key in g.end]
        out[key] = round(mean(values), 1) if values else None
    return out


def compare(games: list[Game]) -> dict[str, dict[str, Any]]:
    """(race mode) -> {on: tally, off: tally}."""
    out: dict[str, dict[str, Any]] = {}
    for g in games:
        out.setdefault(f"{g.race} {g.mode}", {})
    for key in out:
        race, mode = key.split()
        for state in ("on", "off"):
            rows = [g for g in games if g.race == race and g.mode == mode and g.copilot == state]
            out[key][state] = tally(rows)
    return out


def text(games: list[Game], table: dict[str, dict[str, Any]]) -> str:
    lines = [
        f"{'game':18} {'result':8} {'army':>6} {'sup':>4} {'peak':>4} {'bases':>5} "
        f"{'killed':>7} {'lost':>6} {'att':>3} {'ret':>3} {'marks':>5}"
    ]
    for g in sorted(games, key=lambda g: (g.race, g.mode, g.seed, g.copilot)):
        e = g.end
        army, supply = e.get("army_value", 0), e.get("army_supply", 0)
        killed, lost = e.get("killed_value", 0), e.get("lost_army_value", 0)
        lines.append(
            f"{g.name:18} {g.result:8} {army:6.0f} {supply:4.0f} {g.army_supply_peak:4.0f} "
            f"{e.get('bases', 0):5.0f} {killed:7.0f} {lost:6.0f} "
            f"{g.attacks:3d} {g.retreats:3d} {g.marks:5d}"
        )
    lines.append("")
    head = f"{'race mode':14} {'copilot':7} {'W-T-L':7} {'army':>6} {'peak':>5} "
    lines.append(head + f"{'killed':>7} {'lost':>6}")
    for key, both in sorted(table.items()):
        for state in ("on", "off"):
            t = both[state]
            wtl = f"{t['wins']}-{t['ties']}-{t['losses']}"
            army, peak = t["army_value"] or 0, t["army_supply_peak"]
            killed, lost = t["killed_value"] or 0, t["lost_army_value"] or 0
            lines.append(
                f"{key:14} {state:7} {wtl:7} {army:6.0f} {peak:5.0f} {killed:7.0f} {lost:6.0f}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m scenarios.value runs/suite-value-<time>", file=sys.stderr)
        return 2
    folder = Path(args[0])
    games = read_folder(folder)
    table = compare(games)
    out = text(games, table)
    print(out)
    (folder / "value.txt").write_text(out + "\n", encoding="utf-8")
    data = {"games": [asdict(g) for g in games], "compare": table}
    (folder / "value.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return 0 if games else 1


if __name__ == "__main__":
    sys.exit(main())
