"""baneling_morph: which raw command morphs a zergling into a baneling in this SC2 (rule 3), on
Simple64, unattended, not realtime; about 40 s of wall time.

burnysc2's table says MORPHTOBANELING_BANELING (4121); the game data's creation ability for a
BANELING and the older id is MORPHZERGLINGTOBANELING_BANELING (80). The simulated player
(scenarios/sim_races.py) and scenario zerg_build sent them and no baneling came. Here, with
the copilot's assists off (the bank is the scenario's):

  setup   a finished baneling nest and spawning pool and zerglings by the main (debug), 5000
          minerals and gas (debug_all_resources)
  look    the game data (the BANELING's creation ability, cost, supply; abilities 80 and 4121)
          and what SC2 says a zergling can do now (the available-abilities query, raw ids)
  try     one zergling each: 80, then 4121, each as its own raw command (one tag, no target),
          SC2's answer to each (ActionResult), then each ling watched: its type and orders,
          the bank, action errors, until MORPH_S after the order (the morph is 14 s)
  more    then the ability the query lists for a zergling, if it is neither (and the burnysc2
          way, `ling(ability)` through bot.do, for the one that worked)

The verdict: PASS when one of them gave a baneling, it cost what the game data says (the
BANELING's value less the ZERGLING's: 25/25), and scenarios/zerg_common.py `baneling_morph`
picks it. Run 2 (5.0.17): 80 and 4121 NotSupported, 4124 MorphToBaneling works (Z26).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.data import ActionResult
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.unit_command import UnitCommand

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.zerg_common import baneling_morph

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

SETUP_S = 1.0
TRY_S = 3.0  # the units and the money are there by then
MORPH_S = 20.0  # watched this long after each order (the morph is 14 s)
LINGS = 8
END_S = 90.0
CANDIDATES = (80, 4121)  # MORPHZERGLINGTOBANELING_BANELING, MORPHTOBANELING_BANELING
PLAIN = frozenset({1, 4, 16, 17, 18, 23})  # smart, stop, move, patrol, hold, attack
REFUSED_S = 1.0  # a trial SC2 refused is watched this long
# the copilot stays out of it: its macro would spend the bank, its micro move the lings
ASSISTS_OFF: dict[str, Any] = {
    "macro": {
        k: {"mode": "off"} for k in ("auto_worker", "auto_supply", "idle_worker", "auto_gas")
    },
    "races": {"zerg": {k: {"mode": "off"} for k in ("auto_inject", "auto_queens", "auto_creep")}},
    "behaviors": {
        k: {"enabled": False}
        for k in (
            "effect_dodge",
            "baneling_split",
            "low_hp_retreat",
            "blink_back",
            "auto_join",
            "kite",
        )
    },
    "coach": {"enabled": False},
}


def ability_name(raw: int) -> str:
    try:
        return AbilityId(raw).name
    except ValueError:
        return f"unknown {raw}"


@dataclass
class Trial:
    ability: int
    name: str
    how: str  # "raw" (one ActionRawUnitCommand) or "burnysc2" (bot.do)
    tag: int
    sent_s: float
    answer: list[str] = field(default_factory=list)  # SC2's ActionResult for the command
    bank_before: tuple[int, int] = (0, 0)
    bank_after: tuple[int, int] | None = None  # the step after
    seen: list[dict[str, Any]] = field(default_factory=list)  # the ling: type, orders (changes)
    errors: list[dict[str, Any]] = field(default_factory=list)
    became: str = ""  # its type at the end ("" gone)
    baneling: bool = False


@dataclass
class Results:
    data: dict[str, Any] = field(default_factory=dict)
    available: dict[str, list[str]] = field(default_factory=dict)  # tag -> abilities (raw ids)
    trials: list[Trial] = field(default_factory=list)
    banelings_end: int = 0
    cocoons_end: int = 0
    works: list[str] = field(default_factory=list)
    cost_ok: bool = False
    helper_ok: bool = False  # zerg_common.baneling_morph picks the one that worked
    notes: list[str] = field(default_factory=list)


class BanelingMorphScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self._setup = False
        self._queue: list[tuple[int, str]] = []  # (ability, how) still to try
        self._tried_query = False
        self._current: Trial | None = None
        self._used: set[int] = set()

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="baneling_morph")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if not self._setup:
            if t >= SETUP_S:
                await self._create(bot)
            return
        if self._current is None and not self._queue and not self._tried_query and t >= TRY_S:
            await self._look(bot)
        self._watch(bot)
        trial = self._current
        refused = trial is not None and trial.answer[:1] != ["Success"]
        if trial is not None and t - trial.sent_s >= (REFUSED_S if refused else MORPH_S):
            self._close(bot, trial)
            self._current = None
        if self._current is None and self._queue:
            ability, how = self._queue.pop(0)
            await self._try(bot, ability, how)
        done = self._tried_query and self._current is None and not self._queue
        if done or t >= END_S:
            self._finish(bot)
            await bot.client.leave()

    async def _create(self, bot: CopilotBot) -> None:
        start, center = bot.start_location, bot.game_info.map_center
        me = player(bot.player_id)
        nest = await bot.find_placement(
            UnitTypeId.BANELINGNEST, near=start.towards(center, -6), max_distance=12
        )
        pool = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=start.towards(center, 6), max_distance=12
        )
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.BANELINGNEST, 1, nest or start.towards(center, -6), me),
                (UnitTypeId.SPAWNINGPOOL, 1, pool or start.towards(center, 6), me),
                (UnitTypeId.ZERGLING, LINGS, start.towards(center, 4), me),
                (UnitTypeId.OVERLORD, 2, start, me),
            ]
        )
        await bot.client.debug_all_resources()
        self._setup = True

    async def _look(self, bot: CopilotBot) -> None:
        """The game data, the query, then the trials to run."""
        from s2clientprotocol import query_pb2 as query_pb

        r = self.results
        self._tried_query = True
        unit = bot.game_data.units.get(UnitTypeId.BANELING.value)
        if unit is not None:
            made = unit.creation_ability
            r.data["creation_ability"] = (
                f"{made.exact_id.value} {made.exact_id.name}" if made is not None else None
            )
            r.data["cost"] = [unit.cost.minerals, unit.cost.vespene, unit.cost.time]
            r.data["food_required"] = unit._proto.food_required
            r.data["tech_requirement"] = unit._proto.tech_requirement
        ling = bot.game_data.units.get(UnitTypeId.ZERGLING.value)
        if unit is not None and ling is not None:
            # run 2: the BANELING's cost is its whole value (50/25), the morph the difference
            r.data["zergling_cost"] = [ling.cost.minerals, ling.cost.vespene]
            r.data["morph_cost"] = [
                unit.cost.minerals - ling.cost.minerals,
                unit.cost.vespene - ling.cost.vespene,
            ]
        burny = bot.calculate_cost(UnitTypeId.BANELING)
        r.data["burnysc2_cost"] = [burny.minerals, burny.vespene]
        r.data["helper"] = f"{baneling_morph(bot).value} {baneling_morph(bot).name}"
        lings = [u for u in bot.units(UnitTypeId.ZERGLING)][:2]
        listed: set[int] = set()
        if lings:
            res = await bot.client._execute(
                query=query_pb.RequestQuery(
                    abilities=[
                        query_pb.RequestQueryAvailableAbilities(unit_tag=u.tag) for u in lings
                    ],
                    ignore_resource_requirements=False,
                )
            )
            for b in res.query.abilities:
                ids = [a.ability_id for a in b.abilities]
                listed |= set(ids)
                r.available[str(b.unit_tag)] = [f"{i} {ability_name(i)}" for i in ids]
        else:
            r.notes.append("no zerglings by TRY_S")
        r.data["bank_at_look"] = [bot.minerals, bot.vespene]
        # run 1: SC2 lists 4124 for a zergling (burnysc2's name for it is another ability's:
        # its ids are another build's), so every listed id not a plain command is tried
        others = sorted(i for i in listed if i not in PLAIN and i not in CANDIDATES)
        for raw in (*CANDIDATES, *others):
            a = bot.game_data.abilities.get(raw)
            r.data[f"ability_{raw}"] = (
                {
                    "link_name": a._proto.link_name,
                    "button_name": a._proto.button_name,
                    "remaps_to": a._proto.remaps_to_ability_id,
                    "available": a._proto.available,
                    "listed_for_a_zergling": raw in listed,
                }
                if a is not None
                else None
            )
        self._queue = [(a, "raw") for a in (*CANDIDATES, *others)]
        self._queue += [(a, "burnysc2") for a in others]

    async def _try(self, bot: CopilotBot, ability: int, how: str) -> None:
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        free = [
            u
            for u in bot.units(UnitTypeId.ZERGLING)
            if not u._proto.orders and u.tag not in self._used
        ]
        if not free:
            self.results.notes.append(f"no idle zergling for {ability} {how}")
            return
        ling = min(free, key=lambda u: u.tag)
        self._used.add(ling.tag)
        trial = Trial(
            ability=ability,
            name=ability_name(ability),
            how=how,
            tag=ling.tag,
            sent_s=round(bot.time, 2),
            bank_before=(bot.minerals, bot.vespene),
        )
        if how == "raw":
            # the way the synthetic human sends it: one ActionRawUnitCommand, the answer kept
            cmd = raw_pb.ActionRawUnitCommand(ability_id=ability, unit_tags=[ling.tag])
            action = sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))
            res = await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
            trial.answer = [ActionResult(x).name for x in res.action.result]
        else:
            # burnysc2's own path (the human's hand, not the copilot's: rule 4 exception)
            command = UnitCommand(AbilityId(ability), ling)
            answers = await bot.client.actions([command], return_successes=True)
            trial.answer = [a.name for a in answers]
        self.results.trials.append(trial)
        self._current = trial

    def _watch(self, bot: CopilotBot) -> None:
        trial = self._current
        if trial is None:
            return
        t = round(bot.time, 2)
        if trial.bank_after is None and t > trial.sent_s:
            trial.bank_after = (bot.minerals, bot.vespene)
        for e in bot.state.action_errors:
            trial.errors.append(
                {
                    "t": t,
                    "ability": e.ability_id,
                    "tag": e.unit_tag,
                    "result": ActionResult(e.result).name,
                }
            )
        unit = bot.all_own_units.find_by_tag(trial.tag)
        state = (
            {"type": unit.type_id.name, "orders": [o.ability_id for o in unit._proto.orders]}
            if unit is not None
            else {"type": "", "orders": []}
        )
        last = trial.seen[-1] if trial.seen else None
        if last is None or (last["type"], last["orders"]) != (state["type"], state["orders"]):
            trial.seen.append({"t": t, **state})

    def _close(self, bot: CopilotBot, trial: Trial) -> None:
        unit = bot.all_own_units.find_by_tag(trial.tag)
        trial.became = unit.type_id.name if unit is not None else ""
        trial.baneling = trial.became == "BANELING" or any(
            s["type"] in ("BANELING", "BANELINGCOCOON") for s in trial.seen
        )

    def _finish(self, bot: CopilotBot) -> None:
        r = self.results
        if self._current is not None:
            self._close(bot, self._current)
        r.banelings_end = len(bot.units(UnitTypeId.BANELING))
        r.cocoons_end = len(bot.all_own_units(UnitTypeId.BANELINGCOCOON))
        r.works = [f"{x.ability} {x.name} ({x.how})" for x in r.trials if x.baneling]
        cost = r.data.get("morph_cost") or r.data["burnysc2_cost"]
        for x in r.trials:
            if x.baneling and x.bank_after is not None:
                spent = [x.bank_before[0] - x.bank_after[0], x.bank_before[1] - x.bank_after[1]]
                r.data[f"spent_{x.ability}_{x.how}"] = spent
                # the drones still mine: a step's income may come in with it (no gas income)
                r.cost_ok = r.cost_ok or (
                    cost[0] - 10 <= spent[0] <= cost[0] and spent[1] == cost[1]
                )
        helper = baneling_morph(bot).value
        r.helper_ok = any(x.baneling and x.ability == helper for x in r.trials)
        self.finished = True
        bot.telemetry.emit("baneling_morph_results", **asdict(r))

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = bool(r.works) and r.cost_ok and r.helper_ok
        return {"scenario": "baneling_morph", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
    }
    scenario = BanelingMorphScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-baneling_morph",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[baneling_morph] result")
    for key, value in results.items():
        if key == "trials":
            for x in value:
                print(f"  trial: {x}")
            continue
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
