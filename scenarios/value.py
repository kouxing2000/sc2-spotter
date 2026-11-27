"""The copilot's value, measured on its own jobs (Steven, 2026-11-25: "我们的关键点是要测我们的
Copilot 呀"): the same seeded simulated player and seeds with the copilot on and off, and the
micro behaviors on and off in the same trials.

`copilot suite value` plays it (config/suites.yaml `value`: each race, 2 seeds, 1v1 and 2v2
against Medium, copilot on and `--assist all=off`; and the micro A/B scenarios); this reads its
folder:

  python -m scenarios.value runs/suite-value-<time>

Macro, per game (`v-<race>-<mode>-<on|off>-s<seed>`), from what the game already records
(summary.json, and simtest.json's tally: scenarios/simtest.py): supply blocked, worker
production idle (auto_worker's job; the time Zerg's auto_worker keeps the build's next step
its minerals, Z39, is a row of its own, not judged) and army production idle (the player's:
building-seconds that could have made an army unit, money and supply for its cheapest; and
the seconds of it with 500 minerals banked, which runs from before 2026-11-26 have too),
idle workers,
bases out of balance, minerals banked, workers at 3:00 / 5:00 / 8:00, waiting on gas, commands
refused, the copilot's commands and the player's (what it saved him). Seconds and counts are
per 10 game minutes: a game won early is not better for being short. A run from before the
tally gets the workers, idle workers and bases out of balance from its events.jsonl samples
(every 5 s), and no production idle or gas wait. Per race: the means on and
off; per metric: copilot better / worse / same, with the numbers.

Micro (`m-<scenario>`): each scenario's own on/off numbers, from its scenario.json's
`value_rows`, the one on/off format (code audit 2026-11-26): a list of {what, on, off, better}
(`value_row`; better "lower" or "higher"; optional `scenario`, a label of its own such as a
matchup; else the scenario.json's `scenario`). A scenario.json without `value_rows` is read the
old way (LEGACY, `legacy_rows`): runs from before them (kite: units lost, damage taken per
matchup; banelings and storm: marines alive; lowhp and blink: the hurt unit lived, its damage,
the group's losses, blink's off side low_hp_retreat walking it back; kite_amove: cliff vs
cliff_off, unseen_fire's marines lost and damage taken; march and support_safety: CASTS'
rows; these write the same rows as value_rows now: scenarios/trials.py, the code audit's second
batch), and the scenarios that still write only their own fields (the Protoss casts: CASTS).
An m- item whose
run gives no row (no scenario.json, or no on/off: run without --compare, or a format the
report does not read) is missing, said at the bottom; tests/test_value.py has every m- item of
the value suite give at least one row.

The result (win / tie / loss, army value at the time limit) is a smoke line at the bottom, not
the measure: it says more about the simulated player than about the copilot. Written to
value.txt and value.json in the folder.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from scenarios.suite import run_folders

NAME = re.compile(r"^v-(?P<race>[tpz])-(?P<mode>\dv\d)-(?P<state>on|off)-s(?P<seed>\d+)$")
MICRO = re.compile(r"^m-(?P<name>\w+)$")
RACES = {"t": "terran", "p": "protoss", "z": "zerg"}
PER_S = 600.0  # seconds and counts: per 10 game minutes
IMBALANCE = 4  # a base this many over its ideal while another is this many under (simtest's)
SAME_SHARE = 0.05  # a difference within 5% of the larger mean: the same
# The Protoss casts' comparisons (scenarios/protoss_casts.py; 2026-11-26): scenario -> (trial
# kind, measure, the report's words, better)
CASTS: dict[str, list[tuple[str, str, str, str]]] = {
    "protoss_shield": [
        ("all", "damage_taken", "damage taken", "lower"),
        ("all", "own_lost", "units lost (of 6)", "lower"),
    ],
    "protoss_feedback": [
        ("all", "enemy_energy", "enemy energy left", "lower"),
        ("all", "enemy_life", "enemy life left", "lower"),
    ],
    "protoss_beam": [("all", "energy_left", "oracle energy left", "higher")],
    # the shared micro behaviors on the same rig (2026-11-26); kept for their old runs: they
    # write value_rows since refactor batch 2 (2026-11-27)
    "march": [
        ("all", "ahead_s", "s fast/support units ahead", "lower"),
        ("all", "hellions_lost", "hellions lost (of 4)", "lower"),
        ("all", "medivac_damage", "medivac damage", "lower"),
    ],
    "support_safety": [
        ("all", "medivac_damage", "medivac damage", "lower"),
        ("all", "in_reach_s", "s medivacs in reach", "lower"),
    ],
    "protoss_shade": [
        ("danger", "adepts_lost", "adepts lost (of 3)", "lower"),
        ("danger", "moved", "adepts moved in (cells)", "lower"),
    ],
}


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    better: str  # "lower" / "higher" / "" (a count, not judged)
    same: float  # an absolute difference within this: the same
    per_time: bool = True  # per 10 game minutes


MACRO = (
    Metric("supply_blocked_s", "supply blocked (s)", "lower", 2.0),
    Metric("worker_idle_production_s", "worker production idle (s, auto_worker)", "lower", 2.0),
    Metric("worker_held_s", "... held for the build's step (s, Z39)", "", 0.0),
    Metric("army_idle_production_s", "army production idle (s, the player's)", "lower", 2.0),
    Metric("player_idle_banked_s", "... of it with 500 banked (s)", "lower", 2.0),
    Metric("idle_worker_s", "idle workers (worker-s)", "lower", 2.0),
    Metric("imbalance_s", "bases out of balance (s, 4+ over / 4+ under)", "lower", 2.0),
    Metric("mean_bank", "minerals banked (mean)", "lower", 25.0, per_time=False),
    Metric("workers_180", "workers at 3:00", "higher", 0.5, per_time=False),
    Metric("workers_300", "workers at 5:00", "higher", 0.5, per_time=False),
    Metric("workers_480", "workers at 8:00", "higher", 0.5, per_time=False),
    Metric("gas_wait_s", "waiting on gas (s)", "lower", 2.0),
    Metric("refusals", "commands refused", "lower", 0.5),
    Metric("copilot_commands", "the copilot's commands", "", 0.0),
    Metric("player_actions", "the player's commands (off - on: saved)", "lower", 5.0),
)
BY_KEY = {m.key: m for m in MACRO}


@dataclass
class Game:
    name: str
    race: str
    mode: str
    copilot: str  # on / off
    seed: int
    result: str
    minutes: float
    macro: dict[str, float | None]
    end: dict[str, float]
    run: str


@dataclass
class MicroRow:
    scenario: str  # "kite stalkers_lings", "banelings", ...
    what: str
    on: float | None
    off: float | None
    better: str  # "lower" / "higher"
    verdict: str = ""
    run: str = ""


BETTER = ("lower", "higher")


def value_row(
    what: str, on: float | None, off: float | None, better: str, scenario: str | None = None
) -> dict[str, Any]:
    """One row of a scenario.json's `value_rows`: `what` measured with the behavior on and off
    (the same trials; None: that side has none), and which way is better."""
    if better not in BETTER:
        raise ValueError(f"better is one of {BETTER}, not {better!r}")
    row: dict[str, Any] = {"what": what, "on": on, "off": off, "better": better}
    if scenario is not None:
        row["scenario"] = scenario
    return row


@dataclass
class Report:
    games: list[Game] = field(default_factory=list)
    micro: list[MicroRow] = field(default_factory=list)
    # items with no readable run, and micro items whose run gave no on/off row
    missing: list[str] = field(default_factory=list)
    no_rows: list[str] = field(default_factory=list)  # the micro items of `missing` that ran


def _json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _run(log: Path) -> Path | None:
    if not log.is_file():
        return None
    folders = run_folders(log.read_text(encoding="utf-8", errors="replace"))
    return folders[-1] if folders else None


def from_events(path: Path) -> dict[str, float]:
    """For a run from before the tally: workers at 3:00 / 5:00 / 8:00 (the `state` samples),
    idle workers and bases out of balance (the `bases` samples, each held until the next)."""
    out: dict[str, float] = {}
    last: tuple[float, int, bool] | None = None  # (t, idle workers, out of balance)
    idle = imbalance = 0.0
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        if '"kind": "state"' not in line and '"kind": "bases"' not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = float(e.get("t") or 0.0)
        if e.get("kind") == "state":
            for at in (180, 300, 480):
                if t >= at and f"workers_{at}" not in out:
                    out[f"workers_{at}"] = float(e.get("worker_supply") or 0)
            continue
        if last is not None and t > last[0]:
            idle += (t - last[0]) * last[1]
            imbalance += (t - last[0]) * last[2]
        ready = [(b[4], b[5]) for b in e.get("bases") or [] if len(b) > 5 and b[3] >= 1.0]
        over = any(a - i >= IMBALANCE for a, i in ready)
        under = any(i - a >= IMBALANCE for a, i in ready)
        last = (t, int(e.get("idle") or 0), over and under)
    if last is not None:
        out["idle_worker_s"], out["imbalance_s"] = idle, imbalance
    return out


def macro_numbers(
    sim: dict[str, Any], summary: dict[str, Any], events: dict[str, float] | None = None
) -> dict[str, float | None]:
    """One game's macro numbers; seconds and counts per 10 game minutes (None: not recorded).
    `events` (from_events) stands in for the tally a run from before it lacks."""
    seconds = float(summary.get("game_seconds") or sim.get("end_s") or 0.0)
    ledger = summary.get("ledger") or {}
    refused = float(ledger.get("refused") or 0) + sum(
        float(v) for v in (ledger.get("refused_by_game") or {}).values()
    )
    bank = (summary.get("economy") or {}).get("mean_bank") or [None]
    workers = sim.get("workers_at") or {}
    raw: dict[str, Any] = {
        "supply_blocked_s": summary.get("supply_blocked_s"),
        "worker_idle_production_s": sim.get("worker_idle_production_s"),
        "worker_held_s": sim.get("worker_held_s"),
        "army_idle_production_s": sim.get("army_idle_production_s"),
        "player_idle_banked_s": sim.get("player_idle_banked_s"),
        "idle_worker_s": sim.get("idle_worker_s"),
        "imbalance_s": sim.get("imbalance_s"),
        "mean_bank": bank[0],
        "workers_180": workers.get("180"),
        "workers_300": workers.get("300"),
        "workers_480": workers.get("480"),
        "gas_wait_s": sim.get("gas_wait_s"),
        "refusals": refused,
        "copilot_commands": ledger.get("issued", 0),
        "player_actions": sim.get("actions"),
    }
    for key, value in (events or {}).items():
        if raw.get(key) is None:
            raw[key] = value
    out: dict[str, float | None] = {}
    for key, value in raw.items():
        if value is None:
            out[key] = None
        elif BY_KEY[key].per_time:
            out[key] = round(float(value) * PER_S / seconds, 1) if seconds > 0 else None
        else:
            out[key] = float(value)
    return out


def read_game(name: str, log: Path) -> Game | None:
    found = NAME.match(name)
    run = _run(log) if found is not None else None
    if found is None or run is None:
        return None
    sim, summary = _json(run / "simtest.json"), _json(run / "summary.json")
    if sim is None or summary is None:
        return None
    seconds = float(summary.get("game_seconds") or sim.get("end_s") or 0.0)
    return Game(
        name,
        RACES[found["race"]],
        found["mode"],
        found["state"],
        int(found["seed"]),
        str(summary.get("result") or "?"),
        round(seconds / 60.0, 1),
        macro_numbers(
            sim, summary, None if "imbalance_s" in sim else from_events(run / "events.jsonl")
        ),
        {k: float(v) for k, v in (sim.get("end") or {}).items()},
        str(run),
    )


def _f(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def micro_rows(data: dict[str, Any], run: str = "") -> list[MicroRow]:
    """A micro scenario's on / off rows (its scenario.json): its `value_rows`; a scenario.json
    without them, its old fields (legacy_rows)."""
    rows = rows_of(data, run) if "value_rows" in data else legacy_rows(data, run)
    for r in rows:
        r.verdict = judge(r.on, r.off, r.better, 0.0)
    return rows


def rows_of(data: dict[str, Any], run: str = "") -> list[MicroRow]:
    """The scenario.json's `value_rows` (value_row); a row without `what` is left out."""
    label = str(data.get("scenario") or "?")
    rows = []
    for raw in data.get("value_rows") or []:
        if not isinstance(raw, dict) or not raw.get("what"):
            continue
        better = str(raw.get("better") or "")
        rows.append(
            MicroRow(
                str(raw.get("scenario") or label),
                str(raw["what"]),
                _f(raw.get("on")),
                _f(raw.get("off")),
                better if better in BETTER else "",
                run=run,
            )
        )
    return rows


