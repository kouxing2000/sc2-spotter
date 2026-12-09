"""zerg_home: a fight at our own hatchery (Steven, 2026-12-08: "我的虫族女王离得很近都不主动参加
战斗", "附近兵自动加入附近战斗……女王应该也属于其中一种兵种啊"; docs/progress.md deviations
220-223). auto_join takes the idle queens into a fight at home, defends there also when its
weighing says losing (nobody held back, no "too many enemies" notice), and auto_creep sends no
queen to place a tumor while the fight lasts. Plays Zerg on Simple64, unattended, not realtime,
seed 1; well under a minute of wall time.

The field: scenarios/arena.py's Clearing with `our_home` (our hatchery at our start and its
creep stay, every other unit dies), the map shown. Only auto_join (micro) and auto_creep (macro)
are on: MICRO_OFF but auto_join, unseen_fire off, every other macro mode off, the coach off.

Each trial at our hatchery H; u is the way from H to the enemy's spot (ENEMY_GAP from H toward
the map's middle, on H's level), v across it:
  setup   auto_creep's mode off (no tumor trip before the trial's own start), H's life full;
          ours spawned: 2 queens FRONT_AHEAD along u and FRONT_SIDE to either side, 2 roaches
          ROACH_AHEAD along u, 1 queen BACK_DISTANCE behind H (a creep queen: QueenRoles makes
          the one nearest H the inject queen)
  settle  every queen's energy 0.5, until the game shows it (below LOW_ENERGY)
  start   auto_creep's mode back on (nothing to do yet: no energy); the enemy spawned at its
          spot (the opponent's units, under debug_control_enemy), attack-moving H every step
  run     the step the enemy is first seen, every queen's energy ENERGY (a tumor's 25 and
          more): from then on auto_creep would send a creep queen to a tumor but for the fight
Kinds:
  even    EVEN_LINGS zerglings (150 against our 550: a queen is 175 in the game data): auto_join
          takes at least 2 queens, no tumor trip. The queens auto_join sent walk back to where
          they stood once the lings are gone (noted, not checked: a queen that fought where she
          stood has no walk back)
  losing  LOSING_ROACHES roaches (1200 against our 550, below hold_below 0.7): at least 2 of
          ours still joined, auto_join's "sent into losing fights at home" counted, nobody held
          back, no notice; no tumor trip, and auto_creep counted the back queen it held
          (gave_way): she stands beyond join_radius of the fight and safe_distance of the enemy
  quiet   no enemy: auto_creep sends a creep queen to a tumor (the control: they could go)
PASS: every trial ok. auto_join is on in every trial (switch_at "never"): no on/off, no value
rows. A spec of scenarios/trials.py's rig; first in config/suites.yaml's z-arena group
(`needs_start`: our town hall at our start).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.micro.behaviors.auto_join import LOSING, AutoJoin
from copilot.races.zerg_creep import AutoCreep
from scenarios.arena import Clearing
from scenarios.common import player, set_mode
from scenarios.trials import Spec, Trial, TrialRig, run_trials
from scenarios.zerg_common import MICRO_OFF

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

QUEEN, ROACH, LING = UnitTypeId.QUEEN, UnitTypeId.ROACH, UnitTypeId.ZERGLING
KINDS = ("even", "losing", "quiet")
EVEN_LINGS, LOSING_ROACHES = 6, 12
OWN_ROACHES = 2
ENEMY_GAP = 11.0  # from H: within auto_join's home_radius (16) and home_types_radius (12)
FRONT_AHEAD, FRONT_SIDE = 4.0, 3.0  # the 2 front queens: about 7.6 from the enemy (fight_range 8)
ROACH_AHEAD = 4.5
BACK_DISTANCE = 7.0  # the back queen: within home_types_radius of H, behind it (best)
BACK_DISTANCES = (5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5)  # tried
BACK_FROM_ENEMY = 15.0  # ... at least this far from the enemy's spot (beyond join_radius 12)
KEEP_OFF = 0.75  # the back queen's spot: this far beyond minerals, geysers, our keeper depot
ENERGY = 50.0
LOW_ENERGY = 10.0  # the settle: every queen below this (set to 0.5) before the start
ENERGY_ID, LIFE_ID = 1, 2  # debug_set_unit_value
SETTLE_S = 1.0
RUN_S = 12.0  # at most
AFTER_S = 3.0  # even: after the lings are gone (the queens' walk back)
LOSING_S = 5.0  # losing: after the enemy was first seen
CLEANUP_S = 1.0
SPAWN_RADIUS = 4.0  # a group's units are the new ones this close to its spot
CREEP_KEYS = ("queen_sent", "spare_sent", "gave_way", "fight_walks")
JOIN_KEYS = ("home", "queens", "back", "held")


@dataclass
class HomeTrial(Trial):
    queens: list[int] = field(default_factory=list)  # the front ones first, the back one last
    back: int | None = None  # the queen behind H
    roaches: list[int] = field(default_factory=list)
    joined: list[int] = field(default_factory=list)  # ours auto_join leased in the run
    held: list[int] = field(default_factory=list)  # ours a losing fight kept out (none at home)
    odds: list[str] = field(default_factory=list)  # auto_join's weighing, as it went
    creep: dict[str, int] = field(default_factory=dict)  # auto_creep's counts in the run
    join: dict[str, int] = field(default_factory=dict)  # auto_join's counts in the run
    noticed: bool = False  # auto_join wanted its "too many enemies" notice in the run
    seen_at: float | None = None  # run seconds: the enemy first seen
    gone_at: float | None = None  # ... and all of it dead
    checks: dict[str, bool] = field(default_factory=dict)
    ok: bool = False


def _turned(u: tuple[float, float], degrees: float) -> tuple[float, float]:
    a = math.radians(degrees)
    return (u[0] * math.cos(a) - u[1] * math.sin(a), u[0] * math.sin(a) + u[1] * math.cos(a))


def _p(p: Point2) -> list[float]:
    return [round(p.x, 1), round(p.y, 1)]


class HomeSpec(Spec):
    """The scenario on scenarios/trials.py's rig (the module docstring)."""

    name = "zerg_home"
    behavior = "auto_join"
    race = "zerg"
    trial_type = HomeTrial
    switch_at = "never"
    settle_s = SETTLE_S  # and ready(): every queen's energy at 0
    cleanup_s = CLEANUP_S
    duration_s = RUN_S
    keep = ("auto_creep",)
    micro_off = (*(b for b in MICRO_OFF if b != "auto_join"), "unseen_fire")
    arena = None  # the spec's own Clearing: our hatchery and its creep stay
    needs_start = True  # our town hall at our start: first in a group

    def __init__(self, trials: int = 1) -> None:
        self.plan = [(True, kind) for _ in range(trials) for kind in KINDS]
        self.field = Clearing(keep_map=True, our_home=True)
        self.hall: int | None = None
        self.home = self.enemy_spot = self.roach_spot = self.back_spot = Point2((0.0, 0.0))
        self.front: tuple[Point2, Point2] = (self.home, self.home)
        self.notes: list[str] = []
        self._creep0: dict[str, int] = {}
        self._join0: dict[str, int] = {}
        self._noticed0: int | None = None
        self._charged = False  # the queens' energy given in this run

    # ------------------------------------------------------------ the field

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        await self.field.start(bot)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        if not await self.field.step(bot, camera=bot.start_location):
            return False
        if self.field.note:
            self.notes.append(self.field.note)
        self._places(bot)
        return True

    def _places(self, bot: CopilotBot) -> None:
        """Our hatchery, the enemy's spot (ENEMY_GAP toward the middle on H's level, turned
        if need be), the front spots along that way and the back queen's spot behind H."""
        start = bot.start_location
        halls = [s for s in bot.townhalls if s.distance_to(start) < 3]
        if not halls:
            raise RuntimeError("no hatchery of ours at our start after the clear")
        hall = halls[0]
        self.hall, h = hall.tag, hall.position
        self.home = h
        level = bot.get_terrain_height(h)
        middle = bot.game_info.map_center
        norm = h.distance_to(middle) or 1.0
        toward = ((middle.x - h.x) / norm, (middle.y - h.y) / norm)

        def at(u: tuple[float, float], d: float) -> Point2:
            return Point2((h.x + u[0] * d, h.y + u[1] * d))

        def fits(p: Point2) -> bool:
            return (
                bot.in_map_bounds(p)
                and bot.in_pathing_grid(p)
                and bot.get_terrain_height(p) == level
            )

        way = next(
            (
                (_turned(toward, turn), d)
                for d in (ENEMY_GAP, ENEMY_GAP - 1, ENEMY_GAP - 2, ENEMY_GAP - 3)
                for turn in (0, 20, -20, 40, -40)
                if fits(at(_turned(toward, turn), d))
            ),
            None,
        )
        if way is None:
            raise RuntimeError(f"no spot on our main's level {ENEMY_GAP:.0f} toward the middle")
        u, gap = way
        if gap != ENEMY_GAP:
            self.notes.append(f"the enemy's spot {gap:.0f} from our hatchery, not {ENEMY_GAP:.0f}")
        self.enemy_spot = at(u, gap)
        across = (-u[1], u[0])

        def front(side: float) -> Point2:
            return Point2(
                (
                    h.x + u[0] * FRONT_AHEAD + across[0] * side,
                    h.y + u[1] * FRONT_AHEAD + across[1] * side,
                )
            )

        self.front = (front(FRONT_SIDE), front(-FRONT_SIDE))
        self.roach_spot = at(u, ROACH_AHEAD)
        blockers = [*bot.mineral_field, *bot.vespene_geyser, *bot.structures]
        blockers = [b for b in blockers if b.tag != hall.tag]
        why: dict[str, int] = {"ground": 0, "creep": 0, "blocked": 0, "near the enemy": 0}
        spots: list[tuple[float, float, Point2]] = []
        for turn in range(90, 271, 10):  # behind H: 90 to 270 degrees off the enemy's way
            for d in BACK_DISTANCES:
                p = at(_turned(u, turn), d)
                gap_back = p.distance_to(self.enemy_spot)
                if not fits(p):
                    why["ground"] += 1
                elif not bot.has_creep(p):
                    why["creep"] += 1
                elif any(b.distance_to(p) < b.radius + KEEP_OFF for b in blockers):
                    why["blocked"] += 1
                elif gap_back < BACK_FROM_ENEMY:
                    why["near the enemy"] += 1
                else:
                    spots.append((-gap_back, abs(d - BACK_DISTANCE), p))
        if not spots:
            raise RuntimeError(f"no spot behind our hatchery for the back queen: {why}")
        back = min(spots)[2]  # the farthest from the enemy
        self.back_spot = back
        print(
            f"[zerg_home] hatchery at {_p(h)}, enemy spot {_p(self.enemy_spot)} ({gap:.0f} away), "
            f"front {_p(self.front[0])} {_p(self.front[1])}, roaches {_p(self.roach_spot)}, "
            f"back queen {_p(back)} ({back.distance_to(self.enemy_spot):.1f} from the enemy)",
            flush=True,
        )

    # ------------------------------------------------------------ the counts

    @staticmethod
    def _join(bot: CopilotBot) -> AutoJoin:
        join = bot.copilot.behaviors["auto_join"]
        assert isinstance(join, AutoJoin)
        return join

    @staticmethod
    def _creep(bot: CopilotBot) -> dict[str, int]:
        creep = bot.copilot.behaviors["auto_creep"]
        assert isinstance(creep, AutoCreep)
        report = creep.report()
        return {key: int(report.get(key, 0)) for key in CREEP_KEYS}

    def _join_stats(self, bot: CopilotBot) -> dict[str, int]:
        stats = self._join(bot).stats
        return {key: int(stats.get(key, 0)) for key in JOIN_KEYS}

    # ------------------------------------------------------------ a trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        set_mode(bot, "auto_creep", False)
        self._charged = False
        hall = bot.structures.find_by_tag(self.hall) if self.hall is not None else None
        if hall is not None and hall.health < hall.health_max:
            await bot.client.debug_set_unit_value([hall.tag], LIFE_ID, hall.health_max)
        me = player(bot.player_id)
        await bot.client.debug_create_unit(
            [
                (QUEEN, 1, self.front[0], me),
                (QUEEN, 1, self.front[1], me),
                (QUEEN, 1, self.back_spot, me),
                (ROACH, OWN_ROACHES, self.roach_spot, me),
            ]
        )

    def _new(self, rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.units(kind) if u.tag not in rig.known]

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, HomeTrial)
        if t < 0:
            await self._settle(rig, bot, trial)
        else:
            await self._run(rig, bot, trial, t)

    async def _settle(self, rig: TrialRig, bot: CopilotBot, trial: HomeTrial) -> None:
        if trial.queens:
            return
        queens = self._new(rig, bot, QUEEN)
        roaches = self._new(rig, bot, ROACH)
        if len(queens) < 3 or len(roaches) < OWN_ROACHES:
            return
        back = min(queens, key=lambda q: q.distance_to(self.back_spot))
        trial.back = back.tag
        trial.queens = [*sorted(q.tag for q in queens if q.tag != back.tag), back.tag]
        trial.roaches = sorted(r.tag for r in roaches)
        trial.own = sorted([*trial.queens, *trial.roaches])
        # 0.5: the game ignores a debug value of exactly 0 (scenarios/lowhp.py)
        await bot.client.debug_set_unit_value(trial.queens, ENERGY_ID, 0.5)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, HomeTrial)
        if not trial.queens:
            return False
        queens = [q for q in bot.units(QUEEN) if q.tag in set(trial.queens)]
        # below a tumor's 25 (auto_creep has nothing to send at the start); the energy grows
        low = all(q.energy < LOW_ENERGY for q in queens)
        return len(queens) == len(trial.queens) and low

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        set_mode(bot, "auto_creep", True)
        self._creep0 = self._creep(bot)
        self._join0 = self._join_stats(bot)
        self._noticed0 = self._join(bot)._noticed_at
        foe = player(3 - bot.player_id)
        if trial.kind == "even":
            await bot.client.debug_create_unit([(LING, EVEN_LINGS, self.enemy_spot, foe)])
        elif trial.kind == "losing":
            await bot.client.debug_create_unit([(ROACH, LOSING_ROACHES, self.enemy_spot, foe)])

    async def _run(self, rig: TrialRig, bot: CopilotBot, trial: HomeTrial, t: float) -> None:
        if trial.kind != "quiet" and not trial.enemies:
            kind = LING if trial.kind == "even" else ROACH
            foes = [
                e
                for e in bot.enemy_units(kind)
                if e.tag not in rig.enemy_known and e.distance_to(self.enemy_spot) <= SPAWN_RADIUS
            ]
            if not foes:
                return
            trial.enemies = sorted(e.tag for e in foes)
            trial.seen_at = round(t, 2)
        if not self._charged:  # the queens' energy: auto_creep would go now, but for the fight
            self._charged = True
            await bot.client.debug_set_unit_value(trial.queens, ENERGY_ID, ENERGY)
        theirs = set(trial.enemies)
        alive = [e for e in bot.enemy_units if e.tag in theirs]
        for e in alive:
            e.attack(self.home)  # the opponent's unit, under debug_control_enemy
        if trial.enemies and not alive and trial.gone_at is None:
            trial.gone_at = round(t, 2)
        ours = set(trial.own)
        leased = {
            tag
            for tag, lease in bot.copilot.manager.leases.items()
            if lease.behavior == "auto_join" and tag in ours
        }
        trial.joined = sorted(set(trial.joined) | leased)
        join = self._join(bot)
        trial.held = sorted(set(trial.held) | (join.held_tags & ours))
        for odds in join.odds if trial.enemies else ():  # the last fight's wait forget_s
            line = f"{odds.state} {odds.ours:.0f} vs {odds.theirs:.0f}" + (
                " at home" if odds.home else ""
            )
            if not trial.odds or trial.odds[-1] != line:
                trial.odds.append(line)
        now = self._creep(bot)
        trial.creep = {key: now[key] - self._creep0.get(key, 0) for key in CREEP_KEYS}

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, HomeTrial)
        if trial.kind == "quiet":
            return trial.creep.get("queen_sent", 0) >= 1
        if trial.kind == "even":
            return trial.gone_at is not None and t - trial.gone_at >= AFTER_S
        return trial.seen_at is not None and t - trial.seen_at >= LOSING_S

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, HomeTrial)
        now = self._join_stats(bot)
        trial.join = {key: now[key] - self._join0.get(key, 0) for key in JOIN_KEYS}
        trial.noticed = self._join(bot)._noticed_at != self._noticed0
        creep, joined = trial.creep, set(trial.joined)
        queens_joined = len(joined & set(trial.queens))
        tumors = creep.get("queen_sent", 0) + creep.get("spare_sent", 0)
        checks = {"units": len(trial.queens) == 3 and len(trial.roaches) == OWN_ROACHES}
        if trial.kind == "quiet":
            checks["tumor_sent"] = tumors >= 1
        else:
            checks["enemy_seen"] = bool(trial.enemies)
            checks["no_tumor_trip"] = tumors == 0
        if trial.kind == "even":
            checks["queens_joined"] = queens_joined >= 2
        if trial.kind == "losing":
            checks["joined"] = len(joined) >= 2
            checks["losing_at_home"] = any(
                line.startswith(LOSING) and line.endswith("at home") for line in trial.odds
            )
            checks["sent_at_home"] = trial.join.get("home", 0) >= 1
            checks["none_held"] = not trial.held
            checks["no_notice"] = not trial.noticed
            checks["gave_way"] = creep.get("gave_way", 0) >= 1
        trial.checks = checks
        trial.ok = all(checks.values())
        print(
            f"[zerg_home] {trial.kind}: joined {len(joined)} of ours ({queens_joined}/3 queens, "
            f"{len(joined & set(trial.roaches))}/{OWN_ROACHES} roaches), back queen "
            f"{'joined' if trial.back in joined else 'stayed'}; held {len(trial.held)}, "
            f"notice {trial.noticed}; auto_join {trial.join}; auto_creep {creep}; odds "
            f"{', '.join(trial.odds) or 'none'}; {'ok' if trial.ok else 'NOT OK'} "
            f"{[k for k, v in checks.items() if not v] or ''}",
            flush=True,
        )
        return {
            "joined": float(len(joined)),
            "queens_joined": float(queens_joined),
            "tumors_sent": float(tumors),
            "gave_way": float(creep.get("gave_way", 0)),
            "walked_back": float(trial.join.get("back", 0)),
            "home_sent": float(trial.join.get("home", 0)),
        }

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        set_mode(bot, "auto_creep", True)

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        failed = [
            f"{t.kind} {[k for k, v in t.checks.items() if not v]}"
            for t in rig.trials
            if isinstance(t, HomeTrial) and not t.aborted and not t.ok
        ]
        return [f"trials: {'; '.join(failed)}"] if failed else []

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "notes": list(self.notes),
            "spots": {
                "hatchery": _p(self.home),
                "enemy": _p(self.enemy_spot),
                "front": [_p(p) for p in self.front],
                "roaches": _p(self.roach_spot),
                "back_queen": _p(self.back_spot),
            },
        }


def spec(cfg: Config, *, trials: int = 1, **_: object) -> HomeSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return HomeSpec(max(1, trials))


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials))
