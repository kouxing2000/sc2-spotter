"""zerg_morphs: the raw command for each Zerg morph in this SC2 (rule 3), the baneling's too
(4124, not the game data's 80 or burnysc2's 4121: Z26; it replaced scenario baneling_morph).
An investigation, not a regression test (docs/test-audit.md). On Simple64,
unattended, not realtime, the copilot's assists off (the bank is the scenario's); about 40 s.

  setup   by debug, only what each morph needs: a zergling (baneling nest), a roach (roach
          warren), a hydralisk (lurker den), an overlord (a lair: debug at the natural), a
          corruptor (greater spire), the main hatchery (spawning pool) to a lair, the
          natural's lair (infestation pit) to a hive; overlords for the supply; 5000 / 5000
  look    for each morph: the game data's creation ability of the unit made (id, name,
          available), what SC2 lists for the source unit (the available-abilities query, raw
          ids with their game-data names) and the listed one named for the morph
  try     one morph a step, each on its own source unit: the game data's id first, then the
          listed one, then burnysc2's (TRAIN_INFO), each as one raw command (one tag, no
          target), until SC2 answers Success (a refused command leaves the unit as it was).
          The bank the step after (minerals within a step's mining; no gas income); then the
          unit watched by its tag: its type and orders, until it is the morph's unit type
  end     every morph done, or END_S

PASS when every morph was made with the id the source unit lists. The table goes into
docs/races/zerg.md (Z27) for the coach's GameFacts (copilot/coach/facts.py).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from sc2.data import ActionResult
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2, Point3

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.trials import quiet
from scenarios.zerg_common import MICRO_OFF, PLAIN, ability_name, natural

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

SETUP_S = 1.0
TRY_S = 3.0  # the units, buildings and money are there by then
END_S = 110.0  # a hive is 71 s
MINED_SLACK = 10  # minerals a step's mining may add to the bank


@dataclass(frozen=True)
class Morph:
    made: str  # the unit type it makes
    source: str  # the unit type it morphs
    key: str  # in the listed ability's game-data name (link or button, no spaces, lower case)


MORPHS = (
    Morph("BANELING", "ZERGLING", "baneling"),
    Morph("RAVAGER", "ROACH", "ravager"),
    Morph("LURKERMP", "HYDRALISK", "lurker"),
    Morph("OVERSEER", "OVERLORD", "overseer"),
    Morph("BROODLORD", "CORRUPTOR", "broodlord"),
    Morph("LAIR", "HATCHERY", "lair"),
    Morph("HIVE", "LAIR", "hive"),
)


@dataclass
class Row:
    made: str
    source: str
    tag: int = 0
    listed_creation: str = ""  # the game data's creation ability: "id name (link, available)"
    listed_by_sc2: list[str] = field(default_factory=list)  # the source's non-plain abilities
    named: str = ""  # the listed one named for the morph: "id link_name"
    burnysc2: str = ""  # TRAIN_INFO's id
    tries: list[dict[str, Any]] = field(default_factory=list)  # id, name, SC2's answer
    works: int | None = None  # the id SC2 took
    works_name: str = ""  # its game-data link name
    sent_s: float | None = None
    bank_before: tuple[int, int] = (0, 0)
    spent: list[int] | None = None  # [minerals, gas] the step after
    made_cost: list[float] = field(default_factory=list)  # game data: minerals, gas, time s
    source_cost: list[float] = field(default_factory=list)  # game data: minerals, gas
    ability_cost: list[int] = field(default_factory=list)  # game data's, of the id that works
    burnysc2_cost: list[int] = field(default_factory=list)  # bot.calculate_cost(made)
    seen: list[dict[str, Any]] = field(default_factory=list)  # the unit: type, orders
    done_s: float | None = None  # it is the made type
    took_s: float | None = None
    ok: bool = False


@dataclass
class Results:
    rows: list[Row] = field(default_factory=list)
    table: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def link(bot: CopilotBot, raw: int) -> str:
    a = bot.game_data.abilities.get(raw)
    return a._proto.link_name if a is not None else "?"


class ZergMorphsScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self._setup = False
        self._looked = False
        self._queue: list[Row] = []
        self._waiting: Row | None = None  # sent last step: its bank this step

    async def on_start(self, bot: CopilotBot) -> None:
        # the copilot stays out of it: its macro would spend the bank, its micro move the units
        quiet(bot, micro_off=MICRO_OFF)
        bot.telemetry.emit("scenario_start", scenario="zerg_morphs")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if not self._setup:
            if t >= SETUP_S:
                await self._create(bot)
            return
        if not self._looked:
            if t >= TRY_S:
                await self._look(bot)
            return
        if self._waiting is not None:
            row = self._waiting
            row.spent = [row.bank_before[0] - bot.minerals, row.bank_before[1] - bot.vespene]
            self._waiting = None
        self._watch(bot)
        if self._queue:
            await self._try(bot, self._queue.pop(0))
        rows = self.results.rows
        done = (
            not self._queue
            and self._waiting is None
            and all(r.done_s is not None or r.works is None for r in rows)
        )
        if done or t >= END_S:
            self._finish()
            await bot.client.leave()

    async def _create(self, bot: CopilotBot) -> None:
        start, center = bot.start_location, bot.game_info.map_center
        me = player(bot.player_id)
        units: list[tuple[UnitTypeId, int, Point2 | Point3, Literal[1, 2]]] = []
        for i, kind in enumerate(
            (
                UnitTypeId.SPAWNINGPOOL,
                UnitTypeId.BANELINGNEST,
                UnitTypeId.ROACHWARREN,
                UnitTypeId.LURKERDENMP,
                UnitTypeId.GREATERSPIRE,
                UnitTypeId.INFESTATIONPIT,
            )
        ):
            near = start.towards(center, -7).offset(Point2(((i % 3 - 1) * 4, (i // 3) * 4 - 2)))
            spot = await bot.find_placement(kind, near=near, max_distance=10)
            units.append((kind, 1, spot or near, me))
        here = start.towards(center, 5)
        units += [
            (UnitTypeId.LAIR, 1, natural(bot), me),  # the overseer's, then the hive's
            (UnitTypeId.ZERGLING, 1, here, me),
            (UnitTypeId.ROACH, 1, here, me),
            (UnitTypeId.HYDRALISK, 1, here, me),
            (UnitTypeId.CORRUPTOR, 1, here, me),
            (UnitTypeId.OVERLORD, 4, start, me),  # supply: the morphs need up to 2 more each
        ]
        await bot.client.debug_create_unit(units)
        await bot.client.debug_all_resources()
        self._setup = True

    def _source(self, bot: CopilotBot, m: Morph, used: set[int]) -> Any:
        kind = UnitTypeId[m.source]
        pool = [u for u in bot.all_own_units if u.type_id == kind and u.tag not in used]
        if kind == UnitTypeId.HATCHERY:
            pool = [u for u in pool if u.is_ready]
        return min(pool, key=lambda u: u.tag) if pool else None

    async def _look(self, bot: CopilotBot) -> None:
        from s2clientprotocol import query_pb2 as query_pb

        self._looked = True
        used: set[int] = set()
        rows: list[Row] = []
        for m in MORPHS:
            row = Row(made=m.made, source=m.source)
            unit = bot.game_data.units.get(UnitTypeId[m.made].value)
            source = bot.game_data.units.get(UnitTypeId[m.source].value)
            made = unit.creation_ability if unit is not None else None
            if made is not None:
                row.listed_creation = (
                    f"{made.exact_id.value} {made.exact_id.name} "
                    f"({made._proto.link_name}, available {made._proto.available})"
                )
            if unit is not None:
                c = unit.cost
                row.made_cost = [c.minerals, c.vespene, round((c.time or 0.0) / 22.4, 1)]
            if source is not None:
                row.source_cost = [source.cost.minerals, source.cost.vespene]
            burny = bot.calculate_cost(UnitTypeId[m.made])
            row.burnysc2_cost = [burny.minerals, burny.vespene]
            info = TRAIN_INFO.get(UnitTypeId[m.source], {}).get(UnitTypeId[m.made])
            ability = info.get("ability") if info else None
            if isinstance(ability, AbilityId):
                row.burnysc2 = f"{ability.value} {ability.name} ({link(bot, ability.value)})"
            src = self._source(bot, m, used)
            if src is None:
                self.results.notes.append(f"no {m.source} for {m.made}")
            else:
                used.add(src.tag)
                row.tag = src.tag
            rows.append(row)
        tags = [r.tag for r in rows if r.tag]
        res = await bot.client._execute(
            query=query_pb.RequestQuery(
                abilities=[query_pb.RequestQueryAvailableAbilities(unit_tag=t) for t in tags],
                ignore_resource_requirements=False,
            )
        )
        listed = {b.unit_tag: [a.ability_id for a in b.abilities] for b in res.query.abilities}
        for row, m in zip(rows, MORPHS, strict=True):
            ids = [i for i in listed.get(row.tag, []) if i not in PLAIN]
            row.listed_by_sc2 = [f"{i} {link(bot, i)}" for i in ids]
            for i in ids:
                a = bot.game_data.abilities.get(i)
                names = (a._proto.link_name + a._proto.button_name) if a is not None else ""
                if m.key in names.replace(" ", "").lower():
                    row.named = f"{i} {link(bot, i)}"
                    break
        self.results.rows = rows
        self._queue = [r for r in rows if r.tag]

    async def _try(self, bot: CopilotBot, row: Row) -> None:
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        ids: list[int] = []
        for text in (row.listed_creation, row.named, row.burnysc2):
            raw = int(text.split()[0]) if text else None
            if raw is not None and raw not in ids:
                ids.append(raw)
        row.bank_before = (bot.minerals, bot.vespene)
        row.sent_s = round(bot.time, 2)
        for raw in ids:
            # the synthetic human's way: one ActionRawUnitCommand, SC2's answer kept
            cmd = raw_pb.ActionRawUnitCommand(ability_id=raw, unit_tags=[row.tag])
            action = sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))
            res = await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
            answer = [ActionResult(x).name for x in res.action.result]
            row.tries.append({"id": raw, "name": ability_name(raw), "answer": answer})
            if answer[:1] == ["Success"]:
                row.works, row.works_name = raw, link(bot, raw)
                cost = bot.game_data.calculate_ability_cost(AbilityId(raw))
                row.ability_cost = [cost.minerals, cost.vespene]
                break
        if row.works is not None:
            self._waiting = row

    def _watch(self, bot: CopilotBot) -> None:
        t = round(bot.time, 2)
        for row in self.results.rows:
            if row.works is None or row.done_s is not None or row.sent_s is None:
                continue
            unit = bot.all_own_units.find_by_tag(row.tag)
            state = (
                {"type": unit.type_id.name, "orders": [o.ability_id for o in unit._proto.orders]}
                if unit is not None
                else {"type": "", "orders": []}
            )
            last = row.seen[-1] if row.seen else None
            if last is None or (last["type"], last["orders"]) != (state["type"], state["orders"]):
                row.seen.append({"t": t, **state})
            if state["type"] == row.made:
                row.done_s = t
                row.took_s = round(t - row.sent_s, 1)

    def _finish(self) -> None:
        r = self.results
        for row in r.rows:
            named = int(row.named.split()[0]) if row.named else None
            spent_ok = row.spent is not None and bool(row.ability_cost)
            if spent_ok and row.spent is not None:
                m, g = row.ability_cost
                spent_ok = m - MINED_SLACK <= row.spent[0] <= m and row.spent[1] == g
            row.ok = row.works is not None and row.works == named and row.done_s is not None
            creation = row.listed_creation.split()[0] if row.listed_creation else "-"
            r.table.append(
                f"{row.made} from {row.source}: game data {creation}, listed {row.named or '-'}"
                f", took {row.works} ({row.works_name}); spent {row.spent} (ability "
                f"{row.ability_cost}: {'ok' if spent_ok else 'differs'}; units {row.made_cost[:2]}"
                f" - {row.source_cost}, burnysc2 {row.burnysc2_cost}); {row.took_s} s (data "
                f"{row.made_cost[2:] or '-'})"
            )
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = bool(r.rows) and all(x.ok for x in r.rows)
        return {"scenario": "zerg_morphs", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    }
    scenario = ZergMorphsScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-zerg_morphs",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_morphs] result")
    for line in results["table"]:
        print(f"  {line}")
    for row in results["rows"]:
        print(f"  row: {row}")
    for key in ("notes", "verdict", "game_error"):
        print(f"  {key}: {results[key]}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
