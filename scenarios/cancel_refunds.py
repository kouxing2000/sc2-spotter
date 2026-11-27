"""cancel_refunds: what SC2 5.0.17 gives back for each cancel, and what a destroyed building's
work loses (rule 3, before auto_cancel decides anything; Steven, 2026-11-25: "我在想, 我们有没有
一种可以帮助取消的? 比如说马上被打爆了, Copilot 可以做吗"). An investigation, not a regression
test (docs/test-audit.md). `--race` zerg (default), terran, protoss; about 40 s each.

Setup (debug): 5000 / 5000, the starting workers killed (no income: the bank moves only by the
cases), a few idle workers, the tech each case needs, the copilot's assists off. Then one case
after another:

  cancel     start it, wait until it runs (WAIT_S), read the target's available abilities (raw
             ids, their game-data names), send the listed cancels one by one (one raw command,
             no target) until SC2 answers Success; the bank REFUND_S later: the refund, against
             the item's cost (burnysc2's calculate_cost); a Zerg drone back or not
  destroyed  start it, then kill the building (debug) with the work running: the bank change
             (a refund, or nothing: lost)

The report: one row a case (what, cancel id, refund minerals / gas, share of the cost, notes).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.data import ActionResult
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import ability_name, baneling_morph

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

WAIT_S = 2.0  # the work runs this long before the cancel (or the kill)
REFUND_S = 0.5  # the bank is read this long after
TIMEOUT_S = 25.0  # a case whose work never starts
END_S = 240.0
WORKERS = 4
ASSISTS_OFF: dict[str, Any] = {
    "macro": {
        k: {"mode": "off"}
        for k in ("auto_worker", "auto_supply", "idle_worker", "auto_gas", "auto_repair")
    },
    "races": {
        "zerg": {
            k: {"mode": "off"}
            for k in (
                "auto_inject",
                "auto_queens",
                "auto_creep",
                "auto_transfuse",
                "auto_bile",
            )
        },
        "protoss": {k: {"mode": "off"} for k in ("auto_chrono", "auto_shield")},
    },
    "behaviors": {
        k: {"enabled": False}
        for k in (
            "effect_dodge",
            "baneling_split",
            "low_hp_retreat",
            "blink_back",
            "auto_join",
            "kite",
            "unseen_fire",
        )
    },
    "coach": {"enabled": False},
}
WORKER = {"zerg": UnitTypeId.DRONE, "terran": UnitTypeId.SCV, "protoss": UnitTypeId.PROBE}


@dataclass
class Row:
    name: str
    kind: str  # cancel | destroyed
    item: str  # what was paid for
    cost: list[int] = field(default_factory=list)
    target: int | None = None
    target_type: str = ""
    listed: list[str] = field(default_factory=list)  # the target's abilities: "id name (link)"
    tries: list[dict[str, Any]] = field(default_factory=list)
    cancel: str = ""  # the id SC2 took
    bank_before: list[int] = field(default_factory=list)
    bank_after: list[int] = field(default_factory=list)
    refund: list[int] = field(default_factory=list)
    share: list[float] = field(default_factory=list)  # of the cost, minerals / gas
    workers_before: int = 0
    workers_after: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class Case:
    """One case: `start` begins the work, `find` the target (the unit carrying it) once it
    runs."""

    row: Row
    start: Callable[[CopilotBot], Awaitable[None]]
    find: Callable[[CopilotBot], Unit | None]


@dataclass
class Results:
    race: str = ""
    rows: list[Row] = field(default_factory=list)
    table: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def link(bot: CopilotBot, raw: int) -> str:
    a = bot.game_data.abilities.get(raw)
    return f"{a._proto.link_name}/{a._proto.button_name}" if a is not None else "?"


def ordered(u: Unit, ability: AbilityId | int) -> bool:
    want = ability.value if isinstance(ability, AbilityId) else ability
    return any(o.ability_id == want for o in u._proto.orders)


class CancelRefundsScenario:
    def __init__(self, race: str) -> None:
        self.race = race
        self.results = Results(race=race)
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.cases: list[Case] = []
        self.index = 0
        self.phase = "start"
        self.since = 0.0
        self.measure_at = 0.0
        self.spots: dict[str, Point2] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="cancel_refunds", race=self.race)
        self.human = SyntheticHuman(bot)

    # ------------------------------------------------------------ the cases

    def workers(self, bot: CopilotBot) -> list[Unit]:
        return [u for u in bot.units(WORKER[self.race])]

    def idle_worker(self, bot: CopilotBot) -> Unit | None:
        free = [u for u in self.workers(bot) if not u._proto.orders]
        return free[0] if free else None

    async def spot(self, bot: CopilotBot, kind: UnitTypeId, near: Point2) -> Point2:
        found = await bot.find_placement(kind, near=near, max_distance=14)
        return found if found is not None else near

    def build_case(self, name: str, kind: UnitTypeId, ability: AbilityId) -> Case:
        """A worker builds `kind`; the target: the structure under construction."""
        row = Row(name, "cancel", kind.name)

        async def start(bot: CopilotBot) -> None:
            assert self.human is not None
            worker = self.idle_worker(bot)
            if worker is None:
                row.notes.append("no idle worker")
                return
            at = await self.spot(bot, kind, bot.start_location.towards(bot.game_info.map_center, 8))
            await self.human.order([worker.tag], ability, at)

        def find(bot: CopilotBot) -> Unit | None:
            done = [s for s in bot.structures(kind) if 0.0 < s.build_progress < 1.0]
            return done[0] if done else None

        return Case(row, start, find)

    def order_case(
        self,
        name: str,
        kind: str,
        maker: UnitTypeId,
        ability: AbilityId | int,
        item: str,
        tags: Callable[[CopilotBot], list[int]] | None = None,
    ) -> Case:
        """`maker` (a finished one) gets `ability`; the target: the unit carrying the order (or,
        for a morph that changes the unit's type, the same tag)."""
        row = Row(name, kind, item)
        sent: list[int] = []

        async def start(bot: CopilotBot) -> None:
            assert self.human is not None
            units = tags(bot) if tags is not None else []
            if not units:
                pool = [u for u in bot.all_own_units if u.type_id == maker and u.is_ready]
                units = [min(pool, key=lambda u: u.tag).tag] if pool else []
            if not units:
                row.notes.append(f"no {maker.name}")
                return
            sent[:] = units
            raw = ability if isinstance(ability, AbilityId) else AbilityId(ability)
            await self.human.order(units, raw)

        def find(bot: CopilotBot) -> Unit | None:
            for tag in sent:
                u = bot.all_own_units.find_by_tag(tag)
                if u is not None and (ordered(u, ability) or u.type_id != maker):
                    return u
            merged = [u for u in bot.units(UnitTypeId.ARCHON) if not u.is_ready]
            return merged[0] if merged and maker == UnitTypeId.HIGHTEMPLAR else None

        return Case(row, start, find)

    def make_cases(self, bot: CopilotBot) -> list[Case]:
        r = self.race
        if r == "zerg":
            return [
                self.build_case(
                    "evolution chamber building", UnitTypeId.EVOLUTIONCHAMBER,
                    AbilityId.ZERGBUILD_EVOLUTIONCHAMBER,
                ),
                self.order_case(
                    "ling speed research", "cancel", UnitTypeId.SPAWNINGPOOL,
                    AbilityId.RESEARCH_ZERGLINGMETABOLICBOOST, UpgradeId.ZERGLINGMOVEMENTSPEED.name,
                ),
                self.order_case(
                    "queen in training", "cancel", UnitTypeId.HATCHERY,
                    AbilityId.TRAINQUEEN_QUEEN, UnitTypeId.QUEEN.name,
                ),
                self.order_case(
                    "lair morph", "cancel", UnitTypeId.HATCHERY, AbilityId.UPGRADETOLAIR_LAIR,
                    UnitTypeId.LAIR.name,
                ),
                self.order_case(
                    "baneling cocoon", "cancel", UnitTypeId.ZERGLING, baneling_morph(bot),
                    UnitTypeId.BANELING.name,
                ),
                self.order_case(
                    "ravager cocoon", "cancel", UnitTypeId.ROACH, AbilityId.MORPHTORAVAGER_RAVAGER,
                    UnitTypeId.RAVAGER.name,
                ),
                self.order_case(
                    "ling speed research, pool destroyed", "destroyed", UnitTypeId.SPAWNINGPOOL,
                    AbilityId.RESEARCH_ZERGLINGMETABOLICBOOST, UpgradeId.ZERGLINGMOVEMENTSPEED.name,
                ),
                self._destroyed_build(
                    "evolution chamber building, destroyed", UnitTypeId.EVOLUTIONCHAMBER,
                    AbilityId.ZERGBUILD_EVOLUTIONCHAMBER,
                ),
                self.destroyed(
                    "queen in training, hatchery destroyed", UnitTypeId.HATCHERY,
                    AbilityId.TRAINQUEEN_QUEEN, UnitTypeId.QUEEN.name,
                ),
                self.destroyed(
                    "lair morph, hatchery destroyed", UnitTypeId.HATCHERY,
                    AbilityId.UPGRADETOLAIR_LAIR, UnitTypeId.LAIR.name,
                ),
                self.destroyed(
                    "baneling cocoon destroyed", UnitTypeId.ZERGLING, baneling_morph(bot),
                    UnitTypeId.BANELING.name,
                ),
            ]  # fmt: skip
        if r == "terran":
            return [
                self.build_case(
                    "supply depot building",
                    UnitTypeId.SUPPLYDEPOT,
                    AbilityId.TERRANBUILD_SUPPLYDEPOT,
                ),
                self.order_case(
                    "marine in training", "cancel", UnitTypeId.BARRACKS,
                    AbilityId.BARRACKSTRAIN_MARINE, UnitTypeId.MARINE.name,
                ),
                self.order_case(
                    "infantry weapons 1 research", "cancel", UnitTypeId.ENGINEERINGBAY,
                    AbilityId.ENGINEERINGBAYRESEARCH_TERRANINFANTRYWEAPONSLEVEL1,
                    UpgradeId.TERRANINFANTRYWEAPONSLEVEL1.name,
                ),
                self.order_case(
                    "orbital morph", "cancel", UnitTypeId.COMMANDCENTER,
                    AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND, UnitTypeId.ORBITALCOMMAND.name,
                ),
                self.order_case(
                    "barracks tech lab", "cancel", UnitTypeId.BARRACKS,
                    AbilityId.BUILD_TECHLAB_BARRACKS, UnitTypeId.BARRACKSTECHLAB.name,
                ),
                self.order_case(
                    "infantry weapons 1, engineering bay destroyed", "destroyed",
                    UnitTypeId.ENGINEERINGBAY,
                    AbilityId.ENGINEERINGBAYRESEARCH_TERRANINFANTRYWEAPONSLEVEL1,
                    UpgradeId.TERRANINFANTRYWEAPONSLEVEL1.name,
                ),
                self._destroyed_build(
                    "supply depot building, destroyed", UnitTypeId.SUPPLYDEPOT,
                    AbilityId.TERRANBUILD_SUPPLYDEPOT,
                ),
                self.destroyed(
                    "marine in training, barracks destroyed", UnitTypeId.BARRACKS,
                    AbilityId.BARRACKSTRAIN_MARINE, UnitTypeId.MARINE.name,
                ),
                self.destroyed(
                    "orbital morph, command center destroyed", UnitTypeId.COMMANDCENTER,
                    AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND, UnitTypeId.ORBITALCOMMAND.name,
                ),
            ]  # fmt: skip
        return [
            self.build_case("pylon warping in", UnitTypeId.PYLON, AbilityId.PROTOSSBUILD_PYLON),
            self.order_case(
                "zealot in training", "cancel", UnitTypeId.GATEWAY, AbilityId.GATEWAYTRAIN_ZEALOT,
                UnitTypeId.ZEALOT.name,
            ),
            self.order_case(
                "ground weapons 1 research", "cancel", UnitTypeId.FORGE,
                AbilityId.FORGERESEARCH_PROTOSSGROUNDWEAPONSLEVEL1,
                UpgradeId.PROTOSSGROUNDWEAPONSLEVEL1.name,
            ),
            self.order_case(
                "archon merging", "cancel", UnitTypeId.HIGHTEMPLAR, AbilityId.MORPH_ARCHON,
                UnitTypeId.ARCHON.name,
                tags=lambda bot: [u.tag for u in bot.units(UnitTypeId.HIGHTEMPLAR)][:2],
            ),
            self.order_case(
                "ground weapons 1, forge destroyed", "destroyed", UnitTypeId.FORGE,
                AbilityId.FORGERESEARCH_PROTOSSGROUNDWEAPONSLEVEL1,
                UpgradeId.PROTOSSGROUNDWEAPONSLEVEL1.name,
            ),
            self._destroyed_build(
                "pylon warping in, destroyed", UnitTypeId.PYLON, AbilityId.PROTOSSBUILD_PYLON
            ),
            self.destroyed(
                "zealot in training, gateway destroyed", UnitTypeId.GATEWAY,
                AbilityId.GATEWAYTRAIN_ZEALOT, UnitTypeId.ZEALOT.name,
            ),
        ]  # fmt: skip

    def spare(self, kind: UnitTypeId) -> Callable[[CopilotBot], list[int]]:
        """The newest finished one of `kind` (a spare from the setup), for a destroyed case."""

        def pick(bot: CopilotBot) -> list[int]:
            pool = [u for u in bot.all_own_units if u.type_id == kind and u.is_ready]
            return [max(pool, key=lambda u: u.tag).tag] if pool else []

        return pick

    def destroyed(self, name: str, maker: UnitTypeId, ability: AbilityId | int, item: str) -> Case:
        """`ability` at a spare `maker`, then the target killed with the work running."""
        return self.order_case(name, "destroyed", maker, ability, item, tags=self.spare(maker))

    def _destroyed_build(self, name: str, kind: UnitTypeId, ability: AbilityId) -> Case:
        case = self.build_case(name, kind, ability)
        case.row.kind = "destroyed"
        return case

    # ------------------------------------------------------------ the steps

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            await self._prepare(bot)
            self.phase, self.since = "settle", t
            return
        if self.phase == "settle":
            if t - self.since >= 2.0:
                self.cases = self.make_cases(bot)
                self.phase = "setup"
            return
        if self.index >= len(self.cases) or t >= END_S:
            self._finish()
            await bot.client.leave()
            return
        case = self.cases[self.index]
        row = case.row
        if self.phase == "setup":
            await case.start(bot)
            self.phase, self.since = "wait", t
        elif self.phase == "wait":
            target = case.find(bot)
            if target is not None and row.target is None:
                row.target, row.target_type = target.tag, target.type_id.name
                self.since = t  # it runs from now
            if row.target is not None and t - self.since >= WAIT_S:
                self.phase = "act"
            elif row.target is None and t - self.since >= TIMEOUT_S:
                row.notes.append("the work never showed")
                self._next()
        elif self.phase == "act":
            await self._act(bot, case)
            self.phase, self.measure_at = "measure", t + REFUND_S
        elif self.phase == "measure" and t >= self.measure_at:
            row.bank_after = [bot.minerals, bot.vespene]
            row.refund = [
                row.bank_after[0] - row.bank_before[0],
                row.bank_after[1] - row.bank_before[1],
            ]
            row.share = [
                round(r / c, 3) if c else 0.0 for r, c in zip(row.refund, row.cost, strict=True)
            ]
            row.workers_after = len(self.workers(bot))
            self._next()

    def _next(self) -> None:
        self.index += 1
        self.phase = "setup"

    async def _act(self, bot: CopilotBot, case: Case) -> None:
        from s2clientprotocol import query_pb2 as query_pb
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        row = case.row
        item = row.item
        cost = bot.calculate_cost(
            UpgradeId[item] if item in UpgradeId.__members__ else UnitTypeId[item]
        )
        row.cost = [int(cost.minerals), int(cost.vespene)]
        row.bank_before = [bot.minerals, bot.vespene]
        row.workers_before = len(self.workers(bot))
        tag = row.target
        assert tag is not None
        if row.kind == "destroyed":
            await bot.client.debug_kill_unit([tag])
            return
        res = await bot.client._execute(
            query=query_pb.RequestQuery(
                abilities=[query_pb.RequestQueryAvailableAbilities(unit_tag=tag)],
                ignore_resource_requirements=True,
            )
        )
        ids = [a.ability_id for b in res.query.abilities for a in b.abilities]
        row.listed = [f"{i} {ability_name(i)} ({link(bot, i)})" for i in ids]
        cancels = [i for i in ids if "cancel" in link(bot, i).lower()]
        for raw in [*cancels, 3671, 3659]:  # the listed ones first, then CancelLast, Cancel
            if any(x["id"] == raw for x in row.tries):
                continue
            cmd = raw_pb.ActionRawUnitCommand(ability_id=raw, unit_tags=[tag])
            action = sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))
            answer = await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
            names = [ActionResult(x).name for x in answer.action.result]
            row.tries.append(
                {"id": raw, "name": f"{ability_name(raw)} ({link(bot, raw)})", "answer": names}
            )
            if names[:1] == ["Success"]:
                row.cancel = f"{raw} {ability_name(raw)} ({link(bot, raw)})"
                break

    async def _prepare(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        await bot.client.debug_kill_unit([u.tag for u in self.workers(bot)])
        await bot.client.debug_all_resources()
        start, center = bot.start_location, bot.game_info.map_center
        behind = start.towards(center, -7)
        units: list[tuple[UnitTypeId, int, Point2, Any]] = [
            (WORKER[self.race], WORKERS, start.towards(center, 3), me)
        ]
        if self.race == "zerg":
            for i, kind in enumerate(
                (UnitTypeId.SPAWNINGPOOL, UnitTypeId.BANELINGNEST, UnitTypeId.ROACHWARREN)
            ):
                units.append(
                    (kind, 1, await self.spot(bot, kind, behind.offset(Point2((4 * i - 4, 0)))), me)
                )
            units += [
                (UnitTypeId.ZERGLING, 2, start.towards(center, 5), me),
                (UnitTypeId.ROACH, 1, start.towards(center, 5), me),
                (UnitTypeId.OVERLORD, 3, start, me),
            ]
            for i in range(2):  # spare hatcheries for the destroyed queue and morph
                at = await self.spot(bot, UnitTypeId.HATCHERY, start.towards(center, 14 + 7 * i))
                units.append((UnitTypeId.HATCHERY, 1, at, me))
        elif self.race == "terran":
            for i, kind in enumerate((UnitTypeId.BARRACKS, UnitTypeId.ENGINEERINGBAY)):
                units.append(
                    (kind, 1, await self.spot(bot, kind, behind.offset(Point2((6 * i - 3, 0)))), me)
                )
            units.append(
                (
                    UnitTypeId.SUPPLYDEPOT,
                    2,
                    await self.spot(bot, UnitTypeId.SUPPLYDEPOT, behind.offset(Point2((0, 5)))),
                    me,
                )
            )
            # spares for the destroyed queue and morph (the morph needs the barracks: there)
            spare = await self.spot(bot, UnitTypeId.BARRACKS, start.towards(center, 12))
            units.append((UnitTypeId.BARRACKS, 1, spare, me))
            cc = await self.spot(bot, UnitTypeId.COMMANDCENTER, start.towards(center, 20))
            units.append((UnitTypeId.COMMANDCENTER, 1, cc, me))
        else:
            pylon = await self.spot(bot, UnitTypeId.PYLON, behind)
            units.append((UnitTypeId.PYLON, 1, pylon, me))
            for i, kind in enumerate((UnitTypeId.GATEWAY, UnitTypeId.FORGE)):
                at = pylon.offset(Point2((4 * i - 2, 3)))
                units.append((kind, 1, at, me))
            units.append((UnitTypeId.HIGHTEMPLAR, 2, start.towards(center, 5), me))
            units.append((UnitTypeId.GATEWAY, 1, pylon.offset(Point2((0, -3))), me))  # a spare
        await bot.client.debug_create_unit(units)  # type: ignore[arg-type]

    def _finish(self) -> None:
        r = self.results
        r.rows = [c.row for c in self.cases]
        for row in r.rows:
            back = row.workers_after - row.workers_before
            r.table.append(
                f"{row.name} [{row.kind}]: cost {row.cost}, refund {row.refund} ({row.share}), "
                f"cancel {row.cancel or '-'}, target {row.target_type}, workers {back:+d}"
                + (f", notes {row.notes}" if row.notes else "")
            )
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        done = [x for x in r.rows if x.refund]
        ok = bool(done) and len(done) == len(r.rows)
        return {"scenario": "cancel_refunds", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "zerg"
    changes: dict[str, Any] = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
    }
    scenario = CancelRefundsScenario(race)
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix=f"scenario-cancel_refunds-{race}",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[cancel_refunds] {race}")
    for line in results["table"]:
        print(f"  {line}")
    for row in results["rows"]:
        print(f"  row: {row['name']}: listed {row['listed']} tries {row['tries']}")
    print(f"  verdict: {results['verdict']}  game_error: {results['game_error']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    return 0 if results["verdict"] == "PASS" and not outcome.error else 1
