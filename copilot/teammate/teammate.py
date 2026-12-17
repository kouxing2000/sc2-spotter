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

Its race (2v3, 2v4: Terran, the defender; deviation 331): everything race-specific comes from
its kit (copilot/teammate/kit.py). As Terran an SCV stays with a building until it is done; the
3x3 production buildings are placed with room for an add-on (both spots asked); depots are
lowered; a factory gets a tech lab and trains siege tanks; marines fill the bunker at the front.
Its role (teammate.role, deviation 332): attack (T1), or defend: tanks siege at the front of
its newest base, and the rest joins Steven's attack only while his army is out and winning.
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
from copilot.config import MOVED_MODES, Config, TeammateConfig
from copilot.lease.ledger import CommandLedger, CommandSink
from copilot.lease.models import Command
from copilot.snapshot import ObservedCommand, ObservedError
from copilot.team_maps import LEND_ABOVE, TEAMMATE_PLAYER, bank_marker
from copilot.teammate import plan as P
from copilot.teammate.army import ArmyBrain, Plan, Seen, army_orders, center, pushing
from copilot.teammate.bank import Bank, allowance
from copilot.teammate.kit import ADDON_OFFSET, KITS, PROTOSS, TERRAN, Kit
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
# a worker this far from every town hall of its own walks a long way with each load (Steven's
# 2v4 of 2026-12-16: up to 22 SCVs mined the far main's fields, 170 cells off; spike S10aa):
# sent to the base nearest it with minerals, and not again for FAR_RESEND_S (its orders are
# not seen; the game drops the same order again without an echo, S10x). Our side's bases on
# Slowdive are at most 60 apart, so a worker walking between two is within 30 of one
FAR_WORKER = 40.0
FAR_RESEND_S = 60.0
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
# a building spot the placement query failed this often is left out, so the next ones get
# asked: the 24 nearest depot spots all failed from 9:20 on in Steven's 2v3 game of
# 2026-12-16 (runs/20261216-105245), and it sat at 181/181 supply with 20,000 minerals
SPOT_FAILS = 3
SPOTS_ASKED = 24  # spots asked for one item at a time
QUERY_EVERY_S = 6.0  # placement spots asked again this often (things get built on them)
ALLY_OUT = 25.0  # Steven's army this far from his town halls is out (ArmyBrain.ally_army)
AIR_IGNORED = frozenset({"OVERLORD", "OVERLORDTRANSPORT", "OVERSEER", "OBSERVER"})  # no turret
TANKS = frozenset({UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED})
SIEGE_RANGE = 13.0
JOIN_NEAR = 20.0  # Steven's army this near an enemy building or army: at it (join)
HOME_BASE = 6.0  # a base of the map this near a town hall of ours or Steven's: not hunted

