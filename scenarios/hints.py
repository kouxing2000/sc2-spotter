"""hints: two coach hints, every race (the main session, 2026-11-26; Steven: "我觉得你要确保, 如果
适用的话, 我们很多逻辑不是只在同一个种族上起作用"; deviation 187; rule 7). `--race terran`
(default), `protoss`, `zerg`. On Simple64 vs a VeryEasy Zerg, nobody plays but the synthetic
human, not realtime; auto_worker, auto_supply and auto_gas off (nothing else spends or moves).

Setup (debug, at the start): 5000 minerals; for Terran and Protoss two production buildings (two
barracks, two gateways) and supply for them, and the synthetic human queues five units at each
(busy for the whole test); a finished gas building on the main's nearest geyser and three
workers sent to it (full); the build's only step, due at once, an upgrade that costs gas at a
building there (+1 infantry weapons at an engineering bay, +1 ground weapons at a
forge, +1 melee at an evolution chamber): gas is what it waits for. The main's other geyser
stays free. Checks, from the coach's lines, by END_S:
  1. Terran, Protoss: "兵营都在忙, 钱也攒着: 再造一个兵营" ("传送门...") from idle_production, at
     least idle_production.more.short_s after both were busy; never "晶矿多了" (bank_minerals)
     though 5000 are banked all along. Zerg: not asked (its form is larva_short, zerg_larva's)
  2. every race: "气不够, 气矿都满了: 再造一个气矿" (gas_more) once, at least gas_more.window_s in,
     with the gas building's three workers on it
  3. Terran, Protoss (2026-12-06, deviation 205): the build's army mix is what the two make
     (marines, zealots), and a third production building it does not use stands idle all along
     (a factory, a robotics facility: tech, as a bio build's factory is). It is never named
     ("工厂空闲: 造恶火"), and 1 still comes: before, that line kept "all busy" from being said
Pass: all of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

END_S = 45.0
QUEUE = 5
GAS_WORKERS = 3
U = UnitTypeId


@dataclass(frozen=True)
class Case:
    production: UnitTypeId | None  # two of these, busy (None: Zerg, larva_short is its form)
    train: AbilityId | None
    supply: UnitTypeId  # three of these: room for what is queued
    lab: UnitTypeId  # where the build's upgrade is researched
    upgrade: str
    gas: UnitTypeId
    # a production building the build's army mix does not use, idle (None: Zerg), and the mix
    tech: UnitTypeId | None = None
    army: str | None = None


RACES = {
    "terran": Case(
        U.BARRACKS,
        AbilityId.BARRACKSTRAIN_MARINE,
        U.SUPPLYDEPOT,
        U.ENGINEERINGBAY,
        "TERRANINFANTRYWEAPONSLEVEL1",
        U.REFINERY,
        U.FACTORY,
        "MARINE",
    ),
    "protoss": Case(
        U.GATEWAY,
        AbilityId.GATEWAYTRAIN_ZEALOT,
        U.PYLON,
        U.FORGE,
        "PROTOSSGROUNDWEAPONSLEVEL1",
        U.ASSIMILATOR,
        U.ROBOTICSFACILITY,
        "ZEALOT",
    ),
    "zerg": Case(None, None, U.OVERLORD, U.EVOLUTIONCHAMBER, "ZERGMELEEWEAPONSLEVEL1", U.EXTRACTOR),
}


def lines(race: str, language: str = "zh") -> tuple[str, str]:
    """The production line expected ("" for Zerg) and the gas line, in game.language: zh
    "兵营都在忙, 钱也攒着: 再造一个兵营" ("传送门..."), "气不够, 气矿都满了: 再造一个气矿"."""
    from copilot.coach.messages import load_messages

    words = load_messages(race=race, language=language)
    production = RACES[race].production
    busy = words.reminder("production_more")
    busy = busy.format(name=words.unit_name(production.name)) if production is not None else ""
    return busy, words.reminder("gas_more")


def load_production_mark(language: str, race: str) -> str:
    from copilot.coach.messages import load_messages

    return (
        load_messages(race=race, language=language).reminder("production_more").split("{name}")[1]
    )


def tech_name(language: str, race: str) -> str:
    """The idle tech building's name in game.language ("" for Zerg): an idle_production line
    about it starts with it ("工厂空闲: 造恶火")."""
    from copilot.coach.messages import load_messages

    tech = RACES[race].tech
    return load_messages(race=race, language=language).unit_name(tech.name) if tech else ""


def build_file(race: str, case: Case) -> str:
    path = RUNS_DIR / f"hints-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(
            [
                f"name: hints test ({race})",
                f"key: hintstest{race}",
                f"race: {race}",
                "steps:",
                f"  - {{ supply: 12, item: {case.upgrade}, say: 升级, label: Upgrade }}",
                *(["army:", f"  {case.army}: 1"] if case.army is not None else []),
                "",
            ]
        ),
        encoding="utf-8",
    )
    return str(path)


class HintsScenario:
    def __init__(self, race: str, language: str, short_s: float, window_s: float) -> None:
        self.race = race
        self.case = RACES[race]
        # coach.idle_production.more.short_s and coach.gas_more.window_s: results()'s
        self.windows = (short_s, window_s)
        self.busy_words, self.gas_words = lines(race, language)
        # how a production_more line reads between the names: "都在忙, 钱也攒着: 再造一个"
        self.busy_mark = load_production_mark(language, race)
        # the idle tech building's name, as an idle_production line would say it (check 3)
        self.tech_name = tech_name(language, race)
        self.heard: list[dict[str, Any]] = []
        self.human: SyntheticHuman | None = None
        self.phase = "setup"
        self.busy_at: float | None = None  # the queues sent
        self.gas_at: float | None = None  # the workers sent
        self.gas_tag: int | None = None
        self.gas_full = 0  # the most workers seen on it
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule in ("idle_production", "bank_minerals", "gas_more"):
                    self.heard.append({"t": round(snap.time, 1), "rule": r.rule, "text": r.text})
            return out

        coach.step = recording  # type: ignore[method-assign]
        self.human = SyntheticHuman(bot)
        c, me = self.case, player(bot.player_id)
        await bot.client.debug_minerals()
        start, middle = bot.start_location, bot.game_info.map_center
        units: list[tuple[UnitTypeId, int, Any, Any]] = []
        lab = find_pathable(bot, start.towards(middle, 4).offset((3, 3)))
        spots = [lab]
        if c.production is not None:
            for i, d in enumerate((7, 10)):
                spot = find_pathable(bot, start.towards(middle, d).offset((0, 3 * i - 1.5)))
                units.append((c.production, 1, spot, me))
                spots.append(spot)
        if c.tech is not None:  # idle all along: nothing orders it
            spot = find_pathable(bot, start.towards(middle, 13).offset((0, -1.5)))
            units.append((c.tech, 1, spot, me))
            spots.append(spot)
        # the supply buildings next to the others: a Protoss one powers what is 3.5 from it
        for spot in spots:
            units.append((c.supply, 1, find_pathable(bot, spot.offset((0, 3.5))), me))
        units.append((c.lab, 1, lab, me))
        geyser = min(bot.vespene_geyser, key=lambda g: g.distance_to(start))
        units.append((c.gas, 1, geyser.position, me))
        await bot.client.debug_create_unit(units)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        c, t = self.case, bot.time
        if self.phase == "setup" and t > 1.0:
            gas = bot.structures(c.gas).ready
            makers = bot.structures(c.production).ready if c.production is not None else []
            if not gas or (c.production is not None and len(makers) < 2):
                return
            self.gas_tag = gas.first.tag
            if c.production is not None and c.train is not None:
                for _ in range(QUEUE):
                    await self.human.order([m.tag for m in makers], c.train, queue=True)
                self.busy_at = round(t, 1)
            workers = sorted(bot.workers, key=lambda w: w.distance_to(gas.first))[:GAS_WORKERS]
            await self.human.order([w.tag for w in workers], AbilityId.HARVEST_GATHER, self.gas_tag)
            self.gas_at = round(t, 1)
            self.phase = "watch"
            return
        if self.gas_tag is not None:
            g = bot.structures.find_by_tag(self.gas_tag)
            if g is not None:
                self.gas_full = max(self.gas_full, g.assigned_harvesters)
        if t >= END_S:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results(*self.windows)

    def results(self, short_s: float, window_s: float) -> dict[str, Any]:
        c = self.case
        rules = [h["rule"] for h in self.heard]
        more = [
            h for h in self.heard if h["rule"] == "idle_production" and self.busy_mark in h["text"]
        ]
        gas = [h for h in self.heard if h["rule"] == "gas_more"]
        checks = {
            "gas_full": self.gas_full >= GAS_WORKERS,
            # the rule's window is full 1 s early (GasMoreConfig: window_s - 1)
            "gas_line": len(gas) == 1
            and gas[0]["text"] == self.gas_words
            and gas[0]["t"] >= window_s - 1.0,
        }
        if c.production is not None:
            checks["busy_line"] = (
                bool(more)
                and more[0]["text"] == self.busy_words
                and self.busy_at is not None
                and more[0]["t"] >= self.busy_at + short_s
                and all(b["t"] - a["t"] >= short_s for a, b in pairwise(more))
            )
            checks["no_bank_line"] = "bank_minerals" not in rules
        if c.tech is not None:
            checks["tech_quiet"] = not any(
                h["rule"] == "idle_production" and h["text"].startswith(self.tech_name)
                for h in self.heard
            )
        return {
            "scenario": "hints",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": self.heard,
            "busy_at": self.busy_at,
            "gas_at": self.gas_at,
            "gas_full": self.gas_full,
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "terran"
    if race not in RACES:
        print(f"[hints] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    off = {"mode": "off"}
    changes = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": build_file(race, RACES[race])},
        "macro": {k: off for k in ("auto_worker", "auto_supply", "auto_gas")},
    }
    cfg = with_overrides(cfg, changes)
    short_s, window_s = cfg.coach.idle_production.more.short_s, cfg.coach.gas_more.window_s
    scenario = HintsScenario(race, cfg.game.language, short_s, window_s)
    prefix = f"scenario-hints-{race}"
    return run_scenario(cfg, "hints", scenario, int(END_S + 15), run_prefix=prefix, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what was said when, the setup's times, the checks."""
    rows = [f"{h['t']:5.1f}s {h['rule']}: {h['text']}" for h in results.get("heard", [])]
    rows.append(
        f"busy at {results.get('busy_at')} s, gas workers sent at {results.get('gas_at')} s"
    )
    rows.append(f"checks: {results.get('checks')}")
    return rows
