"""runs/index.jsonl, one line per game, and `copilot runs`, which lists the last games and sums
them up (Steven, 2026-11-24: logging good enough to find what to improve): the override rate
per behavior, recurring errors, what the game refused, supply blocks and the `!bug` marks.

Each line (`index_record`): when, the command and its kind (play, autotest, scenario...), race
and opponent, map, build, the assists that differ from the shipped config, result, game and
wall time, errors, the ledger's refused and never-echoed commands, supply blocked, the marks,
the Computer's reinforcements (`reinforced`: how many, their value; deviation 264) and the run
folder. The runner appends it at the end of every game (`telemetry.run_index`). A reinforced
game is kept apart: its result shows "Victory+R" in the table and counts under "Victory
(reinforced)" in the totals, so it does not count as a plain win against that Computer.
Two processes may append at once (two game slots): one short write each, and a line that does
not parse is skipped when reading.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.config import REPO_ROOT
from copilot.telemetry.runlog import clock_text
from copilot.telemetry.summary import ENDED_BY_HIM, OVERRIDE_RATE_LIMIT

if TYPE_CHECKING:
    from copilot.config import Config

INDEX_NAME = "index.jsonl"  # next to the run folders (runner.RUNS_DIR)
INDEX_PATH = REPO_ROOT / "runs" / INDEX_NAME
SHOW_MARKS = 10  # `copilot runs`: the latest marks, with their notes


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def index_record(
    summary: Mapping[str, Any],
    cfg: Config,
    run_dir: Path,
    command: Sequence[str],
    assists: Mapping[str, str],
) -> dict[str, Any]:
    """One game's line, from its summary (summary.json) and config."""
    ledger = summary.get("ledger") or {}
    behaviors = {}
    for behavior, b in (summary.get("behaviors") or {}).items():
        releases = b.get("releases") or {}
        behaviors[behavior] = {
            "takeovers": b.get("acquires", 0),
            "overrides": releases.get("human_override", 0),
            # PREEMPTED hands the unit on: not a finished takeover (summary.py's rate)
            "ended": sum(releases.values()) - releases.get("preempted", 0),
        }
    them = cfg.game.opponent
    build = summary.get("build") or {}
    reinforce = (summary.get("reports") or {}).get("reinforce") or {}
    return {
        "date": datetime.now().isoformat(timespec="seconds"),
        "kind": command[0] if command else "?",
        "command": " ".join(["copilot", *command]),
        "race": summary.get("race"),
        "race_requested": summary.get("race_requested"),
        "vs": {"race": them.race, "difficulty": them.difficulty, "ai_build": them.ai_build},
        "mode": cfg.game.mode,  # 2v2: allies and opponents too (copilot/teams.py)
        **(
            {
                "allies": [a.model_dump() for a in cfg.game.allies],
                "opponents": [o.model_dump() for o in cfg.game.opponents],
            }
            if cfg.game.mode != "1v1"
            else {}
        ),
        "map": cfg.game.map,
        "build": build.get("key"),
        "build_done": [build.get("done"), build.get("steps")] if build else None,
        "assists": dict(assists),
        "result": summary.get("result"),
        "error": summary.get("error"),
        "behavior_errors": dict(summary.get("behavior_errors") or {}),
        "game_s": summary.get("game_seconds"),
        "wall_s": summary.get("wall_seconds"),
        "steps": summary.get("steps"),
        "on_step_p95": (summary.get("on_step_ms") or {}).get("p95"),
        "issued": ledger.get("issued", 0),
        "refused": ledger.get("refused", 0),
        "game_refused": dict(ledger.get("game_errors") or {}),
        "missing": ledger.get("echoes_missing", 0),
        "missing_by_behavior": dict(ledger.get("missing_by_behavior") or {}),
        "supply_blocked_s": summary.get("supply_blocked_s", 0.0),
        "supply_blocks": summary.get("supply_blocks", 0),
        "behaviors": behaviors,
        "reinforced": int(reinforce.get("count") or 0),
        "reinforce_value": int(reinforce.get("value") or 0),
        "marks": [
            {"clock": m.get("clock"), "note": m.get("note")}
            | ({"detector": m.get("detector")} if m.get("auto") else {})
            for m in summary.get("marks") or []
        ],
        # the simulated player's own marks (copilot simtest), by detector
        "auto_marks": dict(
            Counter(str(m.get("detector")) for m in summary.get("marks") or [] if m.get("auto"))
        ),
        "run": _relative(run_dir),
    }


