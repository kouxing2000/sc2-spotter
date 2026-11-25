"""coach_steps: the build-step lines (Steven, 2026-11-23, before going to sleep: a missed step
twice at most, several of one building with how many, a missing building named), in SC2.

Unattended, not realtime, Protoss on Simple64 vs a VeryEasy Zerg. Nobody plays: the scenario
moves the build on with debug units and, for the one research, the synthetic human (as Steven
would). auto_supply, auto_worker and idle_worker are off. The build is
scenarios/coach_steps.yaml:

   1 s   a pylon (the gateways need one)
  10 s   build_next: two gateways, said as one line with the count (two steps at 0:20)
  14 s   two gateways: done. Blink is next: build_next, and build_prereq naming the
         cybernetics core (no core, no twilight council: the deepest first)
  22 s   a cybernetics core. 15 s after the first, build_prereq names the twilight council;
         then no more prerequisite lines (two per step), though it is missing until 50 s.
         Blink is not behind: there is nothing to research it at (Steven, 2026-11-24)
  50 s   the synthetic human has a probe warp in a twilight council (about 36 s): the Next
         line says "AFTER Twilight Council" and "[Twilight Council: B]", still nothing behind
  ~88 s  the council is done: "暮光议会好了, 升闪烁" once; when the human has heard it (or
         READY_TIMEOUT_S later), it researches blink: done. The forge is next and due at
         once: build_next, 15 s later build_behind, once; nothing more about it until the
         end (END_S)
The exact words are WANT below (config/messages.zh.yaml).
Checks: each of those lines said exactly once (with its hotkeys after it), no other build line,
the steps done, and "Gateway x2" / "NEED" on the Next line when they apply.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD = "scenarios/coach_steps.yaml"
END_S = 130.0
# the human researches blink once the coach has said the council is done (as a person
# would: hear it, then act), or this long after the council is done if it never does
READY_TIMEOUT_S = 10.0
READY_WORDS = "暮光议会好了"
WANT = (  # (rule, the words before the hotkeys): each said exactly once
    ("build_next", "下一步：两个传送门"),
    ("build_next", "下一步：闪烁"),
    ("build_prereq", "先造控制核心，闪烁要用"),
    ("build_prereq", "先造暮光议会，闪烁要用"),
    ("build_next", "暮光议会好了，升闪烁"),
    ("build_next", "下一步：锻炉"),
    ("build_behind", "落后了：锻炉"),
)
BUILD_RULES = {"build_next", "build_behind", "build_prereq"}


class FakeSay:
    """A Popen stand-in: 'speaks' for 0.6 s + 0.15 s per character of game time."""

    def __init__(self, bot: CopilotBot, text: str) -> None:
        self.bot = bot
        self.until = bot.time + 0.6 + 0.15 * len(text)

    def poll(self) -> int | None:
        return None if self.bot.time < self.until else 0

    def terminate(self) -> None:
        self.until = self.bot.time


@dataclass
class CoachStepsScenario:
    spoken: list[tuple[float, str]] = field(default_factory=list)
    next_lines: list[tuple[float, str]] = field(default_factory=list)  # when it changed
    done: set[str] = field(default_factory=set)
    finished: bool = False
    bot: CopilotBot | None = None
    human: SyntheticHuman | None = None
    notes: list[str] = field(default_factory=list)
    ready_at: float | None = None  # the twilight council done

    async def on_start(self, bot: CopilotBot) -> None:
        self.bot = bot
        self.human = SyntheticHuman(bot)

        def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
            if env and TEXT_ENV in env:  # Windows: the words and the keys in two variables
                text = full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None)
            else:
                text = argv[-1]
            self.spoken.append((round(bot.time, 1), text))
            return FakeSay(bot, text)

        bot.copilot.speaker = Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
        await bot.client.move_camera(bot.start_location)

    async def _create(self, bot: CopilotBot, type_id: UnitTypeId, near: Point2) -> None:
        spot = await bot.find_placement(
            type_id, near=near, max_distance=15, random_alternative=False
        )
        if spot is None:
            self.notes.append(f"no spot for {type_id.name}")
            return
        await bot.client.debug_create_unit([(type_id, 1, spot, player(bot.player_id))])

    async def _warp_in_council(self, bot: CopilotBot, near: Point2) -> None:
        """The human's part: a probe warps in a twilight council by the pylon (it takes about
        36 s, so blink waits for a building that is being built)."""
        assert self.human is not None
        spot = await bot.find_placement(
            UnitTypeId.TWILIGHTCOUNCIL, near=near, max_distance=10, random_alternative=False
        )
        if spot is None or not bot.workers:
            return
        probe = bot.workers.closest_to(spot)
        await self.human.order([probe.tag], AbilityId.PROTOSSBUILD_TWILIGHTCOUNCIL, spot)
        self.done.add("twilight")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        line = bot.copilot.coach.next_line or ""
        if not self.next_lines or self.next_lines[-1][1] != line:
            self.next_lines.append((round(t, 1), line))
        start = bot.start_location
        toward = start.towards(bot.game_info.map_center, 7)
        pylon = next(iter(bot.structures(UnitTypeId.PYLON)), None)
        near = pylon.position if pylon is not None else toward
        if "pylon" not in self.done and t >= 1.0:
            self.done.add("pylon")
            await self._create(bot, UnitTypeId.PYLON, toward)
        if "gateways" not in self.done and t >= 14.0 and pylon is not None:
            self.done.add("gateways")
            await self._create(bot, UnitTypeId.GATEWAY, near)
            await self._create(bot, UnitTypeId.GATEWAY, near.towards(start, -4))
        if "core" not in self.done and t >= 22.0:
            self.done.add("core")
            await self._create(bot, UnitTypeId.CYBERNETICSCORE, near)
        if "money" not in self.done and t >= 49.0:
            self.done.add("money")
            await bot.client.debug_all_resources()
        if "twilight" not in self.done and t >= 50.0 and self.human is not None:
            await self._warp_in_council(bot, near)
        twilight = next(iter(bot.structures(UnitTypeId.TWILIGHTCOUNCIL).ready), None)
        if twilight is not None and self.ready_at is None:
            self.ready_at = t
        heard = any(text.startswith(READY_WORDS) for _, text in self.spoken)
        late = self.ready_at is not None and t >= self.ready_at + READY_TIMEOUT_S
        ready = self.ready_at is not None and (heard or late)
        if "blink" not in self.done and ready and twilight is not None and self.human:
            self.done.add("blink")
            await self.human.order([twilight.tag], AbilityId.RESEARCH_BLINK)
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def results(self) -> dict[str, Any]:
        bot = self.bot
        if bot is None:
            return {"scenario": "coach_steps", "verdict": "FAIL: the game did not start"}
        texts = [text for _, text in self.spoken]
        counts = {
            f"{rule}: {words}": sum(1 for text in texts if text.startswith(words))
            for rule, words in WANT
        }
        build_words = ("下一步：", "落后了：", "先造")
        extra = [
            text
            for text in texts
            if text.startswith(build_words) and not any(text.startswith(w) for _, w in WANT)
        ]
        tracker = bot.copilot.coach.tracker
        done_steps = sorted(tracker.done) if tracker is not None else []
        shown = [line for _, line in self.next_lines]
        problems = [f"{key} said {n} times" for key, n in counts.items() if n != 1]
        if extra:
            problems.append(f"other build lines: {extra}")
        if done_steps != [0, 1, 2]:
            problems.append(f"steps done {done_steps}, want the gateways and blink")
        if not any("Gateway x2" in line for line in shown):
            problems.append("no 'Gateway x2' on the Next line")
        for name in ("Cybernetics Core", "Twilight Council"):
            if not any(f"NEED {name}" in line for line in shown):
                problems.append(f"no 'NEED {name}' on the Next line")
        blink = [line for line in shown if line.startswith("Next: Blink")]
        if not any("AFTER Twilight Council" in line for line in blink):
            problems.append("no 'AFTER Twilight Council' while it was being built")
        if not any("[Twilight Council: B]" in line for line in blink):
            problems.append("the Next line's keys do not name the twilight council")
        if any(line.endswith("BEHIND") for line in blink):
            problems.append("blink showed BEHIND (nothing to research it at)")
        if not any(line.startswith("Next: Forge") and line.endswith("BEHIND") for line in shown):
            problems.append("the forge never showed BEHIND")
        problems += self.notes
        return {
            "scenario": "coach_steps",
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "counts": counts,
            "spoken": self.spoken,
            "next_lines": self.next_lines,
            "steps_done": done_steps,
            "rules": {
                rule: dict(bot.copilot.stats.coach_lines.get(rule, {})) for rule in BUILD_RULES
            },
        }


def run(cfg: Config, **_: object) -> int:
    off = {"mode": "off"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"build": BUILD, "chat_next": False},
            "macro": {"auto_supply": off, "auto_worker": off, "idle_worker": off},
        },
    )
    scenario = CoachStepsScenario()
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-coach_steps",
        scenario=scenario,
        game_time_limit=int(END_S + 30),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[coach_steps] lines said:")
    for key, n in results.get("counts", {}).items():
        print(f"  {n}x {key}")
    print("[coach_steps] spoken:")
    for t, text in results.get("spoken", []):
        print(f"  {t:6.1f}  {text}")
    print("[coach_steps] Next line:")
    for t, line in results.get("next_lines", []):
        print(f"  {t:6.1f}  {line}")
    print(f"[coach_steps] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
