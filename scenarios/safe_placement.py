"""safe_placement: no new building where the last ones were shot (Steven, 2026-12-14: "如果我们的
建筑能被敌人轻易打到, 我们的农民却一直孜孜不倦地在同一个位置修房子", then "三个都改"; deviation
295; copilot/macro/danger.py). Plays Terran on Simple64 against a Zerg Computer (VeryEasy),
unattended, not realtime; about 35 s of wall time.

His game (runs/20261214-204641, against Zerg): from 8:32 to 12:00 auto_supply put depots at the
same few spots again and again; each was shot while being built, auto_cancel cancelled it, and
the next one went to the same spot, more than 15 times.

Setup (debug): resources, then an enemy roach SHOOTER_BEYOND past auto_supply's depot search
point on the line from the start location (at the main's level), held there
(debug_control_enemy; hold position each step it moved, back to its spot past DRIFT_MAX): the
depot spots nearest the search point are in its range, the command center (4 + both radii: 7.4)
and the mineral line are not. A roach and not a photon cannon: a cannon (range 7) far enough
from the command center not to lock onto it stands off Simple64's main, or by its mineral line
(tried, 2026-12-14). The copilot's assists are off but auto_supply and auto_cancel (auto). Two
trials, macro.placement.safe on (ON_S), then off (OFF_S; off ignores the copilot's memory of
lost buildings, so on goes first and the order cannot help it); medivacs (behind the command
center; no weapon: with marines the held roach was shot dead, most likely from out of its
range) and an SCV for an odd one fill the supply to LEFT left at the start of each, so
auto_supply wants a depot:

  on   every depot the copilot places: its spot, its distance from the roach, its fate.
       PASS: at least one placed, none in the roach's range (the game data's range + both
       radii, as SC2 measures), none cancelled or destroyed, one standing at the end
  off  the same, and it must show the loop of his game: at least LOOP_MIN placed in the
       roach's range, at least LOOP_MIN of them cancelled by auto_cancel, a spot used twice
       (each SCV the roach kills frees a supply: after two, 4 left, and no depot is wanted).
       macro.auto_supply.finish_abandoned is off too: his game was before it (deviation 299),
       and a depot whose SCV the roach killed is otherwise left half-built and not counted
       (its own rules, scenario abandoned_depot)
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.macro.auto_cancel import AutoCancel
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.danger import Danger
from copilot.runner import run_copilot_game, write_json
from copilot.snapshot import Point
from scenarios.cancel_refunds import ASSISTS_OFF
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SHOOTER = UnitTypeId.ROACH
SHOOTER_FROM_START = 8.5  # at least: out of the command center's reach (4 + both radii: 7.4)
# past the search point: the spot nearest it is in reach (4 + 0.5 + 1), and the roach stands
# clear of it (at 1.8 the game refused the depot there, CantBuildLocationInvalid: it stood on it)
SHOOTER_BEYOND = 3.0
LEVEL_GAP = 0.5  # terrain z within this of the start location's: the main's level
DRIFT_MAX = 0.75  # the roach this far off its spot: it walks back
MOVED = 0.05  # the roach moved this much since the last step: hold position again
DEPOTS = {UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}
DEPOT_HALF = 1.0  # a depot is 2 x 2
LEFT = 2  # supply left after a trial's fillers (auto_supply's opening wants one at 3)
FILLERS_BACK = 5.0  # the fillers behind the command center, far from the roach
ON_S = 40.0  # game seconds: the walk, 21 s of building, the next ask
OFF_S = 75.0  # game seconds: the loop, each round an SCV's walk and a few roach shots
SETTLE_S = 2.0  # before the first trial: the roach shows
LOOP_MIN = 2  # off: at least this many placed in range and cancelled (his game: 15+)
SAME_SPOT = 0.5  # two depots this close stood at the same spot
END_S = 150.0


@dataclass
class Placed:
    t: float  # game seconds since the trial began
    spot: Point
    from_shooter: float
    in_range: bool  # within the roach's range + both radii
    fate: str = "building"  # building | finished | gone (cancelled or destroyed)


@dataclass
class Trial:
    mode: str  # on | off
    fillers: list[str] = field(default_factory=list)  # the supply filled: "2 MEDIVAC" ...
    placed: list[Placed] = field(default_factory=list)
    cancels: int = 0  # auto_cancel's depot cancels in the trial
    scvs_lost: int = 0
    repeated: int = 0  # depots placed at a spot one stood at before in the trial
    standing: int = 0  # depots of the trial still there at its end (finished or building)
    shooter_drift: float | None = None  # the roach's farthest from its spot in the trial
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    shooter: Point | None = None
    search_point: Point | None = None
    shooter_range: float | None = None  # the game data's ground range
    shooter_radius: float | None = None
    trials: list[Trial] = field(default_factory=list)
    ok: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class SafePlacementScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.phase = "start"
        self.since = 0.0
        self.trial: Trial | None = None
        self._depots: dict[int, Placed] = {}  # this trial's depots by tag
        self._cancels_before = 0
        self._scvs: set[int] = set()  # our SCVs' tags, each step
        self._last: Point | None = None  # the roach's position last step
        self._way: Point = (1.0, 0.0)  # from the start location to the depot search point
        self._shooter_tag: int | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="safe_placement")

    def danger(self, bot: CopilotBot) -> Danger:
        return bot.copilot.danger

    def depot_cancels(self, bot: CopilotBot) -> int:
        """auto_cancel's depot cancels so far this game."""
        cancel = bot.copilot.behaviors["auto_cancel"]
        assert isinstance(cancel, AutoCancel)
        return sum(1 for item in cancel.saved_items if "SUPPLYDEPOT" in item)

    def shooter(self, bot: CopilotBot) -> Unit | None:
        if self._shooter_tag is None:
            return None
        return bot.enemy_units.find_by_tag(self._shooter_tag)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        self._hold(bot)
        if self.phase == "start":
            await self._prepare(bot)
            self.phase, self.since = "settle", t
        elif self.phase == "settle" and t - self.since >= SETTLE_S:
            if not self._found(bot):
                self.results.notes.append("no roach")
                await self._end(bot)
                return
            await self._begin(bot, "on")
        elif self.phase == "run":
            self._watch(bot, t)
            assert self.trial is not None
            self.trial.scvs_lost += len(self._scvs & set(bot.state.dead_units))
        self._scvs = {u.tag for u in bot.units(UnitTypeId.SCV)}
        if self.phase == "run":
            assert self.trial is not None
            if t - self.since >= (ON_S if self.trial.mode == "on" else OFF_S):
                self._close(bot)
                if len(self.results.trials) >= 2:
                    await self._end(bot)
                    return
                await self._begin(bot, "off")
        if t >= END_S and not self.finished:
            self.results.notes.append("out of time")
            await self._end(bot)

    async def _prepare(self, bot: CopilotBot) -> None:
        """Resources, then the enemy's roach on the line through the search point."""
        supply = bot.copilot.behaviors.get("auto_supply")
        assert isinstance(supply, AutoSupply)
        near = bot.depot_search_point(supply)
        start = (bot.start_location.x, bot.start_location.y)
        gap = math.dist(start, near) or 1.0
        self._way = ((near[0] - start[0]) / gap, (near[1] - start[1]) / gap)
        self.results.search_point = (round(near[0], 2), round(near[1], 2))
        await bot.client.debug_all_resources()
        await bot.client.debug_control_enemy()
        foe = player(3 - bot.player_id)
        spot = self._shooter_spot(bot, start, gap)
        self.results.shooter = (spot.x, spot.y)
        await bot.client.debug_create_unit([(SHOOTER, 1, spot, foe)])

    def _shooter_spot(self, bot: CopilotBot, start: Point, gap: float) -> Point2:
        """SHOOTER_BEYOND past the search point on the line from the start location, pathable
        at the main's level; nearer the start a step at a time if not (not nearer than
        SHOOTER_FROM_START)."""
        level = bot.get_terrain_z_height(bot.start_location)
        d = gap + SHOOTER_BEYOND
        while d >= SHOOTER_FROM_START:
            p = Point2((start[0] + self._way[0] * d, start[1] + self._way[1] * d))
            if bot.in_pathing_grid(p) and abs(bot.get_terrain_z_height(p) - level) <= LEVEL_GAP:
                return p
            d -= 0.5
        self.results.notes.append("no spot at the main's level beyond the search point")
        far = SHOOTER_FROM_START
        return find_pathable(
            bot, Point2((start[0] + self._way[0] * far, start[1] + self._way[1] * far))
        )

    def _found(self, bot: CopilotBot) -> bool:
        roaches = bot.enemy_units(SHOOTER)
        if not roaches:
            return False
        u = roaches.closest_to(bot.start_location)
        r = self.results
        self._shooter_tag = u.tag
        r.shooter_range, r.shooter_radius = float(u.ground_range), float(u.radius)
        return True

    def _hold(self, bot: CopilotBot) -> None:
        """Each step: the roach on hold position at its spot. The Computer gives it orders too
        (a run with a hold every second: it walked 12 after our SCVs), and an enemy's orders
        are not in the observation: so a hold whenever it moved since the last step, and a walk
        back once DRIFT_MAX off its spot."""
        at = self.results.shooter
        if at is None:
            return
        for e in bot.enemy_units(SHOOTER):
            here = (e.position.x, e.position.y)
            drift = math.dist(here, at)
            if self.trial is not None:
                self.trial.shooter_drift = round(max(self.trial.shooter_drift or 0.0, drift), 2)
            moved = self._last is None or math.dist(here, self._last) > MOVED
            self._last = here
            if drift > DRIFT_MAX:
                e.move(Point2(at))  # the opponent's unit, under debug_control_enemy
                e.hold_position(queue=True)
            elif moved:
                e.hold_position()  # the opponent's unit, under debug_control_enemy

    def reach(self) -> float:
        """The roach's range on a depot, center to center, as SC2 measures it."""
        r = self.results
        return (r.shooter_range or 0.0) + (r.shooter_radius or 0.0) + DEPOT_HALF

    async def _begin(self, bot: CopilotBot, mode: str) -> None:
        danger = self.danger(bot)
        danger.cfg = danger.cfg.model_copy(update={"safe": mode == "on"})
        supply = bot.copilot.behaviors["auto_supply"]
        assert isinstance(supply, AutoSupply)  # off: as in his game, before deviation 299
        supply.supply = supply.supply.model_copy(update={"finish_abandoned": mode == "on"})
        trial = Trial(mode)
        self.results.trials.append(trial)
        self.trial, self._depots = trial, {}
        fill = max(0, int(bot.supply_left) - LEFT)
        me = player(bot.player_id)
        back = Point2(
            (
                bot.start_location.x - self._way[0] * FILLERS_BACK,
                bot.start_location.y - self._way[1] * FILLERS_BACK,
            )
        )
        spot = find_pathable(bot, back)
        made = [(UnitTypeId.MEDIVAC, fill // 2), (UnitTypeId.SCV, fill % 2)]
        made = [(kind, n) for kind, n in made if n]
        trial.fillers = [f"{n} {kind.name}" for kind, n in made]
        if made:
            await bot.client.debug_create_unit([(kind, n, spot, me) for kind, n in made])
        self._cancels_before = self.depot_cancels(bot)
        self.phase, self.since = "run", bot.time

    def _watch(self, bot: CopilotBot, t: float) -> None:
        """Each new depot of the trial (spot, distance from the roach), and each one gone."""
        trial = self.trial
        at = self.results.shooter
        assert trial is not None and at is not None
        here = {s.tag: s for s in bot.structures if s.type_id in DEPOTS}
        for tag, s in here.items():
            if tag in self._depots:
                if s.is_ready:
                    self._depots[tag].fate = "finished"
                continue
            spot = (s.position.x, s.position.y)
            if s.is_ready:
                continue  # one standing before the trial
            d = math.dist(spot, at)
            if any(math.dist(spot, p.spot) < SAME_SPOT for p in trial.placed):
                trial.repeated += 1
            placed = Placed(round(t - self.since, 1), spot, round(d, 2), d <= self.reach())
            trial.placed.append(placed)
            self._depots[tag] = placed
        for tag, placed in self._depots.items():
            if tag not in here and placed.fate == "building":
                placed.fate = "gone"

    def _close(self, bot: CopilotBot) -> None:
        trial = self.trial
        assert trial is not None
        self._watch(bot, bot.time)
        trial.cancels = self.depot_cancels(bot) - self._cancels_before
        trial.standing = sum(1 for p in trial.placed if p.fate != "gone")
        if self.shooter(bot) is None:
            trial.notes.append("the roach is gone")

    async def _end(self, bot: CopilotBot) -> None:
        self._finish()
        await bot.client.leave()

    def _finish(self) -> None:
        r = self.results
        by = {x.mode: x for x in r.trials}
        on, off = by.get("on"), by.get("off")
        if on is not None and off is not None:
            in_range_off = [p for p in off.placed if p.in_range]
            r.ok = {
                "on_placed": bool(on.placed),
                "on_out_of_range": all(not p.in_range for p in on.placed),
                "on_nothing_lost": on.cancels == 0 and all(p.fate != "gone" for p in on.placed),
                "on_standing": on.standing >= 1,
                "off_in_range": len(in_range_off) >= LOOP_MIN,
                "off_cancelled": off.cancels >= LOOP_MIN,
                "off_same_spot": off.repeated >= 1,
            }
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = bool(r.ok) and all(r.ok.values())
        return {"scenario": "safe_placement", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
        "macro": {
            **ASSISTS_OFF["macro"],
            "auto_supply": {"mode": "auto"},
            "auto_cancel": {"mode": "auto"},
        },
    }
    scenario = SafePlacementScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-safe_placement",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[safe_placement] result")
    print(
        f"  roach at {results['shooter']} (range {results['shooter_range']}, radius "
        f"{results['shooter_radius']}), depot search point {results['search_point']}"
    )
    for x in results["trials"]:
        print(
            f"  {x['mode']}: {len(x['placed'])} depots placed, {x['cancels']} cancelled, "
            f"{x['repeated']} at a spot used before, {x['standing']} standing, "
            f"{x['scvs_lost']} SCVs lost (fillers {x['fillers']}), roach drift "
            f"{x['shooter_drift']} {x['notes'] or ''}"
        )
        for p in x["placed"]:
            print(
                f"    {p['t']:5.1f} s  {tuple(round(v, 1) for v in p['spot'])}  "
                f"{p['from_shooter']:5.2f} from the roach  "
                f"{'IN RANGE' if p['in_range'] else 'out of range'}  {p['fate']}"
            )
    print(f"  checks {results['ok']}")
    print(f"  verdict: {results['verdict']}  notes {results['notes']}")
    print(f"  game_error: {results['game_error']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
