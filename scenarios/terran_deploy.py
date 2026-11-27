"""terran_deploy: siege tanks and widow mines your A-move sends 20 away undeploy, go, and deploy
again at their places, mines ahead of the tanks; on the way, an enemy deploys them there
(auto_deploy, deviation 183; Steven, 2026-11-26). Plays Terran on Simple64, unattended, without
realtime, micro only: about a minute of wall time.

Setup (Steven: no test that starts from mining): both sides' workers and bases are removed at
the start; each side keeps one supply depot in its corner so nobody loses. The map is shown
(debug_show_map), the camera on the field. The other micro behaviors are off, so the trials
differ in auto_deploy alone. The opponent's units are the rig's (debug_control_enemy).

  move (on)   TANKS tanks, MINES mines and MARINES marines at A, idle: they must deploy by
              themselves (settle_s). Then the synthetic human selects the army (F2, so the
              copilot sees the selection as Steven's) and A-moves all of it to B, GAP (20) away.
              Measured: the seconds to undeploy, to deploy again; where each deployed, along
              A -> B: every mine ahead of every tank (Steven: "寡妇雷稍微靠前埋一点, 坦克可能
              往后架一点"), side by side at least SPREAD apart
  move (off)  --compare: auto_deploy off; the synthetic human sieges and burrows them itself,
              then the same A-move: the tanks stay where they are (the control)
  way (on)    tanks and mines (no marines) A-moved to B as they spawn; two roaches held beyond
              B and an overlord held ahead of the mines: each must deploy on the way, not at
              B (a tank sieges, a mine burrows where the enemy came in reach). Then the enemies
              are removed: they go on (resume_quiet_s) and deploy again near B
Rule 3: the game's own list of abilities for each form (SIEGEMODE_SIEGEMODE 388,
UNSIEGE_UNSIEGE 390, BURROWDOWN_WIDOWMINE 2095, BURROWUP_WIDOWMINE 2097) and the deployed weapon
ranges in the game data (config reach 13 and 5, unverified) are recorded. Also whether the game
echoed the human's A-move for the deployed units, or the copilot saw them by the selection.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import find_pathable, spawn_spot
from scenarios.protoss_rig import spawn
from scenarios.synthetic_human import SyntheticHuman
from scenarios.terran_rig import available, plan, refusals, run_scenario, set_mode, weapon_range

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
MOST = 2  # move trials a side (--compare)
TANKS, MINES, MARINES = 2, 2, 6
GAP = 20.0  # A -> B
DEPLOY_WAIT_S = 10.0  # spawned: deployed by now (settle_s 2 + the siege)
MOVE_LIMIT_S = 30.0  # the A-move: deployed again at B by now
OFF_WATCH_S = 8.0  # off: watched this long after the A-move
WAY_LIMIT_S = 20.0  # way: deployed on the way by now
RESUME_LIMIT_S = 30.0  # way: deployed again near B by now, after the enemies are gone
NEAR_B = 8.0  # "near B"
SPREAD = 1.5  # side by side at least this far apart (mines 3, tanks 2.5 configured)
STAYED = 1.0  # off: a tank moved less than this stayed
SIEGE = AbilityId.SIEGEMODE_SIEGEMODE
BURROW = AbilityId.BURROWDOWN_WIDOWMINE
TANK, SIEGED = UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED
MINE, BURROWED = UnitTypeId.WIDOWMINE, UnitTypeId.WIDOWMINEBURROWED
MOBILE = {TANK, MINE}
DEPLOYED = {SIEGED, BURROWED}
TRACKED = MOBILE | DEPLOYED


@dataclass
class Trial:
    index: int
    kind: str  # move | way
    on: bool
    deployables: list[int] = field(default_factory=list)
    default_deploy_s: float | None = None  # spawn -> all deployed by themselves (on)
    undeploy_s: float | None = None  # the A-move -> all mobile
    redeploy_s: float | None = None  # the A-move -> all deployed again (on)
    tank_along: list[float] = field(default_factory=list)  # where each deployed, along A -> B
    mine_along: list[float] = field(default_factory=list)
    marine_front: float | None = None  # the marines' front then, along A -> B
    marine_rear: float | None = None
    tank_spread: float | None = None  # the smallest distance between two tanks deployed
    mine_spread: float | None = None
    tank_moved: float | None = None  # off: the most a tank moved after the A-move
    on_way_from_b: list[float] = field(default_factory=list)  # way: deployed this far from B
    resumed_s: float | None = None  # way: enemies gone -> all deployed again near B
    end_from_b: list[float] = field(default_factory=list)  # where they ended, from B
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    abilities: dict[str, list[int]] = field(default_factory=dict)  # form -> the game's list
    ranges: dict[str, float | None] = field(default_factory=dict)  # the game data's
    by_selection: int = 0  # deployed units the copilot saw ordered by the selection only
    stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)


class DeployScenario:
    micro_only = True  # Steven: no test that starts from the base (bot.py)

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan: list[tuple[str, bool]] = [("move", on) for on in plan(trials, compare, MOST)]
        self.plan.append(("way", True))
        self.r = Results()
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.a = Point2((0.0, 0.0))
        self.b = Point2((0.0, 0.0))
        self.order_t = 0.0
        self.mobile_seen: set[int] = set()  # moved off since the A-move
        self.first: dict[int, Point2] = {}  # where each was at the A-move
        self.cleared = False

    # ------------------------------------------------------------ the field

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.copilot.auto_group.enabled = False  # its feature layer is for the F2 only
        await bot.client.debug_control_enemy()
        await bot.client.debug_show_map()
        self.a = find_pathable(bot, bot.game_info.map_center)
        self.b = spawn_spot(bot, self.a, GAP)
        await bot.client.move_camera(self.a.towards(self.b, GAP / 2))
        for name in ("SIEGETANKSIEGED", "WIDOWMINEBURROWED"):
            self.r.ranges[name] = weapon_range(bot, UnitTypeId[name])
        # one depot each, in its corner (nobody loses once the bases are gone)
        ours, theirs = bot.start_location, bot.enemy_start_locations[0]
        for owner, near in ((True, ours), (False, theirs)):
            corner = find_pathable(bot, near.towards(bot.game_info.map_center, -6))
            await spawn(bot, UnitTypeId.SUPPLYDEPOT, corner, 1, own=owner)

    async def _clear(self, bot: CopilotBot) -> None:
        """Both sides' workers and bases (the depots stay)."""
        keep = {UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}
        tags = [u.tag for u in bot.all_own_units if u.type_id not in keep]
        tags += [u.tag for u in (*bot.enemy_units, *bot.enemy_structures) if u.type_id not in keep]
        if tags:
            await bot.client.debug_kill_unit(tags)

    def along(self, p: Point2) -> float:
        """Distance along A -> B from A."""
        d = (self.b - self.a) / max(self.a.distance_to(self.b), 1e-6)
        return float((p.x - self.a.x) * d.x + (p.y - self.a.y) * d.y)

    def tracked(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        return [u for u in bot.units if u.tag in trial.deployables]

    # ------------------------------------------------------------ the steps

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            if not self.cleared and t > 0.3:
                await self._clear(bot)
                self.cleared = True
            if t > 1.5:
                self.phase, self.since = "next", t
            return
        if self.phase == "next":
            await self._next(bot, t)
            return
        trial = self.r.trials[-1]
        if trial.kind == "move":
            await self._move_step(bot, trial, t)
        else:
            await self._way_step(bot, trial, t)

    async def _next(self, bot: CopilotBot, t: float) -> None:
        index = len(self.r.trials)
        if index == len(self.plan):
            await self._end(bot)
            return
        kind, on = self.plan[index]
        set_mode(bot, SKILL, on)
        trial = Trial(index, kind, on)
        self.r.trials.append(trial)
        self.mobile_seen, self.first = set(), {}
        forward = self.a.towards(self.b, 1.0)
        back = self.a.towards(self.b, -1.5)
        await spawn(bot, TANK, back, TANKS)
        await spawn(bot, MINE, forward if kind == "move" else self.a, MINES)
        if kind == "move":
            await spawn(bot, UnitTypeId.MARINE, self.a, MARINES)
        else:
            beyond = self.b.towards(self.a, -4.0)
            await spawn(bot, UnitTypeId.ROACH, beyond, 2, own=False)
            await spawn(bot, UnitTypeId.OVERLORD, self.a.towards(self.b, 7.0), 1, own=False)
        self.phase, self.since = "spawned", t

    async def _abilities(self, bot: CopilotBot, units: list[Unit]) -> None:
        """Rule 3: the game's own list, once per form."""
        wanted = {u.type_id.name: u.tag for u in units if u.type_id.name not in self.r.abilities}
        if not wanted:
            return
        lists = await available(bot, wanted.values())
        for name, tag in wanted.items():
            self.r.abilities[name] = lists.get(tag, [])

    async def _a_move(self, bot: CopilotBot, t: float) -> None:
        """The synthetic human: F2 (all the army selected), then an A-move of it all to B."""
        assert self.human is not None
        await self.human.select_army()
        army = [u.tag for u in bot.units if u.type_id in TRACKED or u.type_id == UnitTypeId.MARINE]
        await self.human.order(army, AbilityId.ATTACK_ATTACK, self.b)
        self.order_t = t
        self.first = {u.tag: u.position for u in bot.units if u.type_id in TRACKED}

    async def _move_step(self, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert self.human is not None
        units = [u for u in bot.units if u.type_id in TRACKED]
        if self.phase == "spawned":
            if len(units) < TANKS + MINES:
                return
            trial.deployables = [u.tag for u in units]
            await self._abilities(bot, units)
            if not trial.on:  # the human deploys them (auto_deploy is off)
                await self.human.order([u.tag for u in units if u.type_id == TANK], SIEGE)
                await self.human.order([u.tag for u in units if u.type_id == MINE], BURROW)
            self.phase = "deploying"
            return
        mine = self.tracked(bot, trial)
        if self.phase == "deploying":
            if mine and all(u.type_id in DEPLOYED for u in mine):
                if trial.on:
                    trial.default_deploy_s = round(t - self.since, 2)
                await self._abilities(bot, mine)
                await self._a_move(bot, t)
                self.phase = "go"
            elif t - self.since > DEPLOY_WAIT_S:
                trial.notes.append(f"not deployed in {DEPLOY_WAIT_S} s: {_kinds(mine)}")
                await self._cleanup(bot)
            return
        # go
        await self._abilities(bot, mine)
        self.mobile_seen |= {u.tag for u in mine if u.type_id in MOBILE}
        if trial.undeploy_s is None and len(self.mobile_seen) == len(trial.deployables):
            trial.undeploy_s = round(t - self.order_t, 2)
        if not trial.on:
            if t - self.order_t >= OFF_WATCH_S:
                moved = [
                    u.position.distance_to(self.first[u.tag])
                    for u in mine
                    if u.type_id in (TANK, SIEGED)
                ]
                trial.tank_moved = round(max(moved, default=0.0), 2)
                await self._cleanup(bot)
            return
        redone = [u for u in mine if u.type_id in DEPLOYED and u.tag in self.mobile_seen]
        if mine and len(redone) == len(mine) and not any(_busy(u) for u in mine):
            trial.redeploy_s = round(t - self.order_t, 2)
            self._where(bot, trial, mine)
            await self._cleanup(bot)
        elif t - self.order_t > MOVE_LIMIT_S:
            trial.notes.append(f"not deployed again in {MOVE_LIMIT_S} s: {_kinds(mine)}")
            self._where(bot, trial, mine)
            await self._cleanup(bot)

    def _where(self, bot: CopilotBot, trial: Trial, units: list[Unit]) -> None:
        tanks = [u for u in units if u.type_id in (TANK, SIEGED)]
        mines = [u for u in units if u.type_id in (MINE, BURROWED)]
        marines = bot.units(UnitTypeId.MARINE)
        trial.tank_along = sorted(round(self.along(u.position), 2) for u in tanks)
        trial.mine_along = sorted(round(self.along(u.position), 2) for u in mines)
        if marines:
            trial.marine_front = round(max(self.along(m.position) for m in marines), 2)
            trial.marine_rear = round(min(self.along(m.position) for m in marines), 2)
        trial.tank_spread = _spread(tanks)
        trial.mine_spread = _spread(mines)
        trial.end_from_b = [round(u.position.distance_to(self.b), 2) for u in units]

    async def _way_step(self, bot: CopilotBot, trial: Trial, t: float) -> None:
        for e in bot.enemy_units:
            e.hold_position()  # the rig's (debug_control_enemy): they stay where they are
        units = [u for u in bot.units if u.type_id in TRACKED]
        if self.phase == "spawned":
            if len(units) < TANKS + MINES:
                return
            trial.deployables = [u.tag for u in units]
            await self._a_move(bot, t)  # at once: before they deploy by themselves
            self.phase = "way"
            return
        mine = self.tracked(bot, trial)
        if self.phase == "way":
            done = [u for u in mine if u.type_id in DEPLOYED]
            if mine and len(done) == len(mine) and not any(_busy(u) for u in mine):
                trial.on_way_from_b = sorted(round(u.position.distance_to(self.b), 2) for u in done)
                enemies = [e.tag for e in bot.enemy_units]
                if enemies:
                    await bot.client.debug_kill_unit(enemies)
                self.phase, self.since = "resume", t
                self.mobile_seen = set()
            elif t - self.order_t > WAY_LIMIT_S:
                trial.notes.append(f"not deployed on the way in {WAY_LIMIT_S} s: {_kinds(mine)}")
                await self._cleanup(bot)
            return
        # resume: enemies gone, they go on to B and deploy there
        self.mobile_seen |= {u.tag for u in mine if u.type_id in MOBILE}
        there = [
            u
            for u in mine
            if u.type_id in DEPLOYED
            and u.tag in self.mobile_seen
            and u.position.distance_to(self.b) <= NEAR_B
        ]
        if mine and len(there) == len(mine) and not any(_busy(u) for u in mine):
            trial.resumed_s = round(t - self.since, 2)
            trial.end_from_b = sorted(round(u.position.distance_to(self.b), 2) for u in mine)
            await self._cleanup(bot)
        elif t - self.since > RESUME_LIMIT_S:
            trial.end_from_b = sorted(round(u.position.distance_to(self.b), 2) for u in mine)
            trial.notes.append(f"not deployed again near B in {RESUME_LIMIT_S} s: {_kinds(mine)}")
            await self._cleanup(bot)

    async def _cleanup(self, bot: CopilotBot) -> None:
        keep = {UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}
        tags = [u.tag for u in bot.units if u.type_id not in keep]
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)
        self.phase, self.since = "next", bot.time

    # ------------------------------------------------------------ the verdict

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.stats = dict(getattr(behavior, "stats", {}))
        r.by_selection = r.stats.get("by_selection", 0)
        r.refusals = refusals(bot, SKILL)
        moves_on = [x for x in r.trials if x.kind == "move" and x.on]
        moves_off = [x for x in r.trials if x.kind == "move" and not x.on]
        way = [x for x in r.trials if x.kind == "way"]
        far = bot.copilot.cfg.macro.auto_deploy.far
        listed = r.abilities
        r.checks = {
            "default_deploy": bool(moves_on)
            and all(x.default_deploy_s is not None for x in moves_on),
            "redeployed": bool(moves_on) and all(x.redeploy_s is not None for x in moves_on),
            "mines_ahead_of_tanks": bool(moves_on)
            and all(
                x.tank_along and x.mine_along and min(x.mine_along) > max(x.tank_along)
                for x in moves_on
            ),
            "spread": bool(moves_on)
            and all(
                (x.tank_spread or 0) >= SPREAD and (x.mine_spread or 0) >= SPREAD for x in moves_on
            ),
            "on_the_way": bool(way)
            and all(x.on_way_from_b and min(x.on_way_from_b) > far for x in way),
            "resumed": bool(way) and all(x.resumed_s is not None for x in way),
            "abilities_listed": SIEGE.value in listed.get("SIEGETANK", [])
            and AbilityId.UNSIEGE_UNSIEGE.value in listed.get("SIEGETANKSIEGED", [])
            and BURROW.value in listed.get("WIDOWMINE", [])
            and AbilityId.BURROWUP_WIDOWMINE.value in listed.get("WIDOWMINEBURROWED", []),
            "no_refusal": not r.refusals,
        }
        if moves_off:
            r.checks["off_stays"] = all(
                x.tank_moved is not None and x.tank_moved < STAYED for x in moves_off
            )
        bot.telemetry.emit("terran_deploy_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        on = [x for x in self.r.trials if x.kind == "move" and x.on]
        return {
            "scenario": "terran_deploy",
            "verdict": verdict,
            "redeploy_s": _mean([x.redeploy_s for x in on]),  # the A-move -> deployed again
            "undeploy_s": _mean([x.undeploy_s for x in on]),
            "default_deploy_s": _mean([x.default_deploy_s for x in on]),
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


def _busy(u: Unit) -> bool:
    """Deploying or undeploying (the order shows on the unit; raw ids, as the snapshot reads)."""
    ids = {SIEGE.value, BURROW.value, AbilityId.UNSIEGE_UNSIEGE.value}
    ids.add(AbilityId.BURROWUP_WIDOWMINE.value)
    return any(o.ability_id in ids for o in u._proto.orders)


def _kinds(units: list[Unit]) -> list[str]:
    return sorted(u.type_id.name for u in units)


def _spread(units: list[Unit]) -> float | None:
    gaps = [a.position.distance_to(b.position) for i, a in enumerate(units) for b in units[i + 1 :]]
    return round(min(gaps), 2) if gaps else None


def _mean(values: list[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return round(sum(got) / len(got), 2) if got else None


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    scenario = DeployScenario(trials, compare)
    moves = sum(1 for kind, _ in scenario.plan if kind == "move")
    limit = int(20 + (DEPLOY_WAIT_S + MOVE_LIMIT_S + 2) * moves + WAY_LIMIT_S + RESUME_LIMIT_S + 20)
    others = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back", "auto_join")
    overrides: dict[str, Any] = {
        "game": {"race": "terran", "opponent": {"race": "terran", "difficulty": "VeryEasy"}},
        "behaviors": {b: {"enabled": False} for b in (*others, "kite", "unseen_fire")},
        "auto_group": {"enabled": True},  # its feature layer: the synthetic human's F2
    }
    return run_scenario(
        cfg, "terran_deploy", scenario, SKILL, game_limit_s=limit, overrides=overrides
    )
