"""scout: the coach reminds you to scout (coach.scout, rule 7; Steven, 2026-11-26: "我觉得我们的
Copilot也可以提醒一下去做侦查之类的"; deviation 186). Every race: `--race terran|protoss|zerg`
(default protoss), vs a VeryEasy Zerg on Simple64, nobody plays, not realtime.

The build (written for the run, BUILD below) has one scouting timing: a worker at 0:10, to look
at their gas and natural. stale_s is cut to STALE_S so the test stays short. Checks, from the
coach's scout lines:
  1. the timing at 0:10: "侦查: 派探机去看气矿数、分矿" (the race's worker)
  2. the enemy not seen for STALE_S after it: "很久没看对面了, 派一个探机去看一眼" (nothing better
     to look with; Zerg has its overlord: "派一个领主")
  3. LOOKER (an observer, a reaper, a zergling) spawned: the next one says it ("用观察者")
  4. an enemy barracks spawned in sight by our main: "发现对面的野兵营: 可能要早攻, 先守", and no
     "很久没看对面了" after it (it was seen)
  5. no more scout lines than those (and the report of the barracks); the SCOUT: line on
     screen, ASCII
Pass: all of them by END_S. The words are lines() below, in game.language (`--lang en`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR, run_copilot_game, write_json
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

STALE_S = 25.0
TIMING_S = 10.0
LOOKER_AT_S = 40.0
PROXY_AT_S = 62.0
END_S = 72.0
RACES = ("terran", "protoss", "zerg")
SUPPLY = {
    "terran": ("SUPPLYDEPOT", "补给站"),
    "protoss": ("PYLON", "水晶塔"),
    "zerg": ("OVERLORD", "领主"),
}
LOOKER = {"terran": UnitTypeId.REAPER, "protoss": UnitTypeId.OBSERVER, "zerg": UnitTypeId.ZERGLING}
PROXY = UnitTypeId.BARRACKS
MAX_LINES = 5  # timing, two stale, proxy, the report of what was seen


def lines(race: str, language: str = "zh") -> dict[str, str]:
    """The lines expected, in `language` (config/messages.<language>.yaml). zh, Protoss:
    "侦查: 派探机去看气矿数、分矿", "很久没看对面了, 派一个探机去看一眼" (Zerg: 派一个领主),
    "很久没看对面了, 用观察者去看一眼" (派死神, 派一只小狗), "发现对面的野兵营: 可能要早攻, 先守";
    `stale`: how a stale line starts ("很久没看对面了, ")."""
    from copilot.coach.messages import load_messages
    from copilot.coach.rules import all_unit_names

    words = load_messages(race=race, language=language)
    say = words.reminder
    worker = say("worker")
    looks = words.joined([say("scout_look_gas"), say("scout_look_natural")], pause=True)
    first = say("scout_with_OVERLORD") if race == "zerg" else say("scout_with_worker")
    stale = say("scout_stale")
    return {
        "timing": say("scout_timing").format(
            who=say("scout_who_worker").format(worker=worker), what=looks
        ),
        "first": stale.format(how=first.format(worker=worker)),
        "second": stale.format(how=say(f"scout_with_{LOOKER[race].name}")),
        "proxy": say("scout_proxy").format(name=all_unit_names(language)[PROXY.name]),
        "stale": stale.split("{how}")[0],
    }


def build_file(race: str) -> str:
    """The run's build: one supply step and the scouting timing (written under runs/)."""
    item, say = SUPPLY[race]
    path = RUNS_DIR / f"scout-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(
            [
                f"name: scout test ({race})",
                f"key: scouttest{race}",
                f"race: {race}",
                "steps:",
                f"  - {{ supply: 14, item: {item}, say: {say} }}",
                "scout:",
                '  - { who: worker, when: { time: "0:10" }, look: [gas, natural], source: ours }',
                "",
            ]
        ),
        encoding="utf-8",
    )
    return str(path)


class ScoutScenario:
    def __init__(self, race: str, language: str = "zh") -> None:
        self.race = race
        self.language = language
        self.heard: list[dict[str, Any]] = []
        self.screens: list[str] = []
        self.looker_at: float | None = None
        self.proxy_at: float | None = None
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule == "scout":
                    self.heard.append({"t": round(snap.time, 1), "text": r.text})
            if coach.scout is not None and coach.scout.screen:
                self.screens.append(coach.scout.screen)
            return out

        coach.step = recording  # type: ignore[method-assign]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        me = player(bot.player_id)
        if self.looker_at is None and t >= LOOKER_AT_S:
            self.looker_at = round(t, 1)
            spot = bot.start_location.towards(bot.game_info.map_center, 4)
            await bot.client.debug_create_unit([(LOOKER[self.race], 1, spot, me)])
        if self.proxy_at is None and t >= PROXY_AT_S:
            self.proxy_at = round(t, 1)
            spot = find_pathable(bot, bot.start_location.towards(bot.game_info.map_center, 9))
            await bot.client.debug_create_unit([(PROXY, 1, spot, player(3 - bot.player_id))])
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def results(self) -> dict[str, Any]:
        texts = [h["text"] for h in self.heard]
        want = lines(self.race, self.language)
        timing, first, second, proxy = want["timing"], want["first"], want["second"], want["proxy"]

        def at(text: str) -> float | None:
            return next((h["t"] for h in self.heard if h["text"] == text), None)

        t_timing, t_first, t_second, t_proxy = at(timing), at(first), at(second), at(proxy)
        stale_after_proxy = [
            h
            for h in self.heard
            if t_proxy is not None and h["t"] > t_proxy and h["text"].startswith(want["stale"])
        ]
        checks = {
            "timing": t_timing is not None and TIMING_S <= t_timing <= TIMING_S + 1.0,
            "stale": t_first is not None
            and t_timing is not None
            and abs(t_first - t_timing - STALE_S) <= 1.0,
            "looker": t_second is not None
            and t_first is not None
            and abs(t_second - t_first - STALE_S) <= 1.0,
            "proxy": t_proxy is not None
            and self.proxy_at is not None
            and 0 <= t_proxy - self.proxy_at <= 2.0,
            "seen_stops_stale": not stale_after_proxy,
            "few_lines": len(texts) <= MAX_LINES and texts.count(timing) == 1,
            "screen": bool(self.screens) and all(s.isascii() for s in self.screens),
        }
        return {
            "scenario": "scout",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "looker_at": self.looker_at,
            "proxy_at": self.proxy_at,
            "screens": sorted(set(self.screens))[:6],
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "protoss"
    if race not in RACES:
        print(f"[scout] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    changes = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": build_file(race), "scout": {"stale_s": STALE_S}},
    }
    cfg = with_overrides(cfg, changes)
    scenario = ScoutScenario(race, cfg.game.language)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-scout", scenario=scenario, game_time_limit=90
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for h in results["heard"]:
        print(f"[scout] {h['t']:5.1f}s {h['text']}")
    print(f"[scout] checks: {results['checks']}")
    print(f"[scout] screen: {results['screens'][-1:]}")
    print(f"\n[scout] result ({race}): {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
