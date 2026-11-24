"""auto_chrono: a nexus casts Chrono Boost on a busy building (Steven, 2026-11-22, asked whether
the copilot should auto-cast Chrono Boost and Queen injects: "Yes, both").

Mode off / remind / auto, default auto; `!chrono off|remind|auto`. It acts only through a lease
and the ledger, like every macro behavior:

Trigger: a finished nexus with at least `energy` + `keep_energy` energy (50 + 0: one Chrono
Boost) and a busy target: a finished building of a type in `targets` that is producing or
researching (it has an order; warp gates: while every powered one is on cooldown after a warp-in,
counted by a WarpTracker, copilot/races/protoss_warpgates.py: then any of them is cooling
down, though the game cannot tell which) and is not boosted already (no
CHRONOBOOSTENERGYCOST buff, and not chrono'd by the copilot within `pending_s`, before the buff
shows). `targets` is in order of preference: research first (warp gate research, upgrades),
then units, then probes, then warp gates; the first busy one wins. Each nexus boosts a
different target in a step.
An idle nexus that went idle less than `fresh_idle_s` ago is not a caster: auto_worker is about
to train a probe there (its idle_s is 0.5 s), and the cooldown after a chrono lease (lease
cooldown_s, 1 s) would hold the probe back. For the same reason a nexus whose probe finishes
within `finish_guard_s` is not a caster either (protoss_build scenario 2026-11-23: 9 probes held
back by up to 1 s): the order's progress is read from the raw proto and the probe's build time
from the game data, through the race hook `bot_query` (read-only, no request).

The lease is on the nexus (`structures`); one EFFECT_CHRONOBOOSTENERGYCOST on the target, done
the next step, restore "keep". A nexus the human ordered within `min_human_quiet_ms` (3 s) is
left alone (rule 4): e.g. he cast Chrono Boost himself, or trains from it.
remind mode: "可以星空加速" (reminders.chrono_ready, config/races/protoss.zh.yaml) while a
nexus has the energy and a target is busy, at most every remind_cooldown_s (20 s).
It spends energy, not minerals: nothing to hold in the shared Budget.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import Field, field_validator
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.races.protoss_warpgates import DEFAULT_COOLDOWNS, WARPGATE, WarpTracker, unpowered
from copilot.snapshot import Snapshot, UnitView

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

CHRONO = AbilityId.EFFECT_CHRONOBOOSTENERGYCOST.value
BOOSTED = BuffId.CHRONOBOOSTENERGYCOST.name
BOOSTED_ID = BuffId.CHRONOBOOSTENERGYCOST.value
TRAIN_PROBE = AbilityId.NEXUSTRAIN_PROBE.value
CHRONO_SPEED = 1.5  # Chrono Boost: 50% faster (unverified)
# research and tech first, then army production, then probes, then warp gates
DEFAULT_TARGETS = [
    "CYBERNETICSCORE",  # warp gate research, air upgrades
    "FORGE",  # ground upgrades
    "TWILIGHTCOUNCIL",  # charge, blink, glaives
    "ROBOTICSBAY",
    "FLEETBEACON",
    "TEMPLARARCHIVE",
    "ROBOTICSFACILITY",
    "STARGATE",
    "NEXUS",  # probes
    "WARPGATE",  # on cooldown after a warp-in
    "GATEWAY",
]


class AutoChronoConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_chrono:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 15  # below auto_worker (25): a nexus about to train is left to it
    max_duration_s: float = 0.5
    min_human_quiet_ms: int = 3000
    color: tuple[int, int, int] = (160, 120, 255)
    label: str = "AI-chrono"
    remind_cooldown_s: float = Field(default=20.0, ge=0.0)
    energy: float = Field(default=50.0, gt=0.0)  # one Chrono Boost, unverified
    # kept for Strategic Recall / Battery Overcharge (50 each, unverified); 0: chrono it all
    keep_energy: float = Field(default=0.0, ge=0.0)
    targets: list[str] = DEFAULT_TARGETS
    fresh_idle_s: float = Field(default=1.0, ge=0.0)
    pending_s: float = Field(default=1.5, ge=0.0)  # a just-boosted target, before the buff shows
    # a nexus whose probe is done within this is left to auto_worker (lease cooldown 1 s + a step)
    finish_guard_s: float = Field(default=1.2, ge=0.0)

    @field_validator("targets")
    @classmethod
    def _targets(cls, v: list[str]) -> list[str]:
        unknown = [n for n in v if n not in UnitTypeId.__members__]
        if unknown:
            raise ValueError(f"not a UnitTypeId name in the installed burnysc2: {unknown}")
        return v


class AutoChrono(MacroBase):
    id = "auto_chrono"
    structures = True  # it leases nexuses

    def __init__(
        self,
        cfg: AutoChronoConfig,
        race: RaceProfile,
        warp_cooldowns: Mapping[str, float] = DEFAULT_COOLDOWNS,
    ) -> None:
        super().__init__(cfg, race)
        self.chrono = cfg
        self.casters_types = race.townhalls  # NEXUS
        self.rank = {name: i for i, name in enumerate(cfg.targets)}
        self.warps = WarpTracker(warp_cooldowns)
        self.fresh_loops = seconds_to_loops(cfg.fresh_idle_s)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self.idle_since: dict[int, int] = {}  # nexus tag -> loop it was first seen idle
        self._observed_loop = -1
        self._sent: dict[int, int] = {}  # target tag -> loop the copilot boosted it
        self._plan: dict[int, int] = {}  # nexus tag -> target tag, this step's triggers
        self.finishing: set[int] = set()  # nexuses whose probe is about done (bot_query)
        self.unpowered: set[int] = set()  # targets whose pylon is gone (bot_query): no boost
        self.guard_loops = seconds_to_loops(cfg.finish_guard_s)
        self._probe_loops: float | None = None  # a probe's build time, from the game data

    # ------------------------------------------------------------ what the game shows

    def observe(self, snap: Snapshot) -> None:
        """Once per step: since when each nexus has been idle; forget old boosts."""
        if snap.loop == self._observed_loop:
            return
        self._observed_loop = snap.loop
        idle = {
            u.tag for u in snap.own.values() if u.type_name in self.casters_types and not u.orders
        }
        self.idle_since = {t: self.idle_since.get(t, snap.loop) for t in idle}
        self._sent = {t: at for t, at in self._sent.items() if snap.loop - at < self.pending_loops}

    def casters(self, snap: Snapshot) -> list[UnitView]:
        """Nexuses that may cast now, most energy first."""
        self.observe(snap)
        need = self.chrono.energy + self.chrono.keep_energy
        out = []
        for u in snap.own.values():
            if u.type_name not in self.casters_types or u.build_progress < 1.0:
                continue
            if u.energy < need or not snap.alive(u.tag):
                continue
            since = self.idle_since.get(u.tag)
            if since is not None and snap.loop - since < self.fresh_loops:
                continue  # just went idle: auto_worker's
            if u.tag in self.finishing:
                continue  # its probe is about done: auto_worker's next
            out.append(u)
        return sorted(out, key=lambda u: (-u.energy, u.tag))

    def busy(self, u: UnitView) -> bool:
        """Producing or researching; a warp gate: while every powered one is cooling down."""
        if u.type_name == WARPGATE:
            return self.warps.all_cooling() and u.tag in self.warps.gates
        return bool(u.orders)

    def targets(self, snap: Snapshot) -> list[UnitView]:
        """Busy, finished, not boosted buildings of `targets`, most wanted first."""
        self.observe(snap)
        found = [
            u
            for u in snap.own.values()
            if u.type_name in self.rank
            and u.build_progress >= 1.0
            and snap.alive(u.tag)
            and BOOSTED not in u.buffs
            and u.tag not in self._sent
            and u.tag not in self.unpowered
            and self.busy(u)
        ]
        return sorted(found, key=lambda u: (self.rank[u.type_name], u.tag))

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._plan = {}
        casters = self.casters(snap)
        if not casters:
            return []
        targets = self.targets(snap)
        found = []
        for nexus, target in zip(casters, targets, strict=False):  # a different one each
            self._plan[nexus.tag] = target.tag
            reason = f"chrono {target.type_name} {target.tag} ({nexus.energy:.0f} energy)"
            found.append(self.request(nexus.tag, reason=reason))
        return found

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        target = self._plan.get(unit.tag)
        if target is None or target in self._sent or target not in snap.own:
            planned = set(self._plan.values()) | set(self._sent)
            free = [t.tag for t in self.targets(snap) if t.tag not in planned]
            target = free[0] if free else None
        if target is None or unit.energy < self.chrono.energy:
            return None  # the lease times out (max_duration_s)
        self._sent[target] = snap.loop
        return Command(CHRONO, target_tag=target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        if self.casters(snap) and self.targets(snap):
            return self.reminder("chrono_ready", snap)
        return None

    async def bot_query(self, bot: BotAI) -> None:
        """Read-only, no request: count warp-ins (when warp gates are targets; WarpTracker),
        note targets without power (no boost for a building that makes nothing),
        and which nexuses' probes are about done (the next step's casters skip them).
        """
        if WARPGATE in self.rank:
            await self.warps.query(bot)
        self.unpowered = unpowered(bot, self.rank)
        if self._probe_loops is None:
            data = bot.game_data.units.get(UnitTypeId.PROBE.value)
            self._probe_loops = float(data.cost.time or 272.0) if data is not None else 272.0
        self.finishing = self.about_done(
            [
                (n.tag, o.progress, BOOSTED_ID in n._proto.buff_ids)
                for n in bot.townhalls.ready
                for o in n._proto.orders[:1]
                if o.ability_id == TRAIN_PROBE
            ]
        )

    def about_done(self, training: list[tuple[int, float, bool]]) -> set[int]:
        """Nexuses (tag, progress of the probe, boosted) done within finish_guard_s."""
        build = self._probe_loops or 272.0  # 12.1 s, a probe's build time (game data first)
        out = set()
        for tag, progress, boosted in training:
            left = (1.0 - progress) * build / (CHRONO_SPEED if boosted else 1.0)
            if left <= self.guard_loops:
                out.add(tag)
        return out
