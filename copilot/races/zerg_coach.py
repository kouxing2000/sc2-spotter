"""Zerg's coach (RaceProfile.coach, docs/races/zerg.md): the shared Coach, with three rules said
the Zerg way. The others (build steps, supply, banked minerals) are the shared ones.

  idle_production  Zerg's production is larva, not buildings: larva piling up. A finished
                   hatchery (lair, hive) with `larva.full` (3) larva for idle_s has stopped
                   making larva; the coach then names what to make from it: the build's army
                   shares, else the first of `suggest.LARVA` you can make and afford, as for a
                   Terran barracks ("幼虫攒满了", then the unit). A larva counts for its nearest
                   hatchery. The other way round (Steven, 2026-11-24; `larva_short`, Z20): over
                   short_s (20 s) at most max_idle_per_hatchery (0.5) larva idle on average
                   per hatchery (your units take it as it hatches), min_minerals (300)
                   banked, every inject on time (a late one is energy_ready's), not supply
                   blocked, under 200 supply, no hatchery on the way: build a hatchery, at a
                   free base near one of yours (nearer to you than the enemy, no enemy within
                   safe_distance; the map's bases come from `bot_query`), else at home.
                   reminders.larva_short_expand / larva_short_home; "Make: Hatchery [B H] at
                   a new base / at home" on screen. Same rule: its cooldown, backoff, cap.
  worker_idle      no townhall trains drones: a larva has waited idle_s while drones (alive, and
                   in eggs) are below the target and a drone is affordable. As for Terran, only
                   while auto_worker is not on auto.
  energy_ready     a queen's energy is for injects: "注卵" when a finished hatchery near a queen
                   with `casters.QUEEN` energy (within auto_inject's max_distance) has had no
                   inject (QUEENSPAWNLARVATIMER), and none on the way, for auto_inject's late_s.
                   In every mode: in auto only when the copilot could not inject (a queen busy
                   with your orders, no lease slot). Other casters: the shared rule.
supply_soon / supply_blocked are the shared rules; an overlord egg is one on the way (it carries
LARVATRAIN_OVERLORD, the overlord's creation ability), and zerg.zh.yaml says "领主". While
auto_supply is on auto they are quiet, as for every race, unless the copilot could not make
the overlord (Steven, 2026-11-24, "Yes, those three": your money or larva went to your own
units): `supply_warn` (the race hooks _supply_blocked_auto / _supply_soon_auto):
  blocked  0 supply left and no overlord on the way for `starved_s` (3 s): reminders.supply_blocked
  soon     from `from_cap` (15: the 13 overlord is the copilot's) at `supply_left` (2) or less,
           supply rising in the last `rising_s` (something is being made) and no overlord on
           the way for `starved_s`: reminders.supply_soon (both say 补领主 in zerg.zh.yaml)
The lines' cooldowns, backoff and priorities are the shared supply_blocked / supply_soon ones.
One occasion, one line (Z21): while the shared money_taken has its occasion (the copilot held
money for the overlord and you spent it: reminders.money_taken, auto_supply's `money_short`),
these two stay quiet; they are for the rest, mostly no larva left (money_taken never covers).

Tell you first (Steven, 2026-11-24; Z22): a behavior with a `tell` (zerg_tell.TellFirst; now
auto_queens) that cannot pay asks for its line; the coach says it in the same step (`take`), at
the remind-mode priority, and the behavior then gives you your turn. Linked once in `bot_query`
(the coach is built apart from the behaviors); tests set `tellers`.
"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, cast

from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder
from copilot.coach.facts import GameFacts
from copilot.coach.messages import Messages
from copilot.coach.rules import Coach, Line, Reminder
from copilot.config import CoachConfig, RaceConfig
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import INJECT, INJECT_BUFF, LARVA, QUEEN, drones_alive, finished
from copilot.races.zerg_settings import ZergSettings
from copilot.races.zerg_tell import TellFirst
from copilot.snapshot import Point, Snapshot, UnitView, distance
from copilot.teams import ally_halls, enemy_start_points, point

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.position import Point2

MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value
BUILD_HATCHERY = AbilityId.ZERGBUILD_HATCHERY.value
HATCHERY = "HATCHERY"
TAKEN_WITHIN = 6.0  # a base with a townhall this close is taken
# larva units that are the copilot's, not what more larva is for (larva_unit_wanted, Z29)
MACRO_UNITS = frozenset({"DRONE", "OVERLORD"})
# every race's townhalls: an enemy base is not free (bot_query reads them)
TOWNHALLS = frozenset(
    {
        "HATCHERY",
        "LAIR",
        "HIVE",
        "COMMANDCENTER",
        "COMMANDCENTERFLYING",
        "ORBITALCOMMAND",
        "ORBITALCOMMANDFLYING",
        "PLANETARYFORTRESS",
        "NEXUS",
    }
)
ENEMY_HALLS_EVERY_LOOPS = 112  # 5 s
TELL_PRIORITY = 50  # a tell-first line: as remind mode's lines (copilot.pipeline._remind)


class ZergCoach(Coach):
    def __init__(
        self,
        cfg: CoachConfig,
        messages: Messages,
        race: RaceProfile | None,
        settings: RaceConfig,
        facts: GameFacts | None = None,
        build: BuildOrder | None = None,
    ) -> None:
        super().__init__(cfg, messages, race, settings, facts=facts, build=build)
        zerg = settings if isinstance(settings, ZergSettings) else ZergSettings()
        self.larva_cfg = zerg.larva
        self.inject_cfg = zerg.auto_inject
        self.warn_cfg = zerg.supply_warn
        self._larva_since: dict[int, float] = {}  # larva tag -> since when it has waited
        self._full_since: dict[int, float] = {}  # hatchery tag -> since when it has been full
        self._late_since: dict[int, float] = {}  # hatchery tag -> since when an inject is due
        self._blocked_since: float | None = None  # blocked, no overlord coming, since
        self._short_since: float | None = None  # nearly blocked, no overlord coming, since
        self._used: deque[tuple[float, float]] = deque()  # (time, supply used) at evaluations
        self.short_cfg = zerg.larva_short
        # (time, idle larva per finished hatchery) at each evaluation of the last short_s
        self._idle_per_hall: deque[tuple[float, float]] = deque()
        self._hatch_where: str | None = None  # this check's larva-short place (Make line)
        self._hatch_text: str | None = None
        self.larva_short_fired = 0  # the summary / scenarios
        self.larva_short_text: str | None = None
        # the map (bot_query; tests set them)
        self.expansions: list[Point] = []
        self.start: Point | None = None
        self.enemy_start: Point | None = None  # 1v1 (team games: enemy_starts, Z33)
        self.enemy_starts: list[Point] = []  # every start an enemy may have (copilot.teams)
        self.enemy_halls: list[Point] = []
        self.ally_halls: list[Point] = []  # an ally's base is not free (Z33)
        self._starts: list[Point] = []  # every start location but yours (burnysc2's)
        self._next_enemy_read = 0
        self.tellers: list[TellFirst] = []  # the behaviors' tell-first (bot_query; tests set it)
        self._linked = False
        self.tell_lines = 0  # said (the summary / scenarios)

    # ------------------------------------------------------------ state (every evaluation)

    def halls(self, snap: Snapshot) -> list[UnitView]:
        return finished(snap, self.race.townhalls) if self.race is not None else []

    def larva_per_hall(self, snap: Snapshot) -> dict[int, int]:
        """Hatchery tag -> the larva nearest to it."""
        halls = self.halls(snap)
        counts = {h.tag: 0 for h in halls}
        if not halls:
            return counts
        for u in snap.own.values():
            if u.type_name == LARVA:
                home = min(halls, key=lambda h: distance(h.position, u.position))
                counts[home.tag] += 1
        return counts

    def inject_due(self, snap: Snapshot) -> list[UnitView]:
        """Finished hatcheries with no inject running or on the way, near a queen that has the
        energy for one (any queen: also one busy with your orders)."""
        energy = self.settings.casters.get(QUEEN, self.inject_cfg.min_energy)
        reach = self.inject_cfg.max_distance
        queens = [
            u.position
            for u in snap.own.values()
            if u.type_name == QUEEN and snap.alive(u.tag) and u.energy >= energy
        ]
        if not queens:
            return []
        coming = {
            o.target_tag for u in snap.own.values() for o in u.orders if o.ability_id == INJECT
        }
        return [
            h
            for h in self.halls(snap)
            if INJECT_BUFF not in h.buffs
            and h.tag not in coming
            and any(distance(q, h.position) <= reach for q in queens)
        ]

    def _track_idle(self, snap: Snapshot) -> None:
        super()._track_idle(snap)
        now = snap.time
        larva = {u.tag for u in snap.own.values() if u.type_name == LARVA and self._is_idle(u)}
        self._larva_since = {t: self._larva_since.get(t, now) for t in larva}
        full = {t for t, n in self.larva_per_hall(snap).items() if n >= self.larva_cfg.full}
        self._full_since = {t: self._full_since.get(t, now) for t in full}
        due = {h.tag for h in self.inject_due(snap)}
        self._late_since = {t: self._late_since.get(t, now) for t in due}
        self._track_supply(snap)
        halls = len(self.halls(snap))
        self._idle_per_hall.append((now, len(larva) / halls if halls else float("inf")))
        # keep the newest sample at least short_s old, so the window covers short_s (pruning
        # everything older left a window just under short_s: zerg_larva run 2, no line)
        window, span = self._idle_per_hall, self.short_cfg.short_s
        while len(window) > 1 and now - window[1][0] >= span:
            window.popleft()

    def _track_supply(self, snap: Snapshot) -> None:
        """Since when supply has been short with no overlord on the way (supply_warn)."""
        w, now = self.warn_cfg, snap.time
        self._used.append((now, snap.supply_used))
        while self._used and now - self._used[0][0] > w.rising_s:
            self._used.popleft()
        capped = 0 < snap.supply_cap < 200
        coming = self.provider_on_the_way(snap) if capped else True
        blocked = capped and snap.supply_left <= 0 and not coming
        rising = len(self._used) > 1 and snap.supply_used > self._used[0][1]
        short = (
            capped
            and not coming
            and snap.supply_cap >= w.from_cap
            and 0 < snap.supply_left <= w.supply_left
            and rising
        )
        if not blocked:
            self._blocked_since = None
        elif self._blocked_since is None:
            self._blocked_since = now
        if not short:
            self._short_since = None
        elif self._short_since is None:
            self._short_since = now

    def _starved(self, since: float | None, snap: Snapshot) -> bool:
        w = self.warn_cfg
        return w.enabled and since is not None and snap.time - since >= w.starved_s

    def wanted_units(self) -> set[str]:
        """Not LARVA (the `suggest` key): it is made by no ability, and burnysc2's calculate_cost
        logs an error for it (autotest 2026-11-23). The rules need no fact about larva."""
        return super().wanted_units() - {LARVA}

    # ------------------------------------------------------------ rules

    def _idle_production(self, snap: Snapshot) -> Line | None:
        c = self.cfg.idle_production
        self._hatch_where = self._hatch_text = None
        if snap.supply_left < 1:
            return None  # blocked: supply_blocked says it
        if not any(snap.time - since >= c.idle_s for since in self._full_since.values()):
            return self._larva_short(snap)
        larva = next((u for u in snap.own.values() if u.type_name == LARVA), None)
        unit = self.suggest(larva, snap) if larva is not None else None
        if unit is None:
            return None
        self._suggested = (unit, LARVA)
        text = self.messages.reminder("idle_production").format(
            name=self.messages.unit_name(LARVA), unit=self.messages.unit_name(unit)
        )
        return text, self.hotkeys.get(unit)

    def _worker_idle(self, snap: Snapshot) -> Line | None:
        c, race = self.cfg.worker_idle, self.race
        if race is None:
            return None
        halls = self.halls(snap)
        waited = [since for since in self._larva_since.values() if snap.time - since >= c.idle_s]
        if not halls or not waited:
            return None
        gases = finished(snap, race.gas_buildings)
        target = min(c.max_workers, c.per_base * len(halls) + c.per_gas * len(gases))
        drones = drones_alive(snap)  # one inside an extractor is not seen (Z28)
        eggs = sum(1 for u in snap.own.values() for o in u.orders if o.ability_id == MORPH_DRONE)
        if drones + eggs >= target:
            return None
        if race.worker in self.facts.costs and not self._affordable(race.worker, snap):
            return None
        return self.messages.reminder("worker_idle"), self.hotkeys.get(race.worker)

    def _energy_ready(self, snap: Snapshot) -> Line | None:
        casters = self.settings.casters
        if QUEEN in casters:
            late = self.inject_cfg.late_s
            if any(snap.time - since >= late for since in self._late_since.values()):
                return self.messages.energy_line(QUEEN), None
        ready = sorted(
            u.type_name
            for u in snap.own.values()
            if u.type_name in casters
            and u.type_name != QUEEN
            and u.build_progress >= 1.0
            and u.energy >= casters[u.type_name]
        )
        return (self.messages.energy_line(ready[0]), None) if ready else None

    def _larva_short(self, snap: Snapshot) -> Line | None:
        """Larva short for a while with money banked: build a hatchery (module docstring)."""
        c = self.short_cfg
        if not c.enabled or not self.larva_short_now(snap):
            return None
        if snap.minerals < c.min_minerals or snap.supply_used >= 200 or snap.supply_cap >= 200:
            return None
        late = self.inject_cfg.late_s
        if any(snap.time - s >= late for s in self._late_since.values()):
            return None  # inject first (energy_ready says it)
        if self.race is None or self.hatchery_coming(snap):
            return None
        if self.larva_unit_wanted(snap) is None:
            return None  # more larva would make nothing you want now (no pool: Z29)
        halls = self.halls(snap)
        # a build that never expands (no HATCHERY step: onebase, 2v2 on a small map; Z35):
        # the hatchery goes in the main, never "去分矿"
        spot = self.free_base(snap, halls) if self.build_expands() else None
        self._hatch_where = "at a new base" if spot is not None else "at home"
        key = "larva_short_expand" if spot is not None else "larva_short_home"
        self._hatch_text = self.messages.reminder(key)
        return self._hatch_text, self.hotkeys.get(HATCHERY)

    def build_expands(self) -> bool:
        """The build takes more bases (a HATCHERY step), or there is no build (Z35)."""
        build = self.build
        return build is None or any(step.item == HATCHERY for step in build.steps)

    def larva_unit_wanted(self, snap: Snapshot) -> str | None:
        """What more larva would be for (Z29): the first unit of the build's army mix made from
        larva (else `suggest.LARVA`) whose building is finished (a lair counts as a hatchery,
        Zerg's aliases) and that you can afford now. Not drones and overlords: those are
        auto_worker's and auto_supply's. None: larva is not what is missing. simtest
        z-zvtbane (2026-11-24, no spawning pool): the copilot took every larva for drones
        as it hatched, 700-1000 banked, and the line said build a hatchery three times; the
        fix was the pool (its queens inject), which build_behind had said."""
        table = self.trains.get(LARVA, {})
        have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}

        def ready(building: str | None) -> bool:
            names = {building, *self.aliases.get(building, [])} if building else set()
            return building is None or bool(names & have)

        wanted = [u for u in self.army if u in table and u not in MACRO_UNITS]
        if not wanted:
            wanted = [u for u in self.settings.suggest.get(LARVA, []) if u not in MACRO_UNITS]
        for name in wanted:
            t = table.get(name)
            if t is not None and ready(t.requires) and self._affordable(name, snap):
                return name
        return None

    def larva_short_now(self, snap: Snapshot) -> bool:
        """Over the last short_s (a full window of it), on average at most
        max_idle_per_hatchery idle larva per finished hatchery: your units take the larva about
        as fast as it hatches (zerg_larva 2026-11-24: "none idle for 20 s" never held against a
        player who morphs every 2.5 s, larva sits idle in between)."""
        c, window = self.short_cfg, self._idle_per_hall
        if len(window) < 2 or snap.time - window[0][0] < c.short_s - 1e-6:
            return False
        mean = sum(v for _, v in window) / len(window)
        return mean <= c.max_idle_per_hatchery

    def hatchery_coming(self, snap: Snapshot) -> bool:
        """A hatchery being built, or a drone on her way to build one."""
        return any(
            (u.type_name == HATCHERY and u.build_progress < 1.0)
            or any(o.ability_id == BUILD_HATCHERY for o in u.orders)
            for u in snap.own.values()
        )

    def free_base(self, snap: Snapshot, halls: list[UnitView]) -> Point | None:
        """The nearest base nobody has taken, within expand_within of a hatchery of yours,
        nearer to you than to the enemy, with no enemy seen within safe_distance."""
        c = self.short_cfg
        if not halls or not self.expansions:
            return None
        start = self.start or (snap.base.start if snap.base is not None else halls[0].position)
        taken = [u.position for u in snap.own.values() if u.type_name in TOWNHALLS]
        taken += self.enemy_halls + self.ally_halls
        enemies = self.enemy_starts or ([self.enemy_start] if self.enemy_start else [])

        def near(e: Point) -> float:
            return min(distance(e, h.position) for h in halls)

        for e in sorted(self.expansions, key=near):
            if near(e) > c.expand_within:
                break
            if any(distance(e, p) < TAKEN_WITHIN for p in taken):
                continue
            if any(distance(e, x) <= distance(e, start) for x in enemies):
                continue
            if any(distance(e, u.position) < c.safe_distance for u in snap.enemies):
                continue
            return e
        return None

    def _fired(self, rule: str, snap: Snapshot) -> None:
        super()._fired(rule, snap)
        if rule == "idle_production" and self._hatch_text is not None:
            self.larva_short_fired += 1
            self.larva_short_text = self._hatch_text

    def _show_make(self, snap: Snapshot) -> None:
        """The larva-short line's: "Make: Hatchery [B H] at home" (ASCII, S4)."""
        if self._hatch_where is None:
            super()._show_make(snap)
            return
        keys = self.hotkeys.get(HATCHERY)
        self.make_line = (
            f"Make: {self.label(HATCHERY)}"
            + (f" [{keys}]" if keys else "")
            + f" {self._hatch_where}"
        )
        self._make_until = snap.time + self.cfg.make_line_s

    def step(
        self, snap: Snapshot, auto_supply_mode: str = "auto", auto_worker_mode: str = "off"
    ) -> list[Reminder]:
        """The shared rules, then every step the tell-first lines the behaviors asked for in it
        (TellFirst.take: once an occasion, their own cooldown)."""
        out = super().step(snap, auto_supply_mode, auto_worker_mode)
        if not self.enabled:
            return out
        for tell in self.tellers:
            key = tell.take(snap)
            if key is not None:
                self.tell_lines += 1
                out.append(Reminder(key, self.messages.reminder(key), TELL_PRIORITY))
        return sorted(out, key=lambda r: -r.priority)

    async def bot_query(self, bot: BotAI) -> None:
        """Race hook (copilot/bot.py): the behaviors' tell-first, the map's bases and the
        starts once, the enemy's townhalls every 5 s. Read-only, no request."""
        if not self._linked:
            self._linked = True
            behaviors = getattr(getattr(bot, "copilot", None), "behaviors", {})
            self.tellers += [
                tell
                for behavior in behaviors.values()
                if isinstance(tell := getattr(behavior, "tell", None), TellFirst)
            ]
        if self.start is None:
            self.start = (bot.start_location.x, bot.start_location.y)
            enemy = bot.enemy_start_locations[0] if bot.enemy_start_locations else None
            self.enemy_start = (enemy.x, enemy.y) if enemy is not None else None
            self._starts = [point(x) for x in bot.enemy_start_locations]
            try:
                spots = cast("list[Point2]", bot.expansion_locations_list)
                self.expansions = [(float(p.x), float(p.y)) for p in spots]
            except Exception:  # burnysc2 finds no bases on some maps
                self.expansions = []
        loop = bot.state.game_loop
        if loop >= self._next_enemy_read:
            self._next_enemy_read = loop + ENEMY_HALLS_EVERY_LOOPS
            self.ally_halls = ally_halls(bot)  # and the enemy starts with them (Z33)
            self.enemy_starts = enemy_start_points(self._starts, self.ally_halls)
            self.enemy_halls = [
                (u.position.x, u.position.y)
                for u in bot.enemy_structures
                if u.type_id.name in TOWNHALLS
            ]

    def _supply_blocked_auto(self, snap: Snapshot) -> Line | None:
        """auto_supply on auto could not make the overlord: blocked, none coming (supply_warn)."""
        if self.money_short is not None or not self._starved(self._blocked_since, snap):
            return None
        return self.messages.reminder("supply_blocked"), self.hotkeys.get("OVERLORD")

    def _supply_soon_auto(self, snap: Snapshot) -> Line | None:
        """auto_supply on auto could not make the overlord: nearly blocked, none coming."""
        if self.money_short is not None or snap.supply_left <= 0:
            return None
        if not self._starved(self._short_since, snap):
            return None
        return self.messages.reminder("supply_soon"), self.hotkeys.get("OVERLORD")
