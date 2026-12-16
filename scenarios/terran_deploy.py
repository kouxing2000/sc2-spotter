"""terran_deploy: siege tanks, widow mines and a liberator your A-move sends 20 away undeploy,
go, and deploy again at their places, mines ahead of the tanks, the liberator's circle before the
army; on the way, an enemy deploys them there (auto_deploy, deviation 185; Steven, 2026-11-26).
Plays Terran on Simple64, unattended, without realtime, micro only: about a minute of wall time.

Setup (Steven: no test that starts from mining): the shared field (scenarios/arena.py's
Clearing) clears both sides' workers and bases (the enemy keeps its town hall, out of the way);
the map stays shown (a sieged tank shoots farther than it sees), the camera on the field.
micro_only, and the other micro behaviors off: the trials differ in auto_deploy alone. The
opponent's units are the rig's (debug_control_enemy).

  move (on)   TANKS tanks, MINES mines, LIBERATORS liberator and MARINES marines at A, idle:
              they must deploy by themselves (settle_s). Then the synthetic human selects the
              army (F2, so the copilot sees the selection as Steven's) and A-moves all of it to
              B, GAP (20) away.
              Measured: the seconds to undeploy, to deploy again; where each deployed, along
              A -> B: every mine ahead of every tank (Steven: "寡妇雷稍微靠前埋一点, 坦克可能
              往后架一点"), side by side at least SPREAD apart; the liberator's circle (the
              point of its ground-mode command) before the marines' front
  move (off)  --compare: auto_deploy off; the synthetic human sieges, burrows and sets the
              circle itself, then the same A-move: the tanks and the liberator stay (the control)
  way (on)    tanks, mines and the liberator (no marines) A-moved to B as they spawn; two
              roaches held beyond B and a mutalisk held ahead of the mines: the liberator stays
              in air mode while the mutalisk is near (its ground mode cannot shoot air), its
              circle goes on a roach; tanks and mines must deploy on the way, not at
              B (a tank sieges, a mine burrows where the enemy came in reach). Then the enemies
              are removed: they go on (resume_quiet_s) and deploy again near B
Rule 3: the game's own list of abilities for each form (SIEGEMODE_SIEGEMODE 388,
UNSIEGE_UNSIEGE 390, BURROWDOWN_WIDOWMINE 2095, BURROWUP_WIDOWMINE 2097) and the deployed weapon
ranges in the game data (config reach 13 and 5, unverified) are recorded. Also whether the game
echoed the human's A-move for the deployed units, or the copilot saw them by the selection.
Value row (move): how many of the five ended deployed near B (on: all; off: none, they stay).

A spec of scenarios/trials.py's rig (the code audit, 2026-11-26), in the arena with the map
left shown: each trial runs from its setup (the spawn), its own steps as above, to its end.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import available, find_pathable, refusals, spawn, spawn_spot, weapon_range
from scenarios.terran_rig import TerranSpec
from scenarios.trials import ArenaSetup, Trial, TrialRig, alternating, failed, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
MOST = 2  # move trials a side (--compare)
TANKS, MINES, LIBERATORS, MARINES = 2, 2, 1, 6
ZONE_R = 5.0  # a liberator's circle (unverified: the game data's numbers are recorded)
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
LIB, LIBAG = UnitTypeId.LIBERATOR, UnitTypeId.LIBERATORAG
AG_MODE, AA_MODE = AbilityId.MORPH_LIBERATORAGMODE, AbilityId.MORPH_LIBERATORAAMODE
MOBILE = {TANK, MINE, LIB}
DEPLOYED = {SIEGED, BURROWED, LIBAG}
COUNT = TANKS + MINES + LIBERATORS
TRACKED = MOBILE | DEPLOYED
# off for every trial: the trials differ in auto_deploy alone
OTHERS = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back", "auto_join")
MOVE, WAY = "move", "way"


@dataclass
class DeployTrial(Trial):
    deployables: list[int] = field(default_factory=list)
    default_deploy_s: float | None = None  # spawn -> all deployed by themselves, done (on)
    undeploy_s: float | None = None  # the A-move -> all mobile
    redeploy_s: float | None = None  # the A-move -> all deployed again (on)
    tank_along: list[float] = field(default_factory=list)  # where each deployed, along A -> B
    mine_along: list[float] = field(default_factory=list)
    marine_front: float | None = None  # the marines' front then, along A -> B
    marine_rear: float | None = None
    tank_spread: float | None = None  # the smallest distance between two tanks deployed
    mine_spread: float | None = None
    tank_moved: float | None = None  # off: the most a tank moved after the A-move
    lib_moved: float | None = None  # off: how far the liberator moved after the A-move
    zone_ahead: float | None = None  # its circle's center along A -> B, beyond the marines' front
    zone_from_lib: float | None = None  # its circle's center from the liberator
    zone_on_enemy: float | None = None  # way: its circle's center from the nearest roach
    lib_air_breach: bool = False  # way: in ground mode (or going) with the mutalisk near
    on_way_from_b: list[float] = field(default_factory=list)  # way: deployed this far from B
    resumed_s: float | None = None  # way: enemies gone -> all deployed again near B
    end_from_b: list[float] = field(default_factory=list)  # where they ended, from B
    near_b: int | None = None  # move: deployed within NEAR_B of B at the end (the value row)


@dataclass
class Results:
    abilities: dict[str, list[int]] = field(default_factory=dict)  # form -> the game's list
    ranges: dict[str, float | None] = field(default_factory=dict)  # the game data's
    by_selection: int = 0  # deployed units the copilot saw ordered by the selection only
    sent_tags: int = 0  # units in the synthetic human's last A-move
    stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)


class DeploySpec(TerranSpec):
    name = "terran_deploy"
    behavior = SKILL
    trial_type = DeployTrial
    micro_only = True  # Steven: no test that starts from the base (bot.py)
    micro_off = (*OTHERS, "kite", "unseen_fire")
    feature_layer = True  # auto_group's feature layer: the synthetic human's F2
    arena = ArenaSetup(keep_map=True)  # a sieged tank shoots farther than it sees
    # the liberator is yours by default (deviation 297); the scenario tests its row as before
    overrides = {"macro": {"auto_deploy": {"units": {"LIBERATOR": {"auto": True}}}}}  # noqa: RUF012

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = [*alternating(trials, compare, MOVE, MOST), (True, WAY)]
        self.r = Results()
        self.a = Point2((0.0, 0.0))
        self.b = Point2((0.0, 0.0))
        self.order_t = 0.0
        self.mobile_seen: set[int] = set()  # moved off since the A-move
        self.first: dict[int, Point2] = {}  # where each was at the A-move
        self.step = ""  # spawned, deploying, go (move); spawned, way, resume (way)
        self.step_since = 0.0
        self.over = False

    def game_limit_s(self) -> int:
        moves = sum(1 for _, kind in self.plan if kind == MOVE)
        per_move = DEPLOY_WAIT_S + MOVE_LIMIT_S + 2
        return int(20 + per_move * moves + WAY_LIMIT_S + RESUME_LIMIT_S + 20)

    # ------------------------------------------------------------ the field

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.a = find_pathable(bot, bot.game_info.map_center)
        self.b = spawn_spot(bot, self.a, GAP)
        for name in ("SIEGETANKSIEGED", "WIDOWMINEBURROWED", "LIBERATOR", "LIBERATORAG"):
            self.r.ranges[name] = weapon_range(bot, UnitTypeId[name])
        ability = bot.game_data.abilities.get(AG_MODE.value)
        cast = float(ability._proto.cast_range) if ability is not None else None
        self.r.ranges["MORPH_LIBERATORAGMODE cast_range"] = cast

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        return bot.time > 1.5

    def along(self, p: Point2) -> float:
        """Distance along A -> B from A."""
        d = (self.b - self.a) / max(self.a.distance_to(self.b), 1e-6)
        return float((p.x - self.a.x) * d.x + (p.y - self.a.y) * d.y)

    def tracked(self, bot: CopilotBot, trial: DeployTrial) -> list[Unit]:
        return [u for u in bot.units if u.tag in trial.deployables]

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.mobile_seen, self.first, self.over = set(), {}, False
        forward = self.a.towards(self.b, 1.0)
        back = self.a.towards(self.b, -1.5)
        await spawn(bot, TANK, back, TANKS)
        await spawn(bot, MINE, forward if trial.kind == MOVE else self.a, MINES)
        await spawn(bot, LIB, self.a, LIBERATORS)
        if trial.kind == MOVE:
            await spawn(bot, UnitTypeId.MARINE, self.a, MARINES)
        else:  # a ground target for the circle, an air one the liberator must not land for
            beyond = self.b.towards(self.a, -4.0)
            await spawn(bot, UnitTypeId.ROACH, beyond, 2, own=False)
            await spawn(bot, UnitTypeId.MUTALISK, self.a.towards(self.b, 7.0), 1, own=False)
        self.step, self.step_since = "spawned", bot.time

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, DeployTrial)
        if trial.kind == MOVE:
            await self._move_step(rig, bot, trial, bot.time)
        else:
            await self._way_step(rig, bot, trial, bot.time)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    async def _abilities(self, bot: CopilotBot, units: list[Unit]) -> None:
        """Rule 3: the game's own list, once per form."""
        wanted = {u.type_id.name: u.tag for u in units if u.type_id.name not in self.r.abilities}
        if not wanted:
            return
        lists = await available(bot, wanted.values())
        for name, tag in wanted.items():
            self.r.abilities[name] = lists.get(tag, [])

    async def _a_move(self, rig: TrialRig, bot: CopilotBot, t: float) -> None:
        """The synthetic human: F2 (all the army selected), then an A-move of it all to B."""
        assert rig.human is not None
        await rig.human.select_army()
        army = [u.tag for u in bot.units if u.type_id in TRACKED or u.type_id == UnitTypeId.MARINE]
        await rig.human.order(army, AbilityId.ATTACK_ATTACK, self.b)
        self.r.sent_tags = len(army)
        self.order_t = t
        self.first = {u.tag: u.position for u in bot.units if u.type_id in TRACKED}

    async def _move_step(
        self, rig: TrialRig, bot: CopilotBot, trial: DeployTrial, t: float
    ) -> None:
        assert rig.human is not None
        units = [u for u in bot.units if u.type_id in TRACKED]
        if self.step == "spawned":
            if len(units) < COUNT:
                return
            trial.deployables = [u.tag for u in units]
            await self._abilities(bot, units)
            if not trial.on:  # the human deploys them (auto_deploy is off)
                await rig.human.order([u.tag for u in units if u.type_id == TANK], SIEGE)
                await rig.human.order([u.tag for u in units if u.type_id == MINE], BURROW)
                circle = self.a.towards(self.b, 4.0)
                await rig.human.order([u.tag for u in units if u.type_id == LIB], AG_MODE, circle)
            self.step = "deploying"
            return
        mine = self.tracked(bot, trial)
        if self.step == "deploying":
            # deployed and done with it (the type changes as the morph starts: an A-move then
            # waits for it to end, which is not what this measures)
            if mine and all(u.type_id in DEPLOYED and not _busy(u) for u in mine):
                if trial.on:
                    trial.default_deploy_s = round(t - self.step_since, 2)
                await self._abilities(bot, mine)
                await self._a_move(rig, bot, t)
                self.step = "go"
            elif t - self.step_since > DEPLOY_WAIT_S:
                trial.notes.append(f"not deployed in {DEPLOY_WAIT_S} s: {_kinds(mine)}")
                self.over = True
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
                lib = [
                    u.position.distance_to(self.first[u.tag])
                    for u in mine
                    if u.type_id in (LIB, LIBAG)
                ]
                trial.lib_moved = round(max(lib, default=0.0), 2)
                trial.near_b = self._near_b(mine)
                self.over = True
            return
        redone = [u for u in mine if u.type_id in DEPLOYED and u.tag in self.mobile_seen]
        if mine and len(redone) == len(mine) and not any(_busy(u) for u in mine):
            trial.redeploy_s = round(t - self.order_t, 2)
            self._where(bot, trial, mine)
            self.over = True
        elif t - self.order_t > MOVE_LIMIT_S:
            trial.notes.append(f"not deployed again in {MOVE_LIMIT_S} s: {_kinds(mine)}")
            self._where(bot, trial, mine)
            self.over = True

    def _near_b(self, units: list[Unit]) -> int:
        """Deployed within NEAR_B of B (the value row: on, they went with the A-move)."""
        return sum(
            1 for u in units if u.type_id in DEPLOYED and u.position.distance_to(self.b) <= NEAR_B
        )

    def _where(self, bot: CopilotBot, trial: DeployTrial, units: list[Unit]) -> None:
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
        trial.near_b = self._near_b(units)
        zones: dict[int, Any] = getattr(bot.copilot.behaviors[SKILL], "zones", {})
        for u in units:
            if u.type_id == LIBAG and u.tag in zones:
                zone = Point2(zones[u.tag])
                if trial.marine_front is not None:
                    trial.zone_ahead = round(self.along(zone) - trial.marine_front, 2)
                trial.zone_from_lib = round(zone.distance_to(u.position), 2)

    async def _way_step(self, rig: TrialRig, bot: CopilotBot, trial: DeployTrial, t: float) -> None:
        for e in bot.enemy_units:
            e.hold_position()  # the rig's (debug_control_enemy): they stay where they are
        units = [u for u in bot.units if u.type_id in TRACKED]
        if self.step == "spawned":
            if len(units) < COUNT:
                return
            trial.deployables = [u.tag for u in units]
            await self._a_move(rig, bot, t)  # at once: before they deploy by themselves
            self.step = "way"
            return
        mine = self.tracked(bot, trial)
        if self.step == "way":
            keep = bot.copilot.cfg.macro.auto_deploy.units["LIBERATOR"].keep_for_air
            mutas = bot.enemy_units(UnitTypeId.MUTALISK)
            for u in mine:
                landing = u.type_id == LIBAG or any(
                    o.ability_id == AG_MODE.value for o in u._proto.orders
                )
                if landing and any(m.distance_to(u) <= keep for m in mutas):
                    trial.lib_air_breach = True
            zones: dict[int, Any] = getattr(bot.copilot.behaviors[SKILL], "zones", {})
            roaches = bot.enemy_units(UnitTypeId.ROACH)
            for u in mine:
                if (
                    u.type_id == LIBAG
                    and trial.zone_on_enemy is None
                    and u.tag in zones
                    and roaches
                ):
                    zone = Point2(zones[u.tag])
                    trial.zone_on_enemy = round(min(r.distance_to(zone) for r in roaches), 2)
            done = [u for u in mine if u.type_id in DEPLOYED]
            if mine and len(done) == len(mine) and not any(_busy(u) for u in mine):
                trial.on_way_from_b = sorted(
                    round(u.position.distance_to(self.b), 2) for u in done if u.type_id != LIBAG
                )
                enemies = [e.tag for e in bot.enemy_units]
                if enemies:
                    await bot.client.debug_kill_unit(enemies)
                self.step, self.step_since = "resume", t
                self.mobile_seen = set()
            elif t - self.order_t > WAY_LIMIT_S:
                trial.notes.append(f"not deployed on the way in {WAY_LIMIT_S} s: {_kinds(mine)}")
                self.over = True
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
            trial.resumed_s = round(t - self.step_since, 2)
            trial.end_from_b = sorted(round(u.position.distance_to(self.b), 2) for u in mine)
            self.over = True
        elif t - self.step_since > RESUME_LIMIT_S:
            trial.end_from_b = sorted(round(u.position.distance_to(self.b), 2) for u in mine)
            trial.notes.append(f"not deployed again near B in {RESUME_LIMIT_S} s: {_kinds(mine)}")
            self.over = True

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, DeployTrial)
        keys = ("default_deploy_s", "undeploy_s", "redeploy_s", "resumed_s", "near_b")
        values = {key: getattr(trial, key) for key in keys}
        return {key: float(v) for key, v in values.items() if v is not None}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        tags = [u.tag for u in bot.units]  # units, not the arena's buildings
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    # ------------------------------------------------------------ the verdict

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.stats = dict(getattr(behavior, "stats", {}))
        r.by_selection = r.stats.get("by_selection", 0)
        r.refusals = refusals(bot, SKILL)
        moves_on, moves_off = self.trials(rig, MOVE, True), self.trials(rig, MOVE, False)
        way = self.trials(rig, WAY)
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
            "zone_ahead": bool(moves_on)
            and all(x.zone_ahead is not None and x.zone_ahead > 0 for x in moves_on),
            "zone_on_enemy": bool(way)
            and all(x.zone_on_enemy is not None and x.zone_on_enemy <= ZONE_R for x in way),
            "liberator_kept_air": bool(way) and not any(x.lib_air_breach for x in way),
            "abilities_listed": SIEGE.value in listed.get("SIEGETANK", [])
            and AbilityId.UNSIEGE_UNSIEGE.value in listed.get("SIEGETANKSIEGED", [])
            and BURROW.value in listed.get("WIDOWMINE", [])
            and AbilityId.BURROWUP_WIDOWMINE.value in listed.get("WIDOWMINEBURROWED", [])
            and bool(set(listed.get("LIBERATOR", [])) & {AG_MODE.value, 2554})
            and bool(set(listed.get("LIBERATORAG", [])) & {AA_MODE.value, 2556}),
            "no_refusal": not r.refusals,
        }
        if moves_off:
            r.checks["off_stays"] = all(
                x.tank_moved is not None
                and x.tank_moved < STAYED
                and x.lib_moved is not None
                and x.lib_moved < STAYED
                for x in moves_off
            )
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_deploy_results", **asdict(r), trials=trials)

    @staticmethod
    def trials(rig: TrialRig, kind: str, on: bool | None = None) -> list[DeployTrial]:
        return [t for t in rig.of(on, kind) if isinstance(t, DeployTrial)]

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        on = self.trials(rig, MOVE, True)
        return {
            "redeploy_s": _mean([x.redeploy_s for x in on]),  # the A-move -> deployed again
            "undeploy_s": _mean([x.undeploy_s for x in on]),
            "default_deploy_s": _mean([x.default_deploy_s for x in on]),
            **asdict(self.r),
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        what = f"of {COUNT} tanks, mines and the liberator, deployed near B after an A-move"
        return [rig.row(what, "near_b", "higher", MOVE)]


def _busy(u: Unit) -> bool:
    """Deploying or undeploying (the order shows on the unit; raw ids, as the snapshot reads)."""
    ids = {SIEGE.value, BURROW.value, AbilityId.UNSIEGE_UNSIEGE.value}
    ids |= {AbilityId.BURROWUP_WIDOWMINE.value, AG_MODE.value, AA_MODE.value, 2554, 2556}
    return any(o.ability_id in ids for o in u._proto.orders)


def _kinds(units: list[Unit]) -> list[str]:
    return sorted(u.type_id.name for u in units)


def _spread(units: list[Unit]) -> float | None:
    gaps = [a.position.distance_to(b.position) for i, a in enumerate(units) for b in units[i + 1 :]]
    return round(min(gaps), 2) if gaps else None


def _mean(values: list[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return round(sum(got) / len(got), 2) if got else None


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> DeploySpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return DeploySpec(trials, compare)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