# a Terran building's half size (its center to its edge); a production building's add-on
# makes it 2 wider on the right (kit.ADDON_OFFSET)
HALF = {
    "SUPPLYDEPOT": 1.0,
    "SUPPLYDEPOTLOWERED": 1.0,
    "MISSILETURRET": 1.0,
    "COMMANDCENTER": 2.5,
    "ORBITALCOMMAND": 2.5,
    "PLANETARYFORTRESS": 2.5,
    "TECHLAB": 1.0,
    "REACTOR": 1.0,
    "BARRACKSTECHLAB": 1.0,
    "BARRACKSREACTOR": 1.0,
    "FACTORYTECHLAB": 1.0,
    "FACTORYREACTOR": 1.0,
}
WITH_ROOM = frozenset({"BARRACKS", "FACTORY", "STARPORT"})  # their add-on's room is kept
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
        race = cfg.game.allies[0].race if cfg.game.allies else "protoss"
        self.kit: Kit = KITS.get(race, PROTOSS)
        self.cfg = race_config(cfg.teammate, self.kit)
        self.vs_more = cfg.game.mode in MOVED_MODES  # 2v3, 2v4, 3v3 (deviation 357)
        role = cfg.teammate.role
        self.defends = role == "defend" or (role == "auto" and self.kit is TERRAN)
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
        self.rallied: dict[int, int] = {}  # town hall tag -> the field its workers rally to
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
        self.far_sent: dict[int, float] = {}  # worker tag -> when it was last sent back home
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
        self.signal_tag: int | None = None  # the unit whose STOP opens the gate (S10w)
        self.want_open = False  # it has spending orders waiting for the gate
        self.signaled = -GATE_RESIGNAL_LOOPS  # the loop of its last signal
        self.base_fails: Counter[Point] = Counter()  # nexus spot -> placement queries failed
        self.spot_fails: Counter[tuple[str, Point]] = Counter()  # (item, spot) -> failed
        self.next_transfer = 0.0
        self.next_tick = TICK_S
        self.constructing: dict[int, Point] = {}  # SCV tag -> the building it is building
        self.lowered: set[int] = set()  # depots told to lower
        self.bunkered: dict[int, set[int]] = {}  # bunker tag -> the marines sent into it
        self.air_seen = False
        self.joined = False  # (a defender) with Steven's attack now
        self.pushing = False  # (a defender) attacking on its own near max supply (deviation 351)
        self.out = False  # (a defender) its army out: a join or a push, the brain attacking
        self.home_tank_tags: frozenset[int] = frozenset()  # tanks kept at the front when out
        self.hold: Point | None = None  # (a defender) the front: tanks siege around it
        # a tank's last order: ((ability, point), when); with a move, (its gap to the point,
        # when the tank last came TANK_PROGRESS nearer)
        self.tank_orders: dict[int, tuple[tuple[int, Point | None], float]] = {}
        self.tank_progress: dict[int, tuple[float, float]] = {}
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
        if kind == "echo_missing":  # the unit now: what the game did with it (S10x)
            unit = next((u for u in self.mine if u.tag == fields.get("tag")), None)
            if unit is not None:
                fields["unit"] = {
                    "type": _name(unit),
                    "at": [round(c, 1) for c in _p(unit)],
                    "progress": round(float(unit.build_progress), 2),
                }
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
        self.signal_tag = marker_tags.get("signal")
        if self.want_open and self.gate is not None and self.can_spend:
            self.want_open = False
            self.next_macro = 0.0  # its look now, while the gate is open
        self.mine = mine
        # the signal unit is its too: its STOP goes through the ledger and echoes
        signal = () if self.signal_tag is None else (self.signal_tag,)
        self.tags = frozenset((*(u.tag for u in mine), *signal))
        self._observe(bot, mine)
        # probes seen carrying gas since the last tick: those not on its gas lists were sent
        # by someone else (Steven saw 6/3 on each assimilator, 2026-12-14)
        self.gas_carriers.update(
            u.tag for u in mine if u.type_id == self.kit.worker and self.kit.gas_carry in u.buffs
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
        self._signal_gate()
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
            observed = ObservedCommand(
                game_loop=c.game_loop,
                ability_id=c.ability_id,
                unit_tags=tags,
                target_point=(pos.x, pos.y) if pos is not None else None,
                target_tag=c.target_unit_tag or None,
                queue=c.queue_command,
            )
            other, _ = self.ledger.split(observed)
            if other:  # a command for its units that it did not send (S10x)
                self._emit(
                    "teammate_echo_other",
                    tags=sorted(other),
                    ability=observed.ability_id,
                    target=observed.target_point,
                    target_tag=observed.target_tag,
                    sent_loop=observed.game_loop,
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
            for ts in self.bunkered.values():
                ts -= dead
            lost = sum(n for tag, n in self.carried.items() if tag in dead)
            if lost:
                self.bank.fix_minerals -= lost
            for ts in self.gas.values():
                ts -= dead
        self.carried = {
            u.tag: (7 if BuffId.CARRYHIGHYIELDMINERALFIELDMINERALS in u.buffs else 5)
            for u in mine
            if u.type_id == self.kit.worker
            and (
                BuffId.CARRYMINERALFIELDMINERALS in u.buffs
                or BuffId.CARRYHIGHYIELDMINERALFIELDMINERALS in u.buffs
            )
        }
        if not self.started:
            self.started = True
            self.known = {u.tag for u in mine}
            halls = [u for u in mine if u.type_id in self.kit.halls]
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
        halls = [_p(u) for u in mine if u.type_id in self.kit.halls]
        self.bank.see_fields(
            {
                f.tag: int(f.mineral_contents)
                for f in bot.mineral_field
                if not f.is_snapshot and any(_gap(_p(f), h) <= FIELD_NEAR for h in halls)
            }
        )
        self.bank.see_geysers(
            {
                u.tag: int(u.vespene_contents)
                for u in mine
                if u.type_id in self.kit.gas_types and u.is_ready
            }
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
        """The signal unit's tag when the copilot should signal now (step gives it a STOP):
        spending orders wait and no signal went out in the last few loops. Until 2026-12-16
        the signal was the gate marker's life set with the debug API, and SC2 printed a
        "CHEAT ... SetUnitValueByTag" line in the chat for each (S10w)."""
        if not self.want_open or self.signal_tag is None:
            return None
        if self._loop - self.signaled < GATE_RESIGNAL_LOOPS:
            return None
        self.signaled = self._loop
        self.stats["gate_signals"] += 1
        return self.signal_tag

    def _signal_gate(self) -> None:
        """Spending orders wait: a STOP to the signal unit, through the ledger; the map opens
        the gate in this loop and prints nothing (S10w)."""
        signal = self.gate_signal()
        if signal is not None:
            self._issue(signal, Command(AbilityId.STOP_STOP.value), "gate")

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
            if self.kit is TERRAN and match.item not in self.kit.addons:
                self.constructing[match.builder] = spot  # it builds it until it is done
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
        gas = sum(1 for p in probes if self.kit.gas_carry in p.buffs)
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
        def coming(item: str) -> int:
            return sum(1 for p in self.pending if p.item == item)

        kit = self.kit
        probes = [u for u in mine if u.type_id == kit.worker]
        minerals, gas = self.money(probes)
        self.own = self.own_look = (minerals, gas)
        lent_minerals, lent_gas = self.lent(bot)
        minerals += lent_minerals
        gas += lent_gas
        food = sum(
            int(bot.calculate_supply_cost(u.type_id)) for u in mine if not u.is_structure
        ) + sum(tr.food for tr in self.trains)

        def kinds(name: str) -> frozenset[UnitTypeId]:
            if name == kit.hall:
                return kit.halls
            if name == kit.supply:
                return kit.supply_types
            if name == kit.gas:
                return kit.gas_types
            return frozenset({UnitTypeId[name]})

        items = {kit.hall, kit.supply, kit.gas, *kit.build, *kit.addons}
        have, ready = {}, {}
        for name in items:
            types = kinds(name)
            ready[name] = sum(1 for u in mine if u.type_id in types and u.is_ready)
            have[name] = sum(1 for u in mine if u.type_id in types) + coming(name)
        nexus_ready = ready[kit.hall]
        pylon_ready = ready[kit.supply]
        cap = min(P.SUPPLY_CAP, P.NEXUS_SUPPLY * nexus_ready + P.PYLON_SUPPLY * pylon_ready)
        makers_ready = sum(ready.get(name, 0) for name in kit.producers)
        gas_all = have[kit.gas]
        gas_ready = ready[kit.gas]
        gassers = {tag for ts in self.gas.values() for tag in ts}
        builders = {p.builder for p in self.pending}
        # probes inside an assimilator are out of the observation: the ones on its gas lists
        # not in sight count too (it trained 1-2 too many for each base, 2026-12-14)
        inside = len(gassers - {p.tag for p in probes})
        # marines inside a bunker too (their supply: one each)
        bunkered = sum(1 for ts in self.bunkered.values() for x in ts if x not in self.tags)
        return P.Economy(
            t=t,
            supply_used=food + inside + bunkered,
            supply_cap=cap,
            minerals=minerals,
            gas=gas,
            workers=len(probes)
            + inside
            + sum(1 for tr in self.trains if tr.item == kit.worker_item),
            bases_ready=nexus_ready,
            bases=have[kit.hall],
            pylons_coming=have[kit.supply] - pylon_ready,
            gateways=have.get("GATEWAY", 0),
            cores=have.get("CYBERNETICSCORE", 0),
            cores_ready=ready.get("CYBERNETICSCORE", 0),
            assimilators=gas_all,
            assimilators_ready=gas_ready,
            free_geysers=len(self._free_geysers(bot, mine)),
            producers=nexus_ready + makers_ready,
            mineral_workers=sum(
                1
                for p in probes
                if p.tag not in gassers and p.tag not in builders and p.tag not in self.constructing
            ),
            mineral_room=self.cfg.workers_per_base * nexus_ready,
            bases_started=sum(1 for u in mine if u.type_id in kit.halls),
            free_bases=len(self._expansions(bot, mine)),
            have=have,
            ready=ready,
            air_seen=self.air_seen,
        )

    def _free_geysers(self, bot: Any, mine: list[Any]) -> list[Any]:
        halls = [_p(u) for u in mine if u.type_id in self.kit.halls]
        taken = [_p(u) for u in bot.all_units if u.is_structure and _name(u) in GAS_BUILDINGS]
        taken += [p.spot for p in self.pending if p.item == self.kit.gas]
        return [
            g
            for g in bot.vespene_geyser
            if any(_gap(_p(g), h) <= GEYSER_NEAR for h in halls)
            and all(_gap(_p(g), s) > 1.0 for s in taken)
        ]

    # ------------------------------------------------------------ macro

    def _macro(self, bot: Any, t: float, mine: list[Any]) -> None:
        kit = self.kit
        if not self.air_seen:
            self.air_seen = any(
                e.is_flying and _name(e) not in AIR_IGNORED for e in bot.enemy_units
            )
        self._still_building(mine)
        e = self._economy(bot, t, mine)
        self.economy = e
        minerals, gas = e.minerals, e.gas
        probes = [u for u in mine if u.type_id == kit.worker]
        nexuses = [u for u in mine if u.type_id in kit.halls and u.is_ready]
        self._rally(bot, nexuses)
        # workers first
        worker, train = kit.worker_item, kit.train_worker
        if P.wants_probe(e, self.cfg) and not self._waiting(worker, t):
            for nexus in nexuses:
                if minerals < 50 or e.supply_used >= e.supply_cap:
                    break
                if nexus.is_active or (nexus.tag, train.value) in self.charges:
                    continue
                if self._train(nexus, worker, train, 50, 0, 1, e):
                    minerals -= 50
                    break  # one a look keeps the count right
        # buildings
        supply = kit.supply
        if self.opening < len(self.cfg.opening):
            self.opening, item = P.opening_step(self.cfg.opening, self.opening, e)
            wanted = [item] if item else []
            early = e.supply_used < 20 and not P.supply_blocked(e)
            if P.supply_needed(e, self.cfg) and supply not in wanted and not early:
                wanted.insert(0, supply)  # before the opening's own pylon: no supply block
        elif kit is TERRAN:
            wanted = P.after_opening_terran(e, self.cfg)
        else:
            wanted = P.after_opening(e, self.cfg)
        built = 0
        for item in wanted:
            if built >= MAX_BUILDS_A_LOOK:
                break
            if item == supply and e.pylons_coming > (1 if e.supply_cap >= 60 else 0):
                continue
            cost = bot.calculate_cost(UnitTypeId[item])
            need = kit.needs.get(item)  # a barracks needs a finished depot (else NotSupported)
            if (
                minerals < cost.minerals
                or gas < cost.vespene
                or self._waiting(item, t)
                or (need is not None and not e.ready.get(need, 0))
            ):
                minerals -= cost.minerals  # saved for it: nothing cheaper jumps the queue
                break
            step = self.opening if item == self._opening_item() else None
            m, g = int(cost.minerals), int(cost.vespene)
            if item in kit.addons:
                done = self._addon(bot, item, mine, m, g, step)
            else:
                done = self._build(bot, item, mine, probes, m, g, step)
            if not done:
                # no spot or probe for it yet: its money stays saved too (the gateways spent
                # the nexus' 400 while its spot was asked for, 2026-12-14)
                minerals -= m
                gas -= g
                break
            minerals -= m
            gas -= g
            built += 1
            if step is not None:
                self.opening += 1
        self._produce(bot, t, mine, e, minerals, gas)
        self._workers(bot, t, mine, probes, nexuses, e)
        if kit is TERRAN:
            self._lower(mine)
        if kit.chrono and self.cfg.chrono:
            self._chrono(mine, nexuses, e)

    def _produce(
        self, bot: Any, t: float, mine: list[Any], e: P.Economy, minerals: int, gas: int
    ) -> None:
        """Army units with what is left: at each idle producer the mix's unit it may make
        there furthest below its share; none while the one most wanted waits for money."""
        kit = self.kit
        makers = [u for u in mine if u.is_ready and _name(u) in kit.producers]
        makers.sort(key=lambda u: _name(u) != "FACTORY")  # tanks first: money waits for them
        teched = self._with_addon(mine)
        have: Counter[str] = Counter()
        for u in mine:
            name = UNIT_ALIASES.get(_name(u), _name(u))
            if name in kit.train:
                have[name] += 1
        have["MARINE"] += sum(1 for ts in self.bunkered.values() for x in ts if x not in self.tags)
        for tr in self.trains:
            if tr.item in kit.train:
                have[tr.item] += 1
        for maker in makers:
            if maker.is_active or any(k[0] == maker.tag for k in self.charges):
                continue
            here = _name(maker)
            free = e.supply_cap - e.supply_used
            allowed, affordable = {}, {}
            for name, (where, _) in kit.train.items():
                kind = UnitTypeId[name]
                need = kit.needs.get(name)
                addon = kit.needs_addon.get(name)
                allowed[name] = (
                    where == here
                    and free >= bot.calculate_supply_cost(kind)
                    and (need is None or e.ready.get(need, 0) > 0)
                    and (addon is None or maker.tag in teched)
                )
                c = bot.calculate_cost(kind)
                affordable[name] = (
                    minerals >= c.minerals and gas >= c.vespene and not self._waiting(name, t)
                )
            if not any(allowed.values()):
                continue  # a factory with no tech lab yet: the barracks may still train
            counts = {k: float(v) for k, v in have.items()}
            choice = P.unit_choice(self.cfg.army_mix, counts, allowed, affordable)
            if choice is None:
                break
            kind = UnitTypeId[choice]
            c = bot.calculate_cost(kind)
            food = int(bot.calculate_supply_cost(kind))
            ability = kit.train[choice][1]
            if self._train(maker, choice, ability, int(c.minerals), int(c.vespene), food, e):
                minerals -= int(c.minerals)
                gas -= int(c.vespene)
                e = replace(e, supply_used=e.supply_used + food)
                have[choice] += 1

    def _with_addon(self, mine: list[Any]) -> set[int]:
        """Its producers with a finished add-on (their tags)."""
        addons = [_p(u) for u in mine if u.is_ready and _name(u) in self.kit.addons]
        if not addons:
            return set()
        dx, dy = ADDON_OFFSET
        return {
            u.tag
            for u in mine
            if _name(u) in WITH_ROOM
            and any(_gap((u.position.x + dx, u.position.y + dy), a) < 1.0 for a in addons)
        }

    def _addon(
        self, bot: Any, item: str, mine: list[Any], minerals: int, gas: int, opening: int | None
    ) -> bool:
        """An add-on on a finished, idle building that has none (Terran: a tech lab on a
        factory)."""
        where, ability = self.kit.addons[item]
        dx, dy = ADDON_OFFSET
        taken = [_p(u) for u in mine if _name(u) in ADDON_NAMES]
        taken += [p.spot for p in self.pending if p.item in self.kit.addons]
        for maker in mine:
            if _name(maker) != where or not maker.is_ready or maker.is_active:
                continue
            if any(k[0] == maker.tag for k in self.charges):
                continue
            spot = (float(maker.position.x + dx), float(maker.position.y + dy))
            if any(_gap(spot, a) < 1.0 for a in taken):
                continue
            if not self._gate_open():
                return False
            if not self._issue(maker.tag, Command(ability.value), f"build:{item}"):
                return False
            pending = Pending(item, spot, maker.tag, float(bot.time), minerals, gas, opening)
            self._pay(item, minerals, gas)
            self.pending.append(pending)
            self.bank.reserve(minerals, gas)
            bank = self.economy
            self.charges[(maker.tag, ability.value)] = Charge(
                item,
                minerals,
                gas,
                self._loop,
                bank.minerals if bank else minerals,
                bank.gas if bank else gas,
                pending,
                opening,
            )
            self._emit("teammate_build", item=item, spot=spot, t=round(float(bot.time), 1))
            return True
        return False

    def _still_building(self, mine: list[Any]) -> None:
        """Its SCVs building something keep at it until it is done (Terran)."""
        if not self.constructing:
            return
        alive = {u.tag for u in mine}
        going = [_p(u) for u in mine if u.is_structure and not u.is_ready]
        self.constructing = {
            tag: spot
            for tag, spot in self.constructing.items()
            if tag in alive and any(_gap(spot, b) < 1.0 for b in going)
        }

    def _lower(self, mine: list[Any]) -> None:
        """Its finished depots lowered, so they never wall its own units in."""
        for u in mine:
            if u.type_id == UnitTypeId.SUPPLYDEPOT and u.is_ready and u.tag not in self.lowered:
                lower = Command(AbilityId.MORPH_SUPPLYDEPOT_LOWER.value)
                if self._issue(u.tag, lower, "lower"):
                    self.lowered.add(u.tag)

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
        if item == self.kit.gas:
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
        ability = self.kit.build[item].value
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
        if self.kit is TERRAN:  # the spots it covers, its add-on's room too, and a lane
            placed = _rect(item, (float(spot.x), float(spot.y)))
            for other in list(self.spots):
                self.spots[other] = [
                    s
                    for s in self.spots[other]
                    if not _overlap(_rect(other, (float(s.x), float(s.y))), placed, LANE)
                ]
        else:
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
        busy = {p.builder for p in self.pending} | set(self.constructing)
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
        """The field nearest the hall of the town hall nearest `unit` that still has fields
        (within FIELD_NEAR); None if none of its finished ones has. A base mined out is passed
        over: in Steven's 2v4 of 2026-12-16 its SCVs stood idle at the dry main from 18:20
        (deviation 350)."""
        halls = [
            u for u in bot.all_units if is_its(u) and u.type_id in self.kit.halls and u.is_ready
        ]
        fields = list(bot.mineral_field)
        for hall in sorted(halls, key=lambda h: h.position.distance_to(unit.position)):
            near = [f for f in fields if f.position.distance_to(hall.position) <= FIELD_NEAR]
            if near:
                return int(min(near, key=lambda f: f.position.distance_to(hall.position)).tag)
        return None

    @staticmethod
    def _has_fields(bot: Any, hall: Any) -> bool:
        return any(f.position.distance_to(hall.position) <= FIELD_NEAR for f in bot.mineral_field)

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
        if item == self.kit.hall:
            return self._expansions(bot, mine)[:3]
        every = self._building_spots(bot, item, mine, main)
        spots = [s for s in every if self.spot_fails[(item, (s.x, s.y))] < SPOT_FAILS]
        if every and not spots:  # all left out (a sieged tank on some?): all again
            for s in every:
                self.spot_fails.pop((item, (s.x, s.y)), None)
            spots = every
        return spots[:SPOTS_ASKED]

    def _building_spots(self, bot: Any, item: str, mine: list[Any], main: Point2) -> list[Point2]:
        """Every spot to try for a building that is not a base, best first."""
        if self.kit is TERRAN:
            return self._terran_spots(bot, item, mine, main)
        if item in self.kit.powered:
            pylons = [u for u in mine if u.type_id == UnitTypeId.PYLON and u.is_ready]
            pylons.sort(key=lambda u: u.position.distance_to(main))
            out = []
            for pylon in pylons:
                for dx, dy in GATE_OFFSETS:
                    s = Point2((pylon.position.x + dx, pylon.position.y + dy))
                    if self._clear_of_minerals(s, 6.0):
                        out.append(s)
            return out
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
        return out

    def _terran_spots(self, bot: Any, item: str, mine: list[Any], main: Point2) -> list[Point2]:
        """Spots for a Terran building: rings around its main (a bunker: around the front; a
        turret: beside each base's minerals), clear of its buildings, their add-ons' room and
        the ones on the way, with a lane between (LANE). When its main is full, the rings
        around its other bases (their mining side left free)."""
        whole = HALF.get(item, 1.5) == 1.0  # a 2x2 sits on whole numbers, a 3x3 on halves
        others = [
            line for line in self._mineral_lines(bot, mine) if _gap(line[0], (main.x, main.y)) > 3.0
        ]
        origins: list[tuple[Point, list[tuple[float, int]]]]
        if item == "BUNKER":
            front = self._rally_point(bot, mine)
            origins = [(front, [(0.0, 1), (2.0, 8), (3.5, 12)])]
        elif item == "MISSILETURRET":
            origins = [(m, [(2.0, 8), (3.5, 12)]) for m in self._mineral_sides(bot, mine)]
        else:
            origins = [((main.x, main.y), [(r, 16) for r in (7.0, 9.5, 12.0, 14.5, 17.0)])]
            origins += [(h, [(r, 16) for r in (7.0, 9.5, 12.0)]) for h, _ in others]
        blocked = [_rect(_name(u), _p(u)) for u in mine if u.is_structure]
        blocked += [_rect(p.item, p.spot) for p in self.pending]
        out: list[Point2] = []
        for (ox, oy), rings in origins:
            for radius, n in rings:
                for k in range(n):
                    a = 2 * math.pi * k / n
                    x, y = ox + radius * math.cos(a), oy + radius * math.sin(a)
                    s = (
                        Point2((round(x), round(y)))
                        if whole
                        else Point2((math.floor(x) + 0.5, math.floor(y) + 0.5))
                    )
                    if item not in ("BUNKER", "MISSILETURRET") and not (
                        self._clear_of_minerals(s, 6.0) and _clear_of_lines(s, others, 6.0)
                    ):
                        continue
                    rect = _rect(item, (float(s.x), float(s.y)))
                    if any(_overlap(rect, b, LANE) for b in blocked) or s in out:
                        continue
                    out.append(s)
        if item not in ("BUNKER", "MISSILETURRET"):
            center = bot.game_info.map_center
            out.sort(key=lambda s: s.distance_to(main) + 0.15 * s.distance_to(center))
        return out

    def _mineral_sides(self, bot: Any, mine: list[Any]) -> list[Point]:
        """Beside each finished base's minerals (a turret there sees the mining)."""
        return [
            ((h[0] + 2 * m[0]) / 3, (h[1] + 2 * m[1]) / 3)
            for h, m in self._mineral_lines(bot, mine)
        ]

    def _mineral_lines(self, bot: Any, mine: list[Any]) -> list[tuple[Point, Point]]:
        """(the base, the middle of its minerals) for each finished base with minerals."""
        out = []
        for hall in mine:
            if hall.type_id not in self.kit.halls or not hall.is_ready:
                continue
            h = _p(hall)
            fields = [_p(f) for f in bot.mineral_field if _gap(_p(f), h) <= FIELD_NEAR]
            if not fields:
                continue
            mx = sum(f[0] for f in fields) / len(fields)
            my = sum(f[1] for f in fields) / len(fields)
            out.append((h, (mx, my)))
        return out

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
        taken += [p.spot for p in self.pending if p.item == self.kit.hall]
        # not Steven's bases either: nearer its own main than his start and the enemies'
        enemies = [(p.x, p.y) for p in enemy_starts(bot)]
        steven = (bot.start_location.x, bot.start_location.y)
        if self.vs_more:
            # 2v3, 2v4, 3v3: SC2's list has every start not ours; the empty ones by us (Steven takes
            # them as bases: it never expanded, first 2v3 simtest with seed 12) are no enemy's.
            # One far along our side may be (2v4, deviation 334): OUR_SIDE
            main = self.main
            enemies = [e for e in enemies if min(_gap(e, main), _gap(e, steven)) > OUR_SIDE]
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
        t = float(bot.time)
        if not self.ask:  # (placement queries work with the gate closed: autotest 2026-12-14)
            return
        asks, self.ask = self.ask, {}
        placements = []
        order: list[tuple[str, Point2, bool]] = []  # (item, spot, its add-on's room)
        room = AbilityId.TERRANBUILD_SUPPLYDEPOT.value  # a 2x2 where the add-on goes
        for item, (spots, placer) in asks.items():
            for s in spots:
                asked = [(self.kit.build[item].value, s, False)]
                if item in self.kit.with_addon:
                    extra = Point2((s.x + ADDON_OFFSET[0], s.y + ADDON_OFFSET[1]))
                    asked.append((room, extra, True))
                for ability, at, is_room in asked:
                    q = query_pb2.RequestQueryBuildingPlacement(ability_id=ability)
                    q.target_pos.x, q.target_pos.y = float(at.x), float(at.y)
                    q.placing_unit_tag = placer
                    placements.append(q)
                    order.append((item, s, is_room))
        result = await raw_request(
            bot.client,
            query=query_pb2.RequestQuery(placements=placements, ignore_resource_requirements=True),
        )
        passed: dict[str, list[Point2]] = {item: [] for item in asks}
        no_room = {
            (item, s)
            for (item, s, is_room), r in zip(order, result.query.placements, strict=False)
            if is_room and r.result != 1
        }
        for (item, s, is_room), r in zip(order, result.query.placements, strict=False):
            if is_room:
                continue
            self.stats[f"placement:{r.result}"] += 1
            if r.result == 1 and (item, s) not in no_room:  # ActionResult.Success
                passed[item].append(s)
            elif r.result == 1:
                self.stats["placement:no_addon_room"] += 1
            elif item != self.kit.hall:
                key = (item, (s.x, s.y))
                self.spot_fails[key] += 1
                if self.spot_fails[key] == SPOT_FAILS:
                    self.stats["spots_left_out"] += 1
            else:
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
        """Each town hall's worker rally on a field of its base; again once that field is
        mined out (a rally on a field gone leaves the new workers idle where it was), then on
        the nearest base with minerals."""
        alive = {int(f.tag) for f in bot.mineral_field}
        for nexus in nexuses:
            if self.rallied.get(nexus.tag) in alive:
                continue
            field = self._field_near(bot, nexus)
            if field is None or field == self.rallied.get(nexus.tag):
                continue
            if self._issue(
                nexus.tag, Command(AbilityId.RALLY_WORKERS.value, target_tag=field), "rally"
            ):
                self.rallied[nexus.tag] = field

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
        assimilators = {u.tag: u for u in mine if u.type_id in self.kit.gas_types and u.is_ready}
        for tag in list(self.gas):
            if tag not in assimilators:
                del self.gas[tag]
        busy = {p.builder for p in self.pending} | set(self.constructing)
        gassers = {tag for ts in self.gas.values() for tag in ts}
        miners = [p for p in probes if p.tag not in gassers and p.tag not in busy]
        # gas: workers_per_gas each finished assimilator (one while gas piles up); its own
        # gas, not Steven's it may spend
        self.gas_saving = P.gas_saving(self.own_look[1], self.gas_saving)
        per_gas = P.gas_workers(self.cfg.workers_per_gas, self.gas_saving)
        for tag in assimilators:
            have = self.gas.setdefault(tag, set())
            # back to minerals, one in sight (inside the assimilator it takes no orders), at
            # the base nearest it with minerals
            field_tag = self._field_near(bot, assimilators[tag]) if len(have) > per_gas else None
            seen = [tag for tag in have if tag in self.tags]
            while len(have) > per_gas and seen and field_tag is not None:
                extra = seen.pop()
                back = Command(self.kit.gather.value, target_tag=field_tag)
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
                gather = Command(self.kit.gather.value, target_tag=a.tag)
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
            # to a base with minerals left (a dry one's workers go as idle ones, below)
            dry = [n for n in nexuses if not self._has_fields(bot, n)]
            least = min(
                (n for n in nexuses if n not in dry), key=lambda n: len(near[n.tag]), default=most
            )
            over = len(near[most.tag]) - self.cfg.workers_per_base
            under = self.cfg.workers_per_base - len(near[least.tag])
            moved = 0
            field = self._field_near(bot, least) if least is not most else None
            if field is not None and over > 0 and under > 2:
                for probe in near[most.tag][: min(over, under, 4)]:
                    if self._issue(
                        probe.tag, Command(AbilityId.SMART.value, target_tag=field), "transfer"
                    ):
                        moved += 1
                self.stats["transferred"] += moved
        # idle probes: still, and away from minerals and buildings (a builder waits by its
        # spot). Not its town halls and gas buildings: a worker still for IDLE_PROBE_S by
        # one is idle (Steven's 2v4, 2026-12-16: the dry main's SCVs stood by its refinery).
        # On a 2v3 or 2v4 map player 2's campaign AI no longer sends idle workers to mine
        # (team_maps.WORKERS_SCRIPT, S10aa: it sent them to its start across the map)
        spots = [_p(f) for f in bot.mineral_field] + [
            _p(u)
            for u in mine
            if u.is_structure
            and u.type_id not in self.kit.halls
            and u.type_id not in self.kit.gas_types
        ]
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
        self._far_workers(bot, t, mine, miners)

    def _far_workers(self, bot: Any, t: float, mine: list[Any], miners: list[Any]) -> None:
        """A worker more than FAR_WORKER from every town hall of its own: back to the base
        nearest it with minerals (spike S10aa: player 2's campaign AI sent SCVs to mine at its
        start across the map; one it took the moment it appeared stays sent)."""
        halls = [_p(u) for u in mine if u.type_id in self.kit.halls]
        alive = {p.tag for p in miners}
        self.far_sent = {k: v for k, v in self.far_sent.items() if k in alive}
        if not halls:
            return
        for p in miners:
            here = _p(p)
            if min(_gap(here, h) for h in halls) <= FAR_WORKER:
                continue
            if t - self.far_sent.get(p.tag, -FAR_RESEND_S) < FAR_RESEND_S:
                continue
            field = self._field_near(bot, p)
            if field is not None and self._issue(
                p.tag, Command(AbilityId.SMART.value, target_tag=field), "far"
            ):
                self.far_sent[p.tag] = t
                self.stats["far_workers"] += 1
                self._emit("teammate_far_worker", tag=p.tag, at=[round(c, 1) for c in here])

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
        army = [
            u
            for u in mine
            if not u.is_structure and u.type_id not in (self.kit.worker, UnitTypeId.MULE)
        ]
        if self.kit is TERRAN:
            self._bunker(mine, army)
            sent = {tag for ts in self.bunkered.values() for tag in ts}
            army = [u for u in army if u.tag not in sent]
        workers = {"SCV", "PROBE", "DRONE", "MULE"}
        enemies = [
            Seen(_p(e), self._value(bot, e.type_id))
            for e in bot.enemy_units
            if not e.is_structure and e.type_id.name not in workers
        ]
        if not army:
            return
        # a defender's tanks hold the front (_tanks); out with the army (a join or a push,
        # deviation 351) all but home_tanks go along (_field_tanks). The rest takes the brain's
        # orders
        tanks = sorted((u for u in army if u.type_id in TANKS), key=lambda u: u.tag)
        tanks = tanks if self.defends else []
        rally = self._rally_point(bot, mine)
        home = self._home_tanks(tanks, rally)
        field = [u for u in tanks if u.tag not in self.home_tank_tags]
        others = [u for u in army if u.type_id not in TANKS] if self.defends else army
        if self.defends:
            self._push(bot, others + field)
        steven_out, steven_army = self._steven_out(bot)
        join = self._join(bot, steven_out, steven_army, enemies) if self.defends else False
        movers = others + (field if join or self.pushing else [])
        idle: dict[int, bool] = {}
        for u in army:
            here = _p(u)
            last = self.last_pos.get(u.tag)
            idle[u.tag] = last is not None and _gap(last, here) < STILL
            self.last_pos[u.tag] = here
        ours = [  # in the order of movers: the orders index them
            Seen(
                _p(u),
                self._value(bot, u.type_id),
                bot.calculate_supply_cost(u.type_id),
                idle[u.tag],
            )
            for u in movers
        ]
        alive = {u.tag for u in army}
        self.last_pos = {k: v for k, v in self.last_pos.items() if k in alive}
        homes = [_p(u) for u in mine if u.is_structure and u.type_id.name in TOWNHALLS]
        steven_homes = [_p(h) for h in bot.townhalls]
        known = [_p(s) for s in bot.enemy_structures if s.type_id.name in TOWNHALLS]
        targets = known + [(p.x, p.y) for p in enemy_starts(bot)]
        # every known enemy building and the map's other bases, as the simulated player's:
        # where an attack goes on once the targets are looked at (without them a push at the
        # end of scenario teammate_attack went home and out again every look, 2026-12-16)
        buildings = [
            _p(s) for s in bot.enemy_structures if not s.type_id.name.startswith("CREEPTUMOR")
        ]
        taken = [*homes, *steven_homes]
        hunt = [
            (float(b.x), float(b.y))
            for b in getattr(bot, "expansion_locations_list", [])
            if all(_gap((float(b.x), float(b.y)), h) > HOME_BASE for h in taken)
        ]
        plan = self.brain.decide(
            t,
            ours,
            enemies,
            homes,
            rally,
            targets,
            steven_homes,
            steven_army,
            buildings,
            hunt,
            hold=self.defends,
            join=join,
            push=self.pushing,
        )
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
                if movers[i].type_id not in TANKS:  # tanks: _field_tanks
                    self._issue(movers[i].tag, command, f"army:{plan.phase}")
        out = bool(field) and plan.phase == "attack" and plan.target is not None
        if out != self.out:
            self.stats["tanks_out" if out else "tanks_home"] += 1
            self._emit("teammate_tanks_out", out=out, field=len(field), home=len(home))
        self.out = out
        if out and plan.target is not None:
            ground = [
                _p(e)
                for e in [*bot.enemy_units, *bot.enemy_structures]
                if not e.is_flying and e.type_id.name not in SKIP_GROUND
            ]
            self._tanks(t, mine, home, plan, rally)
            self._field_tanks(t, field, plan.target, ground)
        elif tanks:
            self._tanks(t, mine, tanks, plan, rally)
        alive = {u.tag for u in tanks}
        self.tank_orders = {k: v for k, v in self.tank_orders.items() if k in alive}
        self.tank_progress = {k: v for k, v in self.tank_progress.items() if k in alive}

    def _home_tanks(self, tanks: list[Any], front: Point) -> list[Any]:
        """The tanks that stay at the front when it is out (terran.home_tanks): the ones that
        were, and in place of a lost one the tank nearest the front. Not by tag: the game reuses
        tags, and the 12 tanks made in scenario teammate_attack took the home tanks' places."""
        n = self.cfg.terran.home_tanks
        home = [u for u in tanks if u.tag in self.home_tank_tags][:n]
        rest = sorted(
            (u for u in tanks if u.tag not in self.home_tank_tags), key=lambda u: _gap(_p(u), front)
        )
        home += rest[: n - len(home)]
        self.home_tank_tags = frozenset(u.tag for u in home)
        return sorted(home, key=lambda u: u.tag)

    def _steven_out(self, bot: Any) -> tuple[list[Seen], Point | None]:
        """Steven's army out of his bases (beyond ALLY_OUT of his town halls), and its center
        once 3 or more units are out."""
        workers = {"SCV", "PROBE", "DRONE", "MULE"}
        homes = [_p(h) for h in bot.townhalls]
        out = [
            Seen(_p(u), self._value(bot, u.type_id))
            for u in bot.units
            if not u.is_structure
            and u.type_id.name not in workers
            and all(_gap(_p(u), h) > ALLY_OUT for h in homes)
        ]
        return out, (center(out) if len(out) >= 3 else None)

    def _push(self, bot: Any, army: list[Any]) -> None:
        """(a defender) Whether it attacks on its own now: near max supply (army.push_supply)
        until its army out (all but the home tanks) is below army.push_until (deviation 351)."""
        a, e = self.cfg.army, self.economy
        if e is None:
            return
        supply = sum(bot.calculate_supply_cost(u.type_id) for u in army)
        was = self.pushing
        self.pushing = pushing(was, e.supply_used, supply, a.push_supply, a.push_until)
        if self.pushing != was:
            self.stats["pushes" if self.pushing else "push_ends"] += 1
            self._emit(
                "teammate_push", pushing=self.pushing, supply=e.supply_used, army=round(supply)
            )

    def _field_tanks(self, t: float, tanks: list[Any], target: Point, ground: list[Point]) -> None:
        """(a defender, out with the army; deviation 351) Its tanks but the home ones go along:
        one with an enemy on the ground (a unit or a building) within SIEGE_RANGE sieges where
        it is; sieged, it leaves siege mode once none is within terran.unsiege_at; otherwise it
        attack-moves to the target with the army."""
        c = self.cfg.terran
        for u in tanks:
            here = _p(u)
            near = min((_gap(here, g) for g in ground), default=math.inf)
            if u.type_id == UnitTypeId.SIEGETANKSIEGED:
                if near <= c.unsiege_at:
                    continue
                command = Command(AbilityId.UNSIEGE_UNSIEGE.value)
            elif near <= SIEGE_RANGE:
                command = Command(AbilityId.SIEGEMODE_SIEGEMODE.value)
            else:
                command = Command.attack_move_to(target)
            self._tank_order(t, u, here, command, "tank_out")

    def _join(
        self, bot: Any, steven_out: list[Seen], steven_army: Point | None, enemies: list[Seen]
    ) -> bool:
        """(a defender) Whether it goes with Steven's attack now: his army is out, at an enemy
        base or in a fight, and worth join_above of the enemies there; it stays with it down to
        join_until, and goes home when his army does (deviation 332)."""
        was = self.joined
        if steven_army is None:
            self.joined = False
        else:
            a = self.cfg.army
            his = sum(s.value for s in steven_out if _gap(s.position, steven_army) <= JOIN_NEAR)
            theirs = sum(e.value for e in enemies if _gap(e.position, steven_army) <= JOIN_NEAR)
            at_base = any(_gap(_p(b), steven_army) <= JOIN_NEAR for b in bot.enemy_structures)
            if self.joined:
                self.joined = his >= a.join_until * theirs
            else:
                self.joined = (at_base or theirs > 0) and his >= a.join_above * max(theirs, 1.0)
        if self.joined != was:
            self.stats["joins" if self.joined else "join_ends"] += 1
            self._emit("teammate_join", joined=self.joined, at=steven_army)
        return self.joined

    def _bunker(self, mine: list[Any], army: list[Any]) -> None:
        """Marines into its finished bunkers, bunker_marines each (inside, they are out of the
        observation: the ones sent are counted)."""
        bunkers = [u for u in mine if u.type_id == UnitTypeId.BUNKER and u.is_ready]
        here = {b.tag for b in bunkers}
        for tag in list(self.bunkered):
            if tag not in here and tag not in self.tags:
                del self.bunkered[tag]  # gone: its marines are out again
        sent = {tag for ts in self.bunkered.values() for tag in ts}
        free = [u for u in army if u.type_id == UnitTypeId.MARINE and u.tag not in sent]
        for b in bunkers:
            inside = self.bunkered.setdefault(b.tag, set())
            while len(inside) < self.cfg.terran.bunker_marines and free:
                marine = min(free, key=lambda u: u.position.distance_to(b.position))
                load = Command(AbilityId.SMART.value, target_tag=b.tag)
                if not self._issue(marine.tag, load, "bunker"):
                    return
                inside.add(marine.tag)
                free.remove(marine)
                self.stats["bunkered"] += 1

    def _tanks(self, t: float, mine: list[Any], tanks: list[Any], plan: Plan, front: Point) -> None:
        """(a defender) Siege tanks hold the front of its newest base: each to its spot there,
        sieged; one with a threat in range sieges where it is; a threat far from the front
        and from the tank (terran.unsiege_at) takes it there."""
        c = self.cfg.terran
        self.hold = front
        halls = [_p(u) for u in mine if u.type_id in self.kit.halls]
        hall = min(halls, key=lambda h: _gap(h, front)) if halls else front
        threat = plan.target if plan.phase == "defend" else None
        tanks = sorted(tanks, key=lambda u: u.tag)
        for u, spot in zip(tanks, tank_spots(front, hall, len(tanks)), strict=False):
            here = _p(u)
            sieged = u.type_id == UnitTypeId.SIEGETANKSIEGED
            far = (
                threat is not None
                and _gap(threat, here) > c.unsiege_at
                and _gap(threat, front) > c.unsiege_at
            )
            command: Command | None = None
            if sieged:
                if far or (threat is None and _gap(here, spot) > 2 * c.siege_spot_radius + 1.0):
                    command = Command(AbilityId.UNSIEGE_UNSIEGE.value)
            elif threat is not None and _gap(threat, here) <= SIEGE_RANGE:
                command = Command(AbilityId.SIEGEMODE_SIEGEMODE.value)
            elif far and threat is not None:
                command = Command.attack_move_to(threat)
            elif _gap(here, spot) > c.siege_spot_radius:
                command = Command.move_to(spot)
            else:
                command = Command(AbilityId.SIEGEMODE_SIEGEMODE.value)
            if command is not None:
                self._tank_order(t, u, here, command, "tank")

    def _tank_order(self, t: float, u: Any, here: Point, command: Command, behavior: str) -> None:
        """A tank's order, unless it has it: the game drops a move or an attack-move the tank
        already has, with no echo (S10x: our orders to its units are not in the observation),
        so the same one again only once the tank stops coming TANK_PROGRESS nearer for
        TANK_REORDER_S (stuck, or the order lost); siege, unsiege again after TANK_REORDER_S."""
        key = (command.ability_id, command.target_point)
        last = self.tank_orders.get(u.tag)
        same = last is not None and last[0] == key
        if same and command.target_point:
            gap = _gap(here, command.target_point)
            best, since = self.tank_progress.get(u.tag, (gap, t))
            if gap <= best - TANK_PROGRESS:
                best, since = gap, t
            self.tank_progress[u.tag] = (best, since)
            if t - since < TANK_REORDER_S:
                return
        elif same and last is not None and t - last[1] < TANK_REORDER_S:
            return
        if self._issue(u.tag, command, behavior):
            self.tank_orders[u.tag] = (key, t)
            if command.target_point:
                self.tank_progress[u.tag] = (_gap(here, command.target_point), t)
            name = TANK_STATS.get(command.ability_id, "tank_moves")
            self.stats[name if behavior == "tank" else f"{name}_out"] += 1

    def _rally_point(self, bot: Any, mine: list[Any]) -> Point:
        """Its newest town hall, out toward the map center by army.rally_out (a defender's
        front: its bunker and tanks)."""
        halls = [u.position for u in mine if u.type_id in self.kit.halls]
        if not halls:
            return self.main or (0.0, 0.0)
        if self.kit is TERRAN:  # a command center on its way counts: the bunker goes there
            halls += [Point2(p.spot) for p in self.pending if p.item == self.kit.hall]
        main = Point2(self.main) if self.main else halls[0]
        hall = max(halls, key=lambda h: h.distance_to(main))
        spot = hall.towards(bot.game_info.map_center, self.cfg.army.rally_out + 4.0)
        return (float(spot.x), float(spot.y))

    # ------------------------------------------------------------ what it shows

    def summary(self, brief: bool = False) -> dict[str, Any]:
        e = self.economy
        army_supply = 0.0
        if self._bot is not None:
            army_supply = sum(
                self._bot.calculate_supply_cost(u.type_id)
                for u in self.mine
                if not u.is_structure and u.type_id not in (self.kit.worker, UnitTypeId.MULE)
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
            "race": self.kit.race,
            "role": "defend" if self.defends else "attack",
            "joined": self.joined,
            "pushing": self.pushing,
            **({} if brief else {"stats": dict(self.stats), "ledger": self.ledger.stats.as_dict()}),
        }

    def status_text(self) -> str:
        """One ASCII line for the overlay (S4)."""
        e = self.economy
        if e is None:
            return f"{self.cfg.label}: starting"
        phase = self.plan.phase if self.plan else "-"
        if self.defends and phase == "attack":  # why a defender is out (deviation 351)
            phase += " (push)" if self.pushing else " (join)"
        return (
            f"{self.cfg.label}: {phase} | workers {e.workers} | supply {e.supply_used}/"
            f"{e.supply_cap} | bank {e.minerals}/{e.gas}"
        )


LANE = 1.0  # cells kept free between two Terran buildings (and an add-on's room)
TANK_REORDER_S = 6.0  # a tank's same order again after this long (it did not take)
TANK_PROGRESS = 1.0  # cells nearer its move's point: still on its way (no move again)
# 2v3, 2v4: a start this near Steven's or its main is no enemy's (Slowdive: neighbors 21-23
# apart; a Computer on our side in a 2v4 seed is 40-42 off, deviation 334)
OUR_SIDE = 35.0
# enemy ground units a tank out with the army does not siege for (deviation 351)
SKIP_GROUND = frozenset({"LARVA", "EGG", "BROODLING", "CREEPTUMORBURROWED", "CREEPTUMOR"})
TANK_STATS = {
    AbilityId.SIEGEMODE_SIEGEMODE.value: "tank_sieges",
    AbilityId.UNSIEGE_UNSIEGE.value: "tank_unsieges",
}
UNIT_ALIASES = {"SIEGETANKSIEGED": "SIEGETANK"}  # counted as the unit it trains
ADDON_NAMES = frozenset(
    {"TECHLAB", "REACTOR", "BARRACKSTECHLAB", "BARRACKSREACTOR", "FACTORYTECHLAB"}
    | {"FACTORYREACTOR", "STARPORTTECHLAB", "STARPORTREACTOR"}
)
GAS_BUILDINGS = frozenset(
    {"ASSIMILATOR", "ASSIMILATORRICH", "REFINERY", "REFINERYRICH", "EXTRACTOR", "EXTRACTORRICH"}
)


def race_config(cfg: TeammateConfig, kit: Kit) -> TeammateConfig:
    """Its settings for its race: as Terran, teammate.terran's opening, mix and bases (no
    chrono); as Protoss, teammate's own."""
    if kit is not TERRAN:
        return cfg
    t = cfg.terran
    return cfg.model_copy(
        update={
            "opening": t.opening,
            "army_mix": t.army_mix,
            "max_bases": t.max_bases,
            "chrono": False,
        }
    )


def tank_spots(front: Point, hall: Point, n: int) -> list[Point]:
    """Where a defender's tanks siege: rows of four across the way out of its base, 3 cells
    apart, from 3 cells behind the front (its bunker) back toward the town hall."""
    dx, dy = front[0] - hall[0], front[1] - hall[1]
    d = math.hypot(dx, dy) or 1.0
    ux, uy = dx / d, dy / d
    px, py = -uy, ux
    out = []
    for i in range(n):
        row, col = divmod(i, 4)
        side = (col - 1.5) * 3.0
        back = 3.0 + 3.0 * row
        out.append((front[0] - ux * back + px * side, front[1] - uy * back + py * side))
    return out


def _clear_of_lines(s: Point2, lines: list[tuple[Point, Point]], keep: float) -> bool:
    """Not between any of these bases and its minerals (as `_clear_of_minerals` for its main:
    on the minerals' side, at least `keep` + 6 from the base)."""
    for h, m in lines:
        dx, dy = s.x - h[0], s.y - h[1]
        ax, ay = h[0] - m[0], h[1] - m[1]
        n = math.hypot(ax, ay) or 1.0
        if (dx * ax + dy * ay) / n <= -2.0 and math.hypot(dx, dy) <= keep + 6.0:
            return False
    return True


def _name(u: Any) -> str:
    """Its type's name; "" for a type burnysc2 does not know (2009 on Slowdive, S10t)."""
    try:
        return str(u.type_id.name)
    except ValueError:
        return ""


def _rect(item: str, spot: Point) -> tuple[float, float, float, float]:
    """(left, bottom, right, top) of a Terran building at `spot`, its add-on's room too."""
    half = HALF.get(item, 1.5)
    x, y = spot
    right = x + half + (2.0 if item in WITH_ROOM else 0.0)
    return (x - half, y - half, right, y + half)


def _overlap(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float], gap: float
) -> bool:
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def is_its(u: Any) -> bool:
    """Player 2's: an ally's unit that is the teammate's, not a Computer ally's (3v3: player 3
    is one; deviation 357)."""
    return bool(u.alliance == ALLY and u.owner_id == TEAMMATE_PLAYER)


def split_bank(units: Any) -> tuple[list[Any], dict[str, int], dict[str, int]]:
    """Player 2's units; what its markers show (copilot/team_maps.py: "minerals" and "gas",
    S10m, and "gate", S10p: life - 1); and the markers' tags. The markers are left out of the
    units, and so are a Computer ally's (deviation 357)."""
    mine: list[Any] = []
    bank: dict[str, int] = {}
    tags: dict[str, int] = {}
    for u in units:
        if not is_its(u):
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
