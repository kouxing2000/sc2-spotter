"""The copilot's 2v2 teammate, T1: player 2 plays its own Protoss game, commanded by the copilot
(docs/2v2-proposal.md; Steven 2026-12-13: "做 B", "队友先用神族", "默认陪练").

The teammate map (copilot/team_maps.py) gives player 1 control of player 2's units and turns
player 2's own AI off. CopilotBot runs `Teammate.step(bot)` every step after the copilot's
pipeline, and `answer(bot)` (placement queries) with the other awaited requests.

What it sees is less than for our own units (spike S10b): positions, health, buffs, build
progress, energy and `is_active` (a building producing), but no orders, no harvester counts,
no money and no supply. So it keeps its own books:
  - money: the teammate map's bank markers (S10m: two units of player 2 whose life is its
    minerals + 1 and gas + 1; left out of everything else); on a map without them the
    estimate of copilot/teammate/bank.py (S10d). Steven's money over teammate.borrow_above
    counts as its own (the map lets it spend his, S10k)
  - supply: the food of its units plus the units it ordered that are not out yet; the cap from
    its finished nexuses and pylons
  - who mines gas: the probes it sent there
  - what it ordered: its own CommandLedger (rule 4), whose lease domain is every unit of player
    2 and nothing else (`owns`). Steven cannot select or command player 2's units (the map's
    deselect trigger, S10h), so no human takes one back: every command naming one of them in
    the observation is the teammate's own echo, and the copilot's snapshot leaves them out
    (SnapshotBuilder.foreign_tags)
  - buildings: placed by a probe at a spot the game's placement query passed with that probe
    as the placing unit (S10i: the query then checks player 2's power)

Decisions: copilot/teammate/plan.py (economy, pure) and copilot/teammate/army.py (ArmyBrain,
shared with the simulated player): defend its bases and Steven's, attack at the enemy base
nearest Steven's army when it is out, retreat when losing, else gather at the rally.

Not in T1: coordination beyond that, guiding Steven, speech (T2-T4), warp gates, upgrades.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from s2clientprotocol import query_pb2
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.compat import raw_request
from copilot.config import Config
from copilot.lease.ledger import CommandLedger, CommandSink
from copilot.lease.models import Command
from copilot.snapshot import ObservedCommand, ObservedError
from copilot.team_maps import GATE_OPEN, LEND_ABOVE, bank_marker
from copilot.teammate import plan as P
from copilot.teammate.army import ArmyBrain, Plan, Seen, army_orders, center
from copilot.teammate.bank import Bank, allowance
from copilot.teams import ALLY, TOWNHALLS, enemy_starts, free_bases

Point = tuple[float, float]
EventSink = Callable[..., None]

FIELD_NEAR = 12.0  # a mineral field this near its nexus is that base's
GEYSER_NEAR = 10.0
STILL = 0.3  # moved less than this since the last look: not moving
IDLE_PROBE_S = 2.0  # a probe still this long, away from minerals and buildings: idle
CHECK_AT_S = 240.0  # gate GT1's look: probes and supply at 4:00
TICK_S = 30.0  # a teammate_tick event this often (its books, for the evidence)
TRANSFER_PAUSE_S = 15.0  # between two moves of probes from base to base
MAX_BUILDS_A_LOOK = 2
# with the bank markers, a placed building's reservation is let go this many loops after it
# shows, so the marker has surely taken its price (it is set once a loop)
RELEASE_AFTER_LOOPS = 2
# the gate (copilot/team_maps.py, S10p): its spending orders go only while the map shows at
# least this many loops left open; a signal not seen open is sent again after this many loops
GATE_MIN_LOOPS = 2
GATE_RESIGNAL_LOOPS = 6
# a base whose nexus spot the game failed this often (placement queries) is left out: the money
# saved for it held every building after it (autotest 2026-12-14: a base on Flat64 failed
# CantBuildTooCloseToResources all game, after Zerg took its natural)
BASE_FAILS = 3
QUERY_EVERY_S = 6.0  # placement spots asked again this often (things get built on them)
ALLY_OUT = 25.0  # Steven's army this far from his town halls is out (ArmyBrain.ally_army)
GAS_TYPES = frozenset({UnitTypeId.ASSIMILATOR, UnitTypeId.ASSIMILATORRICH})
GAS_CARRY = BuffId.CARRYHARVESTABLEVESPENEGEYSERGASPROTOSS

BUILD = {
    "PYLON": AbilityId.PROTOSSBUILD_PYLON,
    "GATEWAY": AbilityId.PROTOSSBUILD_GATEWAY,
    "CYBERNETICSCORE": AbilityId.PROTOSSBUILD_CYBERNETICSCORE,
    "NEXUS": AbilityId.PROTOSSBUILD_NEXUS,
    "ASSIMILATOR": AbilityId.PROTOSSBUILD_ASSIMILATOR,
}
TRAIN = {
    "ZEALOT": AbilityId.GATEWAYTRAIN_ZEALOT,
    "STALKER": AbilityId.GATEWAYTRAIN_STALKER,
}
NEEDS_CORE = frozenset({"STALKER"})
POWERED = frozenset({"GATEWAY", "CYBERNETICSCORE"})  # placed next to a finished pylon
# 3x3 buildings around a pylon (a 2x2 at whole numbers): a one-cell lane left between
GATE_OFFSETS = [
    (3.5, 0.5),
    (-3.5, 0.5),
    (0.5, 3.5),
    (0.5, -3.5),
    (3.5, 3.5),
    (-3.5, 3.5),
    (3.5, -3.5),
    (-3.5, -3.5),
]


@dataclass
class Pending:
    """A building ordered whose probe has not placed it yet (its price is reserved)."""

    item: str
    spot: Point
    builder: int
    t: float
    minerals: int
    gas: int
    opening: int | None = None  # the opening step it was: done again when given up


@dataclass
class Charge:
    """Money taken for an order; given back if the game refuses it."""

    item: str
    minerals: int
    gas: int
    loop: int
    bank_minerals: int  # the estimate when ordered (a NotEnough* refusal corrects it)
    bank_gas: int
    pending: Pending | None = None
    opening: int | None = None  # the opening step it was: done again when refused


@dataclass
class Train:
    """A unit ordered that is not out yet: its supply counts."""

    item: str
    food: int
    loop: int


def _p(u: Any) -> Point:
    return (float(u.position.x), float(u.position.y))


def _gap(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class Teammate:
    def __init__(self, cfg: Config, sink: CommandSink, emit: EventSink | None = None) -> None:
        self.cfg = cfg.teammate
        self._sink_emit: EventSink = emit or (lambda kind, **fields: None)
        self.ledger = CommandLedger(
            sink, self.owns, cfg.lease.ledger_match_loops, on_event=self._ledger_event
        )
        self.bank = Bank()
        self.brain = ArmyBrain(self.cfg.army)
        self.tags: frozenset[int] = frozenset()
        self.inbox: list[ObservedError] = []  # refused on arrival (CopilotBot._do_actions)
        self.opening = 0
        self.pending: list[Pending] = []
        self.charges: dict[tuple[int, int], Charge] = {}
        self.trains: list[Train] = []
        self.gas: dict[int, set[int]] = {}  # assimilator tag -> the probes it sent there
        self.rallied: set[int] = set()
        self.known: set[int] = set()
        self.started = False
        self.next_macro = 0.0
        self.next_army = 0.0
        self.ask: dict[str, tuple[list[Point2], int]] = {}  # item -> (spots to ask, placer)
        self.spots: dict[str, list[Point2]] = {}  # item -> spots the game passed
        self.asked_at: dict[str, float] = {}
        self.plan: Plan | None = None
        self.stats: Counter[str] = Counter()
        self.last_pos: dict[int, Point] = {}
        self.still: dict[int, tuple[Point, float]] = {}
        self.main: Point | None = None  # its first nexus
        self.away: Point = (0.0, 0.0)  # from its main's minerals to the nexus (unit vector)
        self.checked = False
        self.economy: P.Economy | None = None
        self.values: dict[UnitTypeId, float] = {}
        self.carried: dict[int, int] = {}  # probe tag -> minerals in its hands last step
        self.gas_carriers: set[int] = set()
        self.gas_saving = False  # one probe an assimilator (plan.gas_saving)
        self.wait: dict[str, float] = {}  # item -> refused: not ordered again before then
        self.later: list[tuple[int, int, int]] = []  # (loop, minerals, gas) to release then
        self.own: tuple[int, int] = (0, 0)  # its own money left this look (Steven's not in)
        self.own_look: tuple[int, int] = (0, 0)  # ... at the start of the look
        self.mine: list[Any] = []  # its units this step, the bank markers left out
        self.gate: int | None = None  # loops the map lets it spend its money; None: no gate
        self.gate_tag: int | None = None
        self.want_open = False  # it has spending orders waiting for the gate
        self.signaled = -GATE_RESIGNAL_LOOPS  # the loop of its last signal
        self.base_fails: Counter[Point] = Counter()  # nexus spot -> placement queries failed
        self.next_transfer = 0.0
        self.next_tick = TICK_S
        self._loop = 0
        self._step = 0
        self._bot: Any = None

    # ------------------------------------------------------------ the lease domain

    def owns(self, tag: int) -> bool:
        """Its lease domain: every unit of player 2 this step, and only those."""
        return tag in self.tags

    def _emit(self, kind: str, /, **fields: Any) -> None:
        fields.setdefault("loop", self._loop)
        self._sink_emit(kind, **fields)

    def _ledger_event(self, kind: str, /, **fields: Any) -> None:
        if kind in ("command_refused", "command_send_failed", "command_dropped"):
            self.stats[kind] += 1
        self._emit(f"teammate_{kind}", **fields)

    def _issue(self, tag: int, command: Command, why: str) -> bool:
        record = self.ledger.issue(tag, command, self._loop, self._step, behavior=f"teammate:{why}")
        if record is None:
            return False
        self.stats["orders"] += 1
        return True

    # ------------------------------------------------------------ each step

    def step(self, bot: Any) -> None:
        self._bot = bot
        self._loop = int(bot.state.game_loop)
        self._step += 1
        mine, bank, marker_tags = split_bank(bot.all_units)
        self.bank.see_bank(bank.get("minerals"), bank.get("gas"))
        gate = bank.get("gate")
        self.gate = None if gate is None else round(gate / 10)
        self.gate_tag = marker_tags.get("gate")
        if self.want_open and self.gate is not None and self.can_spend:
            self.want_open = False
            self.next_macro = 0.0  # its look now, while the gate is open
        self.mine = mine
        self.tags = frozenset(u.tag for u in mine)
        self._observe(bot, mine)
        # probes seen carrying gas since the last tick: those not on its gas lists were sent
        # by someone else (Steven saw 6/3 on each assimilator, 2026-12-14)
        self.gas_carriers.update(
            u.tag for u in mine if u.type_id == UnitTypeId.PROBE and GAS_CARRY in u.buffs
        )
        if not any(u.is_structure for u in mine):
            return
        t = float(bot.time)
        if t >= self.next_macro:
            self.next_macro = t + self.cfg.every_s
            self._macro(bot, t, mine)
        if t >= self.next_army:
            self.next_army = t + self.cfg.army.every_s
            self._army(bot, t, mine)
        if not self.checked and t >= CHECK_AT_S:
            self.checked = True
            self._emit("teammate_check", **self.summary())
        if t >= self.next_tick:
            self.next_tick = t + TICK_S
            ours = {tag for ts in self.gas.values() for tag in ts}
            self._emit(
                "teammate_tick",
                **self.summary(brief=True),
                gas_listed=len(ours),
                gas_carriers=len(self.gas_carriers),
                gas_not_listed=len(self.gas_carriers - ours),
                # what player 1's UI has selected now (raw is_selected; S9)
                selected={
                    f"{'ours' if u.is_mine else 'ally' if u.alliance == ALLY else 'other'}:"
                    f"{u.type_id.name}": n
                    for u, n in _count_selected(bot.all_units).items()
                },
            )
            self.gas_carriers = set()

    def _observe(self, bot: Any, mine: list[Any]) -> None:
        self.ledger.begin_frame(self._loop)
        for c in bot.state.actions_unit_commands:
            tags = tuple(c.unit_tags)
            if not any(t in self.tags for t in tags):
                continue
            pos = c.target_world_space_pos
            self.ledger.split(
                ObservedCommand(
                    game_loop=c.game_loop,
                    ability_id=c.ability_id,
                    unit_tags=tags,
                    target_point=(pos.x, pos.y) if pos is not None else None,
                    target_tag=c.target_unit_tag or None,
                    queue=c.queue_command,
                )
            )
        errors = list(self.inbox)
        self.inbox.clear()
        for e in bot.state.action_errors:
            if int(e.unit_tag) in self.tags:
                errors.append(_error(e))
        if errors:
            self.ledger.note_errors(errors, self._loop)
            for error in errors:
                self._refused(error)
        # charges the game did not refuse within a few steps were taken
        self.charges = {k: c for k, c in self.charges.items() if self._loop - c.loop <= 16}
        # the dead: a probe killed with minerals in its hands took them along (mined, never
        # returned); a probe inside an assimilator is out of the observation but not dead,
        # so only the game's dead list counts (first game: 130 probes sent to gas)
        dead = set(getattr(bot.state, "dead_units", ()))
        if dead:
            lost = sum(n for tag, n in self.carried.items() if tag in dead)
            if lost:
                self.bank.fix_minerals -= lost
            for ts in self.gas.values():
                ts -= dead
        self.carried = {
            u.tag: (7 if BuffId.CARRYHIGHYIELDMINERALFIELDMINERALS in u.buffs else 5)
            for u in mine
            if u.type_id == UnitTypeId.PROBE
            and (
                BuffId.CARRYMINERALFIELDMINERALS in u.buffs
                or BuffId.CARRYHIGHYIELDMINERALFIELDMINERALS in u.buffs
            )
        }
        if not self.started:
            self.started = True
            self.known = {u.tag for u in mine}
            halls = [u for u in mine if u.type_id == UnitTypeId.NEXUS]
            if halls:
                self.main = _p(halls[0])
                fields = [f for f in bot.mineral_field if _gap(_p(f), self.main) <= FIELD_NEAR]
                if fields:
                    mx = sum(_p(f)[0] for f in fields) / len(fields)
                    my = sum(_p(f)[1] for f in fields) / len(fields)
                    dx, dy = self.main[0] - mx, self.main[1] - my
                    n = math.hypot(dx, dy) or 1.0
                    self.away = (dx / n, dy / n)
        for u in mine:
            if u.tag in self.known:
                continue
            self.known.add(u.tag)
            if u.is_structure:
                self._placed(bot, u)
            else:
                name = u.type_id.name
                done = next((tr for tr in self.trains if tr.item == name), None)
                if done is not None:
                    self.trains.remove(done)
        due = [x for x in self.later if x[0] <= self._loop]
        if due:
            self.later = [x for x in self.later if x[0] > self._loop]
            for _, m, g in due:
                self.bank.release(m, g)
        self._give_up_late(float(bot.time))
        # loops: trains that never showed (killed in production...) stop counting
        self.trains = [tr for tr in self.trains if self._loop - tr.loop < 22.4 * 120]
        halls = [_p(u) for u in mine if u.type_id == UnitTypeId.NEXUS]
        self.bank.see_fields(
            {
                f.tag: int(f.mineral_contents)
                for f in bot.mineral_field
                if not f.is_snapshot and any(_gap(_p(f), h) <= FIELD_NEAR for h in halls)
            }
        )
        self.bank.see_geysers(
            {u.tag: int(u.vespene_contents) for u in mine if u.type_id in GAS_TYPES and u.is_ready}
        )

    @property
    def can_spend(self) -> bool:
        """Its spending orders may go now: the map lets the copilot spend its money for at
        least GATE_MIN_LOOPS more loops, or the map has no gate (S10p)."""
        return self.gate is None or self.gate >= GATE_MIN_LOOPS

    def _gate_open(self) -> bool:
        """can_spend; if not, it asks for the gate (gate_signal) and the order waits."""
        if self.can_spend:
            return True
        self.want_open = True
        return False

    def gate_signal(self) -> int | None:
        """The gate marker's tag when the copilot should signal now (answer sets its life to
        GATE_OPEN): spending orders wait and no signal went out in the last few loops."""
        if not self.want_open or self.gate_tag is None:
            return None
        if self._loop - self.signaled < GATE_RESIGNAL_LOOPS:
            return None
        self.signaled = self._loop
        self.stats["gate_signals"] += 1
        return self.gate_tag

    def _refused(self, error: ObservedError) -> None:
        self.stats[f"refused:{error.result}"] += 1
        charge = self.charges.pop((error.unit_tag, error.ability_id), None)
        if charge is None:
            return
        if charge.pending is not None:
            if charge.pending in self.pending:
                self.pending.remove(charge.pending)
            self.bank.release(charge.minerals, charge.gas)
            self.spots.pop(charge.item, None)  # its spot did not fit: ask again
        else:
            self.bank.refund(charge.minerals, charge.gas)
            done = next((tr for tr in self.trains if tr.item == charge.item), None)
            if done is not None:
                self.trains.remove(done)
        if charge.opening is not None:
            self.opening = min(self.opening, charge.opening)  # that step again
        if error.result == "CantSpend":  # the gate closed before it arrived: open it again
            self.want_open = True
        else:
            # not again at once: the next look would ask the same (a pylon refused 5 times in
            # a second while Steven had spent its money, 2026-12-14)
            self.wait[charge.item] = self._loop / 22.4 + self.cfg.refused_wait_s
        if error.result == "NotEnoughMinerals":
            self.bank.too_high("minerals", charge.minerals, charge.bank_minerals)
        elif error.result == "NotEnoughVespene":
            self.bank.too_high("gas", charge.gas, charge.bank_gas)
        self._emit("teammate_refused", item=charge.item, result=error.result)

    def _placed(self, bot: Any, u: Any) -> None:
        """A new building of player 2: its price leaves the bank (the probe paid it now)."""
        name = u.type_id.name
        cost = bot.calculate_cost(u.type_id)
        spot = _p(u)
        match = next(
            (p for p in self.pending if p.item == name and _gap(p.spot, spot) <= 2.0), None
        )
        if match is None:
            match = next((p for p in self.pending if p.item == name), None)
        if match is not None:
            self.pending.remove(match)
            if self.bank.exact:
                self.later.append((self._loop + RELEASE_AFTER_LOOPS, match.minerals, match.gas))
            else:
                self.bank.release(match.minerals, match.gas)
        self.bank.spend(int(cost.minerals), int(cost.vespene))
        self.stats[f"built:{name}"] += 1
        self._emit("teammate_built", item=name, t=round(float(bot.time), 1))

    # ------------------------------------------------------------ the books

    def _carrying(self, probes: list[Any]) -> tuple[int, int, int]:
        minerals = sum(1 for p in probes if BuffId.CARRYMINERALFIELDMINERALS in p.buffs)
        rich = sum(1 for p in probes if BuffId.CARRYHIGHYIELDMINERALFIELDMINERALS in p.buffs)
        gas = sum(1 for p in probes if BuffId.CARRYHARVESTABLEVESPENEGEYSERGASPROTOSS in p.buffs)
        return minerals, rich, gas

    def money(self, probes: list[Any]) -> tuple[int, int]:
        """(minerals, gas) of its own it can spend now: the bank less the buildings on the
        way."""
        m, rich, g = self._carrying(probes)
        minerals = self.bank.minerals(m, rich) - self.bank.reserved_minerals
        gas = self.bank.gas(g) - self.bank.reserved_gas
        return minerals, gas

    def lent(self, bot: Any) -> tuple[int, int]:
        """(minerals, gas) of Steven's it may spend now (teammate.borrow_above). The map lets it
        only while he has over LEND_ABOVE minerals (its gas too), so a lower borrow_above
        counts as that."""
        above, exact = self.cfg.borrow_above, self.bank.exact
        if above <= 0 or int(bot.minerals) <= LEND_ABOVE:
            return 0, 0
        above = max(above, LEND_ABOVE)
        return (
            allowance(int(bot.minerals), above, exact),
            allowance(int(bot.vespene), above, exact),
        )

    def _economy(self, bot: Any, t: float, mine: list[Any]) -> P.Economy:
        def count(kind: UnitTypeId, ready: bool | None = None) -> int:
            return sum(
                1 for u in mine if u.type_id == kind and (ready is None or u.is_ready == ready)
            )

        def coming(item: str) -> int:
            return sum(1 for p in self.pending if p.item == item)

        probes = [u for u in mine if u.type_id == UnitTypeId.PROBE]
        minerals, gas = self.money(probes)
        self.own = self.own_look = (minerals, gas)
        lent_minerals, lent_gas = self.lent(bot)
        minerals += lent_minerals
        gas += lent_gas
        food = sum(
            int(bot.calculate_supply_cost(u.type_id)) for u in mine if not u.is_structure
        ) + sum(tr.food for tr in self.trains)
        nexus_ready = count(UnitTypeId.NEXUS, True)
        pylon_ready = count(UnitTypeId.PYLON, True)
        cap = min(P.SUPPLY_CAP, P.NEXUS_SUPPLY * nexus_ready + P.PYLON_SUPPLY * pylon_ready)
        gates_ready = count(UnitTypeId.GATEWAY, True)
        gas_all = sum(1 for u in mine if u.type_id in GAS_TYPES) + coming("ASSIMILATOR")
        gas_ready = sum(1 for u in mine if u.type_id in GAS_TYPES and u.is_ready)
        gassers = {tag for ts in self.gas.values() for tag in ts}
        builders = {p.builder for p in self.pending}
        # probes inside an assimilator are out of the observation: the ones on its gas lists
        # not in sight count too (it trained 1-2 too many for each base, 2026-12-14)
        inside = len(gassers - {p.tag for p in probes})
        return P.Economy(
            t=t,
            supply_used=food,
            supply_cap=cap,
            minerals=minerals,
            gas=gas,
            workers=len(probes) + inside + sum(1 for tr in self.trains if tr.item == "PROBE"),
            bases_ready=nexus_ready,
            bases=count(UnitTypeId.NEXUS) + coming("NEXUS"),
            pylons_coming=count(UnitTypeId.PYLON, False) + coming("PYLON"),
            gateways=count(UnitTypeId.GATEWAY) + coming("GATEWAY"),
            cores=count(UnitTypeId.CYBERNETICSCORE) + coming("CYBERNETICSCORE"),
            cores_ready=count(UnitTypeId.CYBERNETICSCORE, True),
            assimilators=gas_all,
            assimilators_ready=gas_ready,
            free_geysers=len(self._free_geysers(bot, mine)),
            producers=nexus_ready + gates_ready,
            mineral_workers=sum(
                1 for p in probes if p.tag not in gassers and p.tag not in builders
            ),
            mineral_room=self.cfg.workers_per_base * nexus_ready,
            bases_started=count(UnitTypeId.NEXUS),
            free_bases=len(self._expansions(bot, mine)),
        )

    def _free_geysers(self, bot: Any, mine: list[Any]) -> list[Any]:
        halls = [_p(u) for u in mine if u.type_id == UnitTypeId.NEXUS]
        taken = [
            _p(u)
            for u in bot.all_units
            if u.type_id in GAS_TYPES
            or (
                u.is_structure
                and u.type_id.name in ("REFINERY", "REFINERYRICH", "EXTRACTOR", "EXTRACTORRICH")
            )
        ]
        taken += [p.spot for p in self.pending if p.item == "ASSIMILATOR"]
        return [
            g
            for g in bot.vespene_geyser
            if any(_gap(_p(g), h) <= GEYSER_NEAR for h in halls)
            and all(_gap(_p(g), s) > 1.0 for s in taken)
        ]

    # ------------------------------------------------------------ macro

    def _macro(self, bot: Any, t: float, mine: list[Any]) -> None:
        e = self._economy(bot, t, mine)
        self.economy = e
        minerals, gas = e.minerals, e.gas
        probes = [u for u in mine if u.type_id == UnitTypeId.PROBE]
        nexuses = [u for u in mine if u.type_id == UnitTypeId.NEXUS and u.is_ready]
        self._rally(bot, nexuses)
        # probes first
        if P.wants_probe(e, self.cfg) and not self._waiting("PROBE", t):
            for nexus in nexuses:
                if minerals < 50 or e.supply_used >= e.supply_cap:
                    break
                if nexus.is_active or (nexus.tag, AbilityId.NEXUSTRAIN_PROBE.value) in self.charges:
                    continue
                if self._train(nexus, "PROBE", AbilityId.NEXUSTRAIN_PROBE, 50, 0, 1, e):
                    minerals -= 50
                    break  # one a look keeps the count right
        # buildings
        if self.opening < len(self.cfg.opening):
            self.opening, item = P.opening_step(self.cfg.opening, self.opening, e)
            wanted = [item] if item else []
            early = e.supply_used < 20 and not P.supply_blocked(e)
            if P.supply_needed(e, self.cfg) and "PYLON" not in wanted and not early:
                wanted.insert(0, "PYLON")  # before the opening's own pylon: no supply block
        else:
            wanted = P.after_opening(e, self.cfg)
        built = 0
        for item in wanted:
            if built >= MAX_BUILDS_A_LOOK:
                break
            if item == "PYLON" and e.pylons_coming > (1 if e.supply_cap >= 60 else 0):
                continue
            cost = bot.calculate_cost(UnitTypeId[item])
            if minerals < cost.minerals or gas < cost.vespene or self._waiting(item, t):
                minerals -= cost.minerals  # saved for it: nothing cheaper jumps the queue
                break
            step = self.opening if item == self._opening_item() else None
            if not self._build(
                bot, item, mine, probes, int(cost.minerals), int(cost.vespene), step
            ):
                # no spot or probe for it yet: its money stays saved too (the gateways spent
                # the nexus' 400 while its spot was asked for, 2026-12-14)
                minerals -= int(cost.minerals)
                gas -= int(cost.vespene)
                break
            minerals -= int(cost.minerals)
            gas -= int(cost.vespene)
            built += 1
            if step is not None:
                self.opening += 1
        # gateway units with what is left
        gates = [u for u in mine if u.type_id == UnitTypeId.GATEWAY and u.is_ready]
        core = e.cores_ready > 0
        have = Counter(u.type_id.name for u in mine if u.type_id.name in TRAIN)
        for tr in self.trains:
            if tr.item in TRAIN:
                have[tr.item] += 1
        for gate in gates:
            if gate.is_active or any(k[0] == gate.tag for k in self.charges):
                continue
            free = e.supply_cap - e.supply_used
            allowed, affordable = {}, {}
            for name in TRAIN:
                c = bot.calculate_cost(UnitTypeId[name])
                allowed[name] = free >= bot.calculate_supply_cost(UnitTypeId[name]) and (
                    core or name not in NEEDS_CORE
                )
                affordable[name] = (
                    minerals >= c.minerals and gas >= c.vespene and not self._waiting(name, t)
                )
            counts = {k: float(v) for k, v in have.items()}
            choice = P.unit_choice(self.cfg.army_mix, counts, allowed, affordable)
            if choice is None:
                break
            c = bot.calculate_cost(UnitTypeId[choice])
            food = int(bot.calculate_supply_cost(UnitTypeId[choice]))
            if self._train(gate, choice, TRAIN[choice], int(c.minerals), int(c.vespene), food, e):
                minerals -= int(c.minerals)
                gas -= int(c.vespene)
                e = replace(e, supply_used=e.supply_used + food)
                have[choice] += 1
        self._workers(bot, t, mine, probes, nexuses, e)
        if self.cfg.chrono:
            self._chrono(mine, nexuses, e)

    def _give_up_late(self, t: float) -> None:
        """A building not seen build_timeout_s after its order is given up: its money back,
        and an opening step done again. (The order can fail with no refusal seen: S10r, its
        first pylon's money taken by an order of Steven's in the gate's window, and the
        opening, past that step, waited at 15/15 supply all game.)"""
        for p in list(self.pending):
            if t - p.t > self.cfg.build_timeout_s:
                self.pending.remove(p)
                self.bank.release(p.minerals, p.gas)
                if p.opening is not None:
                    self.opening = min(self.opening, p.opening)
                self.stats["build_given_up"] += 1
                self._emit("teammate_build_given_up", item=p.item, spot=p.spot)

    def _waiting(self, item: str, t: float) -> bool:
        """Refused not long ago (teammate.refused_wait_s)."""
        return t < self.wait.get(item, 0.0)

    def _pay(self, item: str, minerals: int, gas: int) -> None:
        """Its own money this look less this order's price; what that does not cover the game
        takes from Steven's bank (teammate.borrow_above, S10k)."""
        own_m, own_g = self.own
        borrowed_m = max(0, minerals - max(0, own_m))
        borrowed_g = max(0, gas - max(0, own_g))
        self.own = (own_m - minerals, own_g - gas)
        if borrowed_m or borrowed_g:
            self.stats["borrowed_minerals"] += borrowed_m
            self.stats["borrowed_gas"] += borrowed_g
            self._emit("teammate_borrowed", item=item, minerals=borrowed_m, gas=borrowed_g)

    def _opening_item(self) -> str | None:
        if self.opening < len(self.cfg.opening):
            return self.cfg.opening[self.opening].item
        return None

    def _train(
        self,
        maker: Any,
        item: str,
        ability: AbilityId,
        minerals: int,
        gas: int,
        food: int,
        e: P.Economy,
    ) -> bool:
        if not self._gate_open():
            return False
        if not self._issue(maker.tag, Command(ability.value), f"train:{item}"):
            return False
        self._pay(item, minerals, gas)
        self.bank.spend(minerals, gas)
        self.charges[(maker.tag, ability.value)] = Charge(
            item, minerals, gas, self._loop, e.minerals, e.gas
        )
        self.trains.append(Train(item, food, self._loop))
        self.stats[f"trained:{item}"] += 1
        return True

    def _build(
        self,
        bot: Any,
        item: str,
        mine: list[Any],
        probes: list[Any],
        minerals: int,
        gas: int,
        opening: int | None = None,
    ) -> bool:
        target_tag: int | None = None
        spot: Point2 | None
        if item == "ASSIMILATOR":
            geysers = self._free_geysers(bot, mine)
            if not geysers or self.main is None:
                return False
            main = Point2(self.main)
            geyser = min(geysers, key=lambda g: g.position.distance_to(main))
            target_tag, spot = geyser.tag, geyser.position
        else:
            spot = self._spot(bot, item, mine, probes)
        if spot is None:
            return False
        builder = self._builder(probes, spot)
        if builder is None or not self._gate_open():
            return False
        ability = BUILD[item].value
        command = (
            Command(ability, target_tag=target_tag)
            if target_tag is not None
            else Command(ability, target_point=(float(spot.x), float(spot.y)))
        )
        if not self._issue(builder.tag, command, f"build:{item}"):
            return False
        field = self._field_near(bot, builder)
        if field is not None:  # back to mining after placing it (shift)
            self._issue(
                builder.tag, Command(AbilityId.SMART.value, target_tag=field, queue=True), "back"
            )
        pending = Pending(
            item,
            (float(spot.x), float(spot.y)),
            builder.tag,
            float(bot.time),
            minerals,
            gas,
            opening,
        )
        self._pay(item, minerals, gas)
        self.pending.append(pending)
        self.bank.reserve(minerals, gas)
        bank = self.economy
        self.charges[(builder.tag, ability)] = Charge(
            item,
            minerals,
            gas,
            self._loop,
            bank.minerals if bank else minerals,
            bank.gas if bank else gas,
            pending,
            opening,
        )
        for ts in self.gas.values():
            ts.discard(builder.tag)
        if item in self.spots:
            self.spots[item] = [s for s in self.spots[item] if s.distance_to(spot) > 3.0]
        for other in ("GATEWAY", "CYBERNETICSCORE", "PYLON"):
            if other != item and other in self.spots:
                near = 3.5 if item != "PYLON" and other != "PYLON" else 2.5
                self.spots[other] = [s for s in self.spots[other] if s.distance_to(spot) > near]
        self._emit("teammate_build", item=item, spot=pending.spot, t=round(float(bot.time), 1))
        return True

    def _builder(self, probes: list[Any], spot: Point2) -> Any | None:
        gassers = {tag for ts in self.gas.values() for tag in ts}
        busy = {p.builder for p in self.pending}
        free = [p for p in probes if p.tag not in gassers and p.tag not in busy]
        if not free:
            return None
        return min(
            free,
            key=lambda p: (
                p.position.distance_to(spot)
                + (3.0 if BuffId.CARRYMINERALFIELDMINERALS in p.buffs else 0.0)
            ),
        )

    def _field_near(self, bot: Any, unit: Any) -> int | None:
        halls = [
            u
            for u in bot.all_units
            if u.alliance == ALLY and u.type_id == UnitTypeId.NEXUS and u.is_ready
        ]
        if not halls:
            return None
        hall = min(halls, key=lambda h: h.position.distance_to(unit.position))
        fields = [
            f for f in bot.mineral_field if f.position.distance_to(hall.position) <= FIELD_NEAR
        ]
        if not fields:
            return None
        return int(min(fields, key=lambda f: f.position.distance_to(hall.position)).tag)

    # ------------------------------------------------------------ placement

    def _spot(self, bot: Any, item: str, mine: list[Any], probes: list[Any]) -> Point2 | None:
        """A spot the game passed for `item`, else None (and the spots to ask are queued for
        `answer`, with a probe as the placing unit: S10i)."""
        ok = self.spots.get(item) or []
        if ok:
            return ok[0]
        t = float(bot.time)
        if t - self.asked_at.get(item, -1e9) < QUERY_EVERY_S and item in self.spots:
            return None
        placer = next((p for p in probes), None)
        if placer is None:
            return None
        spots = self._candidates(bot, item, mine)
        if spots:
            self.ask[item] = (spots, placer.tag)
        return None

    def _candidates(self, bot: Any, item: str, mine: list[Any]) -> list[Point2]:
        if self.main is None:
            return []
        main = Point2(self.main)
        if item == "NEXUS":
            return self._expansions(bot, mine)[:3]
        if item in POWERED:
            pylons = [u for u in mine if u.type_id == UnitTypeId.PYLON and u.is_ready]
            pylons.sort(key=lambda u: u.position.distance_to(main))
            out = []
            for pylon in pylons:
                for dx, dy in GATE_OFFSETS:
                    s = Point2((pylon.position.x + dx, pylon.position.y + dy))
                    if self._clear_of_minerals(s, 6.0):
                        out.append(s)
            return out[:24]
        # pylons: rings around the main nexus, away from its minerals, spread out
        others = [_p(u) for u in mine if u.type_id == UnitTypeId.PYLON]
        others += [p.spot for p in self.pending if p.item == "PYLON"]
        out = []
        for r in (7.0, 9.0, 11.0, 13.0):
            for k in range(12):
                a = 2 * math.pi * k / 12
                s = Point2((round(main.x + r * math.cos(a)), round(main.y + r * math.sin(a))))
                if not self._clear_of_minerals(s, 5.0):
                    continue
                if any(_gap((s.x, s.y), o) < 5.0 for o in others):
                    continue
                out.append(s)
        center = bot.game_info.map_center
        out.sort(key=lambda s: s.distance_to(main) + 0.15 * s.distance_to(center))
        return out[:24]

    def _clear_of_minerals(self, s: Point2, keep: float) -> bool:
        """Not between its main nexus and the minerals (`keep`: at least this far from the
        nexus on the minerals' side)."""
        if self.main is None:
            return True
        dx, dy = s.x - self.main[0], s.y - self.main[1]
        along = dx * self.away[0] + dy * self.away[1]
        return along > -2.0 or math.hypot(dx, dy) > keep + 6.0

    def _expansions(self, bot: Any, mine: list[Any]) -> list[Point2]:
        if self.main is None:
            return []
        expansions = [(p.x, p.y) for p in getattr(bot, "expansion_locations_list", [])]
        taken = [_p(u) for u in bot.all_units if u.is_structure and u.type_id.name in TOWNHALLS]
        taken += [p.spot for p in self.pending if p.item == "NEXUS"]
        # not Steven's bases either: nearer its own main than his start and the enemies'
        enemies = [(p.x, p.y) for p in enemy_starts(bot)]
        steven = (bot.start_location.x, bot.start_location.y)
        expansions = [e for e in expansions if self.base_fails[e] < BASE_FAILS]
        free = free_bases(expansions, taken, self.main, [*enemies, steven])
        if not free:
            # then one nearer Steven's start than its own, if nobody holds it: on Flat64 the
            # bases between two corners can all be nearer someone else (Steven's second
            # game, 2026-12-14: it never expanded)
            free = free_bases(expansions, taken, self.main, enemies)
        return [Point2(p) for p in free]

    async def answer(self, bot: Any) -> None:
        """The placement queries `step` queued: one request, every spot asked. (Not a money
        check: the query weighs player 1's bank, not player 2's: a try on 2026-12-13 raised the
        estimate 77 times to what player 1 had, and the game refused 197 orders.)"""
        gate = self.gate_signal()
        if gate is not None:  # the map opens the gate a loop later (S10p)
            await bot.client.debug_set_unit_value([gate], 2, float(GATE_OPEN))
        t = float(bot.time)
        if not self.ask:  # (placement queries work with the gate closed: autotest 2026-12-14)
            return
        asks, self.ask = self.ask, {}
        placements = []
        order: list[tuple[str, Point2]] = []
        for item, (spots, placer) in asks.items():
            for s in spots:
                q = query_pb2.RequestQueryBuildingPlacement(ability_id=BUILD[item].value)
                q.target_pos.x, q.target_pos.y = float(s.x), float(s.y)
                q.placing_unit_tag = placer
                placements.append(q)
                order.append((item, s))
        result = await raw_request(
            bot.client,
            query=query_pb2.RequestQuery(placements=placements, ignore_resource_requirements=True),
        )
        passed: dict[str, list[Point2]] = {item: [] for item in asks}
        for (item, s), r in zip(order, result.query.placements, strict=False):
            self.stats[f"placement:{r.result}"] += 1
            if r.result == 1:  # ActionResult.Success
                passed[item].append(s)
            elif item == "NEXUS":
                spot = (float(s.x), float(s.y))
                self.base_fails[spot] += 1
                if self.base_fails[spot] == BASE_FAILS:
                    self.stats["bases_left_out"] += 1
                    self._emit("teammate_base_left_out", spot=spot, result=int(r.result))
        for item, ok in passed.items():
            self.spots[item] = ok
            self.asked_at[item] = t
        self.stats["queries"] += 1

    # ------------------------------------------------------------ workers

    def _rally(self, bot: Any, nexuses: list[Any]) -> None:
        for nexus in nexuses:
            if nexus.tag in self.rallied:
                continue
            field = self._field_near(bot, nexus)
            if field is None:
                continue
            if self._issue(
                nexus.tag, Command(AbilityId.RALLY_WORKERS.value, target_tag=field), "rally"
            ):
                self.rallied.add(nexus.tag)

    def _workers(
        self,
        bot: Any,
        t: float,
        mine: list[Any],
        probes: list[Any],
        nexuses: list[Any],
        e: P.Economy,
    ) -> None:
        alive = {p.tag for p in probes}
        assimilators = {u.tag: u for u in mine if u.type_id in GAS_TYPES and u.is_ready}
        for tag in list(self.gas):
            if tag not in assimilators:
                del self.gas[tag]
        busy = {p.builder for p in self.pending}
        gassers = {tag for ts in self.gas.values() for tag in ts}
        miners = [p for p in probes if p.tag not in gassers and p.tag not in busy]
        # gas: workers_per_gas each finished assimilator (one while gas piles up); its own
        # gas, not Steven's it may spend
        self.gas_saving = P.gas_saving(self.own_look[1], self.gas_saving)
        per_gas = P.gas_workers(self.cfg.workers_per_gas, self.gas_saving)
        field_tag = self._field_near(bot, nexuses[0]) if nexuses else None
        for tag in assimilators:
            have = self.gas.setdefault(tag, set())
            # back to minerals, one in sight (inside the assimilator it takes no orders)
            seen = [tag for tag in have if tag in self.tags]
            while len(have) > per_gas and seen and field_tag is not None:
                extra = seen.pop()
                back = Command(AbilityId.HARVEST_GATHER_PROBE.value, target_tag=field_tag)
                if self._issue(extra, back, "gas_off"):
                    have.discard(extra)
        for tag, a in assimilators.items():
            have = self.gas.setdefault(tag, set())
            while len(have) < per_gas and len(miners) > 8:
                # one with empty hands: minerals in hand are dropped at the assimilator (the
                # estimate drifted over by them, and an expansion was refused: 2026-12-13)
                probe = min(
                    miners,
                    key=lambda p: (
                        p.position.distance_to(a.position)
                        + (20.0 if p.tag in self.carried else 0.0)
                    ),
                )
                gather = Command(AbilityId.HARVEST_GATHER_PROBE.value, target_tag=a.tag)
                if not self._issue(probe.tag, gather, "gas"):
                    break
                self.bank.fix_minerals -= self.carried.get(probe.tag, 0)
                have.add(probe.tag)
                miners.remove(probe)
        # balance the bases: the nexus with more than workers_per_base gives to the one with
        # fewer (a new nexus); then a pause, as the probes walking over count at neither
        # (a simulated game moved 64, back and forth)
        if len(nexuses) >= 2 and t >= self.next_transfer:
            self.next_transfer = t + TRANSFER_PAUSE_S
            near = {
                n.tag: [p for p in miners if p.position.distance_to(n.position) <= FIELD_NEAR]
                for n in nexuses
            }
            most = max(nexuses, key=lambda n: len(near[n.tag]))
            least = min(nexuses, key=lambda n: len(near[n.tag]))
            over = len(near[most.tag]) - self.cfg.workers_per_base
            under = self.cfg.workers_per_base - len(near[least.tag])
            moved = 0
            field = self._field_near(bot, least)
            if field is not None and over > 0 and under > 2:
                for probe in near[most.tag][: min(over, under, 4)]:
                    if self._issue(
                        probe.tag, Command(AbilityId.SMART.value, target_tag=field), "transfer"
                    ):
                        moved += 1
                self.stats["transferred"] += moved
        # idle probes (the campaign AI sends most back itself, S10b): still, and away from
        # minerals, nexuses and assimilators
        spots = [_p(f) for f in bot.mineral_field] + [_p(u) for u in mine if u.is_structure]
        for p in miners:
            here = _p(p)
            last = self.still.get(p.tag)
            if last is None or _gap(last[0], here) > STILL:
                self.still[p.tag] = (here, t)
                continue
            if t - last[1] < IDLE_PROBE_S or any(_gap(here, s) <= 3.5 for s in spots):
                continue
            field = self._field_near(bot, p)
            if field is not None and self._issue(
                p.tag, Command(AbilityId.SMART.value, target_tag=field), "idle"
            ):
                self.still[p.tag] = (here, t)
                self.stats["idle_probes"] += 1
        for tag in list(self.still):
            if tag not in alive:
                del self.still[tag]

    def _chrono(self, mine: list[Any], nexuses: list[Any], e: P.Economy) -> None:
        caster = next((n for n in nexuses if n.energy >= 50), None)
        if caster is None:
            return
        busy = [
            u
            for u in mine
            if u.is_structure
            and u.is_ready
            and u.is_active
            and BuffId.CHRONOBOOSTENERGYCOST not in u.buffs
            and u.type_id in (UnitTypeId.NEXUS, UnitTypeId.GATEWAY)
        ]
        if not busy:
            return
        # probes first while it has few, then the gateways
        early = e.workers < 30
        busy.sort(key=lambda u: (u.type_id == UnitTypeId.NEXUS) != early)
        target = busy[0]
        command = Command(AbilityId.EFFECT_CHRONOBOOSTENERGYCOST.value, target_tag=target.tag)
        if self._issue(caster.tag, command, "chrono"):
            self.stats["chrono"] += 1

    # ------------------------------------------------------------ the army

    def _value(self, bot: Any, kind: UnitTypeId) -> float:
        value = self.values.get(kind)
        if value is None:
            try:
                cost = bot.calculate_unit_value(kind)
                value = float(cost.minerals + cost.vespene)
            except (KeyError, AttributeError):
                value = 0.0
            self.values[kind] = value
        return value

    def _army(self, bot: Any, t: float, mine: list[Any]) -> None:
        army = [u for u in mine if not u.is_structure and u.type_id != UnitTypeId.PROBE]
        ours = []
        for u in army:
            here = _p(u)
            last = self.last_pos.get(u.tag)
            idle = last is not None and _gap(last, here) < STILL
            self.last_pos[u.tag] = here
            ours.append(
                Seen(here, self._value(bot, u.type_id), bot.calculate_supply_cost(u.type_id), idle)
            )
        alive = {u.tag for u in army}
        self.last_pos = {k: v for k, v in self.last_pos.items() if k in alive}
        workers = {"SCV", "PROBE", "DRONE", "MULE"}
        enemies = [
            Seen(_p(e), self._value(bot, e.type_id))
            for e in bot.enemy_units
            if not e.is_structure and e.type_id.name not in workers
        ]
        if not army:
            return
        homes = [_p(u) for u in mine if u.is_structure and u.type_id.name in TOWNHALLS]
        steven_homes = [_p(h) for h in bot.townhalls]
        steven_out = [
            Seen(_p(u), self._value(bot, u.type_id))
            for u in bot.units
            if not u.is_structure
            and u.type_id.name not in workers
            and all(_gap(_p(u), h) > ALLY_OUT for h in steven_homes)
        ]
        steven_army = center(steven_out) if len(steven_out) >= 3 else None
        known = [_p(s) for s in bot.enemy_structures if s.type_id.name in TOWNHALLS]
        targets = known + [(p.x, p.y) for p in enemy_starts(bot)]
        rally = self._rally_point(bot, mine)
        plan = self.brain.decide(t, ours, enemies, homes, rally, targets, steven_homes, steven_army)
        if self.plan is None or (plan.phase, plan.target) != (self.plan.phase, self.plan.target):
            self._emit(
                "teammate_plan",
                phase=plan.phase,
                reason=plan.reason,
                target=plan.target,
                t=round(t, 1),
            )
        self.plan = plan
        for order in army_orders(plan, ours, [False] * len(ours)):
            command = (
                Command.attack_move_to(order.target)
                if order.kind == "attack"
                else Command.move_to(order.target)
            )
            for i in order.units:
                self._issue(army[i].tag, command, f"army:{plan.phase}")

    def _rally_point(self, bot: Any, mine: list[Any]) -> Point:
        """Its newest nexus, out toward the map center by army.rally_out."""
        halls = [u for u in mine if u.type_id == UnitTypeId.NEXUS]
        if not halls:
            return self.main or (0.0, 0.0)
        main = Point2(self.main) if self.main else halls[0].position
        hall = max(halls, key=lambda h: h.position.distance_to(main))
        spot = hall.position.towards(bot.game_info.map_center, self.cfg.army.rally_out + 4.0)
        return (float(spot.x), float(spot.y))

    # ------------------------------------------------------------ what it shows

    def summary(self, brief: bool = False) -> dict[str, Any]:
        e = self.economy
        army_supply = 0.0
        if self._bot is not None:
            army_supply = sum(
                self._bot.calculate_supply_cost(u.type_id)
                for u in self.mine
                if not u.is_structure and u.type_id != UnitTypeId.PROBE
            )
        return {
            "t": round(e.t, 1) if e else None,
            "workers": e.workers if e else 0,
            "supply": e.supply_used if e else 0,
            "supply_cap": e.supply_cap if e else 0,
            "army_supply": army_supply,
            "bases": e.bases_ready if e else 0,
            "minerals": e.minerals if e else 0,
            "gas": e.gas if e else 0,
            "own": list(self.own_look),
            "bank": "markers" if self.bank.exact else "estimate",
            "opening": self.opening,
            "phase": self.plan.phase if self.plan else "",
            "attacks": self.brain.attacks,
            "defends": self.brain.defends,
            "retreats": self.brain.retreats,
            **({} if brief else {"stats": dict(self.stats), "ledger": self.ledger.stats.as_dict()}),
        }

    def status_text(self) -> str:
        """One ASCII line for the overlay (S4)."""
        e = self.economy
        if e is None:
            return f"{self.cfg.label}: starting"
        phase = self.plan.phase if self.plan else "-"
        return (
            f"{self.cfg.label}: {phase} | probes {e.workers} | supply {e.supply_used}/"
            f"{e.supply_cap} | bank {e.minerals}/{e.gas}"
        )


