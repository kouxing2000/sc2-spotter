"""coach: every section 8 rule fires on a staged opening (Phase 3; unattended, not realtime).

Nobody plays: the CC never trains, so the opening stalls and the scenario moves it on with debug
commands (it never orders our units; the copilot's macro behaviors are off or on remind, so
nothing else acts):

   0 s   12/15 supply, the example build    build_next (depot, with B S), supply_soon,
                                             worker_idle (idle CC, 12 of 16 SCVs)
   5 s   2 marines: 14/15                   the depot step is due -> build_behind after 15 s
  24 s   1 marine: 15/15                    supply_blocked (supply_soon was 24 s earlier: G3)
  28 s   a finished depot + 5000 each       the depot step is done; build_next (barracks, B B)
  32 s   a finished barracks                the barracks step is done; bank_minerals (at 33 s,
                                             while the barracks is new), idle_production (it is
                                             idle 3 s; bank_minerals is quiet from then: the idle
                                             line says what to spend on, 2026-11-27)
  42 s   an orbital command (50 energy)     energy_ready; the orbital step is done
         (Terran gives the orbital's energy to auto_mule, casters {}: deviation 180. Here
         auto_mule is off and the orbital is a caster again, so energy_ready is still heard;
         auto_mule's own line is its remind test, tests/test_race_terran_skills.py)
  55 s   leave

The voice is the real queue (copilot/coach/voice.py) with a fake process that "speaks" for a
while in game seconds, so priorities, the gap and the queue run as in a game. Checks: the game
data the coach reads at the start (creation and research abilities, costs), every rule spoken
at least once, the block warned at least 5 s ahead (G3), the steps done, the hotkeys said;
the game chat (voice.chat, 2026-11-29): each line spoken of voice.chat_rules' rules in it once
(by default the build's steps and the plan's calls: build_behind here; deviation 344, Steven
2026-12-16: "也精简"), each build step said once (coach.chat_next), nothing else (worker_idle,
supply_soon... voice only), and SC2 shows every line sent.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.voice import full_text
from copilot.config import Config, with_overrides
from scenarios.common import player
from scenarios.recording import said_form, silent_voice
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD = "builds/terran/211.yaml"
RULES = (
    "supply_soon",
    "supply_blocked",
    "build_next",
    "build_behind",
    "worker_idle",
    "idle_production",
    "bank_minerals",
    "energy_ready",
)
KEYS = ("B S", "B B")  # the first two steps' hotkeys (Steven: hotkeys with "next")


def want_lines(language: str = "zh") -> tuple[str, ...]:
    """The first two steps' lines, hotkeys after them, in game.language: zh "下一步: 补给站, B S",
    "下一步: 兵营, B B"; en "Next: Supply Depot, B S", "Next: Barracks, B B"."""
    from copilot.coach.build_tracker import load_build
    from copilot.coach.messages import load_messages
    from copilot.coach.voice import full_text

    words = load_messages(race="terran", language=language)
    steps = load_build(BUILD).localized(language).steps
    return tuple(
        full_text(words.build_line("build_next", step.say), keys)
        for step, keys in zip(steps, KEYS, strict=False)
    )


WANT_STEPS = {0: "SUPPLYDEPOT", 1: "BARRACKS", 3: "ORBITALCOMMAND"}
END_S = 55.0


@dataclass
class Spoken:
    time: float
    text: str
    rule: str | None = None  # the rule the line was said for (voice.chat_rules)


@dataclass
class CoachScenario:
    spoken: list[Spoken] = field(default_factory=list)
    done: set[str] = field(default_factory=set)
    finished: bool = False
    facts_ok: bool = False
    facts: dict[str, Any] = field(default_factory=dict)
    bot: CopilotBot | None = None
    chat_back: list[tuple[float, str]] = field(default_factory=list)  # our chat, as SC2 shows it
    # what the bot sent (game time, text): build steps (coach.chat_next), lines said (voice.chat)
    chat_sent: list[tuple[float, str]] = field(default_factory=list)
    language: str = "zh"  # game.language: the words want_lines() expects
    rule_of: dict[str, str | None] = field(default_factory=dict)  # a line as said -> its rule

    async def on_start(self, bot: CopilotBot) -> None:
        self.bot = bot
        real_chat_send = bot.chat_send

        async def recording(message: str, team_only: bool = False) -> None:
            self.chat_sent.append((round(bot.time, 1), message))
            await real_chat_send(message, team_only)

        bot.chat_send = recording  # type: ignore[method-assign]

        voice = silent_voice(
            bot, lambda t, text: self.spoken.append(Spoken(t, text, self.rule_of.get(text)))
        )
        real_say = voice.say

        def say(text: str, urgent: bool = False, **kw: Any) -> bool:
            self.rule_of[full_text(text, kw.get("keys"))] = kw.get("rule")
            return real_say(text, urgent, **kw)

        voice.say = say  # type: ignore[method-assign]
        bot.copilot.speaker = voice
        facts = bot.copilot.coach.facts
        self.facts = {
            "creation": dict(facts.creation),
            "research": dict(facts.research),
            "costs": {k: list(v) for k, v in facts.costs.items()},
        }
        self.facts_ok = (
            {"SUPPLYDEPOT", "BARRACKS", "ORBITALCOMMAND", "MARINE", "SCV"} <= set(facts.creation)
            and "STIMPACK" in facts.research
            and facts.costs.get("MARINE") == (50, 0)
        )
        await bot.client.move_camera(bot.start_location)
        print(f"[coach] game data read: {'ok' if self.facts_ok else 'MISSING'}", flush=True)

    async def _create(
        self,
        bot: CopilotBot,
        type_id: UnitTypeId,
        near: Point2,
        footprint: UnitTypeId | None = None,
    ) -> None:
        """`footprint`: place by this type (an orbital is a morph and find_placement has no spot
        for it; a command center's spot fits)."""
        spot = await bot.find_placement(
            footprint or type_id, near=near, max_distance=20, random_alternative=False
        )
        if spot is None:
            print(f"[coach] no spot for {type_id.name}", flush=True)
            return
        await bot.client.debug_create_unit([(type_id, 1, spot, player(bot.player_id))])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        for message in bot.state.chat:  # coach.chat_next lines come back as our own chat
            if message.player_id == bot.player_id:
                self.chat_back.append((round(t, 1), message.message))
        me = player(bot.player_id)
        start = bot.start_location
        center = bot.game_info.map_center
        if "marines" not in self.done and t >= 5.0:
            self.done.add("marines")
            await bot.client.debug_create_unit(
                [(UnitTypeId.MARINE, 2, start.towards(center, 6), me)]
            )
        if "blocked" not in self.done and t >= 24.0:
            self.done.add("blocked")
            await bot.client.debug_create_unit(
                [(UnitTypeId.MARINE, 1, start.towards(center, 6), me)]
            )
        if "depot" not in self.done and t >= 28.0:
            self.done.add("depot")
            await self._create(bot, UnitTypeId.SUPPLYDEPOT, start.towards(center, 8))
            await bot.client.debug_all_resources()
        if "barracks" not in self.done and t >= 32.0:
            self.done.add("barracks")
            await self._create(bot, UnitTypeId.BARRACKS, start.towards(center, 10))
        if "orbital" not in self.done and t >= 42.0:
            self.done.add("orbital")
            await self._create(
                bot, UnitTypeId.ORBITALCOMMAND, start.towards(center, 16), UnitTypeId.COMMANDCENTER
            )
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        bot = self.bot
        if bot is None:
            return {"scenario": "coach", "verdict": "FAIL: the game did not start"}
        stats = bot.copilot.stats
        lines = {rule: dict(stats.coach_lines.get(rule, {})) for rule in RULES}
        missing_rules = [r for r in RULES if not lines[r].get("spoken")]
        warnings = stats.supply_warnings()
        warned = warnings["blocks"] >= 1 and warnings["warned_ahead"] == warnings["blocks"]
        tracker = bot.copilot.coach.tracker
        done_steps = sorted(tracker.done) if tracker is not None else []
        missing_steps = [f"{i} {item}" for i, item in WANT_STEPS.items() if i not in done_steps]
        texts = [s.text for s in self.spoken]
        missing_lines = [line for line in want_lines(self.language) if line not in texts]
        problems = []
        if not self.facts_ok:
            problems.append("game data")
        if missing_rules:
            problems.append(f"rules never spoken: {missing_rules}")
        if not warned:
            problems.append(f"supply block not warned >= 5 s ahead: {warnings}")
        if missing_steps:
            problems.append(f"build steps not done: {missing_steps}")
        if missing_lines:
            problems.append(f"lines not said: {missing_lines}")
        # coach.chat_next (Steven, 2026-11-23) and voice.chat (2026-11-29): every line sent to
        # the game chat comes back in it, Chinese intact (SC2 accepted it; how it looks is
        # Steven's to judge). Not the last second: what is sent as it leaves cannot come back
        sent = [text for t, text in self.chat_sent if t < END_S - 1.0]
        back = {text for _, text in self.chat_back}
        if len(sent) < 2 or any(text not in back for text in sent):
            problems.append(f"chat lines: sent {sent}, came back {sorted(back)}")
        problems += self.chat_problems(bot, sent)
        return {
            "scenario": "coach",
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "lines": lines,
            "supply_warnings": warnings,
            "steps_done": done_steps,
            "spoken": [(s.time, s.text) for s in self.spoken],
            "chat_sent": self.chat_sent,
            "chat_max_10s": max_in(10.0, [t for t, _ in self.chat_sent]),
            "chat_back": self.chat_back,
            "facts": self.facts,
        }

    def chat_problems(self, bot: CopilotBot, sent: list[str]) -> list[str]:
        """voice.chat: the chat's lines other than build steps are the lines spoken of its
        chat_rules' rules (steps; all: every line), each once, and some line was voice only
        (steps); build steps once each time the coach said one (spoken or dropped,
        coach.chat_next)."""
        voice = bot.cfg.voice
        rules = set(voice.chat_rules) if voice.chat == "steps" else None
        prefix = bot.copilot.messages.reminder("build_next").split("{name}")[0]  # zh "下一步"
        said = [said_form(text) for text in sent]
        steps = sum(1 for text in said if text.startswith(prefix))
        others = Counter(text for text in said if not text.startswith(prefix))
        spoken = [s for s in self.spoken if s.time < END_S - 1.0]  # as `sent`
        to_chat = [s for s in spoken if rules is None or s.rule in rules]
        heard = Counter(s.text for s in to_chat if not s.text.startswith(prefix))
        step_lines = sum(bot.copilot.stats.coach_lines.get("build_next", Counter()).values())
        problems = []
        if others != heard or not heard:
            missing = sorted((heard - others).elements())
            extra = sorted((others - heard).elements())
            problems.append(f"chat vs voice: spoken not in chat {missing}, chat not spoken {extra}")
        if rules is not None and len(to_chat) == len(spoken):
            problems.append("chat: no line was voice only (voice.chat steps)")
        if steps != step_lines:
            problems.append(f"build steps in chat: {steps}, coach said {step_lines}")
        return problems


def max_in(window_s: float, times: list[float]) -> int:
    """The most of `times` within any `window_s` (how many chat lines SC2 shows at once)."""
    return max((sum(1 for u in times if t <= u < t + window_s) for t in times), default=0)


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            # scout off: the build's scouting step (an SCV once the barracks is done, 01a9c39)
            # came due at 32 s with the barracks, so 4 lines in 8 s; idle_production waited
            # past the voice's 5 s and was dropped, and the per-minute cap held it to the end
            # (55 s). This staged opening squeezes a minute into seconds; in the simtests it is
            # said 6-9 times. Scouting is `scenario scout`'s (deviation 186).
            "coach": {"build": BUILD, "scout": {"enabled": False}},
            "macro": {
                "auto_supply": {"mode": "remind"},
                "auto_worker": {"mode": "remind"},  # else the coach is quiet about SCVs
                "idle_worker": {"mode": "off"},
                "auto_repair": {"mode": "off"},
            },
            # the rule under test speaks for the orbital: auto_mule (which takes its energy,
            # casters {}) off, the orbital a caster again, as tests/test_coach.py does
            "races": {
                "terran": {"casters": {"ORBITALCOMMAND": 50.0}, "auto_mule": {"mode": "off"}}
            },
        },
    )
    scenario = CoachScenario(language=cfg.game.language)
    return run_scenario(cfg, "coach", scenario, 90, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: the lines per rule, the supply warnings."""
    rows = ["lines per rule:"]
    rows += [f"  {rule:16} {results.get('lines', {}).get(rule, {})}" for rule in RULES]
    rows.append(f"supply warnings: {results.get('supply_warnings')}")
    return rows
