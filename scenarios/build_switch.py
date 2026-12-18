"""build_switch: you clearly go another way, the coach changes the build (Steven, 2026-12-17, a
3v3, runs/20261217-210744: carrierturtle picked, a robotics facility, a twilight council and
blink instead; the build stuck at its Stargate from 4:43 to the end, "晶矿多了, 先造星门" 14
times. "其实他是用的航母战术, 但是我还是用了闪烁"; copilot/coach/rules_switch.py, deviation 365;
rule 7).
Plays Protoss, carrierturtle, on Simple64 against a VeryEasy Terran, not realtime; nobody plays
but the synthetic human; auto_worker, auto_supply and auto_gas off. 1v1 against Terran: the
builds it may change to are those meant for Terran (as the start window lists them).

Setup (debug, at the start: the opening he made, carrierturtle's steps before its stargate):
all resources (5000 minerals, 5000 gas), four pylons, a gateway, a forge, a cybernetics core,
two assimilators, a nexus at the natural, two photon cannons, six stalkers (supply 24: the
stargate's step, at 23, is due). Then the human (his commands, as Steven's): a probe warps in a
twilight council by a pylon; once it is done, he researches blink. Nobody makes a stargate.

Checks, by switch + AFTER_S (END_S at the latest):
  1. said once: one build_switch line, "看你出了闪烁、暮光议会, 开局换成: <the new build>; 想换回打
     !build carrierturtle"; the new build has a blink step
  2. when: stuck_s (60 s) after the stargate became the build's step, give or take WINDOW_S
     (the evaluation every 0.5 s; blink must be researching by then: it is, from about 45 s)
  3. stargate before: a line named the stargate before the switch (the build was stuck there)
  4. quiet after: no coach line names the stargate from the switch on
  5. event: one build_switch event (events.jsonl), from carrierturtle to the new build, why
     naming the Stargate; the summary's build `switches` has it (by auto)
  6. blink: the human's blink research started (the game took his order)
Pass: all of them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD = "carrierturtle"
STUCK = "STARGATE"
STUCK_WORDS = "星门"  # how the coach names it (zh)
END_S = 100.0  # no switch by then: FAIL
AFTER_S = 15.0  # how long the game goes on after the switch (check 4)
WINDOW_S = 10.0
U = UnitTypeId


class BuildSwitchScenario:
    def __init__(self, language: str = "zh") -> None:
        self.words = load_messages(race="protoss", language=language)
        self.language = language
        self.heard: list[dict[str, Any]] = []
        self.human: SyntheticHuman | None = None
        self.stuck_at: float | None = None  # the stargate the build's step from
        self.switch_at: float | None = None
        self.new_key: str | None = None
        self.twilight_ordered: float | None = None
        self.blink_ordered: float | None = None
        self.blink_seen = False
        self.finished = False
        self._spots: list[Any] = []

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            t = round(snap.time, 1)
            for r in out:
                self.heard.append({"t": t, "rule": r.rule, "text": r.text})
                if r.rule == "build_switch" and self.switch_at is None:
                    self.switch_at = t
                    tracker = coach.tracker
                    self.new_key = tracker.order.key if tracker is not None else None
            status = coach.status
            current = status.current if status is not None else None
            if self.stuck_at is None and current is not None and current.item == STUCK:
                self.stuck_at = t
            return out

        coach.step = recording  # type: ignore[method-assign]
        self.human = SyntheticHuman(bot)
        me = player(bot.player_id)
        await bot.client.debug_all_resources()
        start, middle = bot.start_location, bot.game_info.map_center
        # four spots in a row, a pylon by each: the gateway, the forge, the core; the fourth for
        # his twilight council
        spots = [find_pathable(bot, start.towards(middle, 7).offset((3 * i, 3))) for i in range(4)]
        self._spots = spots
        units: list[tuple[UnitTypeId, int, Any, Any]] = []
        units += [(U.PYLON, 1, find_pathable(bot, s.offset((0, 3.5))), me) for s in spots]
        units += [
            (kind, 1, s, me)
            for kind, s in zip((U.GATEWAY, U.FORGE, U.CYBERNETICSCORE), spots, strict=False)
        ]
        units += [(U.PHOTONCANNON, 1, find_pathable(bot, s.offset((0, 6))), me) for s in spots[:2]]
        geysers = sorted(bot.vespene_geyser, key=lambda g: g.distance_to(start))[:2]
        units += [(U.ASSIMILATOR, 1, g.position, me) for g in geysers]
        bases: list[Point2] = sorted(
            bot.expansion_locations_list, key=lambda p: p.distance_to(start)
        )
        natural = next((p for p in bases if p.distance_to(start) > 5), None)
        if natural is not None:
            units.append((U.NEXUS, 1, natural, me))
        units.append((U.STALKER, 6, start.towards(middle, 10), me))
        await bot.client.debug_create_unit(units)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t = bot.time
        if self.twilight_ordered is None and t >= 2.0:
            pylons = bot.structures(U.PYLON).ready
            if len(pylons) >= 4 and bot.workers:
                spot = await bot.find_placement(
                    U.TWILIGHTCOUNCIL, near=self._spots[3], max_distance=6, random_alternative=False
                )
                if spot is not None:
                    probe = bot.workers.closest_to(spot)
                    await self.human.order(
                        [probe.tag], AbilityId.PROTOSSBUILD_TWILIGHTCOUNCIL, spot
                    )
                    self.twilight_ordered = round(t, 1)
        councils = bot.structures(U.TWILIGHTCOUNCIL).ready
        if self.blink_ordered is None and councils:
            await self.human.order([councils.first.tag], AbilityId.RESEARCH_BLINK)
            self.blink_ordered = round(t, 1)
        if self.blink_ordered is not None:
            self.blink_seen = (
                self.blink_seen or bot.already_pending_upgrade(UpgradeId.BLINKTECH) > 0
            )
        done = self.switch_at is not None and t >= self.switch_at + AFTER_S
        if done or t >= END_S:
            self.finished = True
            await bot.client.leave()

    def results(
        self, stuck_s: float, run_dir: Path | None, summary: dict[str, Any]
    ) -> dict[str, Any]:
        heard, switch_at = self.heard, self.switch_at
        switches = [h for h in heard if h["rule"] == "build_switch"]
        new = load_library().find(self.new_key, "protoss") if self.new_key else None
        expected = None
        if new is not None:
            tech = self.words.joined(
                [self.words.unit_name(n) for n in ("BLINKTECH", "TWILIGHTCOUNCIL")], pause=True
            )
            name = new.localized(self.language).name
            expected = self.words.reminder("build_switch").format(tech=tech, name=name, key=BUILD)
        before = [h for h in heard if switch_at is not None and h["t"] < switch_at]
        after = [
            h
            for h in heard
            if switch_at is not None and h["t"] >= switch_at and h["rule"] != "build_switch"
        ]
        events = switch_events(run_dir)
        build = summary.get("build") or {}
        by_auto = [s for s in build.get("switches") or [] if s.get("by") == "auto"]
        stuck_at = self.stuck_at
        checks = {
            "said_once": len(switches) == 1 and switches[0]["text"] == expected,
            "blink_build": new is not None and any(s.item == "BLINKTECH" for s in new.steps),
            "when": (
                switch_at is not None
                and stuck_at is not None
                and stuck_s <= switch_at - stuck_at <= stuck_s + WINDOW_S
            ),
            "stargate_before": any(STUCK_WORDS in h["text"] for h in before),
            "quiet_after": bool(after) and not any(STUCK_WORDS in h["text"] for h in after),
            "event": (
                len(events) == 1
                and events[0].get("from") == BUILD
                and events[0].get("to") == self.new_key
                and "Stargate" in str(events[0].get("why"))
            ),
            "summary": len(by_auto) == 1 and by_auto[0].get("to") == self.new_key,
            "blink": self.blink_seen,
        }
        return {
            "scenario": "build_switch",
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "stuck_at": stuck_at,
            "switch_at": switch_at,
            "new_build": self.new_key,
            "expected": expected,
            "twilight_ordered": self.twilight_ordered,
            "blink_ordered": self.blink_ordered,
            "events": events,
            "summary_switches": build.get("switches"),
            "heard": heard,
        }


def switch_events(run_dir: Path | None) -> list[dict[str, Any]]:
    """The run's `build_switch` events (events.jsonl)."""
    path = run_dir / "events.jsonl" if run_dir is not None else None
    if path is None or not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if '"build_switch"' in line:
            event = json.loads(line)
            if event.get("kind") == "build_switch":
                out.append(event)
    return out


def run(cfg: Config, **_: object) -> int:
    off = {"mode": "off"}
    changes: dict[str, Any] = {
        "game": {"race": "protoss", "opponent": {"race": "terran", "difficulty": "VeryEasy"}},
        "coach": {"build": BUILD},
        "macro": {k: off for k in ("auto_worker", "auto_supply", "auto_gas")},
    }
    cfg = with_overrides(cfg, changes)
    scenario = BuildSwitchScenario(cfg.game.language)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-build_switch",
        scenario=scenario,
        game_time_limit=int(END_S + AFTER_S),
    )
    results = scenario.results(cfg.coach.build_switch.stuck_s, outcome.run_dir, outcome.summary)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for h in results["heard"]:
        print(f"[build_switch] {h['t']:5.1f}s {h['rule']}: {h['text']}")
    print(
        f"[build_switch] the stargate the step from {results['stuck_at']}; switched at "
        f"{results['switch_at']} to {results['new_build']}; twilight ordered at "
        f"{results['twilight_ordered']}, blink at {results['blink_ordered']}"
    )
    print(f"[build_switch] checks: {results['checks']}")
    print(f"\n[build_switch] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
