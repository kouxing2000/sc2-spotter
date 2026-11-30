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
The exact words are want() below: config/messages.<language>.yaml and the build's words, in
game.language (`--lang en`; zh: the lines this file used to spell out).
Checks: each of those lines said exactly once (with its hotkeys after it), no other build line,
the steps done, and "Gateway x2" / "NEED" on the Next line when they apply.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.build_tracker import load_build
from copilot.coach.messages import Messages, load_messages
from copilot.config import Config, with_overrides
from scenarios.common import player
from scenarios.recording import silent_voice
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD = "scenarios/coach_steps.yaml"
END_S = 130.0
# the human researches blink once the coach has said the council is done (as a person
# would: hear it, then act), or this long after the council is done if it never does
READY_TIMEOUT_S = 10.0


def words_of(language: str) -> tuple[Messages, str, str]:
    """The messages, and the build's words for blink and the forge, in `language`."""
    build = load_build(BUILD).localized(language)
    return load_messages(race="protoss", language=language), build.steps[2].say, build.steps[3].say


def ready_words(language: str) -> str:
    """ "暮光议会好了, 升闪烁": the council is done (the human researches blink once heard)."""
    words, blink, _ = words_of(language)
    return words.reminder("build_ready").format(
        maker=words.unit_name("TWILIGHTCOUNCIL"), verb=words.reminder("verb_upgrade"), item=blink
    )


def want(language: str = "zh") -> tuple[tuple[str, str], ...]:
    """(rule, the words before the hotkeys): each said exactly once. zh: "下一步: 两个传送门",
    "下一步: 闪烁", "先造控制核心, 闪烁要用", "先造暮光议会, 闪烁要用", "暮光议会好了, 升闪烁",
    "下一步: 锻炉", "落后了: 锻炉"."""
    words, blink, forge = words_of(language)
    prereq = words.reminder("build_prereq")
    return (
        ("build_next", words.build_line("build_next", words.many(2, words.unit_name("GATEWAY")))),
        ("build_next", words.build_line("build_next", blink)),
        ("build_prereq", prereq.format(building=words.unit_name("CYBERNETICSCORE"), item=blink)),
        ("build_prereq", prereq.format(building=words.unit_name("TWILIGHTCOUNCIL"), item=blink)),
        ("build_next", ready_words(language)),
        ("build_next", words.build_line("build_next", forge)),
        ("build_behind", words.build_line("build_behind", forge)),
    )


def build_starts(language: str) -> tuple[str, ...]:
    """How a build line starts: "下一步: ", "落后了: ", "先造" (the text before the name)."""
    words = load_messages(race="protoss", language=language)
    return tuple(
        words.reminder(k).split("{")[0] for k in ("build_next", "build_behind", "build_prereq")
    )


BUILD_RULES = {"build_next", "build_behind", "build_prereq"}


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
    language: str = "zh"  # game.language: the words want() expects
    # ready_words(language), worked out once: it reads the build and the messages from their
    # YAML files, and once per spoken line per step that was most of the scenario's wall time
    # (35-90 ms a step against the copilot's 1.4; 168-179 s in lean, 2026-11-30)
    ready: str = ""

    async def on_start(self, bot: CopilotBot) -> None:
        self.bot = bot
        self.human = SyntheticHuman(bot)
        self.ready = ready_words(self.language)

        bot.copilot.speaker = silent_voice(bot, lambda t, text: self.spoken.append((t, text)))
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
        heard = bool(self.ready) and any(text.startswith(self.ready) for _, text in self.spoken)
        late = self.ready_at is not None and t >= self.ready_at + READY_TIMEOUT_S
        ready = self.ready_at is not None and (heard or late)
        if "blink" not in self.done and ready and twilight is not None and self.human:
            self.done.add("blink")
            await self.human.order([twilight.tag], AbilityId.RESEARCH_BLINK)
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        bot = self.bot
        if bot is None:
            return {"scenario": "coach_steps", "verdict": "FAIL: the game did not start"}
        texts = [text for _, text in self.spoken]
        wanted = want(self.language)
        counts = {
            f"{rule}: {words}": sum(1 for text in texts if text.startswith(words))
            for rule, words in wanted
        }
        build_words = build_starts(self.language)
        extra = [
            text
            for text in texts
            if text.startswith(build_words) and not any(text.startswith(w) for _, w in wanted)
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
    scenario = CoachStepsScenario(language=cfg.game.language)
    return run_scenario(cfg, "coach_steps", scenario, int(END_S + 30), show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: each line's count, what was said when, the Next line."""
    rows = ["lines said:", *(f"  {n}x {key}" for key, n in results.get("counts", {}).items())]
    rows += ["spoken:", *(f"  {t:6.1f}  {text}" for t, text in results.get("spoken", []))]
    rows += ["Next line:", *(f"  {t:6.1f}  {line}" for t, line in results.get("next_lines", []))]
    return rows
