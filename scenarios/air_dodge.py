"""air_dodge: flying units under an enemy's corrosive bile and psionic storm, and a battlecruiser
in the middle of its Tactical Jump or its Yamato (Steven, 2026-12-14: "我们的大和怎么不会躲火蟑螂
的攻击呢?", "三个都改"; deviation 296: effect_dodge for flyers).

One game, unattended, not realtime, Terran in the arena, every other micro behavior off. Each
trial spawns ours at the arena's middle and the enemy's casters CASTER_GAP away (the opponent's
units, under debug_control_enemy, held). The synthetic human holds ours, so only the copilot
moves them; after SETTLE_S the casters cast at them:

  bile    a battlecruiser and a viking AIR_GAP apart, a ravager for each: each casts its
          corrosive bile at its target's center. On and off (`--trials` a side, at most
          MOST_A_SIDE)
  storm   a battlecruiser and a viking STORM_GAP apart, a high templar: a psionic storm at their
          middle (both inside). On, off
  jump    (on) a battlecruiser: the synthetic human orders a Tactical Jump JUMP_DIST away and,
          in the same step, a ravager casts its bile at the battlecruiser
  yamato  (on) a battlecruiser and an ultralisk YAMATO_GAP from it (in Yamato's range, out of
          its guns'): the synthetic human orders the Yamato at the ultralisk and, in the same
          step, a ravager casts its bile at the battlecruiser

Every trial also has BYSTANDERS idle marines BYSTANDER_GAP away, held: rule 5 lets micro leases
take at most lease.max_fraction of the army at once, and with a BC and a viking alone only one
dodged at a time (the first run: the BC waited for the viking and was hit).

A trial ends EFFECT_END_WAIT_S after the effect is gone and, for jump and yamato, as long again
after the battlecruiser carries the cast no more (the Yamato's shot flies; at most RUN_MAX_S).

Per trial: hits (our flyers that lost life) and damage (life lost, together), effect_dodge's
leases, the effect's time on the map. jump and yamato: the steps the battlecruiser carried the
cast, those with the bile on it (inside effect_dodge's trigger reach), those effect_dodge held
it meanwhile, whether effect_dodge took it once the cast was out; where it ended up (jump), the
ultralisk's life lost (yamato).

Facts (rule 3): bile and storm on a battlecruiser and a viking (the off trials' damage); the
game data's radius of the two effects; the burrowed lurker's weapon target in the game data
(Ground: its spines do not hit air, so threats.air_effects leaves LURKERMP out).

Verdict: FAIL when a trial did not finish or had no effect (the cast failed); a bile on trial
with a hit, or a bile off trial without one (no test); a storm on trial with as much damage as
the off one; effect_dodge without a lease in a bile or storm on trial, or with one in an off
trial; jump or yamato: the bile never on the battlecruiser while it carried the cast (no test),
effect_dodge holding it meanwhile, the jump not landed within LANDED of its target, the Yamato
not fired (the ultralisk lost less than YAMATO_HIT); any effect_dodge command the game refused.

Value rows: hits and damage taken, bile and storm, on and off.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import (
    ENERGY,
    find_pathable,
    plan,
    player,
    refusals,
    spawn_spot,
    vitality,
)
from scenarios.trials import Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BEHAVIOR = "effect_dodge"
BC, VIKING = UnitTypeId.BATTLECRUISER, UnitTypeId.VIKINGFIGHTER
RAVAGER, TEMPLAR, ULTRA = UnitTypeId.RAVAGER, UnitTypeId.HIGHTEMPLAR, UnitTypeId.ULTRALISK
BILE_CAST, STORM_CAST = AbilityId.EFFECT_CORROSIVEBILE, AbilityId.PSISTORM_PSISTORM
JUMP, YAMATO = AbilityId.EFFECT_TACTICALJUMP, AbilityId.YAMATO_YAMATOGUN  # 2358, 401
HOLD = AbilityId.HOLDPOSITION
BILE, STORM = "RAVAGERCORROSIVEBILECP", "PSISTORMPERSISTENT"
CASTS = {JUMP.value, YAMATO.value}
BILE_KIND, STORM_KIND, JUMP_KIND, YAMATO_KIND = "bile", "storm", "jump", "yamato"
EFFECT_OF = {BILE_KIND: BILE, STORM_KIND: STORM, JUMP_KIND: BILE, YAMATO_KIND: BILE}

MOST_A_SIDE = 3
CASTER_GAP = 8.5  # bile and storm reach 9 (+ the caster's radius); a BC's guns: 6 + 1.25 + 0.75
AIR_GAP = 3.5  # bile: the viking from the BC (one bile never reaches both)
STORM_GAP = 1.5  # storm (radius 1.5) at their middle: both inside
CASTER_SPREAD = 1.5  # the second ravager beside the first
JUMP_DIST = 12.0
YAMATO_GAP = 9.0  # Yamato reaches 10 edge to edge; the BC's guns 6 + 1.25 + 1.0 (the ultralisk)
SETTLE_S = 1.0
CAST_WAIT_S = 4.0  # no effect by then: the cast failed
EFFECT_END_WAIT_S = 1.0
RUN_MAX_S = 12.0  # a jump's order is on 5.5 s (scenario terran_repair)
LANDED = 2.5  # the jump: the BC this close to its target once the order went
YAMATO_HIT = 200.0  # the ultralisk's loss: Yamato's 240, armor does not lower it
HIT = 1.0  # life lost that counts as a hit
# Idle marines away from it all: rule 5 lets micro leases take at most lease.max_fraction (0.4)
# of the army at once, so with a BC and a viking alone only one dodged at a time (the first run:
# the BC waited for the viking's lease and was hit). A real army is bigger
BYSTANDERS = 3
BYSTANDER_GAP = 10.0
STORM_ENERGY = 75  # one storm (200: the computer cast a second one on its own)


@dataclass
class AirTrial(Trial):
    tags: dict[str, int] = field(default_factory=dict)  # bc, viking, caster1, caster2, ultra
    held: bool = False
    life: dict[int, float] = field(default_factory=dict)  # our flyers' life + shields at the cast
    target_life: float | None = None  # yamato: the ultralisk's at the cast
    jump_to: tuple[float, float] | None = None
    order_result: list[str] = field(default_factory=list)  # the game's answer to the human's
    cast_loop: int | None = None
    effect_loop: int | None = None
    effect_s: float | None = None  # the effect's time on the map
    no_effect: bool = False
    hits: int | None = None
    damage: float | None = None
    cast_steps: int = 0  # jump, yamato: steps the BC carried the cast
    danger_steps: int = 0  # ... with the bile on it (inside effect_dodge's trigger reach)
    held_steps: int = 0  # ... while effect_dodge held it
    taken_after: bool = False  # effect_dodge took it once the cast was out
    landed: float | None = None  # jump: the BC from its target after the order went
    radius: float | None = None  # the effect's radius in the observation
    lost: dict[str, float] = field(default_factory=dict)  # life lost by our flyer's type
    spots: list[tuple[float, float]] = field(default_factory=list)  # each effect seen (casts)
    bystanders: list[int] = field(default_factory=list)
    target_lost: float | None = None  # yamato: the ultralisk's life lost


class AirDodgeSpec(Spec):
    """The trials (the module docstring) as a spec of scenarios/trials.py."""

    name = "air_dodge"
    behavior = BEHAVIOR
    race = "terran"
    trial_type = AirTrial
    settle_s = 0.0  # ready(): SETTLE_S, the units found and held
    switch_at = "setup"
    gap_style = "next"
    group_off = False
    # nothing else moves our flyers (auto_join would send them at the casters)
    micro_off = (
        "auto_join",
        "kite",
        "low_hp_retreat",
        "unseen_fire",
        "march",
        "support_safety",
    )

    def __init__(self, trials: int) -> None:
        n = max(1, min(trials, MOST_A_SIDE))
        self.plan = [(on, BILE_KIND) for on in plan(n, True, n)]
        self.plan += [(True, STORM_KIND), (False, STORM_KIND), (True, JUMP_KIND)]
        self.plan += [(True, YAMATO_KIND)]
        self.spots: dict[str, Point2] = {}
        self.facts: dict[str, Any] = {}
        self.margin = 0.5  # effect_dodge's trigger margin (on_start: the config's)
        self.step = ""  # cast, effect, over
        self._gone_since: float | None = None
        self._cast_seen = False  # jump, yamato: the BC carried the cast
        self._cast_over: float | None = None  # ... and since when no more
        self._refused_before: dict[str, int] = {}

    def game_limit_s(self) -> int:
        return int(30 + 18 * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        await bot.client.debug_tech_tree()  # storm's research
        await bot.client.debug_upgrade()  # and the BC's Weapon Refit (Yamato)
        self.margin = bot.copilot.cfg.behaviors.effect_dodge.margin
        self._refused_before = refusals(bot, BEHAVIOR)
        from s2clientprotocol import data_pb2

        lurker = bot.game_data.units.get(UnitTypeId.LURKERMPBURROWED.value)
        weapons = list(lurker._proto.weapons) if lurker is not None else []
        self.facts["lurker_weapon_targets"] = [
            data_pb2.Weapon.TargetType.Name(w.type) for w in weapons
        ]

    # ------------------------------------------------------------ the layout

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, AirTrial) and rig.center is not None
        c = rig.center
        at = spawn_spot(bot, c, CASTER_GAP)
        d = Point2(((at.x - c.x) / CASTER_GAP, (at.y - c.y) / CASTER_GAP))
        side = Point2((-d.y, d.x))
        kind = trial.kind
        spots = {"bc": c, "caster1": at}
        aside = find_pathable(bot, c - side * BYSTANDER_GAP)
        if kind == BILE_KIND:
            spots["viking"] = c + side * AIR_GAP
            spots["caster2"] = find_pathable(bot, at + side * CASTER_SPREAD)
        elif kind == STORM_KIND:
            spots["viking"] = c + side * STORM_GAP
        elif kind == JUMP_KIND:
            to = find_pathable(bot, c - d * JUMP_DIST)
            trial.jump_to = (to.x, to.y)
        else:
            spots["ultra"] = find_pathable(bot, c + side * YAMATO_GAP)
        self.spots = spots
        own = player(bot.player_id)
        theirs = player(3 - bot.player_id)
        caster = TEMPLAR if kind == STORM_KIND else RAVAGER
        made = [(BC, 1, spots["bc"], own), (UnitTypeId.MARINE, BYSTANDERS, aside, own)]
        if "viking" in spots:
            made.append((VIKING, 1, spots["viking"], own))
        made += [(caster, 1, spots[n], theirs) for n in ("caster1", "caster2") if n in spots]
        if "ultra" in spots:
            made.append((ULTRA, 1, spots["ultra"], theirs))
        await bot.client.debug_create_unit(made)
        self.step = ""
        self._gone_since = None
        self._cast_seen, self._cast_over = False, None

    def _find(self, rig: TrialRig, bot: CopilotBot, trial: AirTrial) -> bool:
        kinds = {"bc": BC, "viking": VIKING, "ultra": ULTRA}
        caster = TEMPLAR if trial.kind == STORM_KIND else RAVAGER
        for name, spot in self.spots.items():
            if name in trial.tags:
                continue
            kind = kinds.get(name, caster)
            new = rig.own_new(bot, kind) if name in ("bc", "viking") else rig.enemy_new(bot, kind)
            free = [u for u in new if u.tag not in trial.tags.values()]
            if free:
                trial.tags[name] = min(free, key=lambda u: u.distance_to(spot)).tag
        if not trial.bystanders:
            marines = rig.own_new(bot, UnitTypeId.MARINE)
            if len(marines) >= BYSTANDERS:
                trial.bystanders = [u.tag for u in marines]
        return len(trial.tags) == len(self.spots) and bool(trial.bystanders)

    def unit(self, bot: CopilotBot, trial: AirTrial, name: str) -> Unit | None:
        tag = trial.tags.get(name)
        return bot.all_units.find_by_tag(tag) if tag is not None else None

    def ours(self, trial: AirTrial) -> list[int]:
        return [trial.tags[n] for n in ("bc", "viking") if n in trial.tags]

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, AirTrial)
        return t - rig.since >= SETTLE_S and trial.held

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, AirTrial)
        if t < 0:
            await self._settle(rig, bot, trial)
            return
        if self.step == "":
            await self._cast(rig, bot, trial)
            return
        self._watch(bot, trial)
        if self.step != "effect":
            return
        effect = self._effect(bot, trial)
        if trial.effect_loop is None:
            if effect:
                trial.effect_loop = bot.state.game_loop
                trial.radius = self._radius(bot, trial)
            elif t > CAST_WAIT_S:
                trial.no_effect = True
                self.step = "over"
            return
        if effect:
            for x, y in effect:
                if all(math.dist((x, y), q) > 0.5 for q in trial.spots):
                    trial.spots.append((round(x, 1), round(y, 1)))
            self._gone_since = None
            return
        if self._gone_since is None:
            self._gone_since = bot.time
            trial.effect_s = round((bot.state.game_loop - trial.effect_loop) / 22.4, 2)
        waited = bot.time - self._gone_since >= EFFECT_END_WAIT_S
        if trial.kind in (JUMP_KIND, YAMATO_KIND):  # and the cast out a while (the shot flies)
            over = self._cast_over
            waited = waited and over is not None and bot.time - over >= EFFECT_END_WAIT_S
        if waited or t > RUN_MAX_S:
            self.step = "over"

    async def _settle(self, rig: TrialRig, bot: CopilotBot, trial: AirTrial) -> None:
        if trial.held or not self._find(rig, bot, trial):
            return
        assert rig.human is not None
        await rig.human.order([*self.ours(trial), *trial.bystanders], HOLD)
        for name in ("caster1", "caster2", "ultra"):
            enemy = self.unit(bot, trial, name)
            if enemy is not None:
                enemy(HOLD)
        if trial.kind == STORM_KIND and "caster1" in trial.tags:
            await bot.client.debug_set_unit_value([trial.tags["caster1"]], ENERGY, STORM_ENERGY)
        trial.held = True

    async def _cast(self, rig: TrialRig, bot: CopilotBot, trial: AirTrial) -> None:
        """The human's order (jump, yamato) and the casts, in one step."""
        assert rig.human is not None
        bc = self.unit(bot, trial, "bc")
        if bc is None:
            rig.abort(trial, "no battlecruiser")
            return
        for tag in self.ours(trial):
            u = bot.all_units.find_by_tag(tag)
            trial.life[tag] = vitality(u) if u is not None else 0.0
        if trial.kind == JUMP_KIND and trial.jump_to is not None:
            await rig.human.order([bc.tag], JUMP, Point2(trial.jump_to))
            trial.order_result = list(rig.human.last_result)
        if trial.kind == YAMATO_KIND:
            ultra = self.unit(bot, trial, "ultra")
            if ultra is not None:
                trial.target_life = vitality(ultra)
                await rig.human.order([bc.tag], YAMATO, ultra.tag)
                trial.order_result = list(rig.human.last_result)
        caster = self.unit(bot, trial, "caster1")
        if trial.kind == STORM_KIND:
            viking = self.unit(bot, trial, "viking")
            middle = (
                bc.position if viking is None else Point2.center([bc.position, viking.position])
            )
            if caster is not None:
                caster(STORM_CAST, target=middle)
        else:
            if caster is not None:
                caster(BILE_CAST, target=bc.position)
            second, viking = self.unit(bot, trial, "caster2"), self.unit(bot, trial, "viking")
            if second is not None and viking is not None:
                second(BILE_CAST, target=viking.position)
        trial.cast_loop = bot.state.game_loop
        self.step = "effect"

    def _effect(self, bot: CopilotBot, trial: AirTrial) -> list[tuple[float, float]]:
        """The positions of the trial's effect on the map now."""
        name = EFFECT_OF[trial.kind]
        return [
            (p.x, p.y)
            for e in bot.state.effects
            if e.is_enemy and not isinstance(e.id, str) and e.id.name == name
            for p in e.positions
        ]

    def _radius(self, bot: CopilotBot, trial: AirTrial) -> float | None:
        name = EFFECT_OF[trial.kind]
        radii = [
            round(float(e.radius), 2)
            for e in bot.state.effects
            if e.is_enemy and not isinstance(e.id, str) and e.id.name == name
        ]
        return radii[0] if radii else None

    def _casting(self, bot: CopilotBot, trial: AirTrial) -> bool:
        bc = self.unit(bot, trial, "bc")
        return bc is not None and bool(bc.orders) and bc.orders[0].ability.id.value in CASTS

    def _watch(self, bot: CopilotBot, trial: AirTrial) -> None:
        """jump, yamato: each step, the BC's cast, the bile on it, effect_dodge's hold."""
        if trial.kind not in (JUMP_KIND, YAMATO_KIND):
            return
        bc = self.unit(bot, trial, "bc")
        if bc is None:
            return
        lease = bot.copilot.manager.leases.get(bc.tag)
        dodging = lease is not None and lease.behavior == BEHAVIOR
        if not self._casting(bot, trial):
            trial.taken_after |= dodging and trial.cast_steps > 0
            if self._cast_seen and self._cast_over is None:
                self._cast_over = bot.time
            return
        self._cast_seen, self._cast_over = True, None
        trial.cast_steps += 1
        reach = bot.copilot.cfg.threats.effects[BILE] + bc.radius + self.margin
        if any(
            math.dist((bc.position.x, bc.position.y), p) < reach for p in self._effect(bot, trial)
        ):
            trial.danger_steps += 1
        trial.held_steps += dodging

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.step == "over"

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, AirTrial)
        lost = []
        for name in ("bc", "viking"):
            tag = trial.tags.get(name)
            if tag is None or tag not in trial.life:
                continue
            u = bot.all_units.find_by_tag(tag)
            lost.append(max(0.0, trial.life[tag] - (vitality(u) if u is not None else 0.0)))
            trial.lost[name] = round(lost[-1], 1)
        if trial.radius is not None:
            self.facts.setdefault("radius", {})[EFFECT_OF[trial.kind]] = trial.radius
        trial.hits = sum(1 for x in lost if x >= HIT)
        trial.damage = round(sum(lost), 1)
        bc = self.unit(bot, trial, "bc")
        if trial.kind == JUMP_KIND and bc is not None and trial.jump_to is not None:
            trial.landed = round(bc.position.distance_to(Point2(trial.jump_to)), 2)
        if trial.kind == YAMATO_KIND and trial.target_life is not None:
            ultra = self.unit(bot, trial, "ultra")
            now = vitality(ultra) if ultra is not None else 0.0
            trial.target_lost = round(trial.target_life - now, 1)
        print(
            f"[air_dodge]   {trial.kind} {'on' if trial.on else 'off'}: hits {trial.hits}, "
            f"damage {trial.damage} {trial.lost}, effect {trial.effect_s} s, "
            f"effects {len(trial.spots)}, cast steps {trial.cast_steps}, "
            f"in danger {trial.danger_steps}, held {trial.held_steps}, landed {trial.landed}, "
            f"target lost {trial.target_lost}" + (", NO EFFECT" if trial.no_effect else ""),
            flush=True,
        )
        if trial.no_effect or trial.kind not in (BILE_KIND, STORM_KIND):
            return {}
        return {"hits": float(trial.hits), "damage": trial.damage}

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        now = refusals(bot, BEHAVIOR)
        self.facts["refused"] = {
            k: n - self._refused_before.get(k, 0)
            for k, n in now.items()
            if n > self._refused_before.get(k, 0)
        }

    # ------------------------------------------------------------ the verdict

    def numbers(self, trials: list[Trial]) -> dict[str, Any]:
        """The verdict's numbers from the trials (also without a game: tests)."""
        done = [t for t in trials if isinstance(t, AirTrial) and t.hits is not None]

        def of(kind: str, on: bool | None = None) -> list[AirTrial]:
            return [t for t in done if t.kind == kind and (on is None or t.on == on)]

        def avg(kind: str, on: bool, key: str) -> float | None:
            values = [float(getattr(t, key)) for t in of(kind, on) if not t.no_effect]
            return round(sum(values) / len(values), 2) if values else None

        return {
            "done": done,
            "missing": [t.index + 1 for t in done if t.no_effect],
            "bile_hits_on": [t.hits for t in of(BILE_KIND, True)],
            "bile_hits_off": [t.hits for t in of(BILE_KIND, False)],
            "bile_damage_on": avg(BILE_KIND, True, "damage"),
            "bile_damage_off": avg(BILE_KIND, False, "damage"),
            "storm_damage_on": avg(STORM_KIND, True, "damage"),
            "storm_damage_off": avg(STORM_KIND, False, "damage"),
            "no_lease_on": [
                t.index + 1
                for t in done
                if t.on and t.kind in (BILE_KIND, STORM_KIND) and not t.acquires
            ],
            "lease_off": [t.index + 1 for t in done if not t.on and t.acquires],
            "casts": of(JUMP_KIND) + of(YAMATO_KIND),
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        n = self.numbers(rig.trials)
        problems = []
        if len(n["done"]) < len(self.plan):
            return ["not every trial finished"]
        if n["missing"]:
            return [f"no effect in trials {n['missing']}: the cast failed"]
        if any(h for h in n["bile_hits_on"]):
            problems.append(f"bile hit a flyer with effect_dodge on: {n['bile_hits_on']}")
        if not all(n["bile_hits_off"]):
            problems.append(f"a bile off trial without a hit (no test): {n['bile_hits_off']}")
        on, off = n["storm_damage_on"], n["storm_damage_off"]
        if on is None or off is None or on >= off:
            problems.append(f"storm damage on {on} not below off {off}")
        if n["no_lease_on"]:
            problems.append(f"effect_dodge took nobody in on trials {n['no_lease_on']}")
        if n["lease_off"]:
            problems.append(f"effect_dodge took a unit in off trials {n['lease_off']}")
        for t in n["casts"]:
            if not t.danger_steps:
                problems.append(f"{t.kind}: the bile never on the BC during the cast (no test)")
            if t.held_steps:
                problems.append(f"{t.kind}: effect_dodge held the BC {t.held_steps} steps mid-cast")
            if t.kind == JUMP_KIND and (t.landed is None or t.landed > LANDED):
                problems.append(f"jump: the BC {t.landed} from its target")
            if t.kind == YAMATO_KIND and (t.target_lost is None or t.target_lost < YAMATO_HIT):
                problems.append(f"yamato: the ultralisk lost {t.target_lost} (not fired?)")
        if self.facts.get("refused"):
            problems.append(f"the game refused effect_dodge's commands: {self.facts['refused']}")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        n = self.numbers(rig.trials)
        return {
            "trials_planned": len(self.plan),
            "trials_done": len(n["done"]),
            "facts": self.facts,
            "bile_hits_on": n["bile_hits_on"],
            "bile_hits_off": n["bile_hits_off"],
            "bile_damage_on": n["bile_damage_on"],
            "bile_damage_off": n["bile_damage_off"],
            "storm_damage_on": n["storm_damage_on"],
            "storm_damage_off": n["storm_damage_off"],
            "casts": [
                {
                    "kind": t.kind,
                    "radius": t.radius,
                    "order_result": t.order_result,
                    "cast_steps": t.cast_steps,
                    "danger_steps": t.danger_steps,
                    "held_steps": t.held_steps,
                    "taken_after": t.taken_after,
                    "landed": t.landed,
                    "target_lost": t.target_lost,
                    "hits": t.hits,
                    "damage": t.damage,
                }
                for t in n["casts"]
            ],
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("flyers hit by bile (of 2)", "hits", "lower", BILE_KIND, "air_dodge-bile"),
            rig.row("damage taken from bile", "damage", "lower", BILE_KIND, "air_dodge-bile"),
            rig.row("flyers hit by storm (of 2)", "hits", "lower", STORM_KIND, "air_dodge-storm"),
            rig.row("damage taken from storm", "damage", "lower", STORM_KIND, "air_dodge-storm"),
        ]


def spec(cfg: Config, *, trials: int = 1, **_: object) -> AirDodgeSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return AirDodgeSpec(trials)


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials), run_prefix="scenario-air_dodge")
