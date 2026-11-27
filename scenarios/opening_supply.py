"""opening_supply: the opening's first supply building gets its minerals first (P10, shared for
every race since 2026-11-26; Steven: "我觉得你要确保，如果适用的话，我们很多逻辑不是只在同一个种族上
起作用"). Each race (`--race R`, default all three): one short game from the start, unattended,
without realtime, the copilot doing the macro on its own.

Measured until LIMIT_S: when the first supply building was started (Terran's depot, Protoss's
pylon: the structure appears; Zerg: the opening overlord's egg, the second overlord), the
seconds supply blocked (the summary's), the workers at the end. --compare: a second game with
the rule off (macro.auto_supply.save_supply_left 0; Protoss: races.protoss
.pylon_save_supply_left 0). Zerg's overlord keeps its own hold (zerg_macro.LarvaOverlords: Z3,
Z21, Z38), so its two games show the same rule. Checks: every game started a supply building;
with --compare, on is not later than off (OFF_SLACK_S) and not blocked longer.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

RACES = ("terran", "protoss", "zerg")
LIMIT_S = 45
OFF_SLACK_S = 0.5  # on may be this much later than off (step timing)
SUPPLY = {"terran": UnitTypeId.SUPPLYDEPOT, "protoss": UnitTypeId.PYLON}
OVERLORD_EGG = AbilityId.LARVATRAIN_OVERLORD.value


@dataclass
class Opening:
    race: str
    save: bool
    first_supply_s: float | None = None
    supply_blocked_s: float = 0.0
    workers: int = 0
    error: str | None = None


class OpeningRig:
    def __init__(self, race: str, save: bool) -> None:
        self.r = Opening(race, save)
        self.finished = False
        self._overlords = -1

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="opening_supply", save=self.r.save)

    def started(self, bot: CopilotBot) -> bool:
        if self.r.race == "zerg":
            overlords = bot.units(UnitTypeId.OVERLORD).amount
            if self._overlords < 0:
                self._overlords = overlords
            egg = any(
                o.ability_id == OVERLORD_EGG
                for e in bot.units(UnitTypeId.EGG)
                for o in e._proto.orders  # raw ids: burnysc2's lookup can fail on new ones
            )
            return egg or overlords > self._overlords
        return bool(bot.structures(SUPPLY[self.r.race]))

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.r.first_supply_s is None and self.started(bot):
            self.r.first_supply_s = round(bot.time, 1)
        if bot.time >= LIMIT_S:
            self.r.workers = int(bot.workers.amount)
            self.finished = True
            await bot.client.leave()


def _one(cfg: Config, race: str, save: bool) -> Opening:
    changes: dict[str, Any] = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    }
    if not save:
        changes["macro"] = {"auto_supply": {"save_supply_left": 0}}
        if race == "protoss":
            changes["races"] = {"protoss": {"pylon_save_supply_left": 0}}
    rig = OpeningRig(race, save)
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix=f"scenario-opening_supply-{race}",
        scenario=rig,
        game_time_limit=LIMIT_S + 10,
        random_seed=1,
    )
    rig.r.supply_blocked_s = float(outcome.summary.get("supply_blocked_s") or 0.0)
    rig.r.error = outcome.error
    write_json(outcome.run_dir / "scenario.json", asdict(rig.r))
    print(f"[opening_supply] {race} save={'on' if save else 'off'}: {asdict(rig.r)}", flush=True)
    return rig.r


def verdict(games: list[Opening]) -> list[str]:
    problems = []
    for g in games:
        if g.error:
            problems.append(f"{g.race} save={g.save}: {g.error}")
        if g.first_supply_s is None:
            problems.append(f"{g.race} save={g.save}: no supply building by {LIMIT_S} s")
    for race in RACES:
        on = next((g for g in games if g.race == race and g.save), None)
        off = next((g for g in games if g.race == race and not g.save), None)
        if on is None or off is None or on.first_supply_s is None or off.first_supply_s is None:
            continue
        if on.first_supply_s > off.first_supply_s + OFF_SLACK_S:
            problems.append(f"{race}: first at {on.first_supply_s} s on, {off.first_supply_s} off")
        if on.supply_blocked_s > off.supply_blocked_s + OFF_SLACK_S:
            problems.append(
                f"{race}: blocked {on.supply_blocked_s} s on, {off.supply_blocked_s} off"
            )
    return problems


def run(cfg: Config, *, race: str | None = None, compare: bool = False, **_: object) -> int:
    races = (race,) if race else RACES
    games = [_one(cfg, r, save) for r in races for save in ((True, False) if compare else (True,))]
    problems = verdict(games)
    result = "PASS" if not problems else "FAIL: " + "; ".join(problems)
    print(f"\n[opening_supply] {result}", flush=True)
    for g in games:
        state = "on " if g.save else "off"
        line = f"first supply {g.first_supply_s} s, blocked {g.supply_blocked_s} s"
        print(f"  {g.race:8} save {state} {line}, workers {g.workers}")
    return 0 if not problems else 1
