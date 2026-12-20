"""scout_run: one key sends the units selected to scout (copilot/micro/behaviors/scout_run.py).
Plays Terran on Simple64 against a VeryEasy Terran, unattended, not realtime, micro only, in the
arena (scenarios/arena.py Clearing: `our_home`, our command center and its minerals stay; the
enemy's command center at its start stays too; `keep_map`, the map stays shown, so the enemy
units we spawn are known, and held, from the step they show; the scout still reports only what
is within its look_radius). The computer's own new units are removed as they show (it trains:
the barracks we give it made a marine that walked up to the SCV). No OS input: the synthetic
human selects (F1, F2: UI actions) and the scout key goes on the hotkey queue as the listener
puts it there (bot.hotkeys, a HotkeyListener never started: `press_combo(<hotkeys.scout>)`, its
modifiers and key down and up as the keyboard listener hears them).

  setup    an SCV by our command center; their base by debug: a command center at their
           natural, a refinery on a geyser of their main, a barracks and a factory behind their
           main's command center (away from its minerals)
  home     after=home. The human selects the idle SCV (F1) and presses the key. An enemy marine
           holds position at the point of the SCV's round of their main farthest from their
           natural (spawned once its route is planned). Checks: it reaches their natural and
           goes round their main (their barracks or factory seen); a report line names what it
           saw; shot by the marine it runs out of its reach within TURN_S; it does not die; its
           final line is said; then it mines at our minerals
  watch    after=watch. The marine is removed; a reaper by our ramp; the human selects the army
           (F2) and presses the key. The reaper goes the route, then stands outside their
           natural; two enemy marines walk out of their natural past it (SIDE aside: in sight,
           out of anybody's reach): "对面出兵了：两个陆战队". Then the human moves the reaper
           home: it is the human's (taken back), scout_run has no lease on it and the human's
           move still stands a second later
Pass: every check by END_S (game time). About a minute of game, 20 s of wall.
"""  # noqa: RUF002 (the voice line, full-width)

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.control.hotkeys import HotkeyListener
from scenarios.arena import Clearing
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot
    from copilot.micro.behaviors.scout_run import ScoutRun

END_S = 170.0  # game seconds: every check by then
GAME_LIMIT_S = 200
TURN_S = 2.5  # shot: out of the marine's reach within this
MARINE_REACH = 5.0 + 0.375 + 0.375  # its range, edge to edge (an SCV's radius is 0.375)
SIDE = 8.0  # the marines walk out this far beside the watching reaper
BEHIND = 7.0  # their barracks and factory: this far behind their main's command center
NEAR_FIELDS = 12.0
SELECT_TRIES = 5
WAIT_HOME_S = 20.0  # after its route: mining within this


