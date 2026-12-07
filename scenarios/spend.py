"""spend: the coach after the opening, every race (Steven, 2026-11-27, after a PvZ game: "我怎么
感觉他的后期提示就不明显啊? ... 他没有说让我补到6个兵营啊 我的钱花不光, 他也不知道怎么让我去花掉它,
他对我的兵种攻防也不管 文献馆也没让我造啊"; copilot/coach/rules_skip.py, upgrades.py, spend.py;
rule 7).
`--race protoss` (default), `terran`, `zerg`. Simple64 vs a VeryEasy Zerg, not realtime; nobody
plays but the synthetic human; auto_worker, auto_supply and auto_gas off; Zerg's larva_short off
(with every larva spent and money banked it asks for a hatchery, and bank_minerals is quiet for a
minute after that).

Setup (debug, at the start): 5000 minerals and 5000 gas; what the skipped step needs (Protoss a
cybernetics core; Terran the engineering bay, and a supply depot for the barracks the money line
asks for; Zerg a spawning pool); an idle upgrade building (a
forge, an engineering bay, an evolution chamber), Protoss pylons to power them, Zerg three
overlords. No production buildings: the money has nothing to make. The build (written to runs/):
a step nobody does (a stargate, a sensor tower, a roach warren) and, Protoss and Zerg, the unit
made at it (a void ray, a roach), then a worker (made by debug at WORKER_AT_S: a later step done,
so you have moved on and the skip may come); its army mix {ZEALOT: 2, IMMORTAL: 1} ({MARINE: 2,
SIEGETANK: 1}, {ZERGLING: 2, BANELING: 1}). The synthetic human researches level 1 once the
coach has said it (as Steven would) and, Zerg, makes zerglings from every larva (none waits for
long).

Checks, by END_S:
  1. skip: "先跳过星门" once, about build_skip.behind_s after the step could be done; after it no
     build or money line names it; the Next line ends "Build done, <n> skipped" (the unit with it)
  2. upgrade: "锻炉空着: 升地面攻击一级" once; the research started. The key research (Protoss: 4
     stalkers by debug and a twilight council, "暮光议会空着: 升闪烁"; Zerg: the zerglings, at the
     pool, "血池空着: 升跳虫速度"; Terran none: stim needs a tech lab on a barracks, unit tests)
     once, and started (the human researches what it hears)
  3. money: after the skip, "晶矿多了: 造传送门, 狂热者要用" ("造兵营, 陆战队要用", "造毒爆巢,
     毒爆虫要用") once; no money line is said more than 1 + bank_minerals.spend.max_repeats times
  4. back (Protoss, Zerg: the unit made at the skipped building; 2026-12-06, deviation 207):
     BACK_AFTER_S after the skip the skipped building is there (debug, as if you built it late);
     the unit that went with it is the build's next step again within BACK_S, and build_next
     says it; the human makes it on hearing that, so the build ends "Build done" (Terran, whose
     sensor tower nothing needs: "Build done, 1 skipped"). Check 1's "no line names it" looks
     at the lines before the building is there
Pass: all of them.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.coach.build_tracker import load_build
from copilot.coach.messages import load_messages
from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR, run_copilot_game, write_json
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

END_S = 100.0
WORKER_AT_S = 10.0  # one more worker by debug: the build's last step done
BACK_AFTER_S = 5.0  # after the skip: the skipped building made by debug (check 4)
BACK_S = 3.0  # the unit that went with it is the next step again within this
U = UnitTypeId
HEARD = ("build_next", "build_behind", "build_skip", "bank_minerals", "upgrade_next")
MONEY_RULES = ("bank_minerals",)


@dataclass(frozen=True)
class Key:
    """A key research the coach should name: 4 of its units (by debug; None: the human's
    zerglings), where it is researched (by debug when `made`)."""

    units: UnitTypeId | None
    where: UnitTypeId
    made: bool
    item: str
    ability: AbilityId


@dataclass(frozen=True)
class Case:
    needs: tuple[UnitTypeId, ...]  # what the skipped step needs, made by debug
    lab: UnitTypeId  # the idle upgrade building
    skip: str  # the step nobody does
    skip_say: str
    with_it: str | None  # the unit made at it (skipped with it)
    army: dict[str, int]
    level: str  # what upgrade_next says first
    research: AbilityId
    tech: tuple[str, str]  # what the money line asks for, and for which unit
    supply: tuple[UnitTypeId, int]  # supply made by debug
    worker: UnitTypeId  # one more made by debug: the build's later step done
    key: Key | None = None  # Terran: none (stim needs a tech lab on a barracks: unit tests)
    make: AbilityId | None = None  # how the human makes `with_it` (check 4)


RACES = {
    "protoss": Case(
        (U.CYBERNETICSCORE,),
        U.FORGE,
        "STARGATE",
        "星门",
        "VOIDRAY",
        {"ZEALOT": 2, "IMMORTAL": 1},
        "PROTOSSGROUNDWEAPONSLEVEL1",
        AbilityId.FORGERESEARCH_PROTOSSGROUNDWEAPONSLEVEL1,
        ("GATEWAY", "ZEALOT"),
        (U.PYLON, 0),  # one by each building (power)
        U.PROBE,
        Key(U.STALKER, U.TWILIGHTCOUNCIL, True, "BLINKTECH", AbilityId.RESEARCH_BLINK),
        AbilityId.STARGATETRAIN_VOIDRAY,
    ),
    "terran": Case(
        (U.SUPPLYDEPOT,),  # what a barracks needs (the money line: "造兵营")
        U.ENGINEERINGBAY,
        "SENSORTOWER",
        "感应塔",
        None,
        {"MARINE": 2, "SIEGETANK": 1},
        "TERRANINFANTRYWEAPONSLEVEL1",
        AbilityId.ENGINEERINGBAYRESEARCH_TERRANINFANTRYWEAPONSLEVEL1,
        ("BARRACKS", "MARINE"),
        (U.SUPPLYDEPOT, 0),
        U.SCV,
    ),
    "zerg": Case(
        (U.SPAWNINGPOOL,),
        U.EVOLUTIONCHAMBER,
        "ROACHWARREN",
        "蟑螂巢",
        "ROACH",
        {"ZERGLING": 2, "BANELING": 1},
        "ZERGMELEEWEAPONSLEVEL1",
        AbilityId.RESEARCH_ZERGMELEEWEAPONSLEVEL1,
        ("BANELINGNEST", "BANELING"),
        (U.OVERLORD, 3),
        U.DRONE,
        Key(
            None,
            U.SPAWNINGPOOL,
            False,
            "ZERGLINGMOVEMENTSPEED",
            AbilityId.RESEARCH_ZERGLINGMETABOLICBOOST,
        ),
        AbilityId.LARVATRAIN_ROACH,
    ),
}


def build_file(race: str, case: Case) -> str:
    path = RUNS_DIR / f"spend-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    steps = [f"  - {{ supply: 12, item: {case.skip}, say: {case.skip_say} }}"]
    if case.with_it is not None:
        steps.append(f"  - {{ supply: 12, item: {case.with_it}, say: 兵 }}")
    # a later step done (a worker, by debug at WORKER_AT_S): you moved on, so the skip may come
    steps.append(f"  - {{ supply: 12, item: {case.worker.name}, say: 农民, label: Worker }}")
    army = [f"  {unit}: {share}" for unit, share in case.army.items()]
    lines = [f"name: spend test ({race})", f"key: spendtest{race}", f"race: {race}", "steps:"]
    path.write_text("\n".join([*lines, *steps, "army:", *army, ""]), encoding="utf-8")
    return str(path)


class SpendScenario:
    def __init__(self, race: str, build: str, language: str = "zh") -> None:
        self.race = race
        self.case = RACES[race]
        words = load_messages(race=race, language=language)
        skip_words = load_build(build).localized(language).steps[0].say
        self.skip_words = skip_words
        self.skip_text = words.reminder("build_skip").format(name=skip_words)
        c = self.case
        self.upgrade_text = words.reminder("upgrade_next").format(
            maker=words.unit_name(c.lab.name), item=words.unit_name(c.level)
        )
        key = c.key
        self.key_text = (
            words.reminder("upgrade_next").format(
                maker=words.unit_name(key.where.name), item=words.unit_name(key.item)
            )
            if key is not None
            else None
        )
        self.ordered: dict[str, float] = {}  # what the human researched on hearing it, when
        self.key_seen = False
        self.tech_text = words.reminder("spend_tech").format(
            building=words.unit_name(c.tech[0]), unit=words.unit_name(c.tech[1])
        )
        self.heard: list[dict[str, Any]] = []
        self.human: SyntheticHuman | None = None
        self.lab_tag: int | None = None
        self.researched_at: float | None = None
        self.research_seen = False
        self.next_line: str | None = None
        self.finished = False
        self._larva_at = 0.0
        self._worker_made = False
        # check 4: when the skipped building was made, when its unit was the next step again,
        # when the human made that unit
        self.back_at: float | None = None
        self.back_current_at: float | None = None
        self.made_at: float | None = None
        self._spots: list[Any] = []

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule in HEARD:
                    self.heard.append({"t": round(snap.time, 1), "rule": r.rule, "text": r.text})
            return out

        coach.step = recording  # type: ignore[method-assign]
        self.human = SyntheticHuman(bot)
        c, me = self.case, player(bot.player_id)
        await bot.client.debug_all_resources()  # debug_gas alone gives none (burnysc2)
        start, middle = bot.start_location, bot.game_info.map_center
        n = 3 if c.key is not None and c.key.made else 2
        # one spot more, for the skipped building (check 4; a Protoss one powered from now)
        spots = [
            find_pathable(bot, start.towards(middle, 5).offset((3 * i, 3))) for i in range(n + 1)
        ]
        self._spots = spots
        units: list[tuple[UnitTypeId, int, Any, Any]] = [(c.lab, 1, spots[0], me)]
        units += [(kind, 1, spots[1], me) for kind in c.needs]
        if c.key is not None and c.key.made:
            units.append((c.key.where, 1, spots[2], me))
        if c.key is not None and c.key.units is not None:  # 4: upgrade_next.research_units
            units.append((c.key.units, 4, start.towards(middle, 8), me))
        kind, count = c.supply
        if count:  # Zerg: overlords, for the zerglings
            units.append((kind, count, start, me))
        elif kind == U.PYLON:  # a pylon powers what is 3.5 from it
            units += [(kind, 1, find_pathable(bot, s.offset((0, 3.5))), me) for s in spots]
        await bot.client.debug_create_unit(units)

    async def back(self, bot: CopilotBot, t: float) -> bool:
        """Check 4: the skipped building made BACK_AFTER_S after the skip; its unit the next
        step again; the human makes that unit on hearing build_next say it. True: the human
        used a larva this step (Zerg)."""
        c = self.case
        skips = [h["t"] for h in self.heard if h["rule"] == "build_skip"]
        if c.with_it is None or c.make is None or not skips or self.human is None:
            return False
        if self.back_at is None:
            if t >= skips[0] + BACK_AFTER_S:
                me = player(bot.player_id)
                await bot.client.debug_create_unit([(UnitTypeId[c.skip], 1, self._spots[-1], me)])
                self.back_at = round(t, 1)
            return False
        status = bot.copilot.coach.status
        current = status.current if status is not None else None
        if self.back_current_at is None and current is not None and current.item == c.with_it:
            self.back_current_at = round(t, 1)
        said = [h for h in self.heard if h["rule"] == "build_next" and h["t"] >= self.back_at]
        if self.made_at is not None or not said:
            return False
        if c.make == AbilityId.LARVATRAIN_ROACH:
            if not bot.larva:
                return False
            await self.human.order([bot.larva.first.tag], c.make)
            self.made_at = round(t, 1)
            return True
        makers = bot.structures(UnitTypeId[c.skip]).ready
        if makers:
            await self.human.order([makers.first.tag], c.make)
            self.made_at = round(t, 1)
        return False

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        c, t = self.case, bot.time
        labs = bot.structures(c.lab).ready
        if self.lab_tag is None and labs:
            self.lab_tag = labs.first.tag
        said = {h["text"] for h in self.heard if h["rule"] == "upgrade_next"}
        if self.upgrade_text in said and self.researched_at is None and self.lab_tag is not None:
            await self.human.order([self.lab_tag], c.research)
            self.researched_at = round(t, 1)
        key = c.key
        if key is not None and self.key_text in said and key.item not in self.ordered:
            where = bot.structures(key.where).ready
            if where:
                await self.human.order([where.first.tag], key.ability)
                self.ordered[key.item] = round(t, 1)
        if key is not None and key.item in self.ordered:
            pending = bot.already_pending_upgrade(UpgradeId[key.item]) > 0
            self.key_seen = self.key_seen or pending
        lab = bot.structures.find_by_tag(self.lab_tag) if self.lab_tag is not None else None
        if lab is not None and (lab.orders or bot.already_pending_upgrade(UpgradeId[c.level]) > 0):
            self.research_seen = self.research_seen or self.researched_at is not None
        if not self._worker_made and t >= WORKER_AT_S:
            self._worker_made = True
            me = player(bot.player_id)
            await bot.client.debug_create_unit([(c.worker, 1, bot.start_location, me)])
        larva_used = await self.back(bot, t)
        if self.race == "zerg" and t - self._larva_at >= 1.0 and bot.larva and not larva_used:
            self._larva_at = t
            await self.human.order([u.tag for u in bot.larva], AbilityId.LARVATRAIN_ZERGLING)
        if t >= END_S:
            self.next_line = bot.copilot.coach.next_line
            self.finished = True
            await bot.client.leave()

    def results(self, behind_s: float, max_repeats: int) -> dict[str, Any]:
        heard = self.heard
        skips = [h for h in heard if h["rule"] == "build_skip"]
        skip_t = skips[0]["t"] if skips else None
        # from the skip on (the next lines come in the same evaluation), but the skip itself
        after = [
            h
            for h in heard
            if skip_t is not None and h["t"] >= skip_t and h["rule"] != "build_skip"
        ]
        # no line names the skipped step until its building is made (check 4)
        until = self.back_at if self.back_at is not None else float("inf")
        quiet = [h for h in after if h["t"] < until]
        levels = [
            h for h in heard if h["rule"] == "upgrade_next" and h["text"] == self.upgrade_text
        ]
        keys = [h for h in heard if h["rule"] == "upgrade_next" and h["text"] == self.key_text]
        money = [h["text"] for h in heard if h["rule"] in MONEY_RULES]
        tech = [h for h in after if h["rule"] in MONEY_RULES and h["text"] == self.tech_text]
        n_skipped = 0 if self.case.with_it is not None else 1  # check 4: the unit was made
        done = f"Build done, {n_skipped} skipped" if n_skipped else "Build done"
        checks = {
            "skip_once": len(skips) == 1 and skips[0]["text"] == self.skip_text,
            # could be done from about 1 s (the debug buildings): behind_s later, give or take
            "skip_when": skip_t is not None and behind_s <= skip_t <= behind_s + 15.0,
            "skip_quiet": not any(self.skip_words in h["text"] for h in quiet),
            "build_done": self.next_line == done,
            "upgrade_once": len(levels) == 1,
            "research": self.research_seen,
            "money_tech": len(tech) == 1,
            "money_no_repeat": all(n <= 1 + max_repeats for n in Counter(money).values()),
        }
        if self.case.key is not None:  # the key research: once, then started
            checks["key_once"] = len(keys) == 1
            checks["key_research"] = self.key_seen
        if self.case.with_it is not None:  # check 4
            back, current = self.back_at, self.back_current_at
            checks["back"] = back is not None and current is not None and current - back <= BACK_S
            checks["back_made"] = self.made_at is not None
        return {
            "scenario": "spend",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": heard,
            "researched_at": self.researched_at,
            "key_ordered": self.ordered,
            "next_line": self.next_line,
            "back_at": self.back_at,
            "back_current_at": self.back_current_at,
            "made_at": self.made_at,
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "protoss"
    if race not in RACES:
        print(f"[spend] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    off = {"mode": "off"}
    build = build_file(race, RACES[race])
    changes: dict[str, Any] = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": build},
        "macro": {k: off for k in ("auto_worker", "auto_supply", "auto_gas")},
    }
    if race == "zerg":
        changes["races"] = {"zerg": {"larva_short": {"enabled": False}}}
    cfg = with_overrides(cfg, changes)
    scenario = SpendScenario(race, build, cfg.game.language)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-spend-{race}",
        scenario=scenario,
        game_time_limit=int(END_S + 15),
    )
    c = cfg.coach
    results = scenario.results(c.build_skip.behind_s, c.bank_minerals.spend.max_repeats)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for h in results["heard"]:
        print(f"[spend] {h['t']:5.1f}s {h['rule']}: {h['text']}")
    print(f"[spend] researched at {results['researched_at']}; Next: {results['next_line']}")
    if results["back_at"] is not None:
        print(
            f"[spend] skipped building made at {results['back_at']}, its unit the next step "
            f"again at {results['back_current_at']}, made at {results['made_at']}"
        )
    print(f"[spend] checks: {results['checks']}")
    print(f"\n[spend] result ({race}): {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