# The scenarios whose own fields legacy_rows reads: runs from before `value_rows` (kept: old runs
# must still read; march and support_safety write value_rows since refactor batch 2), and the
# scenarios that do not write them yet (the Protoss casts in CASTS: their session moves them)
LEGACY = frozenset({"kite", "banelings", "storm", "lowhp", "blink", "kite_amove", *CASTS})


def legacy_rows(data: dict[str, Any], run: str = "") -> list[MicroRow]:
    """The on / off numbers of a scenario.json without `value_rows` (LEGACY's fields)."""
    name, rows = data.get("scenario"), []

    def row(scenario: str, what: str, on: Any, off: Any, better: str) -> None:
        rows.append(MicroRow(scenario, what, _f(on), _f(off), better, run=run))

    if name == "kite":
        for matchup, m in (data.get("matchups") or {}).items():
            row(f"kite {matchup}", "units lost", m["own_lost"]["on"], m["own_lost"]["off"], "lower")
            taken = m["damage_taken"]
            row(f"kite {matchup}", "damage taken", taken["on"], taken["off"], "lower")
    elif name == "banelings":
        on, off = data.get("mean_survivors_on"), data.get("mean_survivors_off")
        row("banelings", "marines alive (of 10)", on, off, "higher")
    elif name == "storm" and data.get("compare"):
        on, off = data.get("mean_survivors"), data.get("mean_survivors_off")
        row(
            f"{data.get('effect', 'storm')}",
            f"marines alive (of {data.get('marines')})",
            on,
            off,
            "higher",
        )
    elif name in ("lowhp", "blink") and data.get("compare"):
        lived, lost = data.get("victim_lived") or {}, data.get("group_lost") or {}
        # blink_back off: low_hp_retreat walks the stalker back instead (2026-11-25)
        name = "blink (off: walks)" if name == "blink" else name
        row(name, "hurt unit lived (share)", lived.get("on"), lived.get("off"), "higher")
        row(name, f"group lost (of {data.get('group')})", lost.get("on"), lost.get("off"), "lower")
        damage = data.get("victim_damage") or {}
        if damage:
            row(name, "hurt unit's damage taken", damage.get("on"), damage.get("off"), "lower")
    elif name in CASTS:
        for kind, key, what, better in CASTS[name]:
            pair = (data.get("compare") or {}).get(kind, {}).get(key) or {}
            row(name.replace("protoss_", ""), what, pair.get("on"), pair.get("off"), better)
    elif name == "kite_amove":
        variants = data.get("variants") or {}
        on, off = variants.get("cliff") or {}, variants.get("cliff_off") or {}
        if on and off:
            row(
                "unseen_fire (cliff)",
                "marines lost",
                on.get("own_lost"),
                off.get("own_lost"),
                "lower",
            )
            taken_on, taken_off = on.get("damage_taken"), off.get("damage_taken")
            row("unseen_fire (cliff)", "damage taken", taken_on, taken_off, "lower")
    return rows


