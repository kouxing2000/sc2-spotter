"""auto_cancel: cancel what is about to be destroyed before it is done (Steven, 2026-11-25: "我在想,
我们有没有一种可以帮助取消的? 比如说马上被打爆了, Copilot 可以做吗"; deviation 150). Every race;
mode off / remind / auto, default auto; `!cancel`.

What SC2 5.0.17 gives back (scenario cancel_refunds, all three races, measured):

  building under construction   cancel (CANCEL_BUILDINPROGRESS, 314): 75% of its cost, and a
                                Zerg drone comes back; destroyed: nothing (the drone is lost)
  a unit's cocoon (baneling,    cancel (baneling 3659 Cancel, its own 4125 has no burnysc2
  ravager)                      name; ravager CANCEL_MORPHRAVAGER 2331): 76%, the zergling or
                                roach back; destroyed: 76% anyway, the unit lost
  research, a unit in training,  destroyed: refunded as a cancel would be (100%, 100%, 75%),
  a building's morph (lair,      so a cancel saves nothing: never cancelled
  orbital)

So it cancels two things: a building under construction (what it saves: 75% of the cost, the
drone) and a cocoon (the unit inside), when that is worth `min_value` (minerals + gas).

When: from the target's hit points and shields over the last `window_s`, how long it has at
that rate (a building under construction gains hit points as it builds: that is counted); it
is cancelled when that is at most `death_s` (a cocoon: `cocoon_death_s`, earlier: its unit comes
out with what the cocoon has left, and the cancel takes a step or two) and its work would not be
done before (a building's
build time from the game data x what is left of it; a cocoon's morph time less how long it has
been one). Not a target you commanded within `human_hold_s` (you may have cancelled or
re-ordered it yourself), nor one you command now (the lease rules). One command each, a lease of
one step. remind: "快取消!" (reminders.cancel_now), "Cancel now: <name>" on screen (ASCII).
"""

from __future__ import annotations

import math
from collections import deque
from typing import TYPE_CHECKING, Any

from copilot.config import AutoCancelConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Snapshot, UnitView

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

CANCEL_BUILDING = 314  # CANCEL_BUILDINPROGRESS (stableid BuildInProgress/Cancel; measured)
# a cocoon -> (the unit it gives back, the cancel SC2 takes, the unit it makes): measured
COCOONS: dict[str, tuple[str, int, str]] = {
    "BANELINGCOCOON": ("ZERGLING", 3659, "BANELING"),  # CANCEL (its listed 4125 is unnamed)
    "RAVAGERCOCOON": ("ROACH", 2331, "RAVAGER"),  # CANCEL_MORPHRAVAGER
}
REFUND = 0.75  # of a building's cost, cancelled under construction (measured: 75-76%)
DRONE = "DRONE"
DRONE_VALUE = 50  # a drone back (Zerg: the drone became the building)
FREE = frozenset({"CREEPTUMOR", "CREEPTUMORQUEEN", "CREEPTUMORBURROWED"})  # nothing to save
LOOPS_PER_S = 22.4


def hit_points(u: UnitView) -> float:
    return u.health_percentage * u.health_max + u.shield


