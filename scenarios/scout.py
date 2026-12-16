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
  5. at NEWS_AT_S an enemy command center (off their start), factory and photon cannon spawned
     in sight: the report says only what is new (coach.scout.report_new_only; Steven,
     2026-12-14: "前面那个发现敌方建筑的播报太烦人了"; deviation 294), "又开了一个分矿, 新发现:
     工厂": not the barracks the proxy line named, not the cannon (static defense)
  6. no more scout lines than those; the SCOUT: line on screen, ASCII, with what the report
     said ("| new 1:10: +1 base, Factory")
Pass: all of them by END_S. The words are lines() below, in game.language (`--lang en`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR
from scenarios.common import find_pathable, player
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

STALE_S = 25.0
TIMING_S = 10.0
LOOKER_AT_S = 40.0
PROXY_AT_S = 62.0
NEWS_AT_S = 66.0  # after the barracks' report settled (named by the proxy line: nothing said)
END_S = 76.0
RACES = ("terran", "protoss", "zerg")
SUPPLY = {
    "terran": ("SUPPLYDEPOT", "补给站"),
    "protoss": ("PYLON", "水晶塔"),
    "zerg": ("OVERLORD", "领主"),
}
LOOKER = {"terran": UnitTypeId.REAPER, "protoss": UnitTypeId.OBSERVER, "zerg": UnitTypeId.ZERGLING}
PROXY = UnitTypeId.BARRACKS
# (type, toward the map center, to the side) from our start: in sight of our main
NEWS = (
    (UnitTypeId.COMMANDCENTER, 6.0, 5.5),  # a base off their start: "又开了一个分矿"
    (UnitTypeId.FACTORY, 6.0, -5.0),  # a new type: "新发现: 工厂"
    (UnitTypeId.PHOTONCANNON, 3.0, -5.0),  # static defense: never news
)
MAX_LINES = 5  # timing, two stale, proxy, the report of what is new


def lines(race: str, language: str = "zh") -> dict[str, str]:
    """The lines expected, in `language` (config/messages.<language>.yaml). zh, Protoss:
    "侦查: 派探机去看气矿数、分矿", "很久没看对面了, 派一个探机去看一眼" (Zerg: 派一个领主),
    "很久没看对面了, 用观察者去看一眼" (派死神, 派一只小狗), "发现对面的野兵营: 可能要早攻, 先守",
    "又开了一个分矿, 新发现: 工厂"; `stale`: how a stale line starts ("很久没看对面了, ")."""
    from copilot.coach.messages import load_messages
    from copilot.coach.rules import all_unit_names

    words = load_messages(race=race, language=language)
    say = words.reminder
    worker = say("worker")
    looks = words.joined([say("scout_look_gas"), say("scout_look_natural")], pause=True)
    first = say("scout_with_OVERLORD") if race == "zerg" else say("scout_with_worker")
    stale = say("scout_stale")
    names = all_unit_names(language)
    base = say("scout_new_bases").format(what=words.many(1, say("scout_base")))
    new = say("scout_new").format(what=names[UnitTypeId.FACTORY.name])
    return {
        "timing": say("scout_timing").format(
            who=say("scout_who_worker").format(worker=worker), what=looks
        ),
        "first": stale.format(how=first.format(worker=worker)),
        "second": stale.format(how=say(f"scout_with_{LOOKER[race].name}")),
        "proxy": say("scout_proxy").format(name=names[PROXY.name]),
        "news": words.joined([base, new]),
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
        self.news_at: float | None = None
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
        if self.news_at is None and t >= NEWS_AT_S:
            self.news_at = round(t, 1)
            start, center = bot.start_location, bot.game_info.map_center
            ahead = (center - start).normalized
            side = Point2((-ahead.y, ahead.x))
            enemy = player(3 - bot.player_id)
            await bot.client.debug_create_unit(
                [
                    (kind, 1, find_pathable(bot, start + ahead * front + side * aside), enemy)
                    for kind, front, aside in NEWS
                ]
            )
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        texts = [h["text"] for h in self.heard]
        want = lines(self.race, self.language)
        timing, first, second, proxy = want["timing"], want["first"], want["second"], want["proxy"]

        def at(text: str) -> float | None:
            return next((h["t"] for h in self.heard if h["text"] == text), None)

        t_timing, t_first, t_second, t_proxy = at(timing), at(first), at(second), at(proxy)
        t_news = at(want["news"])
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
            "news": t_news is not None
            and self.news_at is not None
            and 0 <= t_news - self.news_at <= 6.0
            and texts.count(want["news"]) == 1,
            "few_lines": len(texts) <= MAX_LINES and texts.count(timing) == 1,
            "screen": bool(self.screens)
            and all(s.isascii() for s in self.screens)
            and any("| new " in s for s in self.screens),
        }
        return {
            "scenario": "scout",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "looker_at": self.looker_at,
            "proxy_at": self.proxy_at,
            "news_at": self.news_at,
            "screens": list(dict.fromkeys(self.screens))[-6:],  # the last ones, in order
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
    return run_scenario(cfg, "scout", scenario, 90, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what was said when, the checks, the last screen."""
    rows = [f"{h['t']:5.1f}s {h['text']}" for h in results.get("heard", [])]
    rows.append(f"checks: {results.get('checks')}")
    rows.append(f"screen: {results.get('screens', [])[-1:]}")
    return rows
