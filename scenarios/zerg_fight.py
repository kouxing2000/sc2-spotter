"""The Zerg casts' fights (zerg_transfuse, zerg_bile: copilot/races/zerg_casts.py; zerg_lurker:
the shared auto_deploy's lurker row; docs/races/zerg.md Z40-Z42): one debug fight per trial,
the behavior on, or with --compare on and off in turn (on, off, on, off). Plays Zerg on
Simple64, unattended, not realtime, seed 1; only the behavior on (the rig's `quiet`: every macro
mode off, the coach off, MICRO_OFF and unseen_fire switched off); each run well under 3 minutes
of wall time. A spec of scenarios/trials.py's rig (the code audit's second batch, 2026-11-27;
it was its own FightScenario).

First the shared arena (scenarios/arena.py Clearing, in the spec's begin(); Steven, 2026-11-26:
"能不能直接把兵种做好, 设置好两军交战这样的场景? 因为这些都跟那些 building 没有关系啊"): every
unit of both sides killed but our depot behind our start and the enemy's town hall, the map kept
shown (`keep_map`: the opponent's units are ordered and counted wherever they are); for a fight
on creep (`creep`: a queen transfuses only standing on creep) creep tumors there, and the trials
wait for their creep (at most ARENA_WAIT_S, then on with a note). Not `micro_only`: that leaves
out every race behavior, these three too.

Each trial at the map centre (the map revealed): our units (debug; `hold`: the synthetic human
holds first, the lease rules' quiet time passes; the setup), then, after SETTLE_S, the
opponent's (debug, under debug_control_enemy) `gap` away (the run's start); `charge`: they
attack-move at our group every step, else they stand. The run ends when either side is gone, or
after FIGHT_S. Measured per trial: our units lost and their value (minerals + gas), the
opponent's units lost (and its `targets`), the behavior's casts. Then every unit the trial made
dies, by tag (the cannon too), and the next trial follows CLEANUP_S later.

PASS: every on trial cast at least once and every off trial never; with --compare also the main
number (the fight's `main`) is no worse on than off. With --compare scenario.json has
`value_rows` (own value lost, own lost, the opponent's lost, and the targets lost when the fight
has targets) for the value report; without it, none.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.arena import Clearing
from scenarios.common import player, spawn_spot
from scenarios.trials import Spec, Trial, TrialRig, alternating, failed, run_trials
from scenarios.zerg_common import MICRO_OFF

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SETTLE_S = 1.5  # after our units appear (and are held): the human's quiet time passes
FIGHT_S = 25.0
CLEANUP_S = 1.0
SPAWN_RADIUS = 6.0  # a trial's units are those of its types this near their spawn point
ARENA_WAIT_S = 20.0  # at most, for the tumors' creep under the arena
CREEP_SPOTS = ((0.0, 0.0), (4.0, 0.0), (-4.0, 0.0), (0.0, 4.0), (0.0, -4.0))  # tumors, offsets
CREEP_CHECK = ((0.0, 0.0), (2.0, 0.0), (-2.0, 0.0), (0.0, 2.0), (0.0, -2.0))  # creep there first
ENERGY = 1  # debug_set_unit_value
MEASURES = ("own_lost", "own_value_lost", "foes_lost", "targets_lost", "casts")


@dataclass(frozen=True)
class Fight:
    name: str  # the scenario
    behavior: str  # what it measures
    own: tuple[tuple[UnitTypeId, int], ...]
    foes: tuple[tuple[UnitTypeId, int], ...]
    gap: float  # the opponent's spawn from ours
    charge: bool  # they attack-move at us (else they stand: sieged tanks)
    hold: bool  # ours hold position (the synthetic human)
    # the number the verdict compares: own_value_lost (lower), foes_lost or targets_lost (higher)
    main: str
    energy: float = 0.0  # our casters' energy (queens)
    trials: int = 2  # each side
    targets: frozenset[str] = frozenset()  # targets_lost counts the opponent's of these types
    creep: bool = False  # the arena on creep (tumors)


@dataclass
class FightTrial(Trial):
    """`own` and `enemies` (the opponent's units) are the trial's, by tag."""

    own_lost: int = 0
    own_value_lost: int = 0
    foes_lost: int = 0
    targets_lost: int = 0
    casts: int = 0
    seconds: float = 0.0
    gap_end: float | None = None  # the two sides' closest at the end (did they meet?)
    items: list[str] = field(default_factory=list)  # what the behavior cast at


class FightSpec(Spec):
    race = "zerg"
    trial_type = FightTrial
    switch_at = "setup"  # the settle has the trial's mode too (held units, a caster's energy)
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = FIGHT_S
    micro_off = (*MICRO_OFF, "unseen_fire")
    arena = None  # the spec's own Clearing (begin): creep relative to the map's middle

    def __init__(self, fight: Fight, compare: bool) -> None:
        self.fight = fight
        self.name = fight.name
        self.behavior = fight.behavior
        self.compare = compare
        self.plan = alternating(fight.trials, compare)
        self.field: Clearing | None = None
        self.notes: list[str] = []
        self.foe_spot: Point2 | None = None
        self.values: dict[str, int] = {}
        self.types: dict[int, UnitTypeId] = {}  # this trial's own units, seen alive
        self.foe_types: dict[int, UnitTypeId] = {}
        self._spawned: set[int] = set()  # every unit a trial made: killed by tag after it
        self._casts = 0
        self._items = 0
        self._own: list[Unit] = []
        self._foes: list[Unit] = []
        self._fought = False  # a step of the fight seen (not only the one that found theirs)
        self._t = 0.0

    # ------------------------------------------------------------ the arena

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        assert rig.center is not None
        center = rig.center
        self.foe_spot = spawn_spot(bot, center, self.fight.gap)
        # keep_map: every unit in sight, the opponent's can be ordered and counted wherever
        # they are (the first runs: marines spawned out of our sight never charged, or left it
        # and were counted as lost)
        creep = self.fight.creep
        self.field = Clearing(
            keep_map=True,
            creep=[center.offset(d) for d in CREEP_SPOTS] if creep else [],
            creep_check=[center.offset(d) for d in CREEP_CHECK] if creep else None,
            creep_wait_s=ARENA_WAIT_S,
        )
        await self.field.start(bot)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        assert self.field is not None
        if not await self.field.step(bot, rig.center):
            return False
        if self.field.note:
            self.notes.append(self.field.note)
        return True

    # ------------------------------------------------------------ the counts

    def behavior_of(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors[self.fight.behavior]

    def casts(self, bot: CopilotBot) -> int:
        """The behavior's count so far: a cast's `cast`; auto_deploy's deploys (where they
        stopped and on the way: zerg_lurker)."""
        behavior = self.behavior_of(bot)
        cast = getattr(behavior, "cast", None)
        if isinstance(cast, int):
            return cast
        stats = getattr(behavior, "stats", {})
        return int(stats.get("deploys", 0)) + int(stats.get("engaged", 0))

    def value(self, bot: CopilotBot, kind: UnitTypeId) -> int:
        if kind.name not in self.values:
            cost = bot.calculate_cost(kind)
            self.values[kind.name] = int(cost.minerals + cost.vespene)
        return self.values[kind.name]

    # ------------------------------------------------------------ a trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        self.types, self.foe_types = {}, {}
        me = player(bot.player_id)
        await bot.client.debug_create_unit([(k, n, rig.center, me) for k, n in self.fight.own])

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if t < 0:
            await self._settle(rig, bot, trial)
        else:
            self._fight(rig, bot, trial, t)

    async def _settle(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """Our units, once they are there: their energy, the human's hold."""
        assert rig.center is not None and rig.human is not None
        if trial.own:
            return
        f, center = self.fight, rig.center
        kinds = {k for k, _ in f.own}
        mine = [
            u
            for u in bot.units
            if u.tag not in rig.known
            and u.type_id in kinds
            and u.distance_to(center) <= SPAWN_RADIUS
        ]
        if not mine:
            return
        trial.own = sorted(u.tag for u in mine)
        self._spawned |= set(trial.own)
        if f.energy:
            casters = [u.tag for u in mine if u.energy_max > 0]
            if casters:
                await bot.client.debug_set_unit_value(casters, ENERGY, f.energy)
        if f.hold:
            await rig.human.order(trial.own, AbilityId.HOLDPOSITION_HOLD)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return bool(trial.own)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert self.foe_spot is not None
        foe = player(3 - bot.player_id)
        spot = self.foe_spot
        await bot.client.debug_create_unit([(k, n, spot, foe) for k, n in self.fight.foes])
        self._casts = self.casts(bot)
        self._items = len(self.behavior_of(bot).report().get("items", []))
        self._own, self._foes, self._fought = [], [], False

    def _fight(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert self.foe_spot is not None
        f, spot = self.fight, self.foe_spot
        self._t = t
        if not trial.enemies:
            kinds = {k for k, _ in f.foes}
            foes = [
                u
                for u in (*bot.enemy_units, *bot.enemy_structures)
                if u.tag not in rig.enemy_known
                and u.type_id in kinds
                and u.distance_to(spot) <= SPAWN_RADIUS
            ]
            trial.enemies = sorted(u.tag for u in foes)
            self._spawned |= set(trial.enemies)
            self.foe_types = {u.tag: u.type_id for u in foes}
            return
        own = [u for u in bot.units if u.tag in set(trial.own)]
        self.types.update({u.tag: u.type_id for u in own})
        theirs = set(trial.enemies)
        foes = [u for u in (*bot.enemy_units, *bot.enemy_structures) if u.tag in theirs]
        if f.charge and own:
            # every step: the computer gives them its own orders between ours (as lowhp)
            for u in foes:
                u.attack(own[0].position)  # the opponent's unit, under debug_control_enemy
        self._own, self._foes, self._fought = own, foes, True

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self._fought and not (self._own and self._foes)

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, FightTrial)
        own, foes = self._own, self._foes
        alive = {u.tag for u in own}
        trial.own_lost = len(trial.own) - len(alive)
        trial.foes_lost = len(trial.enemies) - len(foes)
        standing = {u.tag for u in foes}
        trial.targets_lost = sum(
            1
            for tag, kind in self.foe_types.items()
            if kind.name in self.fight.targets and tag not in standing
        )
        trial.seconds = round(self._t, 1)
        pairs = [a.distance_to(b) for a in own for b in foes]
        trial.gap_end = round(min(pairs), 1) if pairs else None
        trial.own_value_lost = sum(
            self.value(bot, self.types[tag])
            for tag in trial.own
            if tag not in alive and tag in self.types
        )
        trial.casts = self.casts(bot) - self._casts
        trial.items = list(self.behavior_of(bot).report().get("items", []))[self._items :]
        return {key: float(getattr(trial, key)) for key in MEASURES}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        # by tag, only what the trial made (the map is revealed: the opponent's base is in
        # sight too); one left over fought in the next trial (the first runs: 9 of 8 marines)
        if self._spawned:
            await bot.client.debug_kill_unit(sorted(self._spawned))
        self._spawned = set()

    # ------------------------------------------------------------ the verdict

    def checks(self, rig: TrialRig) -> dict[str, bool]:
        on, off = rig.of(True), rig.of(False)
        casts = {t.index: t.measures.get("casts", 0.0) for t in rig.of()}
        ok = {
            "on_casts": bool(on) and all(casts[x.index] >= 1 for x in on),
            "off_never": all(casts[x.index] == 0 for x in off),
        }
        if self.compare and on and off:
            main = self.fight.main
            lower = main not in ("foes_lost", "targets_lost")
            a, b = rig.side(main, True), rig.side(main, False)
            if a is not None and b is not None:
                ok["main_no_worse"] = a <= b if lower else a >= b
        return ok

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.checks(rig))

    def report(self, rig: TrialRig) -> dict[str, Any]:
        means = {
            side: {key: rig.side(key, on) for key in MEASURES}
            for side, on in (("on", True), ("off", False))
        }
        return {"ok": self.checks(rig), "means": means, "notes": list(self.notes)}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        if not self.compare:
            return []
        keys = [("own_value_lost", "lower"), ("own_lost", "lower"), ("foes_lost", "higher")]
        if self.fight.targets:
            keys.append(("targets_lost", "higher"))
        return [rig.row(key.replace("_", " "), key, better) for key, better in keys]