def compared(rows: list[MicroRow]) -> bool:
    """At least one row has both sides: an on / off comparison."""
    return any(r.on is not None and r.off is not None for r in rows)


def read_folder(folder: Path) -> Report:
    summary = _json(folder / "summary.json") or {}
    report = Report()
    for item in summary.get("items", []):
        name, log = str(item.get("name")), Path(str(item.get("log")))
        if NAME.match(name):
            game = read_game(name, log)
            if game is None:
                report.missing.append(name)
            else:
                report.games.append(game)
        elif MICRO.match(name):
            run = _run(log)
            data = _json(run / "scenario.json") if run is not None else None
            rows = micro_rows(data, str(run)) if data is not None else []
            if not compared(rows):  # no run, or no on / off from it: missing too
                report.missing.append(name)
                if data is not None:
                    report.no_rows.append(name)
            report.micro += rows
    return report


def judge(on: float | None, off: float | None, better: str, same: float) -> str:
    """copilot better / worse / same (a difference within `same` or SAME_SHARE of the larger:
    the same); "-" with a side missing or nothing to judge."""
    if on is None or off is None or not better:
        return "-"
    if abs(on - off) <= max(same, SAME_SHARE * max(abs(on), abs(off))):
        return "same"
    lower = on < off
    return "better" if lower == (better == "lower") else "worse"


