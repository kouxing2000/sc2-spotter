"""spend_expand: banked minerals with every base full by the copilot's own count: "晶矿多了,
农民也满了: 开分矿" (2026-12-06, runs/20261206-210858; deviation 206). In that game
auto_worker stopped at 36 SCVs on two bases from 6:10 to 11:18 (its target: the main drying, gas
workers taken off while gas piled up), and the coach's "every base full" was 16 a base + 3 a gas
building (38-44), so with 1000-2000 minerals banked it never said to expand. It reads
auto_worker's target and count now, as worker_idle does (deviation 200). `--race terran`
(default), `protoss`, `zerg`.

Unattended, not realtime, Simple64 vs a VeryEasy Zerg; nobody plays. auto_worker on auto (its
target is what the coach reads; with more workers than it, it trains none), auto_supply and
auto_gas off; expand_soon off (the main below its low share would say "主矿快挖完了" too: this
is about bank_minerals); Zerg's larva_short off (larva piling up with money asks for a hatchery,
and bank_minerals is quiet after it). The build (written to runs/): one step far off, no army
shares (no tech line before it).

Setup (debug, at the start): 5000 minerals; the main's mineral fields but KEEP removed: SC2's
ideal and auto_worker's target drop to 2 a field (8), under the 12 workers the game starts with,
still under the old rule's 16.
Checks, by END_S:
  1. target: auto_worker's target was under the workers counted (the case to show)
  2. expand: "晶矿多了, 农民也满了: 开分矿" from bank_minerals, within FIRST_S
  3. no plain "晶矿多了, 花钱" before it (the old rule's line for this case)
Pass: all of them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from copilot.coach.messages import load_messages
from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

RACES = ("terran", "protoss", "zerg")
END_S = 25.0
FIRST_S = 15.0  # bank_minerals: 600 for 5 s, then its first evaluation
KEEP = 4  # mineral fields left at the main: 8 workers wanted, 12 there


def build_file(race: str) -> str:
    path = RUNS_DIR / f"spend_expand-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    item = {"terran": "ENGINEERINGBAY", "protoss": "FORGE", "zerg": "EVOLUTIONCHAMBER"}[race]
    path.write_text(
        "\n".join(
            [
                f"name: spend_expand test ({race})",
                f"key: spendexpandtest{race}",
                f"race: {race}",
                "steps:",
                f"  - {{ supply: 200, item: {item}, say: 别的, label: Later }}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return str(path)


class SpendExpandScenario:
    def __init__(self, race: str, language: str) -> None:
        self.race = race
        words = load_messages(race=race, language=language)
        self.expand_text = words.reminder("spend_expand")
        self.plain_text = words.reminder("bank_minerals")
        self.heard: list[dict[str, Any]] = []
        self.counts: list[tuple[float, int, int]] = []  # (t, auto_worker's target, workers)
        self.fields_left: int | None = None
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            target, count = coach.worker_target, coach.worker_count
            sample = not self.counts or snap.time - self.counts[-1][0] >= 1.0
            if target is not None and count is not None and snap.time >= 1.0 and sample:
                self.counts.append((round(snap.time, 1), target(snap), count(snap)))
            for r in out:
                if r.rule == "bank_minerals":
                    self.heard.append({"t": round(snap.time, 1), "rule": r.rule, "text": r.text})
            return out

        coach.step = recording  # type: ignore[method-assign]
        await bot.client.debug_minerals()
        fields = sorted(
            bot.mineral_field.closer_than(12, bot.start_location),
            key=lambda f: f.distance_to(bot.start_location),
        )
        await bot.client.debug_kill_unit([f.tag for f in fields[KEEP:]])
        self.fields_left = min(KEEP, len(fields))

    async def on_step(self, bot: CopilotBot) -> None:
        if not self.finished and bot.time >= END_S:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        expand = [h for h in self.heard if h["text"] == self.expand_text]
        first = expand[0]["t"] if expand else None
        plain_before = [
            h
            for h in self.heard
            if h["text"] == self.plain_text and (first is None or h["t"] < first)
        ]
        checks = {
            "target": any(target < count for _, target, count in self.counts),
            "expand": first is not None and first <= FIRST_S,
            "no_plain_before": not plain_before,
        }
        return {
            "scenario": "spend_expand",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "fields_left": self.fields_left,
            "counts": self.counts[:6],
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "terran"
    if race not in RACES:
        print(f"[spend_expand] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    off = {"mode": "off"}
    changes: dict[str, Any] = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": build_file(race), "expand_soon": {"enabled": False}},
        "macro": {"auto_supply": off, "auto_gas": off, "auto_worker": {"mode": "auto"}},
    }
    if race == "zerg":
        changes["races"] = {"zerg": {"larva_short": {"enabled": False}}}
    cfg = with_overrides(cfg, changes)
    scenario = SpendExpandScenario(race, cfg.game.language)
    prefix = f"scenario-spend_expand-{race}"
    return run_scenario(
        cfg, "spend_expand", scenario, int(END_S + 15), run_prefix=prefix, show=show
    )


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what was said when, the counts, the checks."""
    rows = [f"{h['t']:5.1f}s {h['rule']}: {h['text']}" for h in results.get("heard", [])]
    rows.append(
        f"fields left {results.get('fields_left')}; (t, target, workers) {results.get('counts')}"
    )
    rows.append(f"checks: {results.get('checks')}")
    return rows