def run_fight(cfg: Config, fight: Fight, compare: bool) -> int:
    return run_trials(cfg, FightSpec(fight, compare))


def fight_spec(fight: Fight, compare: bool) -> FightSpec:
    """A fight's spec (each fight's spec(): also a part of a group, scenarios/together.py)."""
    return FightSpec(fight, compare)


TRANSFUSE = Fight(
    name="zerg_transfuse",
    behavior="auto_transfuse",
    own=((UnitTypeId.ROACH, 4), (UnitTypeId.QUEEN, 2)),
    # a close fight where the damage spreads (melee): marines focused one roach down through
    # a heal (6 and 9 marines: the same losses on and off); 4 zealots about match us
    foes=((UnitTypeId.ZEALOT, 4),),
    gap=10.0,
    charge=True,
    hold=False,  # held roaches (range 4) never reach marines that stop at their 5
    main="own_value_lost",
    energy=200.0,
    trials=3,
    creep=True,  # SC2 refuses a transfusion from a queen off creep (scenario zerg_casts)
)
BILE = Fight(
    name="zerg_bile",
    behavior="auto_bile",
    own=((UnitTypeId.RAVAGER, 4),),
    # an unpowered cannon (no pylon): a building target that does not shoot; the sieged tanks
    # outrange the held ravagers (13 vs 6): only biles reach them
    foes=((UnitTypeId.SIEGETANKSIEGED, 2), (UnitTypeId.PHOTONCANNON, 1)),
    gap=8.5,
    charge=False,
    hold=True,
    main="targets_lost",
    targets=frozenset({"SIEGETANKSIEGED", "PHOTONCANNON"}),
)
# the shared auto_deploy's lurker row (Z42): off, an unburrowed lurker has no weapon
LURKER = Fight(
    name="zerg_lurker",
    behavior="auto_deploy",
    own=((UnitTypeId.LURKERMP, 2),),
    foes=((UnitTypeId.MARINE, 8),),
    gap=14.0,
    charge=True,
    hold=False,
    main="foes_lost",
)