class AutoCancel(MacroBase):
    """auto_cancel (module docstring)."""

    id = "auto_cancel"
    structures = True  # it leases buildings and cocoons, never army
    in_army_share = False

    def __init__(self, cfg: AutoCancelConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.cancel_cfg = cfg
        self.unit_types = frozenset()
        self._seen: dict[int, deque[tuple[int, float, float]]] = {}  # tag -> (loop, hp, progress)
        self._cocoon_since: dict[int, int] = {}  # cocoon tag -> loop first seen as one
        self._human: dict[int, int] = {}  # tag -> loop you last commanded it
        self._asked: dict[int, tuple[str, str, float]] = {}  # tag -> (kind, type, value)
        self._issued: set[int] = set()  # cancels sent (never again for that tag)
        self.build_s: dict[str, float] = {}  # type -> build (or morph) time, game data
        self.costs: dict[str, tuple[int, int]] = {}  # type -> (minerals, gas), game data
        self.hold_loops = seconds_to_loops(cfg.human_hold_s)
        self.window_loops = max(1, seconds_to_loops(cfg.window_s))
        self.screen: str | None = None  # remind mode: the ASCII line on screen
        self.cancels: dict[str, int] = {"building": 0, "cocoon": 0}
        self.saved = 0.0  # minerals + gas the cancels kept (estimated: REFUND, drones, units)
        self.saved_items: list[str] = []  # "m:ss TYPE value"
        self.lines = 0

    # ------------------------------------------------------------ game data

    async def bot_query(self, bot: BotAI) -> None:
        """Build times and costs of the types it may cancel (the game data; never a
        command). Once each type, when it is first seen."""
        from sc2.ids.unit_typeid import UnitTypeId

        names = {
            u.type_id.name
            for u in bot.structures
            if not u.is_ready and u.type_id.name not in self.build_s
        }
        names |= {made for _, (_, _, made) in COCOONS.items() if made not in self.build_s}
        names |= {source for source, _, _ in COCOONS.values() if source not in self.costs}
        for name in names:
            try:
                kind = UnitTypeId[name]
                data = bot.game_data.units.get(kind.value)
                if data is not None and data.cost.time:
                    self.build_s[name] = float(data.cost.time) / LOOPS_PER_S
                cost = bot.calculate_cost(kind)
                self.costs[name] = (int(cost.minerals), int(cost.vespene))
            except Exception:  # a type burnysc2 cannot price: never cancelled
                self.build_s.setdefault(name, 0.0)

    # ------------------------------------------------------------ watching

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        self._human[tag] = loop

    def targets(self, snap: Snapshot) -> list[UnitView]:
        """Own buildings under construction and cocoons."""
        return [
            u
            for u in snap.own.values()
            if snap.alive(u.tag)
            and (
                (u.is_structure and u.build_progress < 1.0 and u.type_name not in FREE)
                or u.type_name in COCOONS
            )
        ]

    def watch(self, snap: Snapshot) -> list[UnitView]:
        """Keep each target's recent hit points; the targets."""
        found = self.targets(snap)
        tags = {u.tag for u in found}
        self._seen = {t: q for t, q in self._seen.items() if t in tags}
        self._issued &= tags
        self._cocoon_since = {t: at for t, at in self._cocoon_since.items() if t in tags}
        for u in found:
            q = self._seen.setdefault(u.tag, deque())
            q.append((snap.loop, hit_points(u), u.build_progress))
            while q and snap.loop - q[0][0] > self.window_loops:
                q.popleft()
            if u.type_name in COCOONS:
                self._cocoon_since.setdefault(u.tag, snap.loop)
        return found

    def time_to_death(self, u: UnitView, snap: Snapshot) -> float:
        """Seconds left at the damage of the last window_s, or of its last third when that is
        more (math.inf: none). Damage that just began: the whole window still starts at full
        health, so a burst read as slow, and a ravager cocoon under six roaches died before it
        was cancelled (lean, 2026-11-26). Each rate is over at least its span, so one hit on a
        unit just seen is not a burst. A building under construction gains hit points as it
        builds, counted back in."""
        q = self._seen.get(u.tag)
        if not q or len(q) < 2:
            return math.inf
        loop1, hp1, progress1 = q[-1]
        rate = 0.0
        for span in (self.window_loops, max(1, self.window_loops // 3)):
            loop0, hp0, progress0 = next(s for s in q if loop1 - s[0] <= span)
            if loop0 >= loop1:
                continue
            dt = max(loop1 - loop0, span) / LOOPS_PER_S
            grown = max(0.0, progress1 - progress0) * u.health_max if u.is_structure else 0.0
            rate = max(rate, (hp0 + grown - hp1) / dt)
        return hp1 / rate if rate > 1e-6 else math.inf

    def time_left(self, u: UnitView, snap: Snapshot) -> float:
        """Seconds until its work is done (math.inf: not known yet)."""
        if u.type_name in COCOONS:
            made = COCOONS[u.type_name][2]
            total = self.build_s.get(made, 0.0)
            since = self._cocoon_since.get(u.tag, snap.loop)
            return max(0.0, total - (snap.loop - since) / LOOPS_PER_S) if total else math.inf
        total = self.build_s.get(u.type_name, 0.0)
        return (1.0 - u.build_progress) * total if total else math.inf

    def value(self, u: UnitView) -> float:
        """What a cancel keeps: minerals + gas (0: nothing known)."""
        if u.type_name in COCOONS:
            m, g = self.costs.get(COCOONS[u.type_name][0], (0, 0))
            return float(m + g)
        m, g = self.costs.get(u.type_name, (0, 0))
        drone = DRONE_VALUE if self.race.worker == DRONE else 0
        return REFUND * (m + g) + (drone if m + g else 0)

    def doomed(self, snap: Snapshot) -> list[tuple[UnitView, float, float]]:
        """(target, seconds left, value): about to die before it is done, worth min_value,
        not yours now."""
        c = self.cancel_cfg
        self._human = {t: at for t, at in self._human.items() if snap.loop - at <= self.hold_loops}
        out = []
        for u in self.watch(snap):
            if u.tag in self._human or u.tag in self._issued:
                continue
            if u.type_name in COCOONS and not c.cocoons:
                continue
            death = self.time_to_death(u, snap)
            limit = c.cocoon_death_s if u.type_name in COCOONS else c.death_s
            if death > limit or self.time_left(u, snap) <= death:
                continue
            worth = self.value(u)
            if worth < c.min_value:
                continue
            out.append((u, death, worth))
        return sorted(out, key=lambda x: (x[1], -x[2], x[0].tag))

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.screen = None
        out = []
        self._asked = {}
        for u, death, worth in self.doomed(snap):
            kind = "cocoon" if u.type_name in COCOONS else "building"
            self._asked[u.tag] = (kind, u.type_name, worth)
            reason = f"{u.type_name} dies in {death:.1f} s; cancel keeps {worth:.0f}"
            out.append(self.request(u.tag, reason=reason))
        return out

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        kind, name, worth = self._asked.get(unit.tag, ("building", unit.type_name, 0.0))
        self._issued.add(unit.tag)
        ability = COCOONS[name][1] if kind == "cocoon" and name in COCOONS else CANCEL_BUILDING
        self.cancels[kind] += 1
        self.saved += worth
        t = snap.time
        self.saved_items.append(f"{int(t // 60)}:{int(t % 60):02d} {name} {worth:.0f}")
        return Command(ability)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        """The step after the cancel was sent (or the target is gone)."""
        issued = lease.last_issued
        if issued is None:
            return unit.tag not in self._asked
        return snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        """remind: one line while something is about to die before it is done."""
        doomed = self.doomed(snap)
        if not doomed:
            self.screen = None
            return None
        name = doomed[0][0].type_name.title()
        key = self.reminder("cancel_now", snap)
        if key is not None:
            self.lines += 1
            self.screen = f"Cancel now: {name}"
        return key

    def report(self) -> dict[str, Any]:
        """The post-game summary's line and numbers (copilot.pipeline: behaviors' `report`)."""
        n = sum(self.cancels.values())
        return {
            "line": (
                f"cancels: {n} ({self.cancels['building']} buildings under construction, "
                f"{self.cancels['cocoon']} cocoons), kept about {self.saved:.0f} minerals + gas"
                f"; {self.lines} remind lines"
            ),
            "cancels": dict(self.cancels),
            "saved": round(self.saved),
            "items": list(self.saved_items),
            "lines": self.lines,
        }
