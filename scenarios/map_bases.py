"""map_bases: the coach follows the bases the map gives us, every race (Steven, 2026-12-15,
masscarrier on Simple64: "本来就只有两矿, 你怎么让我开三基地、四基地啊? 能把地图的情况考虑进去吗?";
copilot/coach/map_bases.py, deviation 313; rule 7). `--race protoss` (default), `terran`,
`zerg`. Two games vs a VeryEasy Zerg, not realtime, nobody plays: Simple64 (a main and a natural
a side), then Simple96 (three a side). auto_worker, auto_supply and auto_gas off; auto_step on
auto with wait_s WAIT_S (it makes the build's townhalls: the natural, on Simple96 the third).

The build (written to runs/): the natural at once, the third at 0:20, the fourth at 0:40, a late
step (supply 190). Its plan: hold the natural, at 0:25 "开三矿了, 守三矿" (our_third), at 0:50 an
attack on their third. Debug: all resources at the start.
Checks, at END_S:
  Simple64  the map's bases 2; "这张图只有两个矿……" said once; no line names 三矿 or 四矿 (the
            build's, the plan's); two townhalls (auto_step made no third); the plan has no
            phase for the third and attacks their natural; the `map_bases` event once
  Simple96  the map's bases 3; "这张图只有三个矿……" once (the fourth is skipped); "下一步: 开
            三矿" and the plan's "开三矿了, 守三矿" said; no line names 四矿; the third made
            (three townhalls); the plan attacks their third; the `map_bases` event once
Pass: both. About 75 game seconds a game.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from copilot.coach.messages import load_messages
from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR, run_copilot_game, write_json

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

END_S = 75.0
WAIT_S = 3.0  # auto_step: a step due this long is made
HALL = {"protoss": "NEXUS", "terran": "COMMANDCENTER", "zerg": "HATCHERY"}
LATE = {"protoss": "FORGE", "terran": "ENGINEERINGBAY", "zerg": "EVOLUTIONCHAMBER"}
MAPS = {"Simple64": 2, "Simple96": 3}  # the bases each gives a side


def build_file(race: str) -> str:
    path = RUNS_DIR / f"map-bases-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    hall = HALL[race]
    lines = [
        f"name: map bases test ({race})",
        f"key: mapbasestest{race}",
        f"race: {race}",
        "steps:",
        f"  - {{ supply: 12, item: {hall}, say: 开分矿, label: Natural }}",
        f'  - {{ time: "0:20", item: {hall}, say: 开三矿, label: Third }}',
        f'  - {{ time: "0:40", item: {hall}, say: 开四矿, label: Fourth }}',
        f"  - {{ supply: 190, item: {LATE[race]}, say: 后面, label: Later }}",
        "plan:",
        "  - posture: defend",
        "    label: Hold the natural",
        "    say: 先守分矿",
        "    squads: [{ name: main, units: rest, target: our_natural }]",
        "  - posture: defend",
        '    when: { time: "0:25" }',
        "    label: Hold the third",
        "    say: 开三矿了，守三矿",
        "    squads: [{ name: main, units: rest, target: our_third }]",
        "  - posture: attack",
        '    when: { time: "0:50" }',
        "    label: Push",
        "    say: 进攻",
        "    squads: [{ name: main, units: rest, target: enemy_third }]",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


class MapBasesScenario:
    def __init__(self, race: str, map_name: str, language: str = "zh") -> None:
        self.race, self.map_name = race, map_name
        self.bases = MAPS[map_name]
        words = load_messages(race=race, language=language)
        count = words.numbers.get(self.bases, str(self.bases))
        self.map_line = words.reminder("map_bases").format(count=count)
        self.heard: list[dict[str, Any]] = []
        self.read: int | None = None  # the coach's map_bases.ours
        self.halls = 0
        self.plan: list[dict[str, Any]] = []
        self.not_on_map: list[str] = []
        self.current: str | None = None  # the build's current step at the end
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                self.heard.append({"t": round(snap.time, 1), "rule": r.rule, "text": r.text})
            return out

        coach.step = recording  # type: ignore[method-assign]
        await bot.client.debug_all_resources()

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or bot.time < END_S:
            return
        coach = bot.copilot.coach
        self.read = coach.map_bases.ours if coach.map_bases is not None else None
        self.halls = len(bot.townhalls)
        plan = coach.plan
        if plan is not None:
            self.plan = [
                {
                    "label": p.label,
                    "words": plan.phase_words(p),
                    "targets": [q.target for q in p.squads],
                }
                for p in plan.phases
            ]
        tracker = coach.tracker
        if tracker is not None:
            self.not_on_map = [tracker.order.steps[i].label for i in sorted(coach._off_map)]
        status = coach.status
        self.current = status.current.label if status and status.current else None
        self.finished = True
        await bot.client.leave()

    def results(self, run_dir: Path | None) -> dict[str, Any]:
        texts = [h["text"] for h in self.heard]
        events = map_events(run_dir)
        targets = [t for p in self.plan for t in p["targets"]]
        checks: dict[str, bool] = {
            "read": self.read == self.bases,
            "map_line_once": [t for t in texts if t == self.map_line] == [self.map_line]
            and sum(1 for h in self.heard if h["rule"] == "map_bases") == 1,
            "no_fourth": not any("四矿" in t for t in texts),
            "event_once": len(events) == 1 and events[0].get("bases") == self.bases,
        }
        if self.bases == 2:
            checks.update(
                {
                    "no_third": not any("三矿" in t for t in texts),
                    "two_halls": self.halls == 2,
                    "plan_natural": "our_third" not in targets
                    and targets[-1:] == ["enemy_natural"],
                }
            )
        else:
            checks.update(
                {
                    "third_said": any(
                        h["rule"] == "build_next" and "开三矿" in h["text"] for h in self.heard
                    ),
                    "plan_third_said": any("守三矿" in t for t in texts),
                    "three_halls": self.halls == 3,
                    "plan_third": targets[-1:] == ["enemy_third"],
                }
            )
        return {
            "map": self.map_name,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "bases_read": self.read,
            "halls": self.halls,
            "plan": self.plan,
            "not_on_map": self.not_on_map,
            "current": self.current,
            "map_bases_events": events,
        }


def map_events(run_dir: Path | None) -> list[dict[str, Any]]:
    """The run's `map_bases` events (events.jsonl)."""
    path = run_dir / "events.jsonl" if run_dir is not None else None
    if path is None or not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if '"map_bases"' in line:
            event = json.loads(line)
            if event.get("kind") == "map_bases":
                out.append(event)
    return out


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "protoss"
    if race not in HALL:
        print(f"[map_bases] --race: one of {', '.join(HALL)}, not {race!r}", flush=True)
        return 2
    build = build_file(race)
    results: dict[str, Any] = {"scenario": "map_bases", "race": race}
    error = None
    off = {"mode": "off"}
    for map_name in MAPS:
        changes = {
            "game": {
                "race": race,
                "map": map_name,
                "opponent": {"race": "zerg", "difficulty": "VeryEasy"},
            },
            "coach": {"build": build},
            "macro": {
                **{k: off for k in ("auto_worker", "auto_supply", "auto_gas")},
                "auto_step": {"mode": "auto", "wait_s": WAIT_S},
            },
        }
        game_cfg = with_overrides(cfg, changes)
        scenario = MapBasesScenario(race, map_name, game_cfg.game.language)
        outcome = run_copilot_game(
            game_cfg,
            realtime=False,
            run_prefix=f"scenario-map-bases-{race}-{map_name.lower()}",
            scenario=scenario,
            game_time_limit=int(END_S + 15),
        )
        part = scenario.results(outcome.run_dir)
        part["run_dir"] = str(outcome.run_dir)
        results[map_name] = part
        error = error or outcome.error
        for h in part["heard"]:
            print(f"[map_bases] {map_name} {h['t']:5.1f}s {h['rule']}: {h['text']}")
        print(
            f"[map_bases] {map_name}: bases {part['bases_read']}, townhalls {part['halls']}, "
            f"not on the map {part['not_on_map']}, current {part['current']}"
        )
        for p in part["plan"]:
            print(f"[map_bases] {map_name} plan: {p['label']} -> {p['targets']}: {p['words']}")
        print(f"[map_bases] {map_name}: {part['verdict']} {part['checks']}", flush=True)
        write_json(outcome.run_dir / "scenario.json", part)
    passed = all(results[m]["verdict"] == "PASS" for m in MAPS)
    results["verdict"] = "PASS" if passed else "FAIL"
    print(f"\n[map_bases] result ({race}): {results['verdict']}", flush=True)
    if error:
        return 1
    return 0 if passed else 1