def split_bank(units: Any) -> tuple[list[Any], dict[str, int], dict[str, int]]:
    """Player 2's units; what its markers show (copilot/team_maps.py: "minerals" and "gas",
    S10m, and "gate", S10p: life - 1); and the markers' tags. The markers are left out of the
    units."""
    mine: list[Any] = []
    bank: dict[str, int] = {}
    tags: dict[str, int] = {}
    for u in units:
        if u.alliance != ALLY:
            continue
        kind = bank_marker(u.health_max)
        if kind is None:
            mine.append(u)
        else:
            bank[kind] = round(u.health) - 1
            tags[kind] = u.tag
    return mine, bank, tags


def _count_selected(units: Any) -> dict[Any, int]:
    """One unit of each selected type and how many of that type (keyed by the first seen)."""
    first: dict[tuple[bool, int, Any], Any] = {}
    out: dict[Any, int] = {}
    for u in units:
        if not u.is_selected:
            continue
        key = (u.is_mine, u.alliance, u.type_id)
        head = first.setdefault(key, u)
        out[head] = out.get(head, 0) + 1
    return out


def _error(e: Any) -> ObservedError:
    from sc2.data import ActionResult

    try:
        result = ActionResult(e.result).name
    except ValueError:
        result = str(e.result)
    return ObservedError(int(e.unit_tag), int(e.ability_id), result)
