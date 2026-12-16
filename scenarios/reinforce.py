"""reinforce: the Computer's reinforcements after a won fight (Steven, 2026-12-14: "给电脑补兵",
deviation 264). On Simple64, Terran vs a VeryEasy Zerg, not realtime, nobody plays; about 40
game seconds:

  SPAWN_AT_S   our army (OURS) in front of our main, toward the map center; FOE_AT_S later a
               small Zerg army (FOES) a few cells from it, for the Computer: the units shoot
               on their own and ours win
  the ask      the copilot asks (mode remind, the default): its question said once, a
               `reinforce_ask` event
  "!reinforce" typed in the game chat a second after it, as Steven would: the reinforcements
               go out (debug_create_unit for player 2) at the Computer's main, behind its
               hatchery, at least min_distance from our army; their types from what we saw
               (roaches and zerglings); their value close to percent x ours - theirs. The map is
               then shown (debug_show_map) and the units counted there
  again        refused: the cooldown (reinforce_wait; OVERRIDES sets cooldown_s 90, the
               default has none since deviation 314)
  "!reinforce auto"  the mode changes

Then the run folder: one `reinforce` event, summary.json's reports.reinforce (count 1, its
value), runs/index.jsonl's last line `reinforced: 1`.

The won-fight thresholds are lowered for the small fight (OVERRIDES: won_kill_min 600): the
defaults were checked on Steven's games (docs/reinforce-spikes/s11a_trigger.py), this checks
the mechanism. The scenario sets `reinforce = True`: only a person's game is allowed otherwise.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from scenarios.common import find_pathable, spawn
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.runner import GameOutcome
    from copilot.snapshot import Snapshot

SPAWN_AT_S = 0.5
FOE_AT_S = 2.0
OURS = ((UnitTypeId.MARINE, 20), (UnitTypeId.MARAUDER, 6), (UnitTypeId.MEDIVAC, 2))  # 2150
FOES = ((UnitTypeId.ROACH, 5), (UnitTypeId.ZERGLING, 12))  # 800: killed >= 600
ARMY_OUT = 22.0  # our army: this far from our start, toward the map center
FOE_GAP = 6.0  # the Zerg army: this far from ours, toward the center
TYPE_AFTER_S = 1.0  # "!reinforce" this long after the question
LOOK_S = 2.0  # the map shown, then the units counted this long after
NEAR = 14.0  # counted within this of the spot (the Computer moves them a few cells)
GIVE_UP_S = 45.0  # game seconds; the game's limit is GAME_LIMIT_S
GAME_LIMIT_S = 60
OVERRIDES: dict[str, Any] = {
    "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    # small fight: lower thresholds (the defaults: S11a); ours is health-scaled after it
    # cooldown_s: no gap by default (deviation 314); the scenario still checks the mechanism
    "reinforce": {
        "mode": "remind",
        "won_kill_min": 600,
        "min_army_value": 1500,
        "cooldown_s": 90.0,
    },
}


class ReinforceScenario:
    reinforce = True  # CopilotBot: Reinforce.allowed in this game (deviation 264)

    def __init__(self, min_distance: float, wait_line: str, percent: int) -> None:
        self.min_distance = min_distance  # reinforce.min_distance
        self.wait_line = wait_line  # reinforce_wait's text before its number
        self.share = percent / 100  # reinforce.percent
        self.asked: list[dict[str, Any]] = []  # the question, when and why
        self.answers: list[dict[str, Any]] = []  # each request: its source and line
        self.typed: list[tuple[float, str]] = []
        self.spawn: dict[str, Any] | None = None
        self.counted: dict[str, int] = {}
        self.mode_after: str | None = None
        self.shown_at: float | None = None
        self.stage = "spawn"
        self.finished = False
        self.after: dict[str, Any] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        reinforce = bot.copilot.reinforce
        step, request = reinforce.step, reinforce.request

        def stepping(snap: Snapshot) -> str | None:
            line = step(snap)
            if line is not None and not reinforce.sent:
                f = reinforce.fight
                self.asked.append(
                    {
                        "t": round(snap.time, 1),
                        "line": line,
                        "killed": round(f.killed),
                        "lost": round(f.lost),
                        "ours": round(f.ours),
                        "theirs": round(f.theirs),
                    }
                )
            return line

        def requesting(snap: Snapshot, source: str, percent: float | None = None) -> str:
            line = request(snap, source, percent)
            self.answers.append(
                {
                    "t": round(snap.time, 1),
                    "source": source,
                    "line": line,
                    "sent": len(reinforce.sent),
                }
            )
            return line

        reinforce.step = stepping  # type: ignore[method-assign]
        reinforce.request = requesting  # type: ignore[method-assign]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        now = bot.time
        center = bot.game_info.map_center
        army_at = find_pathable(bot, bot.start_location.towards(center, ARMY_OUT))
        if self.stage == "spawn" and now >= SPAWN_AT_S:
            for type_id, count in OURS:
                await spawn(bot, type_id, army_at, count)
            self.stage = "foes"
        elif self.stage == "foes" and now >= FOE_AT_S:
            foe_at = find_pathable(bot, army_at.towards(center, FOE_GAP))
            for type_id, count in FOES:
                await spawn(bot, type_id, foe_at, count, own=False)
            self.stage = "fight"
        elif self.stage == "fight" and self.asked and now >= self.asked[0]["t"] + TYPE_AFTER_S:
            await self._type(bot, "!reinforce")
            self.stage = "sent"
        elif self.stage == "sent" and bot.copilot.reinforce.sent:
            self.spawn = bot.copilot.reinforce.sent[0].record()
            await bot.client.debug_show_map()
            self.shown_at = now
            self.stage = "look"
        elif self.stage == "look" and self.shown_at is not None and now >= self.shown_at + LOOK_S:
            self.counted = self._count(bot)
            await self._type(bot, "!reinforce")  # within the cooldown: refused
            self.stage = "again"
        elif self.stage == "again" and len(self.answers) >= 2:
            await self._type(bot, "!reinforce auto")
            self.stage = "mode"
        elif self.stage == "mode" and bot.copilot.reinforce.mode == "auto":
            self.mode_after = bot.copilot.reinforce.mode
            self.stage = "done"
        if self.stage == "done" or now >= GIVE_UP_S:
            self.finished = True
            await bot.client.leave()

    async def _type(self, bot: CopilotBot, text: str) -> None:
        self.typed.append((round(bot.time, 1), text))
        await bot.chat_send(text)

    def _count(self, bot: CopilotBot) -> dict[str, int]:
        """The Computer's units of the spawned types near the spot, the map shown."""
        if self.spawn is None:
            return {}
        spot = Point2(self.spawn["at"])
        out: dict[str, int] = {}
        for name in self.spawn["units"]:
            type_id = UnitTypeId[name]
            near = [u for u in bot.enemy_units(type_id) if u.distance_to(spot) <= NEAR]
            out[name] = len(near)
        return out

    def read_run(self, outcome: GameOutcome) -> None:
        """run_scenario's `after`: the run folder's events, summary and the index's line."""
        from copilot.runner import RUNS_DIR
        from copilot.telemetry.runs import INDEX_NAME, load_runs

        run_dir = outcome.run_dir
        events = []
        path = run_dir / "events.jsonl"
        if path.is_file():
            events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        summary_path = run_dir / "summary.json"
        summary = (
            json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
        )
        records = load_runs(RUNS_DIR / INDEX_NAME)
        last = records[-1] if records else {}
        self.after = {
            "events_reinforce": sum(1 for e in events if e.get("kind") == "reinforce"),
            "events_ask": sum(1 for e in events if e.get("kind") == "reinforce_ask"),
            "summary_reinforce": (summary.get("reports") or {}).get("reinforce"),
            "index_this_run": str(last.get("run", "")).endswith(run_dir.name),
            "index_reinforced": last.get("reinforced"),
        }

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the checks and what they were made from."""
        checks = judge(self)
        failed = [k for k, v in checks.items() if v is False]
        return {
            "scenario": "reinforce",
            "verdict": "FAIL: " + ", ".join(failed) if failed else "PASS",
            "checks": checks,
            "asked": self.asked[:2],
            "answers": self.answers,
            "typed": self.typed,
            "spawn": self.spawn,
            "counted": self.counted,
            "after": self.after,
        }


def judge(s: ReinforceScenario) -> dict[str, bool]:
    spawn_ = s.spawn or {}
    units: dict[str, int] = spawn_.get("units") or {}
    summary = s.after.get("summary_reinforce") or {}
    first = s.answers[0] if s.answers else {}
    again = s.answers[1] if len(s.answers) > 1 else {}
    target = float(spawn_.get("target") or 0)
    return {
        "asked_once": len(s.asked) == 1,
        "won_fight": bool(s.asked) and s.asked[0]["killed"] >= 600,
        "sent_by_chat": first.get("source") == "chat" and first.get("sent") == 1,
        "at_its_main": spawn_.get("where") == "main",
        "away_from_us": (spawn_.get("nearest") or 0) >= s.min_distance,
        "seen_types": spawn_.get("mix") == "seen" and set(units) <= {"ROACH", "ZERGLING"},
        "value_near_target": target > 0 and abs(float(spawn_.get("value", 0)) - target) <= 100,
        "target_is_ratio": abs(
            target - (s.share * float(spawn_.get("ours", 0)) - float(spawn_.get("theirs", 0)))
        )
        <= 2,
        "units_there": bool(units) and all(s.counted.get(n, 0) >= c for n, c in units.items()),
        "refused_in_cooldown": again.get("sent") == 1
        and str(again.get("line", "")).startswith(s.wait_line),
        "mode_changed": s.mode_after == "auto",
        "event": s.after.get("events_reinforce") == 1 and s.after.get("events_ask", 0) >= 1,
        "summary": summary.get("count") == 1 and summary.get("value") == spawn_.get("value"),
        "index": bool(s.after.get("index_this_run")) and s.after.get("index_reinforced") == 1,
    }


def run(cfg: Config, **_: object) -> int:
    from copilot.coach.messages import load_messages

    cfg = with_overrides(cfg, OVERRIDES)
    wait = load_messages(race="terran", language=cfg.game.language).reminder("reinforce_wait")
    r = cfg.reinforce
    scenario = ReinforceScenario(r.min_distance, wait.split("{")[0], r.percent)
    return run_scenario(
        cfg,
        "reinforce",
        scenario,
        GAME_LIMIT_S,
        after=scenario.read_run,
        show=show,
    )


def show(results: dict[str, Any]) -> list[str]:
    rows = [f"asked: {a}" for a in results.get("asked", [])]
    rows += [f"answer: {a}" for a in results.get("answers", [])]
    rows.append(f"spawn: {results.get('spawn')}")
    rows.append(f"counted there: {results.get('counted')}")
    rows.append(f"run folder: {results.get('after')}")
    failed = [k for k, v in (results.get("checks") or {}).items() if v is False]
    rows.append(f"checks failed: {failed or 'none'}")
    return rows
