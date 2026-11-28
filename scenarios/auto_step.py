"""auto_step: the build's step made for you when it is left behind, switch on and off (Steven,
2026-11-27: "如果我听不到, 可不可以让他自己给我造一个?", "加, 可开关"; copilot/macro/auto_step.py;
rule 7). `--race protoss` (default), `terran`, `zerg`. Two games on Simple64 vs a VeryEasy Zerg,
not realtime, nobody plays: macro.auto_step on auto, then off.

Setup (debug, at the start): 5000 minerals and gas; Protoss a pylon near the main (power). The
build (written to runs/): an upgrade building (a forge, an engineering bay, an evolution
chamber) and its first level, both due at once; nobody makes them.
Checks, by END_S:
  on   the building is placed by the copilot about wait_s after it was due (from wait_s to
       wait_s + 15 s), and level 1 is researched once the building is done; the coach said
       "帮你造了锻炉" and "帮你造了地面攻击一级" once each; auto_step made 2 orders
  off  no such building, nothing researched, no "帮你造了"
Pass: both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.coach.build_tracker import load_build
from copilot.coach.messages import load_messages
from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR, run_copilot_game, write_json
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

END_S = 110.0
U = UnitTypeId


@dataclass(frozen=True)
class Case:
    lab: UnitTypeId
    lab_say: str
    level: str
    level_say: str
    power: bool  # a pylon by debug


RACES = {
    "protoss": Case(U.FORGE, "锻炉", "PROTOSSGROUNDWEAPONSLEVEL1", "地面攻击一级", True),
    "terran": Case(
        U.ENGINEERINGBAY, "工程站", "TERRANINFANTRYWEAPONSLEVEL1", "步兵攻击一级", False
    ),
    "zerg": Case(U.EVOLUTIONCHAMBER, "进化腔", "ZERGMELEEWEAPONSLEVEL1", "近战攻击一级", False),
}


def build_file(race: str, case: Case) -> str:
    path = RUNS_DIR / f"auto-step-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"name: auto_step test ({race})",
        f"key: autosteptest{race}",
        f"race: {race}",
        "steps:",
        f"  - {{ supply: 12, item: {case.lab.name}, say: {case.lab_say} }}",
        f"  - {{ supply: 12, item: {case.level}, say: {case.level_say} }}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


class AutoStepScenario:
    def __init__(self, race: str, build: str, on: bool, language: str = "zh") -> None:
        self.race = race
        self.case = RACES[race]
        self.on = on
        words = load_messages(race=race, language=language)
        steps = load_build(build).localized(language).steps
        self.helped_texts = [words.reminder("build_helped").format(name=s.say) for s in steps]
        self.heard: list[dict[str, Any]] = []
        self.placed_at: float | None = None  # our building first seen
        self.researching_at: float | None = None
        self.next_line: str | None = None
        self.made = 0
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule in ("auto_step", "build_next", "build_behind", "build_skip"):
                    self.heard.append({"t": round(snap.time, 1), "rule": r.rule, "text": r.text})
            return out

        coach.step = recording  # type: ignore[method-assign]
        await bot.client.debug_all_resources()
        if self.case.power:
            start, middle = bot.start_location, bot.game_info.map_center
            spot = find_pathable(bot, start.towards(middle, 6))
            await bot.client.debug_create_unit([(U.PYLON, 1, spot, player(bot.player_id))])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        c, t = self.case, bot.time
        if self.placed_at is None and bot.structures(c.lab):
            self.placed_at = round(t, 1)
        if self.researching_at is None and bot.already_pending_upgrade(UpgradeId[c.level]) > 0:
            self.researching_at = round(t, 1)
        if t >= END_S:
            self.next_line = bot.copilot.coach.next_line
            helper = bot.copilot.behaviors.get("auto_step")
            self.made = getattr(helper, "made", 0)
            self.finished = True
            await bot.client.leave()

    def results(self, wait_s: float) -> dict[str, Any]:
        helped = [h["text"] for h in self.heard if h["rule"] == "auto_step"]
        if self.on:
            checks = {
                "placed": self.placed_at is not None and wait_s <= self.placed_at <= wait_s + 15.0,
                "researched": self.researching_at is not None,
                "said_each_once": sorted(helped) == sorted(self.helped_texts),
                "made_two": self.made == 2,
            }
        else:
            checks = {
                "not_placed": self.placed_at is None,
                "not_researched": self.researching_at is None,
                "nothing_said": helped == [],
                "made_none": self.made == 0,
            }
        return {
            "on": self.on,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "placed_at": self.placed_at,
            "researching_at": self.researching_at,
            "next_line": self.next_line,
            "made": self.made,
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "protoss"
    if race not in RACES:
        print(f"[auto_step] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    build = build_file(race, RACES[race])
    results: dict[str, Any] = {"scenario": "auto_step", "race": race}
    error = None
    for on in (True, False):
        changes = {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"build": build},
            "macro": {"auto_step": {"mode": "auto" if on else "off"}},
        }
        game_cfg = with_overrides(cfg, changes)
        scenario = AutoStepScenario(race, build, on, game_cfg.game.language)
        outcome = run_copilot_game(
            game_cfg,
            realtime=False,
            run_prefix=f"scenario-auto-step-{race}-{'on' if on else 'off'}",
            scenario=scenario,
            game_time_limit=int(END_S + 15),
        )
        part = scenario.results(game_cfg.macro.auto_step.wait_s)
        part["run_dir"] = str(outcome.run_dir)
        results["on" if on else "off"] = part
        error = error or outcome.error
        for h in part["heard"]:
            print(f"[auto_step] {'on ' if on else 'off'} {h['t']:5.1f}s {h['rule']}: {h['text']}")
        print(
            f"[auto_step] {'on ' if on else 'off'} placed {part['placed_at']}, researching "
            f"{part['researching_at']}, made {part['made']}; checks {part['checks']}"
        )
        write_json(outcome.run_dir / "scenario.json", part)
    passed = all(results[k]["verdict"] == "PASS" for k in ("on", "off"))
    results["verdict"] = "PASS" if passed else "FAIL"
    print(f"\n[auto_step] result ({race}): {results['verdict']}", flush=True)
    if error:
        return 1
    return 0 if passed else 1