def _mean(games: list[Game], key: str) -> float | None:
    values = [g.macro[key] for g in games if g.macro.get(key) is not None]
    return round(mean(v for v in values if v is not None), 1) if values else None


def macro_table(games: list[Game]) -> dict[str, dict[str, dict[str, Any]]]:
    """group ("terran 1v1", ..., "all 2v2") -> metric -> {on, off, verdict, games}. By mode:
    a 2v2 base the enemy razes leaves its workers idle and none at 8:00, which a mean over 1v1
    and 2v2 together read as the copilot's (the first run, 2026-11-25)."""
    groups: dict[str, list[Game]] = {}
    for g in games:
        groups.setdefault(f"{g.race} {g.mode}", []).append(g)
        groups.setdefault(f"all {g.mode}", []).append(g)
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for group, rows in sorted(groups.items()):
        on = [g for g in rows if g.copilot == "on"]
        off = [g for g in rows if g.copilot == "off"]
        out[group] = {}
        for m in MACRO:
            a, b = _mean(on, m.key), _mean(off, m.key)
            out[group][m.key] = {
                "on": a,
                "off": b,
                "verdict": judge(a, b, m.better, m.same),
                "games": [len(on), len(off)],
            }
    return out


def result_table(games: list[Game]) -> dict[str, dict[str, Any]]:
    """(race mode) -> {on, off}: wins / ties / losses and the mean army value at the end."""
    out: dict[str, dict[str, Any]] = {}
    for key in sorted({f"{g.race} {g.mode}" for g in games}):
        race, mode = key.split()
        out[key] = {}
        for state in ("on", "off"):
            rows = [g for g in games if (g.race, g.mode, g.copilot) == (race, mode, state)]
            army = [g.end["army_value"] for g in rows if "army_value" in g.end]
            out[key][state] = {
                "games": len(rows),
                "wins": sum(g.result == "Victory" for g in rows),
                "ties": sum(g.result == "Tie" for g in rows),
                "losses": sum(g.result == "Defeat" for g in rows),
                "army_value": round(mean(army)) if army else None,
            }
    return out


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:g}"


