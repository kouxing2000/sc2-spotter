"""zerg_queens: enough queens, injects and creep, in one game on Simple64, unattended (Steven,
2026-11-23: inject queens and creep queens; 2026-11-24: "Yes, those three"; docs/races/zerg.md,
Z12-Z18). Under 3 minutes of wall time (about 55 s).

At the start (debug): a finished spawning pool, a hatchery at the natural, two overlords and all
resources; no queen. Then nobody plays but the copilot and, once, the synthetic human.

  queens  auto_queens trains up to one inject queen per hatchery plus creep_queens (2 + 2 = 4)
          by QUEENS_BY_S; each hatchery has an inject queen (QueenRoles)
  inject  from the fourth queen on, for PHASE_S: each hatchery is injected (its
          QUEENSPAWNLARVATIMER buff comes on) at least MIN_INJECTS times
  tumors  in the same PHASE_S: the creep queens put at least MIN_QUEEN_TUMORS tumors and the
          tumors spread at least MIN_SPREADS times (auto_creep's counts; the tumors seen on the
          map at least MIN_QUEEN_TUMORS + MIN_SPREADS)
  spots   no tumor seen within auto_creep's keep_off_base of a base's spot, or within
          keep_off_ramp of a ramp's top or bottom
  creep   the creep on the map grows by at least MIN_CREEP_GROWTH cells over the phase
  human   HUMAN_AT_S into the phase the synthetic human moves a creep queen (outside the
          ledger, as you would); for HUMAN_CHECK_S (< human_hold_s) she has no copilot lease
          and no tumor order
  spare   from SPARE_AT_S into the phase, the next time a hatchery's inject comes on, its
          inject queen gets SPARE_ENERGY (debug): she puts at least one spare tumor, within
          inject_reach + SPARE_SLACK of her hatchery (the injects above still have to keep up)
  home    no creep queen (but the human's) waits idle, without a tumor's energy, further than
          home_distance + home_slack + HOME_SLACK from every hatchery for more than HOME_WAIT_S;
          at least one walk home
  warn    after the phase, every overlord, egg and larva is killed (debug), and new larva for
          STARVE_S: the copilot cannot make an overlord. The coach's supply_blocked
          (the 补领主 line) comes within WARN_BY_S, and no auto-mode supply line came before
  third   (Steven, 2026-11-25: "not every base has queen"; Z31) THIRD_AT_S into the phase a
          finished hatchery appears away from the queens and auto_creep's front goal (its
          creep there would leave auto_creep no goal on Simple64: run 1), and a
          fifth queen at the main (debug: one beyond creep_queens to fetch). The new hatchery
          has an inject queen within ASSIGN_S, she is within auto_inject's max_distance of it
          within THIRD_BY_S, no queen is trained there while she lives (one was fetched; the
          spot can be 12 from the enemy's natural on Simple64, and in the nightly of
          2026-12-01 the enemy killed her: one for the base then is right, third_replaced,
          not checked), no hatchery's inject
          queen changes during the phase (the first two), and at the end every finished
          hatchery has one. `inject` is checked on the first two hatcheries
  lanes   (Steven, 2026-11-25: "did we try to balance them between bases?"; Z32) at the end,
          with three bases: the two creep queens have a lane each (auto_creep), no two the
          same, two goals or two home bases among them, and every base an inject queen.
          Reported: each creep queen's lane and the hatchery she ended nearest

Each part reports PASS / FAIL with its numbers; the scenario passes when all eleven do.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import natural, order_ids

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

QUEENS_BY_S = 110.0  # two rounds of two queens (36 s each, unverified), and slack
PHASE_S = 100.0
MIN_INJECTS = 2  # per hatchery in PHASE_S (25 energy back in about 32 s, unverified)
MIN_QUEEN_TUMORS = 2  # a tumor from each creep queen
MIN_SPREADS = 2
MIN_CREEP_GROWTH = 50  # cells
HUMAN_AT_S = 30.0
HUMAN_CHECK_S = 15.0
SPARE_AT_S = 5.0
SPARE_ENERGY = 100.0
SPARE_SLACK = 1.5  # the queen casts from next to the spot
HOME_SLACK = 2.0
HOME_WAIT_S = 6.0
STARVE_S = 12.0
WARN_BY_S = 7.0  # starved_s (3 s), the coach's interval and a step or two
ENERGY = 1  # debug_set_unit_value
THIRD_AT_S = 20.0
ASSIGN_S = 2.0  # QueenRoles fetches at once; a step or two
THIRD_BY_S = 60.0  # the walk from the main or a creep spot, off creep (run 1: 11.2 s)
THIRD_FROM_QUEENS = 16.0  # the third base this far from every queen and hatchery
THIRD_FROM_FRONT = 22.0  # and from auto_creep's front goal (a hatchery's creep: about 12)
TRAIN_QUEEN = AbilityId.TRAINQUEEN_QUEEN.value
TUMOR_TYPES = {UnitTypeId.CREEPTUMOR, UnitTypeId.CREEPTUMORQUEEN, UnitTypeId.CREEPTUMORBURROWED}
TUMOR_BY_QUEEN = AbilityId.BUILD_CREEPTUMOR_QUEEN.value
INJECTED = BuffId.QUEENSPAWNLARVATIMER
SUPPLY_RULES = ("supply_blocked", "supply_soon")


@dataclass
class Results:
    queens_s: float | None = None  # when the fourth queen was out
    queens_most: int = 0
    queen_leases: int = 0
    roles: dict[str, Any] = field(default_factory=dict)
    queens_ok: bool = False
    injects: dict[str, int] = field(default_factory=dict)  # hatchery tag -> buffs seen coming on
    inject_ok: bool = False
    queen_tumors: int = 0
    spreads: int = 0
    tumors_seen: int = 0
    tumors_ok: bool = False
    bad_spots: list[dict[str, Any]] = field(default_factory=list)
    spots_ok: bool = False
    creep_start: int | None = None
    creep_end: int | None = None
    creep_ok: bool = False
    human_queen: int | None = None
    human_violations: list[str] = field(default_factory=list)
    human_ok: bool = False
    spare_queen: int | None = None
    spare_placed: int = 0
    spare_far: list[float] = field(default_factory=list)  # new tumors' distance from her hatchery
    spare_ok: bool = False
    home_trips: int = 0
    home_late: list[str] = field(default_factory=list)
    home_ok: bool = False
    supply_lines_before: int = 0  # auto-mode supply lines before the starving
    warn_after_s: float | None = None
    warn_ok: bool = False
    third_hall: int | None = None
    third_spot: tuple[float, float] | None = None
    third_at_s: float | None = None  # into the phase
    third_assigned_s: float | None = None  # after it appeared
    third_queen: int | None = None
    third_arrived_s: float | None = None
    third_injects: int = 0
    third_trained: int = 0  # queen orders at the new hatchery while the fetched queen lives
    third_died_s: float | None = None  # the fetched queen died (after the base appeared)
    third_replaced: int = 0  # queen orders there after she died (right, not checked)
    inject_changes: list[str] = field(default_factory=list)  # "hall: old -> new"
    uncovered_end: list[int] = field(default_factory=list)
    fetched: int = 0
    third_ok: bool = False
    lanes: dict[str, Any] = field(default_factory=dict)  # creep queen -> [goal, home]
    creep_near: dict[str, int] = field(default_factory=dict)  # creep queen -> nearest hatchery
    lane_changes: int = 0
    lanes_ok: bool = False
    notes: list[str] = field(default_factory=list)


class ZergQueensScenario:
    def __init__(
        self,
        keep_off_base: float,
        keep_off_ramp: float,
        home_far: float,
        reach: float,
        inject_distance: float = 10.0,
        front: float = 0.45,
    ) -> None:
        self.keep_off_base = keep_off_base
        self.keep_off_ramp = keep_off_ramp
        self.home_far = home_far  # home_distance + home_slack
        self.reach = reach  # inject_reach
        self.inject_distance = inject_distance  # auto_inject.max_distance
        self.front = front  # auto_creep.front: its goal toward the enemy
        self.first_halls: list[int] = []
        self.first_inject: dict[int, int] = {}
        self._third_ordered: set[int] = set()
        self.results = Results()
        self.phase = "setup"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.tumors: dict[int, Point2] = {}
        self.buffed: set[int] = set()
        self.human_since: float | None = None
        self.bases: list[Point2] = []
        self.ramps: list[Point2] = []
        self.spare_hall: Point2 | None = None
        self.waiting: dict[int, float] = {}  # creep queen -> since when she waits far away

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="zerg_queens")
        self.human = SyntheticHuman(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.phase == "setup":
            await self._setup(bot)
        elif self.phase == "queens":
            self._queens(bot)
        elif self.phase == "creep":
            await self._creep(bot)
        elif self.phase == "starve":
            await self._starve(bot)

    async def _setup(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
        pool = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=start.towards(center, -6), max_distance=12
        )
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SPAWNINGPOOL, 1, pool or start.towards(center, -6), me),
                (UnitTypeId.HATCHERY, 1, natural(bot), me),
                (UnitTypeId.OVERLORD, 2, start, me),
            ]
        )
        await bot.client.debug_all_resources()
        self.bases = list(bot.expansion_locations_list)
        for ramp in bot.game_info.map_ramps or []:
            self.ramps += [ramp.top_center, ramp.bottom_center]
        self.phase, self.since = "queens", bot.time

    def _queens(self, bot: CopilotBot) -> None:
        r = self.results
        queens = bot.units(UnitTypeId.QUEEN)
        r.queens_most = max(r.queens_most, len(queens))
        if len(queens) >= 4 and len(bot.townhalls.ready) >= 2:
            r.queens_s = round(bot.time - self.since, 1)
            self._start_creep(bot)
        elif bot.time - self.since > QUEENS_BY_S:
            r.notes.append(f"only {len(queens)} queens by {QUEENS_BY_S:.0f} s")
            self._start_creep(bot)

    def _start_creep(self, bot: CopilotBot) -> None:
        self.results.creep_start = int(bot.state.creep.data_numpy.sum())
        self.first_halls = sorted(h.tag for h in bot.townhalls.ready)
        self.phase, self.since = "creep", bot.time

    async def _third(self, bot: CopilotBot, t: float) -> None:
        """The new hatchery out of reach (Z31): placed at THIRD_AT_S, then watched."""
        r = self.results
        roles = self._roles(bot)
        for h in self.first_halls:  # the first two keep their inject queens
            q = roles.inject.get(h)
            old = self.first_inject.get(h)
            if q is not None and old is not None and q != old:
                r.inject_changes.append(f"{t:.1f} s {h}: {old} -> {q}")
            if q is not None:
                self.first_inject[h] = q
        if r.third_at_s is None:
            if t >= THIRD_AT_S:
                await self._place_third(bot, t)
            return
        if r.third_hall is None:
            new = [h for h in bot.townhalls.ready if h.tag not in self.first_halls]
            if not new:
                return
            r.third_hall = new[0].tag
        hall = bot.townhalls.find_by_tag(r.third_hall)
        if hall is None:
            return
        since = t - r.third_at_s
        q = roles.inject.get(r.third_hall)
        if q is not None and r.third_assigned_s is None:
            r.third_assigned_s, r.third_queen = round(since, 2), q
        queen = bot.units.find_by_tag(q) if q is not None else None
        near = queen is not None and queen.distance_to(hall) <= self.inject_distance
        if near and r.third_arrived_s is None:
            r.third_arrived_s = round(since, 1)
        fetched = r.third_queen
        gone = fetched is not None and bot.units.find_by_tag(fetched) is None
        if gone and r.third_died_s is None:
            r.third_died_s = round(since, 1)
            r.notes.append(f"the fetched queen died {since:.1f} s after the third base appeared")
        training = any(o.ability_id == TRAIN_QUEEN for o in hall._proto.orders)
        if training and hall.tag not in self._third_ordered:
            self._third_ordered.add(hall.tag)
            if r.third_died_s is None:
                r.third_trained += 1
            else:  # the base lost its queen: training one for it is right (nightly 12-01)
                r.third_replaced += 1
        if not training:
            self._third_ordered.discard(hall.tag)

    def _third_spot(self, bot: CopilotBot) -> Point2 | None:
        """A placeable spot for the third hatchery: THIRD_FROM_QUEENS from every queen and
        hatchery, THIRD_FROM_FRONT from auto_creep's front goal (run 1 put it at the map's
        center: its creep covered the front, the only goal left on Simple64 with both of our
        bases taken, and auto_creep put no tumor after; zerg_creep.goals), nearest our start."""
        from sc2.position import Point2

        grid = bot.game_info.placement_grid.data_numpy  # [y][x], 1: placeable
        area = bot.game_info.playable_area
        start = bot.start_location
        enemy = bot.enemy_start_locations[0] if bot.enemy_start_locations else None
        front = start.towards(enemy, start.distance_to(enemy) * self.front) if enemy else None
        keep = [u.position for u in (*bot.units(UnitTypeId.QUEEN), *bot.townhalls)]
        best: tuple[float, Point2] | None = None
        for x in range(int(area.x) + 3, int(area.x + area.width) - 3, 2):
            for y in range(int(area.y) + 3, int(area.y + area.height) - 3, 2):
                if not grid[y - 2 : y + 3, x - 2 : x + 3].all():  # a hatchery's 5x5
                    continue
                p = Point2((x + 0.5, y + 0.5))
                if any(p.distance_to(k) < THIRD_FROM_QUEENS for k in keep):
                    continue
                if front is not None and p.distance_to(front) < THIRD_FROM_FRONT:
                    continue
                if enemy is not None and p.distance_to(enemy) < p.distance_to(start):
                    continue
                d = p.distance_to(start)
                if best is None or d < best[0]:
                    best = (d, p)
        return best[1] if best is not None else None

    async def _place_third(self, bot: CopilotBot, t: float) -> None:
        me = player(bot.player_id)
        near = self._third_spot(bot)
        if near is None:
            self.results.notes.append("no spot away from the queens and the front")
            near = bot.game_info.map_center
        spot = await bot.find_placement(UnitTypeId.HATCHERY, near=near, max_distance=4)
        if spot is None:
            self.results.notes.append("no spot for the third hatchery")
            spot = near
        self.results.third_spot = (round(spot.x, 1), round(spot.y, 1))
        far = min((q.distance_to(spot) for q in bot.units(UnitTypeId.QUEEN)), default=99.0)
        if far <= self.inject_distance:
            self.results.notes.append(f"a queen within {far:.1f} of the third base")
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.HATCHERY, 1, spot, me),
                (UnitTypeId.QUEEN, 1, bot.start_location, me),  # one beyond creep_queens
            ]
        )
        self.results.third_at_s = round(t, 1)

    def _roles(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors["auto_queens"].roles  # type: ignore[attr-defined]

    async def _creep(self, bot: CopilotBot) -> None:
        r, t = self.results, bot.time - self.since
        for hall in bot.townhalls.ready:
            on = hall.has_buff(INJECTED)
            if on and hall.tag not in self.buffed:
                r.injects[str(hall.tag)] = r.injects.get(str(hall.tag), 0) + 1
                await self._spare(bot, t, hall.tag, hall.position)
            if on:
                self.buffed.add(hall.tag)
            else:
                self.buffed.discard(hall.tag)
        for u in bot.structures.of_type(TUMOR_TYPES):
            if u.tag not in self.tumors:
                self.tumors[u.tag] = u.position
                self._check_spot(u.position)
                if self.spare_hall is not None:
                    r.spare_far.append(round(u.position.distance_to(self.spare_hall), 1))
        await self._human(bot, t)
        self._home(bot)
        await self._third(bot, t)
        if t >= PHASE_S:
            self._finish(bot)
            await self._start_starve(bot)

    async def _spare(self, bot: CopilotBot, t: float, hall: int, at: Point2) -> None:
        """The first inject that comes on after SPARE_AT_S: her queen gets spare energy."""
        r = self.results
        if r.spare_queen is not None or t < SPARE_AT_S:
            return
        queen = self._roles(bot).inject.get(hall)
        if queen is None:
            return
        await bot.client.debug_set_unit_value([queen], ENERGY, SPARE_ENERGY)
        r.spare_queen, self.spare_hall = queen, at

    def _home(self, bot: CopilotBot) -> None:
        """Creep queens waiting without energy are not left far from every hatchery."""
        r, now = self.results, bot.time
        halls = list(bot.townhalls.ready)
        creep = set(self._roles(bot).creep) - {r.human_queen}
        for q in bot.units(UnitTypeId.QUEEN):
            if q.tag not in creep or not halls:
                continue
            far = min(h.distance_to(q) for h in halls) > self.home_far + HOME_SLACK
            if far and not order_ids(q) and q.energy < 25:
                since = self.waiting.setdefault(q.tag, now)
                if now - since > HOME_WAIT_S and len(r.home_late) < 10:
                    r.home_late.append(f"{now:.0f}s queen {q.tag} {q.position}")
                    self.waiting[q.tag] = now  # once per HOME_WAIT_S
            else:
                self.waiting.pop(q.tag, None)

    def _check_spot(self, p: Point2) -> None:
        base = min((b.distance_to(p) for b in self.bases), default=99.0)
        ramp = min((q.distance_to(p) for q in self.ramps), default=99.0)
        if base < self.keep_off_base or ramp < self.keep_off_ramp:
            self.results.bad_spots.append(
                {
                    "at": (round(p.x, 1), round(p.y, 1)),
                    "base": round(base, 1),
                    "ramp": round(ramp, 1),
                }
            )

    async def _human(self, bot: CopilotBot, t: float) -> None:
        r = self.results
        if r.human_queen is None and t >= HUMAN_AT_S and self.human is not None:
            roles = self._roles(bot)
            creep = [q for q in bot.units(UnitTypeId.QUEEN) if q.tag in roles.creep]
            if not creep:
                return
            q = creep[0]
            r.human_queen = q.tag
            spot = bot.start_location.towards(bot.game_info.map_center, 4)
            await self.human.move([q.tag], spot)
            self.human_since = bot.time
            return
        if r.human_queen is None or self.human_since is None:
            return
        held = bot.time - self.human_since
        if 0.5 < held <= HUMAN_CHECK_S:
            lease = bot.copilot.manager.leases.get(r.human_queen)
            moved = bot.units.find_by_tag(r.human_queen)
            if lease is not None:
                r.human_violations.append(f"{held:.1f}s: lease {lease.behavior}")
            if moved is not None and TUMOR_BY_QUEEN in order_ids(moved):
                r.human_violations.append(f"{held:.1f}s: tumor order")

    def _supply_lines(self, bot: CopilotBot) -> int:
        lines = bot.copilot.stats.coach_lines
        return sum(sum(lines[rule].values()) for rule in SUPPLY_RULES if rule in lines)

    async def _start_starve(self, bot: CopilotBot) -> None:
        self.results.supply_lines_before = self._supply_lines(bot)
        await self._kill_supply(bot)
        self.phase, self.since = "starve", bot.time

    async def _kill_supply(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units.of_type({UnitTypeId.OVERLORD, UnitTypeId.EGG})]
        tags += [u.tag for u in bot.larva]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def _starve(self, bot: CopilotBot) -> None:
        r, t = self.results, bot.time - self.since
        if t <= STARVE_S:
            larva = [u.tag for u in bot.larva]
            if larva:
                await bot.client.debug_kill_unit(larva)
        if r.warn_after_s is None and self._supply_lines(bot) > r.supply_lines_before:
            r.warn_after_s = round(t, 1)
        if t >= STARVE_S + 2.0:
            r.warn_ok = (
                r.supply_lines_before == 0
                and r.warn_after_s is not None
                and r.warn_after_s <= WARN_BY_S
            )
            self.finished = True
            bot.telemetry.emit("zerg_queens_results", **asdict(r))
            await bot.client.leave()

    def _finish(self, bot: CopilotBot) -> None:
        """The checks of the creep phase (warn is checked after the starving)."""
        r = self.results
        queens = bot.copilot.behaviors["auto_queens"]
        creep = bot.copilot.behaviors["auto_creep"]
        roles = queens.roles  # type: ignore[attr-defined]
        r.queen_leases = bot.copilot.stats.acquires["auto_queens"]
        r.roles = {"inject": {str(h): q for h, q in roles.inject.items()}, "creep": roles.creep}
        r.queens_ok = (
            r.queens_s is not None and r.queens_s <= QUEENS_BY_S and len(roles.inject) >= 2
        )
        halls = self.first_halls  # the third one came late (Z31: `third`)
        r.inject_ok = len(halls) >= 2 and all(
            r.injects.get(str(h), 0) >= MIN_INJECTS for h in halls
        )
        r.third_injects = r.injects.get(str(r.third_hall), 0) if r.third_hall else 0
        r.uncovered_end = list(roles.uncovered)
        r.fetched = roles.fetched
        every = all(h.tag in roles.inject for h in bot.townhalls.ready)
        lanes = creep.lanes  # type: ignore[attr-defined]
        r.lanes = {str(t): [x.goal, x.home] for t, x in sorted(lanes.items())}
        r.lane_changes = creep.lane_changes  # type: ignore[attr-defined]
        bases = list(bot.townhalls.ready)
        for tag in roles.creep:
            q = bot.units.find_by_tag(tag)
            if q is not None and bases:
                r.creep_near[str(tag)] = min(bases, key=lambda b: b.distance_to(q)).tag
        spread = creep.lane_goals() >= 2 or creep.lane_homes() >= 2  # type: ignore[attr-defined]
        r.lanes_ok = len(lanes) >= 2 and len(set(lanes.values())) == len(lanes) and spread and every
        r.third_ok = (
            r.third_hall is not None
            and r.third_assigned_s is not None
            and r.third_assigned_s <= ASSIGN_S
            and r.third_arrived_s is not None
            and r.third_arrived_s <= THIRD_BY_S
            and r.third_trained == 0
            and not r.inject_changes
            and every
        )
        r.queen_tumors = creep.queen_placed  # type: ignore[attr-defined]
        r.spreads = creep.spreads  # type: ignore[attr-defined]
        r.tumors_seen = len(self.tumors)
        r.tumors_ok = (
            r.queen_tumors >= MIN_QUEEN_TUMORS
            and r.spreads >= MIN_SPREADS
            and r.tumors_seen >= MIN_QUEEN_TUMORS + MIN_SPREADS
        )
        r.spots_ok = not r.bad_spots and r.tumors_seen > 0
        r.creep_end = int(bot.state.creep.data_numpy.sum())
        r.creep_ok = r.creep_start is not None and r.creep_end - r.creep_start >= MIN_CREEP_GROWTH
        r.human_ok = r.human_queen is not None and not r.human_violations
        r.spare_placed = creep.spare_placed  # type: ignore[attr-defined]
        r.spare_ok = r.spare_placed >= 1 and any(d <= self.reach + SPARE_SLACK for d in r.spare_far)
        r.home_trips = creep.home_trips  # type: ignore[attr-defined]
        r.home_ok = r.home_trips >= 1 and not r.home_late

    def report(self) -> dict[str, Any]:
        r = self.results
        parts = (
            r.queens_ok,
            r.inject_ok,
            r.tumors_ok,
            r.spots_ok,
            r.creep_ok,
            r.human_ok,
            r.spare_ok,
            r.home_ok,
            r.warn_ok,
            r.third_ok,
            r.lanes_ok,
        )
        verdict = "PASS" if all(parts) else "FAIL"
        return {"scenario": "zerg_queens", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(
        cfg, {"game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}}
    )
    zerg = cfg.races["zerg"]
    c = getattr(zerg, "auto_creep", None)
    scenario = ZergQueensScenario(
        float(getattr(c, "keep_off_base", 6.5)),
        float(getattr(c, "keep_off_ramp", 3.0)),
        float(getattr(c, "home_distance", 4.0)) + float(getattr(c, "home_slack", 4.0)),
        float(getattr(c, "inject_reach", 8.5)),
        float(getattr(getattr(zerg, "auto_inject", None), "max_distance", 10.0)),
        float(getattr(c, "front", 0.45)),
    )
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-zerg_queens",
        scenario=scenario,
        game_time_limit=300,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_queens] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
