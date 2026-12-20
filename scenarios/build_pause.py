"""build_pause: you clearly go another way, the build's prompts pause (the coach does not
switch the build by itself: when you stray far from it, it stops the build's prompts and says
once, briefly, how to switch with a command; the case, a 3v3: carrierturtle picked, a robotics
facility, a twilight council and blink instead, "晶矿多了, 先造星门" 13 times;
copilot/coach/rules_pause.py).
Plays Protoss, carrierturtle, on Simple64 against a VeryEasy Terran, not realtime; nobody plays
but the synthetic human; auto_worker, auto_supply and auto_gas off. 1v1 against Terran: the
builds the line may name are those meant for Terran (as the start window lists them).

Setup (debug, at the start: the opening the player made, carrierturtle's steps before its
stargate):
all resources (5000 minerals, 5000 gas), four pylons, a gateway, a forge, a cybernetics core,
two assimilators, a nexus at the natural, two photon cannons, six stalkers (supply 24: the
stargate's step, at 23, is due). Then the human (the player's commands): a probe warps in a
twilight council by a pylon; once it is done, the human researches blink. Nobody makes a
stargate. Part 2, RESUME_S after the pause: the human types "!build <the build the line named>"
in the game chat (bot.chat_send: the copilot reads it back as the player's chat, the handler a
typed one goes to).

Checks (the game ends AFTER_S after the !build, END_S at the latest):
  1. said once: one build_pause line, "换打法了, 不再提示开局; 要换打 !build <key>", and the build
     it names has a blink step
  2. when: stuck_s (60 s) after the stargate became the build's step, give or take WINDOW_S
     (the evaluation every 0.5 s; blink must be researching by then: it is, from about 45 s)
  3. stargate before: a line named the stargate before the pause
  4. quiet while paused: from the pause to the !build no coach line names a build step (no
     build rule's line, no line about a step, none naming the stargate), and the coach still
     talks (some other line meanwhile: money banked, the scout)
  5. kept: while paused the build is still carrierturtle, with no tracker (no step followed)
  6. event: one build_pause event (events.jsonl), from carrierturtle, naming that key, why
     naming the Stargate; the summary's build `pause` has it, resumed with that key
  7. resumed: after the !build the coach follows that build (its tracker), a build line is said,
     and the !build's build_switch event is marked resumed
  8. blink: the human's blink research started (the game took the order)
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
END_S = 110.0  # no pause and resume by then: FAIL
RESUME_S = 15.0  # how long after the pause the human types the !build (check 4's window)
AFTER_S = 10.0  # how long the game goes on after the !build (check 7)
WINDOW_S = 10.0
# the rules whose lines name a build step (bank_minerals' "先造星门" is a line about a step)
STEP_RULES = ("build_next", "build_behind", "build_afford", "build_prereq", "build_skip")
U = UnitTypeId


class BuildPauseScenario:
    def __init__(self, language: str = "zh") -> None:
        self.words = load_messages(race="protoss", language=language)
        self.language = language
        self.heard: list[dict[str, Any]] = []
        self.human: SyntheticHuman | None = None
        self.stuck_at: float | None = None  # the stargate the build's step from
        self.pause_at: float | None = None
        self.named: str | None = None  # the build the pause line named (its event's key)
        self.typed_at: float | None = None  # the !build
        self.resumed_key: str | None = None  # the build followed after it
        self.kept: list[bool] = []  # while paused, each step: carrierturtle, no tracker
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
                self.heard.append({"t": t, "rule": r.rule, "text": r.text, "steps": list(r.steps)})
                if r.rule == "build_pause" and self.pause_at is None:
                    self.pause_at = t
                    record = coach.pause or {}
                    self.named = record.get("key")
            if coach.build_paused:
                build = coach.build
                self.kept.append(build is not None and build.key == BUILD and coach.tracker is None)
            elif self.typed_at is not None and coach.tracker is not None:
                self.resumed_key = coach.tracker.order.key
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
        # the human's twilight council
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
        pause_at = self.pause_at
        if self.typed_at is None and pause_at is not None and t >= pause_at + RESUME_S:
            await bot.chat_send(f"!build {self.named or BUILD}")
            self.typed_at = round(t, 1)
        done = self.typed_at is not None and t >= self.typed_at + AFTER_S
        if done or t >= END_S:
            self.finished = True
            await bot.client.leave()

    def results(
        self, stuck_s: float, run_dir: Path | None, summary: dict[str, Any]
    ) -> dict[str, Any]:
        heard, pause_at, typed_at, named = self.heard, self.pause_at, self.typed_at, self.named
        pauses = [h for h in heard if h["rule"] == "build_pause"]
        new = load_library().find(named, "protoss") if named else None
        expected = self.words.reminder("build_pause").format(key=named) if named else None
        before = [h for h in heard if pause_at is not None and h["t"] < pause_at]
        paused = [
            h
            for h in heard
            if pause_at is not None
            and h["t"] >= pause_at
            and (typed_at is None or h["t"] < typed_at)
            and h["rule"] != "build_pause"
        ]
        after = [h for h in heard if typed_at is not None and h["t"] > typed_at]
        events = kind_events(run_dir, "build_pause")
        chat = [e for e in kind_events(run_dir, "build_switch") if e.get("key") == named]
        build = summary.get("build") or {}
        pause = build.get("pause") or {}
        stuck_at = self.stuck_at

        def names_a_step(h: dict[str, Any]) -> bool:
            return h["rule"] in STEP_RULES or bool(h["steps"]) or STUCK_WORDS in h["text"]

        checks = {
            "said_once": len(pauses) == 1 and pauses[0]["text"] == expected,
            "blink_build": new is not None and any(s.item == "BLINKTECH" for s in new.steps),
            "when": (
                pause_at is not None
                and stuck_at is not None
                and stuck_s <= pause_at - stuck_at <= stuck_s + WINDOW_S
            ),
            "stargate_before": any(STUCK_WORDS in h["text"] for h in before),
            "quiet_while_paused": (
                typed_at is not None and bool(paused) and not any(map(names_a_step, paused))
            ),
            "kept": bool(self.kept) and all(self.kept),
            "event": (
                len(events) == 1
                and events[0].get("from") == BUILD
                and events[0].get("key") == named
                and "Stargate" in str(events[0].get("why"))
                and pause.get("key") == named
                and (pause.get("resumed") or {}).get("to") == named
            ),
            "resumed": (
                named is not None
                and self.resumed_key == named
                and any(h["steps"] for h in after)
                and len(chat) == 1
                and chat[0].get("resumed") is True
            ),
            "blink": self.blink_seen,
        }
        return {
            "scenario": "build_pause",
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "stuck_at": stuck_at,
            "pause_at": pause_at,
            "named": named,
            "expected": expected,
            "typed_at": typed_at,
            "resumed_key": self.resumed_key,
            "twilight_ordered": self.twilight_ordered,
            "blink_ordered": self.blink_ordered,
            "events": events,
            "build_switch_events": chat,
            "summary_build": build,
            "heard": heard,
        }


def kind_events(run_dir: Path | None, kind: str) -> list[dict[str, Any]]:
    """The run's events of this kind (events.jsonl)."""
    path = run_dir / "events.jsonl" if run_dir is not None else None
    if path is None or not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if f'"{kind}"' in line:
            event = json.loads(line)
            if event.get("kind") == kind:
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
    scenario = BuildPauseScenario(cfg.game.language)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-build_pause",
        scenario=scenario,
        game_time_limit=int(END_S + 20),
    )
    results = scenario.results(cfg.coach.build_pause.stuck_s, outcome.run_dir, outcome.summary)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for h in results["heard"]:
        print(f"[build_pause] {h['t']:5.1f}s {h['rule']}: {h['text']}")
    print(
        f"[build_pause] the stargate the step from {results['stuck_at']}; paused at "
        f"{results['pause_at']}, naming {results['named']}; !build typed at "
        f"{results['typed_at']}, then following {results['resumed_key']}; twilight ordered at "
        f"{results['twilight_ordered']}, blink at {results['blink_ordered']}"
    )
    print(f"[build_pause] checks: {results['checks']}")
    print(f"\n[build_pause] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
