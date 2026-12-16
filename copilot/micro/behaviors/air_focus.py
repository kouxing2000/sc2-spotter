"""air_focus: an army all in the air shoots the enemy's anti-air first (Steven, 2026-12-15:
"我觉得如果我们都是空军的话，那我们应该优先打那些能防空的单位啊", then
"新行为：全空军时自动点防空"). Deviation 306.

  units    own flying army units with a weapon (the game data's, or `threats.weapon_ranges`: a
           carrier's interceptors, a void ray's beam; copilot/micro/air.py), not `skip_types`
           (a sieged liberator: it shoots only in its zone)
  when     your last order to the unit was an a-move (an attack on a point; the hook
           note_human_command), or you gave it none and it attacks or stands: never when you
           sent it at an enemy of your choosing (an attack or a right-click on a unit), or
           moved it. Not its current order: a carrier on your a-move shows the zealot it
           picked as its target (scenario air_focus, 2026-12-15: taken only once the zealots
           were dead, 12 s in, on and off alike); every army unit of ours
           within `army_radius` of it flies (`all_air`: a stalker or a marine there, and it is
           not); and an enemy that can shoot air (units and structures: a marine, a hydralisk,
           a queen, a turret, a spore, a cannon; Air.anti_air) is in its range + `range_slack`
           and it can shoot that enemy (a viking only flyers)
  step     attack that enemy: the one in range with the least life + shields left (as kite
           picks), kept while it lives and stays within its range + `keep_slack` (a carrier's
           interceptors do not change targets every step); when it dies, the next one: in range
           first (least life), then one within range + `keep_slack` (it flies the last bit
           itself to shoot it)
  done     no such enemy within its range + `keep_slack`, or a ground unit of ours came near
           (not all air). Not range_slack: the marines the first ones' deaths left 0.1-0.7
           beyond it ended the lease, and your a-move, restored, went for the zealots in front
           (scenario air_focus 2026-12-15, after deviation 312 restored it as an attack: the
           marines died at 13.6 s on, 13.3 s off; deviation 341)
  kite     a flyer kite takes (it steps back while its weapon cools) shoots the same way when
           air_focus is on and the units near it are all air (Kite.wire: this behavior's
           `prefers`): kite keeps the unit, priority 45 over this behavior's 44
  targets  only enemies an attack can be ordered on (not burrowed, not invulnerable, in our
           vision, not one the game refused within `refused_target_s`), as kite's
  default  priority 44 (below kite 45, low_hp_retreat 50, yamato 47; above auto_join 40), at
           most 8 s, restore "prior" (your a-move goes on); not in rule 5's army share
           (`army_share`): every carrier of the fight may switch at once
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import AirFocusConfig, ThreatsConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import edge
from copilot.micro.strength import ATTACKS
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

ATTACK = AbilityId.ATTACK_ATTACK.value  # the command kite sends too
INTERCEPTOR = "INTERCEPTOR"  # a carrier's: flies, never a unit of the army to weigh


class AirFocus(BehaviorBase):
    id = "air_focus"

    def __init__(self, cfg: AirFocusConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.focus = cfg
        self.in_army_share = cfg.army_share
        self.air = Air.of_config(threats)
        self.skip = frozenset(cfg.skip_types)
        self.target: dict[int, int] = {}  # unit -> the enemy it was sent at
        self.refused: dict[int, int] = {}  # enemy -> loop: refused as a target until then
        self.refused_loops = seconds_to_loops(cfg.refused_target_s)
        # unit -> your last order to it was an a-move (True) or another (False): note_human_command
        self.amoved: dict[int, bool] = {}

    # ------------------------------------------------------------ who and what

    def flyer(self, unit: UnitView, snap: Snapshot) -> bool:
        """One of ours that air_focus may send: a flying army unit with a weapon."""
        return (
            unit.is_flying
            and not unit.is_structure
            and unit.build_progress >= 1.0
            and unit.type_name not in snap.non_army
            and unit.type_name not in self.skip
            and unit.type_name != INTERCEPTOR
            and snap.alive(unit.tag)
            and self.air.armed(unit)
        )

    def all_air(self, unit: UnitView, snap: Snapshot) -> bool:
        """Every army unit of ours within army_radius of it flies (it among them)."""
        reach = self.focus.army_radius
        for u in snap.own.values():
            if (
                u.is_structure
                or u.type_name in snap.non_army
                or u.build_progress < 1.0
                or not snap.alive(u.tag)
                or distance(u.position, unit.position) > reach
            ):
                continue
            if not u.is_flying:
                return False
        return True

    def your_amove(self, unit: UnitView) -> bool:
        """Your last order to it was an a-move; none given: it attacks (on an a-move the bot
        gave, a target it picked) or stands. Not sent at an enemy by you, not moved."""
        yours = self.amoved.get(unit.tag)
        if yours is not None:
            return yours
        order = unit.order
        return order is None or order.ability_id in ATTACKS

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Each of your orders to an own unit (the pipeline's hook): an a-move, or not."""
        self.amoved[tag] = observed.ability_id in ATTACKS and observed.target_tag is None

    def targetable(self, e: UnitView, snap: Snapshot) -> bool:
        return (
            not e.is_burrowed
            and not e.invulnerable
            and e.tag not in snap.enemy_unseen
            and self.refused.get(e.tag, -1) < snap.loop
        )

    def anti_air_in_range(
        self, unit: UnitView, snap: Snapshot, slack: float | None = None
    ) -> list[UnitView]:
        """Enemies that can shoot air, in its range + `slack` (range_slack by default), that it
        can shoot."""
        if slack is None:
            slack = self.focus.range_slack
        out = []
        for a in self.air.anti_air(snap):
            ours = self.air.against(unit, a)
            if ours > 0 and self.targetable(a, snap) and edge(unit, a) <= ours + slack:
                out.append(a)
        return out

    def pick(self, unit: UnitView, snap: Snapshot, slack: float | None = None) -> UnitView | None:
        """Among the anti-air within its range + `slack` (range_slack by default): the one it
        was sent at while that is still there, else one in range (range_slack) before one
        beyond, the least life + shields left first."""
        close = self.anti_air_in_range(unit, snap, slack)
        if not close:
            return None
        kept = self.target.get(unit.tag)
        for a in close:
            if a.tag == kept:
                return a
        slack_in = self.focus.range_slack

        def rank(a: UnitView) -> tuple[bool, float, float, int]:
            at = edge(unit, a)
            return (at > self.air.against(unit, a) + slack_in, a.hit_points, at, a.tag)

        return min(close, key=rank)

    @property
    def keep_slack(self) -> float:
        """While it has the unit: keep_slack, never less than range_slack (what started it)."""
        return max(self.focus.keep_slack, self.focus.range_slack)

    def prefers(self, unit: UnitView, snap: Snapshot) -> bool:
        """Kite's flyer shoots anti-air first (Kite.target_in_range): ours near it all air."""
        return self.focus.kite_too and unit.is_flying and self.all_air(unit, snap)

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        if len(self.amoved) > len(snap.own) + 200:  # your orders to units that died
            self.amoved = {t: v for t, v in self.amoved.items() if t in snap.own}
        if not self.air.anti_air(snap):
            return []  # no anti-air in sight (most steps of a game)
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.flyer(unit, snap) or not self.your_amove(unit):
                continue
            target = self.pick(unit, snap)
            if target is None or not self.all_air(unit, snap):
                continue
            reason = f"air_focus: {target.type_name} shoots air, in range"
            found.append((edge(unit, target), self.request(unit.tag, reason=reason)))
        found.sort(key=lambda item: item[0])  # the nearest first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        target = self.pick(unit, snap, self.keep_slack)
        if target is None:
            self.target.pop(unit.tag, None)
            return None
        self.target[unit.tag] = target.tag
        return Command(ATTACK, target_tag=target.tag)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        keep = self.keep_slack
        if not self.anti_air_in_range(unit, snap, keep) or not self.all_air(unit, snap):
            self.target.pop(unit.tag, None)
            return True
        return False

    def note_refused_target(self, target: int, result: str, loop: int) -> None:
        """The game refused an attack on `target` (the pipeline's hook): not sent at it again
        for a while."""
        self.refused[target] = loop + self.refused_loops
        self.refused = {t: until for t, until in self.refused.items() if until >= loop}
