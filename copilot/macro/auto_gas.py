"""auto_gas: finished gas buildings get their workers (Steven, 2026-11-23, after a Protoss game:
"the miner/worker auto build/assign seems not works for gas"). Shared by every race: the gas
buildings (refinery, assimilator, extractor) and the worker are the race's RaceProfile
(deviation 83).

auto_worker already trains 3 workers per finished gas building, but nothing sent them there:
the surplus stayed on minerals (a 23/16 base next to 0/3 assimilators in his game).

Trigger: a finished gas building with gas left (ideal_harvesters > 0) within GAS_BASE_RADIUS of
a finished townhall, with fewer workers than `workers_per_gas` (and the game's ideal, 3). A
worker on it is one whose order is gathering that building, or returning cargo since it was,
or one that went into it (a worker inside a gas building is not in the observation) and has
not come out yet; SC2's assigned_harvesters when that is higher. After a pause (!gas off, then
auto) it watches WARMUP_S before sending anyone; a gas building that just finished waits
`finished_grace_s` (the SCV that built a refinery mines it by itself). Each missing worker is a
mineral worker of that base (gathering a field within MINERAL_RADIUS of its townhall; one not
carrying minerals first, then the nearest to the gas; when none is free it waits), or the
nearest mineral worker anywhere when that base has no mineral workers at all. At most
`per_step` a step; one gather order per lease, done the next step, restore keep (it carries on
mining gas).

The human comes first:
  - rule 4: a worker you ordered within `min_human_quiet_ms` (5 s) is not taken
  - you take a worker off a gas building (any order to it but that gas, a group order
    included): that building is left at what you left it for `human_hold_s` (60 s); your own
    order to put a worker on it ends the wait. Sending a gas worker to build something is not
    taking it off: its place is filled at once
  - !gas off|remind|auto (chat), and workers_per_gas 0-3 in config/default.yaml
With `fix_overfill`, a gas building with more workers than the game's ideal (3) sends the extra
back to the minerals of its base (Steven's game had a 6/3 assimilator for ten minutes).
remind mode: "气矿缺农民" while a gas building is short.
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoGasConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase, nearest
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

GAS_BASE_RADIUS = 12.0  # a gas building this close to a finished townhall is that base's
MINERAL_RADIUS = 10.0  # idle_worker's: a mineral field this close to a townhall is its
LOST_S = 4.0  # a gas worker unseen this long (dead out of sight?) is forgotten
SENT_S = 2.0  # a worker sent to gas counts there this long before its order shows it
REJECTED_S = 2.0  # a worker the lease manager refused is not asked for again this long
# Switched back on (!gas auto) after a pause: watch this long before sending anyone, so the
# workers inside a gas building come out and are seen (otherwise SC2's count and the copilot's
# could each miss different workers, and one too many is sent)
WARMUP_S = 4.0
SMART = AbilityId.SMART.value
# A gas worker you send to build is borrowed, not taken off gas: no hold (its place is filled)
BUILDS = frozenset(
    a.value for a in AbilityId if a.name.startswith(("TERRANBUILD_", "PROTOSSBUILD_", "ZERGBUILD_"))
)


class AutoGas(MacroBase):
    id = "auto_gas"

    def __init__(self, cfg: AutoGasConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.gas_cfg = cfg
        self.gather = race.gather_id
        self.returns = race.mining_ids - {race.gather_id}
        self.gas_types = race.gas_buildings
        self.hold_loops = seconds_to_loops(cfg.human_hold_s)
        self.quiet_loops = cfg.min_human_quiet_loops
        self.lost_loops = seconds_to_loops(LOST_S)
        self.sent_loops = seconds_to_loops(SENT_S)
        self.rejected_loops = seconds_to_loops(REJECTED_S)
        self.warmup_loops = seconds_to_loops(WARMUP_S)
        self.grace_loops = seconds_to_loops(cfg.finished_grace_s)
        self.finished_at: dict[int, int] = {}  # gas building -> loop first seen finished
        self._warm_until = -1
        self.on_gas: dict[int, int] = {}  # worker tag -> the gas building it works
        self.last_seen: dict[int, int] = {}  # gas worker -> last loop it was in the observation
        self.held_until: dict[int, int] = {}  # gas building -> loop: you took a worker off it
        self.last_human: dict[int, int] = {}  # worker -> loop of your last order to it
        self.sent: dict[int, tuple[int, int]] = {}  # worker -> (gas building, loop sent)
        self.skip_until: dict[int, int] = {}  # worker -> loop: refused by the lease manager
        self._gas_seen: set[int] = set()  # every gas building tag seen (your orders to them)
        self._plan: dict[int, int] = {}  # this step's requests: worker -> target tag
        self._observed = -1

    # ------------------------------------------------------------ the human

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        self.last_human[tag] = loop
        target = observed.target_tag
        to_gas = observed.ability_id in (self.gather, SMART) and target in self._gas_seen
        if to_gas and target is not None:
            self.held_until.pop(target, None)  # you put a worker on it: no waiting
        gas = self.on_gas.get(tag)
        stays = (to_gas and target == gas) or observed.ability_id in self.returns  # its cargo
        if gas is not None and not stays:
            if observed.ability_id not in BUILDS:
                self.held_until[gas] = loop + self.hold_loops
            del self.on_gas[tag]
        self.sent.pop(tag, None)

    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None:
        """The lease manager refused this worker (leased, cooldown...): ask for another. Rule 5
        (no macro lease slot left this step) is not about the worker: it is asked again."""
        if rule != 5:
            self.skip_until[request.tag] = loop + self.rejected_loops

    # ------------------------------------------------------------ who is on gas

    def gas_buildings(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.gas_types and u.build_progress >= 1.0
        ]

    def observe(self, snap: Snapshot) -> None:
        """Track each gas worker from its orders (once per step)."""
        if snap.loop == self._observed:
            return
        if self._observed >= 0 and snap.loop - self._observed > self.warmup_loops // 4:
            self._warm_until = snap.loop + self.warmup_loops  # not watched for a while
        self._observed = snap.loop
        mine = [u for u in snap.own.values() if u.type_name in self.gas_types]
        if not mine and not self.on_gas:
            return  # no gas building yet (the opening): nothing to track
        gases = {u.tag for u in mine if u.build_progress >= 1.0}
        self._gas_seen |= {u.tag for u in mine}
        self.finished_at = {g: self.finished_at.get(g, snap.loop) for g in gases}
        for u in snap.own.values():
            if u.type_name not in self.unit_types:
                continue
            o = u.order
            if o is not None and o.ability_id == self.gather and o.target_tag in gases:
                self.on_gas[u.tag] = o.target_tag  # type: ignore[assignment]
                self.sent.pop(u.tag, None)
            elif u.tag in self.on_gas and not (o is not None and o.ability_id in self.returns):
                del self.on_gas[u.tag]  # it does something else now
            if u.tag in self.on_gas:
                self.last_seen[u.tag] = snap.loop
        for tag in list(self.on_gas):
            gone = tag in snap.dead or self.on_gas[tag] not in gases
            unseen = (
                tag not in snap.own and snap.loop - self.last_seen.get(tag, 0) > self.lost_loops
            )
            if gone or unseen:
                del self.on_gas[tag]
        self.last_seen = {t: at for t, at in self.last_seen.items() if t in self.on_gas}
        self.sent = {
            t: (g, at) for t, (g, at) in self.sent.items() if snap.loop - at <= self.sent_loops
        }
        self.held_until = {g: at for g, at in self.held_until.items() if at > snap.loop}
        self.last_human = {
            t: at for t, at in self.last_human.items() if snap.loop - at <= self.quiet_loops
        }
        self.skip_until = {t: at for t, at in self.skip_until.items() if at > snap.loop}

    def count(self, gas: UnitView) -> int:
        tracked = sum(1 for g in self.on_gas.values() if g == gas.tag)
        sent = sum(1 for g, _ in self.sent.values() if g == gas.tag)
        return max(tracked, gas.assigned_harvesters) + sent

    def wanted(self, gas: UnitView) -> int:
        return min(self.gas_cfg.workers_per_gas, gas.ideal_harvesters)

    def sites(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(gas building, its finished townhall) for each finished gas building with gas left
        at a finished base, by tag."""
        halls = self.townhalls(snap)
        out = []
        for gas in sorted(self.gas_buildings(snap), key=lambda u: u.tag):
            if gas.ideal_harvesters <= 0:
                continue  # mined out
            close = [h for h in halls if distance(h.position, gas.position) <= GAS_BASE_RADIUS]
            hall = nearest(close, gas.position)
            if hall is not None:
                out.append((gas, hall))
        return out

    def short(self, snap: Snapshot) -> list[tuple[UnitView, UnitView, int]]:
        """(gas, hall, workers missing) for each site short of workers and not on hold."""
        self.observe(snap)
        out = []
        for gas, hall in self.sites(snap):
            if gas.tag in self.held_until:
                continue
            if snap.loop - self.finished_at.get(gas.tag, snap.loop) < self.grace_loops:
                continue  # just finished: its builder may be about to mine it
            missing = self.wanted(gas) - self.count(gas)
            if missing > 0:
                out.append((gas, hall, missing))
        return out

    # ------------------------------------------------------------ choosing workers

    def free(self, u: UnitView, snap: Snapshot, taken: set[int]) -> bool:
        return (
            u.tag not in taken
            and u.tag not in self.on_gas
            and u.tag not in self.sent
            and u.tag not in self.last_human
            and u.tag not in self.skip_until
            and snap.alive(u.tag)
            and not u.is_constructing
        )

    def mineral_workers(self, snap: Snapshot) -> list[tuple[UnitView, tuple[float, float]]]:
        """Workers gathering a mineral field, with that field's position."""
        out = []
        for u in snap.own.values():
            o = u.order
            if u.type_name not in self.unit_types or o is None or o.ability_id != self.gather:
                continue
            field = snap.mineral_fields.get(o.target_tag or -1)
            if field is not None:
                out.append((u, field))
        return out

    def pick(
        self,
        gas: UnitView,
        hall: UnitView,
        miners: list[tuple[UnitView, tuple[float, float]]],
        snap: Snapshot,
        taken: set[int],
    ) -> UnitView | None:
        home = [u for u, field in miners if distance(field, hall.position) <= MINERAL_RADIUS]
        # a base with miners gives its own (it waits for one to be free); only a base without
        # any takes the nearest from elsewhere
        pool = [u for u in (home or [u for u, _ in miners]) if self.free(u, snap, taken)]
        if not pool:
            return None
        return min(pool, key=lambda u: (u.is_carrying, distance(u.position, gas.position), u.tag))

    def overfilled(
        self, snap: Snapshot, taken: set[int]
    ) -> list[tuple[UnitView, UnitView, UnitView]]:
        """(worker, its gas, the base's hall): visible workers beyond the game's ideal on a gas
        building, not carrying gas first."""
        out = []
        for gas, hall in self.sites(snap):
            extra = self.count(gas) - gas.ideal_harvesters
            if extra <= 0:
                continue
            visible = [
                snap.own[t]
                for t, g in self.on_gas.items()
                if g == gas.tag and t in snap.own and t not in taken and t not in self.last_human
            ]
            visible.sort(key=lambda u: (u.is_carrying, -distance(u.position, gas.position), u.tag))
            out += [(u, gas, hall) for u in visible[:extra]]
        return out

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._plan = {}
        left = self.gas_cfg.per_step
        found: list[LeaseRequest] = []
        short = self.short(snap)
        if snap.loop < self._warm_until:
            return []
        miners = self.mineral_workers(snap) if short else []
        for gas, hall, missing in short:
            for _ in range(missing):
                if left <= 0:
                    break
                unit = self.pick(gas, hall, miners, snap, set(self._plan))
                if unit is None:
                    break
                self._plan[unit.tag] = gas.tag
                have = self.count(gas) + sum(1 for g in self._plan.values() if g == gas.tag) - 1
                reason = f"gas {gas.type_name} {gas.tag} {have}/{self.wanted(gas)}"
                found.append(self.request(unit.tag, reason=reason))
                left -= 1
        if self.gas_cfg.fix_overfill and left > 0:
            for unit, gas, hall in self.overfilled(snap, set(self._plan))[:left]:
                field = self._field(hall, unit, snap)
                if field is None:
                    continue
                self._plan[unit.tag] = field
                reason = f"gas {gas.tag} over ideal: {self.count(gas)}/{gas.ideal_harvesters}"
                found.append(self.request(unit.tag, reason=reason))
        return found

    @staticmethod
    def _field(hall: UnitView, unit: UnitView, snap: Snapshot) -> int | None:
        """The base's mineral field nearest the worker, a visible one first (idle_worker's)."""
        near = [
            (distance(p, unit.position), tag)
            for tag, p in snap.mineral_fields.items()
            if distance(p, hall.position) <= MINERAL_RADIUS
        ]
        visible = [(d, tag) for d, tag in near if tag not in snap.snapshot_minerals]
        return min(visible or near)[1] if near else None

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        target = self._plan.get(unit.tag)
        if target is None:
            return None
        if target in self._gas_seen:
            self.sent[unit.tag] = (target, snap.loop)
        else:  # back to minerals (overfill)
            self.on_gas.pop(unit.tag, None)
        return Command(self.gather, target_tag=target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("gas_short", snap) if self.short(snap) else None