class ScoutRunScenario:
    micro_only = True  # the arena: the copilot runs only its micro (no idle_worker, no coach)

    def __init__(self, language: str = "zh") -> None:
        self.language = language
        # the map stays shown: the enemy units of ours are known (and held) as they spawn
        self.field = Clearing(our_home=True, keep_map=True)
        self.allowed: set[int] = set()  # the enemy units we spawned, once they showed
        self.expected: Counter[UnitTypeId] = Counter()  # spawned, not shown yet
        self.removed = 0  # the computer's own new units, removed as they showed
        self.human: SyntheticHuman | None = None
        self.stage = "clear"
        self.stage_at = 0.0
        self.tries = 0
        self.finished = False
        self.scv: int | None = None
        self.reaper: int | None = None
        self.marine: int | None = None
        self.walkers: list[int] = []
        self.walk_to: Point2 | None = None
        self.walk_at = -10.0
        self.hold_at = -10.0
        self.their_natural: Point2 | None = None
        self.spawned: dict[str, int] = {}
        self.shot: dict[str, Any] | None = None  # the SCV's first shot: when, how far
        self.turned_at: float | None = None  # out of the marine's reach again
        self.home_at: float | None = None  # its route done (or hurt): home
        self.mining_at: float | None = None
        self.watch_at: float | None = None
        self.leaving_at: float | None = None
        self.taken_at: float | None = None
        self.free_at: float | None = None
        self.human_order = False  # the human's move still stands a second after it
        self.checks: dict[str, bool] = {}
        self.notes: list[str] = []
        self.timeline: list[dict[str, Any]] = []
        self.behavior: ScoutRun | None = None  # the game's scout_run (its words, its events)
        self.scv_saw: dict[str, Any] = {}  # what the SCV had seen when it went home
        self.route: list[dict[str, Any]] = []  # the SCV's route as planned
        self.track: list[tuple[float, float, float]] = []  # the SCV: (time, x, y) every 2 s
        self.track_at = -10.0

    # ------------------------------------------------------------ helpers

    @staticmethod
    def scout(bot: CopilotBot) -> ScoutRun:
        from copilot.micro.behaviors.scout_run import ScoutRun

        behavior = bot.copilot.behaviors["scout_run"]
        assert isinstance(behavior, ScoutRun)
        return behavior

    def note(self, bot: CopilotBot, what: str, **fields: Any) -> None:
        self.timeline.append({"t": round(bot.time, 1), "what": what, **fields})
        print(f"[scout_run] {bot.time:6.1f}s {what} {fields if fields else ''}", flush=True)

    def go(self, bot: CopilotBot, stage: str) -> None:
        self.stage, self.stage_at, self.tries = stage, bot.time, 0
        self.note(bot, stage)

    def own(self, bot: CopilotBot, tag: int | None) -> Unit | None:
        return bot.units.find_by_tag(tag) if tag is not None else None

    def press(self, bot: CopilotBot) -> None:
        """The scout key (ctrl+e: ctrl down, e down and up, ctrl up), as the keyboard listener
        hears it (no OS input)."""
        assert bot.hotkeys is not None
        key = bot.cfg.hotkeys.scout
        assert key is not None, "hotkeys.scout is off"
        bot.hotkeys.press_combo(key)

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="scout_run")
        self.human = SyntheticHuman(bot)
        self.behavior = self.scout(bot)
        bot.copilot.auto_group.enabled = False  # its feature layer stays: the human's F1, F2
        bot.hotkeys = HotkeyListener(bot.cfg.hotkeys)  # never started: no listener thread
        await bot.client.debug_control_enemy()
        await self.field.start(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if not await self.field.step(bot):
            return
        if bot.time >= END_S:
            self.notes.append(f"ended at stage {self.stage}")
            await self.end(bot)
            return
        stages = {
            "clear": self._clear,
            "select_scv": self._select_scv,
            "press_scv": self._press_scv,
            "run_home": self._run_home,
            "setup_watch": self._setup_watch,
            "select_reaper": self._select_reaper,
            "press_reaper": self._press_reaper,
            "run_watch": self._run_watch,
            "leave": self._leave,
            "taken": self._taken,
            "done": self.end,
        }
        await stages[self.stage](bot)
        await self._enemy_orders(bot)

    async def end(self, bot: CopilotBot) -> None:
        self.finished = True
        await bot.client.leave()

    # ------------------------------------------------------------ the stages

    async def _clear(self, bot: CopilotBot) -> None:
        """The field is clear: our SCV and their base."""
        me, foe = player(bot.player_id), player(3 - bot.player_id)
        start, enemy = bot.start_location, bot.enemy_start_locations[0]
        middle = bot.game_info.map_center
        bases: list[Point2] = list(bot.expansion_locations_list)
        spots = [e for e in bases if e.distance_to(enemy) > 6]
        self.their_natural = min(spots, key=lambda e: e.distance_to(enemy))
        fields = bot.mineral_field.closer_than(NEAR_FIELDS, enemy)
        toward = fields.center if fields else middle
        behind = enemy.towards(toward, -BEHIND)
        side = Point2((-(toward.y - enemy.y), toward.x - enemy.x)).normalized * 4
        units: list[Any] = [  # (type, count, where, owner)
            (UnitTypeId.SCV, 1, find_pathable(bot, start.towards(middle, 4)), me),
            (UnitTypeId.COMMANDCENTER, 1, self.their_natural, foe),
            (UnitTypeId.BARRACKS, 1, find_pathable(bot, behind + side), foe),
            (UnitTypeId.FACTORY, 1, find_pathable(bot, behind - side), foe),
        ]
        geysers = bot.vespene_geyser.closer_than(NEAR_FIELDS, enemy)
        if geysers:
            units.append((UnitTypeId.REFINERY, 1, geysers.first.position, foe))
        await bot.client.debug_create_unit(units)
        self.go(bot, "select_scv")

    async def _select_scv(self, bot: CopilotBot) -> None:
        assert self.human is not None
        scvs = bot.units(UnitTypeId.SCV)
        if not scvs:
            return
        self.scv = scvs.first.tag
        self.spawned = {
            name: len(bot.enemy_structures(t))
            for name, t in (
                ("COMMANDCENTER", UnitTypeId.COMMANDCENTER),
                ("BARRACKS", UnitTypeId.BARRACKS),
                ("FACTORY", UnitTypeId.FACTORY),
                ("REFINERY", UnitTypeId.REFINERY),
            )
        }
        await self.human.select_idle_worker()  # F1
        self.go(bot, "press_scv")

    async def _press_scv(self, bot: CopilotBot) -> None:
        scv = self.own(bot, self.scv)
        if scv is None:
            return
        if not scv.is_selected:
            self.tries += 1
            if self.tries > SELECT_TRIES:
                self.notes.append("the SCV never showed as selected")
                await self.end(bot)
            elif self.human is not None:
                await self.human.select_idle_worker()
            return
        self.press(bot)
        self.go(bot, "run_home")

    async def _run_home(self, bot: CopilotBot) -> None:
        scout = self.scout(bot)
        scv = self.own(bot, self.scv)
        run = scout.runs.get(self.scv) if self.scv is not None else None
        if self.marine is None and run is not None and run.legs:
            await self._place_marine(bot, run)
        marine = bot.enemy_units.find_by_tag(self.marine) if self.marine is not None else None
        if scv is None:
            self.notes.append("the SCV died")
            self.go(bot, "setup_watch")
            return
        if bot.time - self.track_at >= 2.0:  # where it went: the route checked afterwards
            self.track_at = bot.time
            self.track.append(
                (round(bot.time, 1), round(scv.position.x, 1), round(scv.position.y, 1))
            )
        if self.shot is None and scout.counts["shot"]:
            far = scv.distance_to(marine) if marine is not None else None
            self.shot = {"t": round(bot.time, 1), "from_marine": _round(far)}
            self.note(bot, "shot", **self.shot)
        if self.shot is not None and self.turned_at is None:
            gone = marine is None or scv.distance_to(marine) > MARINE_REACH
            if gone:
                self.turned_at = round(bot.time, 1)
                self.note(bot, "out of reach")
        if self.home_at is None:
            if run is not None and run.phase != "home":
                return
            self.home_at = round(bot.time, 1)
            facts = scout.facts()  # what it saw on its route
            self.scv_saw = {
                "bases": facts.bases,
                "gas": facts.gas,
                "buildings": dict(facts.buildings),
                "army": dict(facts.army),
            }
            self.note(bot, "home", phase=run.phase if run is not None else None, saw=self.scv_saw)
        # burnysc2 reads a gather order as the general HARVEST_GATHER (remapped)
        if self.mining_at is None and (scv.is_gathering or scv.is_returning):
            self.mining_at = round(bot.time, 1)
            self.note(bot, "mining")
        waited = bot.time - self.home_at > WAIT_HOME_S
        if run is None and (self.mining_at is not None or waited):
            if self.mining_at is None:
                self.notes.append("the SCV did not mine after its route")
            self.go(bot, "setup_watch")

    async def _place_marine(self, bot: CopilotBot, run: Any) -> None:
        """An enemy marine holding at the point of the scout's round of their main farthest
        from their natural (its last: the first run had it by their natural, and the SCV never
        got round their main). On the point itself: the SCV is shot before it is near enough
        to count the point as seen."""
        main = next((leg for leg in run.legs if leg.key == "main"), None)
        if main is None or not main.points or self.their_natural is None:
            self.notes.append("no round of their main in the route")
            self.marine = -1
            return
        natural = self.their_natural
        self.route = [
            {"key": leg.key, "points": [(round(p[0], 1), round(p[1], 1)) for p in leg.points]}
            for leg in run.legs
        ]
        x, y = max(main.points, key=lambda p: natural.distance_to(Point2(p)))
        await self.spawn_enemy(bot, UnitTypeId.MARINE, 1, Point2((x, y)))
        self.marine = -1  # its tag once it shows
        self.note(bot, "marine", at=(round(x, 1), round(y, 1)))

    async def spawn_enemy(self, bot: CopilotBot, kind: UnitTypeId, count: int, at: Point2) -> None:
        """Enemy units of ours (debug): kept when they show; the computer's own are not."""
        await bot.client.debug_create_unit([(kind, count, at, player(3 - bot.player_id))])
        self.expected[kind] += count

    async def _enemy_orders(self, bot: CopilotBot) -> None:
        """The computer's own new units are removed as they show (it still trains: with the
        barracks given to it, the first runs had a marine of its walk up to the SCV); the
        marine holds where it stands, the walkers walk out past the reaper (re-sent: the
        computer still gives its own orders)."""
        doomed = []
        for e in bot.enemy_units:
            if e.tag in self.allowed:
                continue
            if self.expected[e.type_id] <= 0:
                doomed.append(e.tag)
                continue
            self.expected[e.type_id] -= 1
            self.allowed.add(e.tag)
            if e.type_id == UnitTypeId.MARINE:
                if self.marine == -1:
                    self.marine = e.tag
                else:
                    self.walkers.append(e.tag)
        if doomed:
            await bot.client.debug_kill_unit(doomed)
            self.removed += len(doomed)
        if bot.time - self.hold_at >= 1.0 and self.marine is not None and self.marine > 0:
            self.hold_at = bot.time
            marine = bot.enemy_units.find_by_tag(self.marine)
            if marine is not None:
                marine.hold_position()  # the opponent's unit, under debug_control_enemy
        if self.walk_to is not None and bot.time - self.walk_at >= 1.0:
            self.walk_at = bot.time
            for e in bot.enemy_units(UnitTypeId.MARINE):
                if e.tag in self.walkers:
                    e.move(self.walk_to)  # the opponent's unit, under debug_control_enemy

    async def _setup_watch(self, bot: CopilotBot) -> None:
        if self.marine is not None and self.marine > 0:
            await bot.client.debug_kill_unit([self.marine])
        self.marine = None
        ramp = bot.main_base_ramp.top_center
        spot = find_pathable(bot, ramp.towards(bot.start_location, 3))
        await bot.client.debug_create_unit([(UnitTypeId.REAPER, 1, spot, player(bot.player_id))])
        self.scout(bot).after = "watch"
        self.go(bot, "select_reaper")

    async def _select_reaper(self, bot: CopilotBot) -> None:
        assert self.human is not None
        reapers = bot.units(UnitTypeId.REAPER)
        if not reapers:
            return
        self.reaper = reapers.first.tag
        await self.human.select_army()  # F2
        self.go(bot, "press_reaper")

    async def _press_reaper(self, bot: CopilotBot) -> None:
        reaper = self.own(bot, self.reaper)
        if reaper is None:
            return
        if not reaper.is_selected:
            self.tries += 1
            if self.tries > SELECT_TRIES:
                self.notes.append("the reaper never showed as selected")
                await self.end(bot)
            elif self.human is not None:
                await self.human.select_army()
            return
        self.press(bot)
        self.go(bot, "run_watch")

    async def _run_watch(self, bot: CopilotBot) -> None:
        scout = self.scout(bot)
        reaper = self.own(bot, self.reaper)
        run = scout.runs.get(self.reaper) if self.reaper is not None else None
        if reaper is None or run is None:
            self.notes.append(f"the reaper's run ended before watching ({reaper is None})")
            self.go(bot, "done")
            return
        if run.phase != "watch" or run.spot is None:
            return
        spot = Point2(run.spot)
        if reaper.distance_to(spot) > scout.scout_cfg.seen_radius + 1:
            return
        self.watch_at = round(bot.time, 1)
        assert self.their_natural is not None
        out = spot - self.their_natural
        side = Point2((-out.y, out.x)).normalized * SIDE
        self.walk_to = find_pathable(bot, spot + side)
        start = find_pathable(bot, self.their_natural.towards(spot, 4))
        await self.spawn_enemy(bot, UnitTypeId.MARINE, 2, start)
        self.go(bot, "leave")

    async def _leave(self, bot: CopilotBot) -> None:
        assert self.human is not None
        if len(self.walkers) < 2:
            self.walk_at = -10.0  # walk at once
            return
        scout = self.scout(bot)
        if not any(rule == "scout_run_leaving" for _, rule, _ in scout.said):
            return
        self.leaving_at = round(bot.time, 1)
        reaper = self.own(bot, self.reaper)
        if reaper is None:
            self.notes.append("the reaper died watching")
            self.go(bot, "done")
            return
        home = bot.main_base_ramp.top_center
        await self.human.move([reaper.tag], home)  # the human's order: the reaper is theirs again
        self.taken_at = round(bot.time, 1)
        self.go(bot, "taken")

    async def _taken(self, bot: CopilotBot) -> None:
        if bot.time - self.stage_at < 1.0:
            return
        scout = self.scout(bot)
        lease = bot.copilot.manager.leases.get(self.reaper) if self.reaper is not None else None
        reaper = self.own(bot, self.reaper)
        # the human's move still stands (burnysc2 reads MOVE_MOVE as the general MOVE: is_moving)
        self.human_order = reaper is not None and reaper.is_moving
        if self.reaper not in scout.runs and (lease is None or lease.behavior != "scout_run"):
            self.free_at = round(bot.time, 1)
        self.note(bot, "free" if self.free_at else "still ours", human_order=self.human_order)
        self.go(bot, "done")

    # ------------------------------------------------------------ the results

    def report(self, error: str | None) -> dict[str, Any]:
        return self.results()

    def results(self) -> dict[str, Any]:
        said: list[tuple[float, str, str]] = []
        legs: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        events: list[dict[str, Any]] = []
        final = None
        scout = self.behavior
        if scout is not None:
            said, final = list(scout.said), scout.final
            legs = [e for e in scout.events if e.get("event") == "leg"]
            events = [e for e in scout.events if e.get("event") != "leg"]
            counts = dict(scout.counts)
        rules = [rule for _, rule, _ in said]
        scv_legs = {e["key"]: e["seen"] for e in legs if e.get("tag") == self.scv}
        tech = set(self.scv_saw.get("buildings", {})) & {"BARRACKS", "FACTORY"}
        shot = self.shot
        self.checks = {
            "natural": scv_legs.get("natural") is True,  # reached, not given up
            "main": "main" in scv_legs and bool(tech),  # round it: their tech seen
            "reported": "scout_run_seen" in rules,
            "shot": shot is not None,
            "turned": shot is not None
            and self.turned_at is not None
            and self.turned_at - shot["t"] <= TURN_S,
            "alive": counts.get("lost", 0) == 0,
            "final": "scout_run_done" in rules and final is not None,
            "home_mining": self.mining_at is not None,
            "watch": self.watch_at is not None,
            "leaving": "scout_run_leaving" in rules,
            "taken_back": self.free_at is not None
            and counts.get("taken_back", 0) >= 1
            and self.human_order,  # the human's move a second later: nothing of ours replaced it
        }
        return {
            "scenario": "scout_run",
            "verdict": "PASS" if all(self.checks.values()) else "FAIL",
            "checks": self.checks,
            "said": [{"t": t, "rule": rule, "text": text} for t, rule, text in said],
            "final": final,
            "legs": legs,
            "counts": counts,
            "shot": shot,
            "turned_at": self.turned_at,
            "home_at": self.home_at,
            "mining_at": self.mining_at,
            "watch_at": self.watch_at,
            "leaving_at": self.leaving_at,
            "taken_at": self.taken_at,
            "free_at": self.free_at,
            "human_order": self.human_order,
            "spawned": self.spawned,
            "scv_saw": self.scv_saw,
            "their_natural": _point(self.their_natural),
            "route": self.route,
            "track": self.track,
            "events": events,
            "removed": self.removed,
            "notes": self.notes,
            "timeline": self.timeline,
        }


def _round(value: float | None) -> float | None:
    return round(float(value), 1) if value is not None else None


def _point(p: Point2 | None) -> tuple[float, float] | None:
    return (round(p.x, 1), round(p.y, 1)) if p is not None else None


def run(cfg: Config, **_: object) -> int:
    changes = {
        "game": {"race": "terran", "opponent": {"race": "terran", "difficulty": "VeryEasy"}},
        "behaviors": {"scout_run": {"enabled": True, "after": "home"}},
    }
    cfg = with_overrides(cfg, changes)
    scenario = ScoutRunScenario(cfg.game.language)
    return run_scenario(cfg, "scout_run", scenario, GAME_LIMIT_S, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what it said when, the checks."""
    rows = [f"{s['t']:5.1f}s {s['rule']}: {s['text']}" for s in results.get("said", [])]
    rows.append(f"checks: {results.get('checks')}")
    rows.append(f"notes: {results.get('notes')}")
    return rows
