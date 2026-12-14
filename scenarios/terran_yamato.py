"""terran_yamato: the Battlecruiser's Yamato Cannon in this SC2, and auto_yamato (Steven,
2026-12-10, "三项都做"; deviations 245-249). Plays Terran on Simple64 in the shared arena,
unattended, without realtime; about 25 s of wall time.

  facts     (auto_yamato off) rule 3: the game data's cast range; whether the game lists Yamato
            (YAMATO_YAMATOGUN, 401) for a fresh Battlecruiser before any research, and after
            debug_upgrade (the Weapon Refit research, BATTLECRUISERENABLESPECIALIZATIONS); then
            the synthetic human casts, as a player would (the BCs on hold position first, so
            their guns stay off the ultralisks, which cannot shoot up and hold still):
              cancel  your order during the channel, CANCEL_AFTER_S after the Yamato: BC3 at
                      ULTRA4 then a move ("move"), BC6 at ULTRA5 then a stop ("stop"). Their
                      raw orders, whether the ultralisk is hit, whether the game lists Yamato
                      for the BC at 2 s and at 5 s (spent or not)
              near    BC1 at ULTRA1 (in range): the order to the hit, the damage (the biggest
                      one-step drop), when the order goes, the cooldown (the game lists it again)
              far     BC2 at ULTRA2, FAR_GAP away: where BC2 stops to cast (centre and edge
                      distance), the stop to the hit
              probes  BC4 and BC5 just inside and just outside the range (edge to edge)
Then auto_yamato's own trials, two fresh BCs (on hold: their guns, range 6, stay off) BC_GAP
from enemies that hold still (the opponent's, under debug_control_enemy):
  thor      on auto, a Thor and MARINES marines: one Yamato, at the Thor; none at the marines
            (not worth it), and no second one (160 left: less than a whole Yamato)
  capitals  on auto, a Carrier and a Tempest: two Yamatos, one BC each, different targets
  human     the synthetic human fires BC1 at the Thor; auto_yamato on once his order is on:
            BC2 fires nothing (his shot is on the way, then the Thor is at 160)
  remind    on remind, a Thor: the line said, no cast, no lease
  cheap     on auto, a Ravager (200: below min_value 250) and a Corruptor (250, 200 life: half a
            Yamato or more left; 2026-12-13, deviation 253): one Yamato, at the Corruptor, none
            at the Ravager; the Corruptor dies of it and auto_yamato counts that as a hit,
            killed (deviation 254: its summary said "0 hits seen" for Steven's 12 casts)
Every fight trial: each Yamato order hits its target within LAND_S of going (the order goes as
the shot is fired: nothing cut it), auto_yamato's leases end as done, not as your take-back
(the game's attack after the shot is ATTACK_BATTLECRUISER: deviation 248), and the game refuses
none of its commands (the casts, the restores). Recorded too: the BC's raw orders a second after
the shot, and how long the game's attack at the target stays its first order (`tail_s`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import available, find_pathable, offset, refusals, spawn
from scenarios.terran_rig import TerranSpec
from scenarios.trials import ArenaSetup, Trial, TrialRig, failed, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_yamato"
YAMATO = AbilityId.YAMATO_YAMATOGUN  # 401
MOVE = AbilityId.MOVE_MOVE
HOLD = AbilityId.HOLDPOSITION_HOLD
STOP = AbilityId.STOP_STOP
REFIT = UpgradeId.BATTLECRUISERENABLESPECIALIZATIONS.name
BC = UnitTypeId.BATTLECRUISER
ULTRA = UnitTypeId.ULTRALISK
NEAR_GAP = 9.5  # BC1 to ULTRA1, centre to centre: within the cast range, beyond the guns (6)
FAR_GAP = 16.0  # BC2 to ULTRA2: BC2 must fly in to cast
CANCEL_AFTER_S = 0.25
ASK_EVERY_S = 0.5  # the cooldown: the game asked this often
FACTS_MAX_S = 130.0
HOLD_AGAIN_S = 1.0
HIT_DROP = 100.0  # a one-step drop this big is the Yamato
# the range's edge: BC4 this far (centre) from ULTRA3, edge 9.75: in range edge to edge; BC5 at
# PROBE_OUT, edge 10.25: out of it. Does each cast where it stands?
PROBE_IN, PROBE_OUT = 12.0, 12.5
BCS = ("bc1", "bc2", "bc3", "bc4", "bc5", "bc6")
ULTRAS = ("ultra1", "ultra2", "ultra3", "ultra4", "ultra5")
# the cancel tests: name -> (BC, its ultralisk, your order during the channel)
CANCELS = {"move": ("bc3", "ultra4", MOVE), "stop": ("bc6", "ultra5", STOP)}
FACTS, THOR, CAPITALS, HUMAN, REMIND = "facts", "thor", "capitals", "human", "remind"
CHEAP = "cheap"
BC_GAP = 9.0  # a fight trial's BCs to the enemy, centre to centre (in range, out of the guns)
MARINES = 4
FIGHT_MAX_S = 12.0
AFTER_HIT_S = 3.0  # a fight trial goes on this long after its last hit (no second Yamato)
REMIND_S = 3.0
HUMAN_AT_S = 0.3  # the human's Yamato, this long into the run
LAND_S = 1.5  # a Yamato order gone: its target is hit within this (the shot's flight)
BC_ATTACK = AbilityId.ATTACK_BATTLECRUISER.value  # 3771: the game's, after the shot
AFTER_ORDERS_S = 1.0  # the BC's orders this long after its Yamato order went (the restore)


@dataclass
class Facts:
    research_at_start: bool | None = None  # Weapon Refit already ours (an earlier part's cheat)
    listed_at_start: bool | None = None  # 401 listed before any upgrade
    upgraded: bool = False  # debug_upgrade called here
    listed_after_upgrade: bool | None = None
    refit_after: bool | None = None  # Weapon Refit in our upgrades after
    game_data: dict[str, Any] = field(default_factory=dict)
    cancel: dict[str, Any] = field(default_factory=dict)
    near: dict[str, Any] = field(default_factory=dict)
    far: dict[str, Any] = field(default_factory=dict)
    probes: dict[str, Any] = field(default_factory=dict)  # bc4, bc5: moved to cast or not
    notes: list[str] = field(default_factory=list)


@dataclass
class YamatoTrial(Trial):
    casts: int = 0  # auto_yamato's casts in the trial
    lines: int = 0  # its remind lines in the trial
    items: list[str] = field(default_factory=list)  # its casts: "m:ss TYPE"
    aims: list[str] = field(default_factory=list)  # "bc1>thor": a BC seen carrying a Yamato
    hits: list[str] = field(default_factory=list)  # "t name drop"
    hit_at: dict[str, float] = field(default_factory=dict)  # target -> its first hit
    damage: list[float] = field(default_factory=list)  # each hit's life + shields lost
    fired: list[str] = field(default_factory=list)  # "t bc": its Yamato order went
    cut: list[str] = field(default_factory=list)  # a Yamato order gone, no hit within LAND_S
    takebacks: int = 0  # auto_yamato's leases ended as your take-back (none of yours here)
    hits_seen: int = 0  # auto_yamato's own count in the trial (its summary's "hits seen")
    killed: int = 0  # ... of them, the target died (deviation 254)
    orders_after: dict[str, list[int]] = field(default_factory=dict)  # raw, AFTER_ORDERS_S on
    # the game's attack at the target after the shot (ATTACK_BATTLECRUISER): how long it is the
    # BC's first order (our restore waits behind it)
    tail_s: dict[str, float] = field(default_factory=dict)
    human_sent: float = 0.0  # human: his Yamato's time
    auto_from: float = 0.0  # human: auto_yamato on from (his order seen on BC1)
    checks: dict[str, bool] = field(default_factory=dict)


def life_of(u: Unit) -> float:
    return float(u.health + u.shield)


class YamatoSpec(TerranSpec):
    name = "terran_yamato"
    behavior = SKILL
    trial_type = YamatoTrial
    duration_s = None  # done() ends each run
    arena = ArenaSetup(keep_map=True)  # FAR's target is beyond the BC's sight
    # nothing else moves the BCs (auto_join would send them at the enemy)
    micro_off = ("auto_join", "march", "kite", "low_hp_retreat", "support_safety")

    def __init__(self) -> None:
        self.plan = [
            (False, FACTS),
            (True, THOR),
            (True, CAPITALS),
            (True, HUMAN),
            (True, REMIND),
            (True, CHEAP),
        ]
        self.facts = Facts()
        self.tags: dict[str, int] = {}
        self.spots: dict[str, Point2] = {}
        self.done_steps: set[str] = set()
        self._held_at = -10.0
        self._asked_at = -10.0
        self._where: dict[str, Point2] = {}
        self._life: dict[str, float] = {}
        self.layout: dict[str, tuple[UnitTypeId, Point2]] = {}
        self._aim_from: dict[str, tuple[str, float]] = {}
        self._fired: dict[str, tuple[str, float, float]] = {}  # bc -> (target, aimed, gone)
        self.takebacks_before = 0
        self.cast_before = 0
        self.lines_before = 0
        self.hits_before = 0
        self.killed_before = 0
        self.end_at: float | None = None
        self.refused: dict[str, int] = {}

    def game_limit_s(self) -> int:
        return int(40 + FACTS_MAX_S + 5 * (FIGHT_MAX_S + 3.0))

    # ------------------------------------------------------------ setup

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None and isinstance(trial, YamatoTrial)
        if trial.kind != FACTS:
            await self._setup_fight(rig, bot, trial)
            return
        c = rig.center
        u1 = find_pathable(bot, offset(c, 5.0, -6.0))
        u2 = find_pathable(bot, offset(c, 10.0, 6.0))
        u3 = find_pathable(bot, offset(c, -6.0, 0.0))
        # away from the enemy's start (a BC attacks its target after the Yamato: run 120129
        # had BC3 kill their hatchery and win the game)
        u4 = find_pathable(bot, offset(c, -2.0, 8.0))
        u5 = find_pathable(bot, offset(c, -4.0, 16.0))
        self.spots = {
            "bc1": offset(u1, -NEAR_GAP),
            "bc3": offset(u4, -NEAR_GAP),
            "bc6": offset(u5, -NEAR_GAP),
            "bc2": offset(u2, -FAR_GAP),
            "bc4": offset(u3, 0.0, PROBE_IN),
            "bc5": offset(u3, 0.0, -PROBE_OUT),
            "ultra1": u1,
            "ultra2": u2,
            "ultra3": u3,
            "ultra4": u4,
            "ultra5": u5,
        }
        for name in BCS:
            await spawn(bot, BC, self.spots[name])
        for name in ULTRAS:
            await spawn(bot, ULTRA, self.spots[name], own=False)

    def _find(self, rig: TrialRig, bot: CopilotBot) -> bool:
        bcs = [u for u in bot.units(BC) if u.tag not in rig.known]
        ultras = [u for u in bot.enemy_units(ULTRA) if u.tag not in rig.enemy_known]
        if len(bcs) < len(BCS) or len(ultras) < len(ULTRAS):
            return False
        for name in BCS:
            spot = self.spots[name]
            self.tags[name] = min(bcs, key=lambda u: u.distance_to(spot)).tag
        for name in ULTRAS:
            spot = self.spots[name]
            self.tags[name] = min(ultras, key=lambda u: u.distance_to(spot)).tag
        return len(set(self.tags.values())) == len(BCS) + len(ULTRAS)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if trial.kind != FACTS:
            return self._find_fight(rig, bot)
        return self._find(rig, bot)

    def unit(self, bot: CopilotBot, name: str) -> Unit | None:
        tag = self.tags.get(name)
        return bot.all_units.find_by_tag(tag) if tag is not None else None

    # ------------------------------------------------------------ the facts

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, YamatoTrial)
        if trial.kind != FACTS:
            await self._start_fight(rig, bot, trial)
            return
        f = self.facts
        assert rig.human is not None
        trial.own = [self.tags[n] for n in BCS]
        trial.enemies = [self.tags[n] for n in ULTRAS]
        await rig.human.order(trial.own, HOLD)  # their guns stay off the ultralisks
        f.research_at_start = REFIT in {u.name for u in bot.state.upgrades}
        a = bot.game_data.abilities.get(YAMATO.value)
        if a is not None:
            p = a._proto
            f.game_data["401"] = {
                "link": p.link_name,
                "button": p.button_name,
                "cast_range": round(p.cast_range, 2),
                "available": p.available,
            }
        bc = self.unit(bot, "bc1")
        ultra = self.unit(bot, "ultra1")
        if bc is not None:
            data = bot.game_data.units.get(BC.value)
            f.game_data["bc"] = {
                "radius": round(bc.radius, 3),
                "energy": [bc.energy, bc.energy_max],
                "life": bc.health_max,
                "armor": data._proto.armor if data is not None else None,
                "weapons": len(data._proto.weapons) if data is not None else None,
                "sight": round(bc.sight_range, 2),
            }
        if ultra is not None:
            data = bot.game_data.units.get(ULTRA.value)
            f.game_data["ultralisk"] = {
                "radius": round(ultra.radius, 3),
                "life": ultra.health_max,
                "armor": data._proto.armor if data is not None else None,
                "armor_level": ultra._proto.armor_upgrade_level,
            }
        found = await available(bot, [self.tags["bc1"]])
        f.listed_at_start = YAMATO.value in found.get(self.tags["bc1"], [])
        # asked for even when an earlier part turned it on (scenarios/trials.py: the cheats)
        await bot.client.debug_upgrade()
        f.upgraded = not f.research_at_start

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if t < 0:
            return
        assert isinstance(trial, YamatoTrial)
        if trial.kind != FACTS:
            await self._act_fight(rig, bot, trial, t)
            return
        f = self.facts
        human = rig.human
        assert human is not None
        if bot.time - self._held_at >= HOLD_AGAIN_S:
            self._held_at = bot.time
            for name in ULTRAS:
                u = self.unit(bot, name)
                if u is not None:
                    u.hold_position()  # the opponent's, under debug_control_enemy
        bc1, bc2 = self.unit(bot, "bc1"), self.unit(bot, "bc2")
        u1, u2 = self.unit(bot, "ultra1"), self.unit(bot, "ultra2")
        if "after_upgrade" not in self.done_steps and t >= 0.5 and bc1 is not None:
            self.done_steps.add("after_upgrade")
            found = await available(bot, [bc1.tag])
            f.listed_after_upgrade = YAMATO.value in found.get(bc1.tag, [])
            f.refit_after = REFIT in {u.name for u in bot.state.upgrades}
            if u1 is not None:
                f.game_data["ultralisk_armor_level_after"] = u1._proto.armor_upgrade_level
        for name in CANCELS:
            await self._cancel(bot, human, name, t)
        if "cast" not in self.done_steps and t >= 2.5:
            if bc1 is None or bc2 is None or u1 is None or u2 is None:
                f.notes.append(f"{t:.2f}: a unit is missing for the cast")
                return
            self.done_steps.add("cast")
            f.near.update(
                sent=round(t, 2),
                before=life_of(u1),
                centre_at_order=round(bc1.distance_to(u1), 2),
                edge_at_order=round(bc1.distance_to(u1) - bc1.radius - u1.radius, 2),
            )
            f.far.update(
                sent=round(t, 2),
                before=life_of(u2),
                centre_at_order=round(bc2.distance_to(u2), 2),
            )
            self._life = {"ultra1": life_of(u1), "ultra2": life_of(u2)}
            await human.order([bc1.tag], YAMATO, u1.tag)
            await human.order([bc2.tag], YAMATO, u2.tag)
            u3 = self.unit(bot, "ultra3")
            for name in ("bc4", "bc5"):
                probe = self.unit(bot, name)
                if probe is None or u3 is None:
                    continue
                gap = float(probe.distance_to(u3))
                f.probes[name] = {
                    "centre": round(gap, 2),
                    "edge": round(gap - probe.radius - u3.radius, 2),
                    "at": (round(probe.position.x, 2), round(probe.position.y, 2)),
                    "moved": 0.0,
                }
                await human.order([probe.tag], YAMATO, u3.tag)
            return
        if "sent" not in f.near:
            return
        self._watch(t, bc1, u1, f.near, "ultra1")
        self._watch(t, bc2, u2, f.far, "ultra2")
        for name, probe in f.probes.items():
            unit = self.unit(bot, name)
            if unit is None or "order_gone" in probe:
                continue
            x, y = probe["at"]
            moved = float(unit.position.distance_to(Point2((x, y))))
            probe["moved"] = round(max(probe["moved"], moved), 2)
            if not any(o.ability.id == YAMATO for o in unit.orders):
                probe["order_gone"] = round(t, 2)
        n = f.near
        if bc1 is not None and "listed_mid" not in n and t >= n["sent"] + 1.0:
            found = await available(bot, [bc1.tag])  # the order on, not fired yet
            n["listed_mid"] = YAMATO.value in found.get(bc1.tag, [])
        if bc1 is not None and "hit" in n and "listed_at_hit" not in n:
            found = await available(bot, [bc1.tag])
            n["listed_at_hit"] = YAMATO.value in found.get(bc1.tag, [])
        if (
            bc1 is not None
            and "order_gone" in n
            and "cooldown_s" not in n
            and bot.time - self._asked_at >= ASK_EVERY_S
        ):
            self._asked_at = bot.time
            found = await available(bot, [bc1.tag])
            listed = YAMATO.value in found.get(bc1.tag, [])
            n.setdefault("listed_after_order", listed)
            if listed and not n["listed_after_order"]:
                n["listed_again_at"] = round(t, 2)
                n["cooldown_s"] = round(t - n["order_gone"], 2)  # from the order's end
                n["cooldown_from_sent_s"] = round(t - n["sent"], 2)
            elif not listed:
                n["listed_after_order"] = False

    async def _cancel(self, bot: CopilotBot, human: Any, name: str, t: float) -> None:
        """One cancel test (CANCELS): the Yamato at 1 s, your order CANCEL_AFTER_S later, the
        game asked at 2 s and 5 s; every step the BC's raw orders and the ultralisk's hit."""
        bc_name, ultra_name, ability = CANCELS[name]
        out = self.facts.cancel.setdefault(name, {})
        bc, ultra = self.unit(bot, bc_name), self.unit(bot, ultra_name)
        if bc is None:
            return
        if "sent" not in out:
            if t >= 1.0 and ultra is not None:
                out.update(sent=round(t, 2), before=life_of(ultra))
                self._life[ultra_name] = life_of(ultra)
                await human.order([bc.tag], YAMATO, ultra.tag)
            return
        if "ordered" not in out and t >= out["sent"] + CANCEL_AFTER_S:
            out["orders_then"] = [o.ability_id for o in bc._proto.orders]
            if ability == MOVE:
                await human.order([bc.tag], MOVE, offset(bc.position, -6.0))
                await human.order([bc.tag], HOLD, queue=True)
            else:
                await human.order([bc.tag], ability)
            out["ordered"] = round(t, 2)
        for at, key in ((2.0, "listed_at_2s"), (5.0, "listed_at_5s")):
            if key not in out and t >= at:
                found = await available(bot, [bc.tag])
                out[key] = YAMATO.value in found.get(bc.tag, [])
        orders = " ".join(str(o.ability_id) for o in bc._proto.orders)  # raw ids
        seen = out.setdefault("orders", [])
        if not seen or not seen[-1].endswith(f"[{orders}]"):
            seen.append(f"{t:.2f}: [{orders}]")
        if ultra is None:
            return
        now = life_of(ultra)
        drop = self._life.get(ultra_name, now) - now
        self._life[ultra_name] = now
        if "hit" not in out and drop > HIT_DROP:
            out.update(hit=round(t, 2), damage=round(drop, 1))

    def _watch(
        self, t: float, bc: Unit | None, target: Unit | None, out: dict[str, Any], name: str
    ) -> None:
        """One cast: the BC's orders as they change, where it stopped to cast, the order gone,
        and the hit (the biggest one-step drop of the target's life + shields)."""
        if bc is None:
            return
        orders = " ".join(str(o.ability_id) for o in bc._proto.orders)  # raw ids
        seen = out.setdefault("orders", [])
        if not seen or not seen[-1].endswith(f"[{orders}]"):
            seen.append(f"{t:.2f}: [{orders}]")
        casting = any(o.ability.id == YAMATO for o in bc.orders)
        here = bc.position
        last = self._where.get(name)
        if (
            "stop" not in out
            and casting
            and last is not None
            and here.distance_to(last) < 0.01
            and target is not None
        ):
            gap = float(bc.distance_to(target))
            out.update(
                stop=round(t, 2),
                centre=round(gap, 2),
                edge=round(gap - bc.radius - target.radius, 2),
            )
        self._where[name] = here
        if "order_gone" not in out and not casting and t > out["sent"] + 0.05:
            out["order_gone"] = round(t, 2)
        if target is None:
            return
        now = life_of(target)
        drop = self._life.get(name, now) - now
        self._life[name] = now
        if "hit" not in out and drop > HIT_DROP:
            out.update(
                hit=round(t, 2), damage=round(drop, 1), order_to_hit_s=round(t - out["sent"], 2)
            )
            if "stop" in out:
                out["stop_to_hit_s"] = round(t - out["stop"], 2)
            if "order_gone" in out:  # the shot's flight: the order ends as it is fired
                out["gone_to_hit_s"] = round(t - out["order_gone"], 2)
        elif drop > 0.5:
            out["other_drops"] = out.get("other_drops", 0) + 1

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, YamatoTrial)
        if trial.kind != FACTS:
            return self._fight_done(trial, t)
        f = self.facts
        far = "hit" in f.far or t >= 20.0
        cancels = all("listed_at_5s" in f.cancel.get(name, {}) for name in CANCELS)
        return t >= FACTS_MAX_S or ("cooldown_s" in f.near and far and cancels)

    # ------------------------------------------------------------ auto_yamato's trials

    def _behavior(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors[SKILL]

    def _layout(
        self, rig: TrialRig, bot: CopilotBot, trial: Trial
    ) -> dict[str, tuple[UnitTypeId, Point2]]:
        """Where each unit of a fight trial goes: name -> (type, spot)."""
        assert rig.center is not None
        c = rig.center
        if trial.kind == CAPITALS:
            return {
                "bc1": (BC, offset(c, 5.0 - BC_GAP, -1.5)),
                "bc2": (BC, offset(c, 5.0 - BC_GAP, 1.5)),
                "carrier": (UnitTypeId.CARRIER, offset(c, 5.0, -2.5)),
                "tempest": (UnitTypeId.TEMPEST, offset(c, 5.0, 2.5)),
            }
        if trial.kind == CHEAP:  # the ravager nearer to bc1, the corruptor to bc2
            ravager = find_pathable(bot, offset(c, 5.0, 0.0))
            return {
                "bc1": (BC, offset(ravager, -BC_GAP, 0.0)),
                "bc2": (BC, offset(ravager, -BC_GAP, 4.0)),
                "ravager": (UnitTypeId.RAVAGER, ravager),
                "corruptor": (UnitTypeId.CORRUPTOR, offset(ravager, 0.0, 4.0)),
            }
        thor = find_pathable(bot, offset(c, 5.0, 0.0))
        spots: dict[str, tuple[UnitTypeId, Point2]] = {
            "bc1": (BC, offset(thor, -BC_GAP, 0.0)),
            "bc2": (BC, offset(thor, -BC_GAP + 1.0, 3.5)),
            "thor": (UnitTypeId.THOR, thor),
        }
        if trial.kind != REMIND:
            for i in range(MARINES):  # beyond the Thor: out of the BCs' guns
                spots[f"marine{i}"] = (UnitTypeId.MARINE, offset(thor, 2.5, -1.5 + i))
        return spots

    async def _setup_fight(self, rig: TrialRig, bot: CopilotBot, trial: YamatoTrial) -> None:
        # the rig set auto; human: auto once your Yamato is on
        if trial.kind == HUMAN:
            bot.copilot.switches.set_mode(SKILL, "off")
        elif trial.kind == REMIND:
            bot.copilot.switches.set_mode(SKILL, "remind")
        self.layout = self._layout(rig, bot, trial)
        for name, (kind, spot) in self.layout.items():
            await spawn(bot, kind, spot, own=name.startswith("bc"))
        behavior = self._behavior(bot)
        self.cast_before, self.lines_before = behavior.cast, behavior.lines
        self.hits_before, self.killed_before = behavior.landed_shots, behavior.killed
        self.end_at = None

    def _find_fight(self, rig: TrialRig, bot: CopilotBot) -> bool:
        taken: set[int] = set()
        for name, (kind, spot) in self.layout.items():
            units = rig.own_new(bot, kind) if name.startswith("bc") else rig.enemy_new(bot, kind)
            free = [u for u in units if u.tag not in taken]
            if not free:
                return False
            tag = min(free, key=lambda u: u.distance_to(spot)).tag
            self.tags[name] = tag
            taken.add(tag)
        return True

    async def _start_fight(self, rig: TrialRig, bot: CopilotBot, trial: YamatoTrial) -> None:
        assert rig.human is not None
        trial.own = [self.tags[n] for n in self.layout if n.startswith("bc")]
        trial.enemies = [self.tags[n] for n in self.layout if not n.startswith("bc")]
        await rig.human.order(trial.own, HOLD)  # their guns stay off: the Yamatos alone hit
        self._life = {}
        self._aim_from = {}
        self._fired = {}
        self.takebacks_before = self._takebacks(bot)
        self._held_at = -10.0

    async def _act_fight(
        self, rig: TrialRig, bot: CopilotBot, trial: YamatoTrial, t: float
    ) -> None:
        assert rig.human is not None
        if bot.time - self._held_at >= HOLD_AGAIN_S:
            self._held_at = bot.time
            for tag in trial.enemies:
                u = bot.all_units.find_by_tag(tag)
                if u is not None:
                    u.hold_position()  # the opponent's, under debug_control_enemy
        names = {tag: name for name, tag in self.tags.items() if name in self.layout}
        if trial.kind == HUMAN and t >= HUMAN_AT_S and not trial.human_sent:
            bc1, thor = self.unit(bot, "bc1"), self.unit(bot, "thor")
            if bc1 is not None and thor is not None:
                trial.human_sent = round(t, 2)
                await rig.human.order([bc1.tag], YAMATO, thor.tag)
        if trial.kind == HUMAN and trial.human_sent and not trial.auto_from:
            bc1 = self.unit(bot, "bc1")
            if bc1 is not None and any(o.ability.id == YAMATO for o in bc1.orders):
                trial.auto_from = round(t, 2)  # your order is on: auto_yamato on from now
                bot.copilot.switches.set_mode(SKILL, "auto")
        for tag in trial.enemies:
            u = bot.all_units.find_by_tag(tag)
            name = names.get(tag, "?")
            now = life_of(u) if u is not None else 0.0
            drop = self._life.get(name, now) - now
            self._life[name] = now
            if drop > HIT_DROP:
                trial.hits.append(f"{t:.2f} {name} {drop:.0f}")
                trial.hit_at.setdefault(name, round(t, 2))
                trial.damage.append(round(drop, 1))
        for tag in trial.own:
            self._aim(bot, trial, tag, names, t)
        behavior = self._behavior(bot)
        trial.casts = behavior.cast - self.cast_before
        trial.lines = behavior.lines - self.lines_before
        trial.hits_seen = behavior.landed_shots - self.hits_before
        trial.killed = behavior.killed - self.killed_before
        trial.takebacks = self._takebacks(bot) - self.takebacks_before
        for name in ("bc1", "bc2"):
            gone = next((float(f.split()[0]) for f in trial.fired if f.endswith(name)), None)
            u = self.unit(bot, name)
            if gone is None or u is None:
                continue
            orders = [o.ability_id for o in u._proto.orders]
            if t >= gone + AFTER_ORDERS_S and name not in trial.orders_after:
                trial.orders_after[name] = orders
            if name not in trial.tail_s and (not orders or orders[0] != BC_ATTACK):
                trial.tail_s[name] = round(t - gone, 2)  # the game's attack after the shot
        trial.items = (
            list(behavior.aimed[len(behavior.aimed) - trial.casts :]) if trial.casts else []
        )
        self.end_at = max(trial.hit_at.values(), default=None)

    def _aim(
        self, bot: CopilotBot, trial: YamatoTrial, tag: int, names: dict[int, str], t: float
    ) -> None:
        """A BC's Yamato order: its target, and whether it stayed the first order to the hit."""
        u = bot.all_units.find_by_tag(tag)
        bc = names.get(tag, "?")
        aim = None
        if u is not None and u.orders and u.orders[0].ability.id == YAMATO:
            target = u.orders[0].target
            aim = names.get(target, str(target)) if isinstance(target, int) else "?"
        if aim is not None:
            pair = f"{bc}>{aim}"
            if pair not in trial.aims:
                trial.aims.append(pair)
                self._aim_from[bc] = (aim, t)
        elif bc in self._aim_from:  # fired (or cut): its target is hit within LAND_S
            aimed, since = self._aim_from.pop(bc)
            self._fired[bc] = (aimed, since, t)
            trial.fired.append(f"{t:.2f} {bc}")
        for name, (aimed, since, gone) in list(self._fired.items()):
            hit_at = trial.hit_at.get(aimed)
            if hit_at is not None and hit_at >= since:
                del self._fired[name]
            elif t - gone > LAND_S:
                del self._fired[name]
                trial.cut.append(f"{gone:.2f} {name}>{aimed}")  # no hit: the cast was cut

    @staticmethod
    def _takebacks(bot: CopilotBot) -> int:
        return int(bot.copilot.stats.releases[SKILL]["human_override"])

    def _fight_done(self, trial: YamatoTrial, t: float) -> bool:
        if t >= FIGHT_MAX_S:
            return True
        if trial.kind == REMIND:
            return t >= REMIND_S
        want = 2 if trial.kind == CAPITALS else 1
        last = self.end_at
        return len(trial.hit_at) >= want and last is not None and t >= last + AFTER_HIT_S

    @staticmethod
    def fight_checks(trial: YamatoTrial) -> dict[str, bool]:
        """The trial's checks (the module docstring)."""
        auto = [a for a in trial.aims if not (trial.kind == HUMAN and a.startswith("bc1>"))]
        if trial.kind == THOR:
            return {
                "thor_one_yamato": trial.casts == 1 and auto in (["bc1>thor"], ["bc2>thor"]),
                "thor_none_at_marines": not [a for a in trial.aims if ">marine" in a],
                "thor_hit": "thor" in trial.hit_at,
                "thor_channel_kept": not trial.cut,
                "thor_no_takeback": trial.takebacks == 0,
            }
        if trial.kind == CAPITALS:
            return {
                "capitals_two_yamatos": trial.casts == 2,
                "capitals_different_targets": sorted(a.split(">")[1] for a in trial.aims)
                == ["carrier", "tempest"],
                "capitals_one_bc_each": sorted(a.split(">")[0] for a in trial.aims)
                == ["bc1", "bc2"],
                "capitals_hit": len(trial.hit_at) == 2,
                "capitals_channel_kept": not trial.cut,
                "capitals_no_takeback": trial.takebacks == 0,
            }
        if trial.kind == CHEAP:
            return {
                "cheap_one_yamato": trial.casts == 1
                and auto in (["bc1>corruptor"], ["bc2>corruptor"]),
                "cheap_none_at_ravager": not [a for a in trial.aims if ">ravager" in a],
                "cheap_corruptor_hit": "corruptor" in trial.hit_at,
                "cheap_kill_is_a_hit": trial.hits_seen == 1 and trial.killed == 1,
                "cheap_channel_kept": not trial.cut,
                "cheap_no_takeback": trial.takebacks == 0,
            }
        if trial.kind == HUMAN:
            return {
                "human_order_seen": bool(trial.auto_from),
                "human_no_second": trial.casts == 0 and not auto,
                "human_hit": "thor" in trial.hit_at,
            }
        return {
            "remind_no_cast": trial.casts == 0 and not trial.aims and trial.acquires == 0,
            "remind_said": trial.lines >= 1,
        }

    def _fights(self, rig: TrialRig) -> list[YamatoTrial]:
        return [t for t in rig.of() if isinstance(t, YamatoTrial) and t.kind != FACTS]

    # ------------------------------------------------------------ the verdict

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.refused = refusals(bot, SKILL)  # its casts and their restores

    def verdict(self, rig: TrialRig) -> list[str]:
        f = self.facts
        problems = []
        if not (f.listed_at_start or f.listed_after_upgrade):
            problems.append("the game never listed Yamato for a Battlecruiser")
        for key in ("damage", "cooldown_s"):
            if key not in f.near:
                problems.append(f"near: no {key}")
        if "stop" not in f.far:
            problems.append("far: BC2 never stopped to cast")
        fights = self._fights(rig)
        kinds = {t.kind for t in fights}
        problems += [
            f"{kind}: did not run"
            for kind in (THOR, CAPITALS, HUMAN, REMIND, CHEAP)
            if kind not in kinds
        ]
        for trial in fights:
            trial.checks = self.fight_checks(trial)
            problems += failed(trial.checks)
        if self.refused:
            problems.append(f"the game refused: {self.refused}")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        fights = self._fights(rig)
        for trial in fights:
            trial.checks = self.fight_checks(trial)
        return {
            "facts": asdict(self.facts),
            "checks": {k: v for t in fights for k, v in t.checks.items()},
            "damage": sorted({d for t in fights for d in t.damage}),
            "refused": self.refused,
        }


def spec(cfg: Config, **_: object) -> YamatoSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return YamatoSpec()


def run(cfg: Config, **_: object) -> int:
    return run_trials(cfg, spec(cfg))