def append_run(record: Mapping[str, Any], path: Path | None = None) -> None:
    path = path or INDEX_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)  # one write: another process's line does not land inside it


def load_runs(path: Path | None = None) -> list[dict[str, Any]]:
    """Every line that parses, oldest first."""
    path = path or INDEX_PATH
    if not path.is_file():
        return []
    out = []
    for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(text)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append(record)
    return out


# ---------------------------------------------------------------- copilot runs


def _cut(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "~"


def _errors(record: Mapping[str, Any]) -> int:
    return int(bool(record.get("error"))) + sum((record.get("behavior_errors") or {}).values())


def _refused(record: Mapping[str, Any]) -> int:
    return int(record.get("refused") or 0) + sum((record.get("game_refused") or {}).values())


COLUMNS = (
    ("when", 11),
    ("kind", 8),
    ("race", 8),
    ("vs", 15),
    ("map", 12),
    ("build", 8),
    ("result", 8),
    ("game", 6),
    ("wall", 5),
    ("marks", 5),
    ("err", 3),
    ("refused", 7),
    ("missing", 7),
    ("blocked", 7),
)


def result_text(r: Mapping[str, Any]) -> str:
    """The game's result; "+R" after it when the Computer got reinforcements (deviation 264)."""
    result = str(r.get("result") or ("error" if r.get("error") else "-"))
    return result + "+R" if r.get("reinforced") else result


def table_row(r: Mapping[str, Any]) -> str:
    vs = r.get("vs") or {}
    race = str(r.get("race") or "?") + ("*" if r.get("race_requested") else "")
    result = result_text(r)
    cells = [
        str(r.get("date") or "")[5:16].replace("T", " "),
        str(r.get("kind") or "?"),
        race,
        f"{vs.get('race', '?')} {vs.get('difficulty', '')}",
        str(r.get("map") or ""),
        str(r.get("build") or "-"),
        str(result),
        clock_text(r.get("game_s")),
        f"{float(r.get('wall_s') or 0):.0f}s",
        str(len(r.get("marks") or [])),
        str(_errors(r)),
        str(_refused(r)),
        str(r.get("missing") or 0),
        f"{float(r.get('supply_blocked_s') or 0):.0f}s",
    ]
    row = " ".join(_cut(c, w).ljust(w) for c, (_, w) in zip(cells, COLUMNS, strict=True))
    assists = ", ".join(f"{k} {v}" for k, v in (r.get("assists") or {}).items())
    return (row + (f"  {assists}" if assists else "")).rstrip()


def totals(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summed over the runs: results, override rate per behavior, errors, refusals, blocks."""
    results: Counter[str] = Counter(
        str(r.get("result") or "no result") + (" (reinforced)" if r.get("reinforced") else "")
        for r in records
    )
    taken: Counter[str] = Counter()
    overrides: Counter[str] = Counter()
    ended: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    behavior_errors: Counter[str] = Counter()
    game_refused: Counter[str] = Counter()
    missing: Counter[str] = Counter()
    for r in records:
        for behavior, b in (r.get("behaviors") or {}).items():
            taken[behavior] += int(b.get("takeovers") or 0)
            overrides[behavior] += int(b.get("overrides") or 0)
            ended[behavior] += int(b.get("ended") or 0)
        if r.get("error"):
            errors[str(r["error"])] += 1
        behavior_errors.update(r.get("behavior_errors") or {})
        game_refused.update(r.get("game_refused") or {})
        missing.update(r.get("missing_by_behavior") or {})
    rates = {
        b: {
            "takeovers": taken[b],
            "overrides": overrides[b],
            "rate": round(overrides[b] / ended[b], 3) if ended[b] else None,
        }
        for b in sorted(taken)
    }
    return {
        "runs": len(records),
        "results": dict(results.most_common()),
        "with_errors": sum(1 for r in records if _errors(r)),
        "marks": sum(len(r.get("marks") or []) for r in records),
        "behaviors": rates,
        "errors": dict(errors.most_common()),
        "behavior_errors": dict(behavior_errors.most_common()),
        "game_refused": dict(game_refused.most_common()),
        "refused_by_ledger": sum(int(r.get("refused") or 0) for r in records),
        "missing": dict(missing.most_common()),
        "supply_blocked_s": round(sum(float(r.get("supply_blocked_s") or 0) for r in records), 1),
        "supply_blocks": sum(int(r.get("supply_blocks") or 0) for r in records),
        "games_blocked": sum(1 for r in records if r.get("supply_blocks")),
    }


def _pairs(counts: Mapping[str, Any], limit: int = 8) -> str:
    items = list(counts.items())[:limit]
    more = len(counts) - len(items)
    return ", ".join(f"{k} {v}" for k, v in items) + (f", +{more} more" if more > 0 else "")


def format_runs(records: Sequence[Mapping[str, Any]], path: Path | None = None) -> str:
    """The table (oldest first) and the totals under it."""
    if not records:
        path = path or INDEX_PATH
        return f"no games in {path} yet (each game adds a line when it ends)"
    header = " ".join(name.ljust(w) for name, w in COLUMNS) + "  assists changed"
    lines = [header, *(table_row(r) for r in records)]
    t = totals(records)
    lines.append("")
    lines.append(
        f"{t['runs']} games: {_pairs(t['results'])}; with errors {t['with_errors']}; "
        f"marks {t['marks']}  (race*: random; refused = by the ledger + by the game)"
    )
    if t["behaviors"]:
        parts = []
        for behavior, b in t["behaviors"].items():
            rate = b["rate"]
            text = f"{behavior} {b['overrides']} of {b['takeovers']}"
            if rate is not None:
                over = rate > OVERRIDE_RATE_LIMIT and behavior not in ENDED_BY_HIM
                text += f" ({rate:.0%})" + (" <-- over 30%" if over else "")
            parts.append(text)
        lines.append("taken back by you, per behavior: " + "; ".join(parts))
    if t["errors"]:
        lines.append(
            "game errors: " + "; ".join(f"{n}x {e}" for e, n in list(t["errors"].items())[:5])
        )
    if t["behavior_errors"]:
        lines.append(
            "behavior errors (switched off for that game): " + _pairs(t["behavior_errors"])
        )
    if t["game_refused"] or t["refused_by_ledger"]:
        lines.append(
            f"refused by the game: {_pairs(t['game_refused']) or 'none'}; "
            f"by the ledger (no lease, or yours that frame): {t['refused_by_ledger']}"
        )
    if t["missing"]:
        lines.append("never echoed, by behavior: " + _pairs(t["missing"]))
    lines.append(
        f"supply blocked: {t['supply_blocked_s']} s in {t['games_blocked']} of {t['runs']} games "
        f"({t['supply_blocks']} blocks)"
    )
    marks = [(r, m) for r in records for m in (r.get("marks") or [])][-SHOW_MARKS:]
    if marks:
        lines.append("marks (!bug), latest last; the replay is in the run folder:")
        for r, m in marks:
            when = str(r.get("date") or "")[5:16].replace("T", " ")
            lines.append(f"  {when} at {m.get('clock')}  {m.get('note') or '-'}  ({r.get('run')})")
    return "\n".join(lines)
