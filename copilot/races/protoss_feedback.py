"""auto_feedback: a high templar Feedbacks an enemy caster that has energy, in range (Steven,
2026-11-26: "再帮我想一下，还有哪些兵种的哪些技能是可以自动释放的？", then "交给会话做第一批吧"; the
first batch of Protoss casts).

Feedback (FEEDBACK_FEEDBACK, a unit target; 50 energy and range 10: the config's, unverified)
drains all of the target's energy and damages it for the energy drained. It hits its target
only: never an own or allied unit. A high templar casts when all of these hold:
  - it is finished, alive, has `energy`, and did not cast within `pending_s`;
  - an enemy of `targets` (the casters: ghost, raven, infestor, high templar, viper, oracle,
    medivac, sentry, banshee...) with at least `min_target_energy` (50: one spell or more) is
    within `cast_range` plus both radii (no walk: a cast out of range would pull the templar
    forward);
  - no high templar cast on that enemy within `pending_s` (the energy shows gone a step later),
    and none is given it this step.
The targets, the most energy first, then the most valuable (the game data's minerals + gas),
then the tag; each goes to the nearest free high templar in range. Feedback is a targeted order:
it replaces the templar's own, so the lease restores it ("prior") once the cast is gone from the
templar's orders or its energy dropped (at most max_duration_s).
priority 47: above auto_shield (45) and auto_join (40), below low_hp_retreat (50).
remind: "可以反馈". !feedback off|remind|auto. Snapshot: enemy energy is read (copilot/snapshot.py).
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, RestoreMode, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.races.protoss_combat import enemy_army, own_army
from copilot.snapshot import Snapshot, UnitView, distance

FEEDBACK = AbilityId.FEEDBACK_FEEDBACK.value
TEMPLAR = UnitTypeId.HIGHTEMPLAR.name
CASTERS = (
    "GHOST",
    "GHOSTNOVA",
    "RAVEN",
    "MEDIVAC",
    "BANSHEE",
    "INFESTOR",
    "INFESTORBURROWED",
    "VIPER",
    "HIGHTEMPLAR",
    "SENTRY",
    "ORACLE",
    "MOTHERSHIP",
)


class AutoFeedbackConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_feedback:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 47  # above auto_shield (45) and auto_join (40), below low_hp_retreat (50)
    max_duration_s: float = 1.0  # the cast, then the templar's own order back
    min_human_quiet_ms: int = 1000  # a templar you just ordered (maybe to Feedback) is left alone
    restore: RestoreMode = "prior"  # a targeted cast replaces its order: put it back
    color: tuple[int, int, int] = (120, 200, 255)
    label: str = "AI-feedback"
    remind_cooldown_s: float = Field(default=10.0, ge=0.0)
    energy: float = Field(default=50.0, gt=0.0)  # one Feedback, unverified
    cast_range: float = Field(default=10.0, gt=0.0)  # unverified
    min_target_energy: float = Field(default=50.0, ge=0.0)  # a spell's worth or more
    targets: tuple[str, ...] = CASTERS
    pending_s: float = Field(default=1.0, ge=0.0)  # just cast, before the energy shows gone


class AutoFeedback(MacroBase):
    id = "auto_feedback"

    def __init__(self, cfg: AutoFeedbackConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.feedback = cfg
        self.unit_types = frozenset({TEMPLAR})
        self.targets = frozenset(cfg.targets)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self.cast_loops = seconds_to_loops(cfg.max_duration_s)
        self.value_of: Any = None  # name -> minerals + gas (wire(): the game data's)
        self._planned: dict[int, int] = {}  # templar -> its target (this step's choice)
        self._sent: dict[int, int] = {}  # target -> loop a templar was sent at it
        self._cast_from: dict[int, float] = {}  # templar -> its energy when sent
        self.casts = 0  # Feedbacks sent this game (the summary's report)

    def wire(self, services: Services) -> None:
        """Targets ranked by the game data's unit values (2026-11-26)."""
        self.value_of = services.value_of

    def in_range(self, templar: UnitView, enemy: UnitView) -> bool:
        reach = self.feedback.cast_range + templar.radius + enemy.radius
        return distance(templar.position, enemy.position) <= reach

    def worth(self, enemy: UnitView) -> float:
        value = self.value_of(enemy.type_name) if self.value_of is not None else None
        return float(value or 0.0)

    def choose(self, snap: Snapshot) -> dict[int, UnitView]:
        """Templar tag -> the enemy it Feedbacks now (the module docstring)."""
        c = self.feedback
        self._sent = {t: at for t, at in self._sent.items() if snap.loop - at < self.pending_loops}
        enemies = [
            e
            for e in enemy_army(snap)
            if e.type_name in self.targets
            and e.energy >= c.min_target_energy
            and e.tag not in self._sent
            and e.tag not in snap.enemy_unseen
        ]
        if not enemies:
            return {}
        templars = [u for u in own_army(snap) if u.type_name == TEMPLAR and u.energy >= c.energy]
        enemies.sort(key=lambda e: (-e.energy, -self.worth(e), e.tag))
        chosen: dict[int, UnitView] = {}
        for e in enemies:
            free = [t for t in templars if t.tag not in chosen and self.in_range(t, e)]
            if free:
                best = min(free, key=lambda t: (distance(t.position, e.position), t.tag))
                chosen[best.tag] = e
        return chosen

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        chosen = self.choose(snap)
        self._planned = {t: e.tag for t, e in chosen.items()}
        return [
            self.request(t, reason=f"feedback {e.type_name} {e.tag} ({e.energy:.0f} energy)")
            for t, e in chosen.items()
        ]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        target = self._planned.get(unit.tag)
        if target is None:
            return None
        self._sent[target] = snap.loop
        self._cast_from[unit.tag] = unit.energy
        self.casts += 1
        return Command(FEEDBACK, target_tag=target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """Cast: the order is gone from the templar or its energy dropped (then "prior" puts
        its own order back); or never sent."""
        issued = lease.last_issued
        if issued is None:
            return unit.tag not in self._planned
        if snap.step <= issued.step:
            return False
        casting = any(o.ability_id == FEEDBACK for o in unit.orders)
        spent = unit.energy < self._cast_from.get(unit.tag, unit.energy) - 1.0
        if spent or not casting or snap.loop - issued.loop >= self.cast_loops:
            self._cast_from.pop(unit.tag, None)
            return True
        return False

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        return {"casts": self.casts, "line": f"feedback: {self.casts} cast"}

    def remind(self, snap: Snapshot) -> str | None:
        if not self.choose(snap):
            return None
        return self.reminder("feedback_ready", snap)