def text(report: Report, folder: str = "") -> str:
    games, table = report.games, macro_table(report.games)
    lines = [f"The copilot's value: on vs off, the same seeded player and seeds ({folder})", ""]
    lines.append("macro, per race and mode (means; seconds and counts per 10 game minutes)")
    modes = sorted({g.mode for g in games})
    head = "".join(f" {mode + ': on':>10} {'off':>7} {'copilot':>7}" for mode in modes)
    for race in ("terran", "protoss", "zerg"):
        groups = [f"{race} {mode}" for mode in modes]
        if not any(group in table for group in groups):
            continue
        seeds = sorted({f"s{g.seed}" for g in games if g.race == race})
        lines.append(f"{race} (seeds {', '.join(seeds)})".ljust(46) + head)
        for m in MACRO:
            line = f"  {m.label:44}"
            for group in groups:
                got: dict[str, Any] = table.get(group, {}).get(m.key) or {}
                line += f" {_num(got.get('on')):>10} {_num(got.get('off')):>7}"
                line += f" {got.get('verdict', ''):>7}"
            lines.append(line)
    lines += [
        "",
        "macro, every race: one line a metric (each mode: the mean of every race's games)",
    ]
    for m in MACRO:
        parts = []
        for mode in modes:
            if m.key not in table.get(f"all {mode}", {}):
                continue
            row = table[f"all {mode}"][m.key]
            races = [r for r in ("terran", "protoss", "zerg") if f"{r} {mode}" in table]
            votes = [table[f"{r} {mode}"][m.key]["verdict"] for r in races]
            count = ", ".join(
                f"{v} in {votes.count(v)}" for v in ("better", "worse", "same") if v in votes
            )
            word = row["verdict"] if row["verdict"] != "-" else "not judged"
            extra = ""
            if m.key == "player_actions" and row["on"] is not None and row["off"] is not None:
                extra = f", saved {row['off'] - row['on']:.0f}"
            parts.append(
                f"{mode} {word} (on {_num(row['on'])}, off {_num(row['off'])}{extra}; "
                f"races: {count or '-'})"
            )
        lines.append(f"  {m.label}: copilot " + "; ".join(parts))
    lines += ["", "micro (the behavior on vs off, the same trials)"]
    if not report.micro:
        lines.append("  (no micro items in this run)")
    for r in report.micro:
        lines.append(
            f"  {r.scenario:24} {r.what:26} on {_num(r.on):>6}  off {_num(r.off):>6}  {r.verdict}"
        )
    lines += ["", "result (a smoke line, NOT the measure: W-T-L and army value at the end)"]
    for key, both in result_table(games).items():
        cells = []
        for state in ("on", "off"):
            t = both[state]
            cells.append(f"{state} {t['wins']}-{t['ties']}-{t['losses']} {_num(t['army_value'])}")
        lines.append(f"  {key:12} " + "   ".join(cells))
    unread = [name for name in report.missing if name not in report.no_rows]
    if unread:
        lines += ["", f"no readable run for: {', '.join(unread)}"]
    if report.no_rows:
        lines += [
            "",
            f"ran, but no on/off row (value_rows) from: {', '.join(report.no_rows)}",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m scenarios.value runs/suite-value-<time>", file=sys.stderr)
        return 2
    folder = Path(args[0])
    report = read_folder(folder)
    out = text(report, str(folder))
    print(out)
    (folder / "value.txt").write_text(out + "\n", encoding="utf-8")
    data = {
        "macro": macro_table(report.games),
        "micro": [asdict(r) for r in report.micro],
        "result": result_table(report.games),
        "games": [asdict(g) for g in report.games],
        "missing": report.missing,
        "no_rows": report.no_rows,
    }
    (folder / "value.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return 0 if report.games or report.micro else 1


if __name__ == "__main__":
    sys.exit(main())
