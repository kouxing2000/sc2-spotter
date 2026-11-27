"""The Zerg casts' fights (zerg_transfuse, zerg_bile: copilot/races/zerg_casts.py; zerg_lurker:
the shared auto_deploy's lurker row; docs/races/zerg.md Z40-Z42): one debug fight per trial,
the behavior on, or with --compare on and
off in turn (on, off, on, off). Plays Zerg on Simple64, unattended, not realtime; every other
assist off (the fight measures one behavior); each run well under 3 minutes of wall time.

First the arena (Steven, 2026-11-26: "能不能直接把兵种做好, 设置好两军交战这样的场景? 因为这些都跟
那些 building 没有关系啊"): both sides' workers, bases and overlords killed, a pylon left in each
side's corner (SC2 ends the game for a side with no building), the camera on the arena; for a fight
on creep (`creep`: a queen transfuses only standing on creep) creep tumors there, and the trials
wait for their creep. Not `micro_only`: that leaves out every race behavior, these three too; the
other assists are off instead.

Each trial at the map centre (the map revealed): our units (debug; `hold`: the synthetic human holds
first, the lease rules' quiet time passes), then the opponent's (debug, under debug_control_enemy)
`gap` away; `charge`: they attack-move at our group every step, else they stand. The trial
ends when either side is gone, or after FIGHT_S. Counted per trial: our units lost and their value
(minerals + gas), the opponent's units lost, the behavior's casts.

PASS: every on trial cast at least once and every off trial never; with --compare also the main
number (the scenario's `main`) is no worse on than off. scenario.json has `value_rows` (what,
on, off, better) for the value report.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, mean, player, spawn_spot
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import ASSISTS_OFF

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

SETTLE_S = 1.5  # after our units appear (and are held): the human's quiet time passes
FIGHT_S = 25.0
CLEANUP_S = 1.0
RETARGET_S = 0.0  # every step: the computer gives them its own orders between ours (as lowhp)
SPAWN_RADIUS = 6.0  # a trial's units are those of its types this near their spawn point
ARENA_WAIT_S = 20.0  # at most, for the tumors' creep under the arena
CREEP_SPOTS = ((0.0, 0.0), (4.0, 0.0), (-4.0, 0.0), (0.0, 4.0), (0.0, -4.0))  # tumors, offsets
CREEP_CHECK = ((0.0, 0.0), (2.0, 0.0), (-2.0, 0.0), (0.0, 2.0), (0.0, -2.0))  # creep there first
KEEP = frozenset({UnitTypeId.PYLON, UnitTypeId.CREEPTUMORBURROWED, UnitTypeId.CREEPTUMOR})
ENERGY = 1  # debug_set_unit_value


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
class Trial:
    index: int
    on: bool
    own: list[int] = field(default_factory=list)
    foes: list[int] = field(default_factory=list)
    own_lost: int = 0
    own_value_lost: int = 0
    foes_lost: int = 0
    targets_lost: int = 0
    casts: int = 0
    seconds: float = 0.0
    gap_end: float | None = None  # the two sides' closest at the end (did they meet?)
    items: list[str] = field(default_factory=list)  # what the behavior cast at


class FightScenario:
    def __init__(self, fight: Fight, compare: bool) -> None:
        self.fight = fight
        self.compare = compare
        sides = [True, False] if compare else [True]
        self.plan = [on for _ in range(fight.trials) for on in sides]
        self.trials: list[Trial] = []
        self.phase = "arena"
        self._arena_step = 0
        self.notes: list[str] = []
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.values: dict[str, int] = {}
        self.types: dict[int, UnitTypeId] = {}  # this trial's own units, seen alive
        self.foe_types: dict[int, UnitTypeId] = {}
        self._spawned: set[int] = set()  # every unit a trial made: killed by tag after it
        self._known: set[int] = set()
        self._retarget = 0.0
        self._casts = 0
        self._items = 0

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        # every unit in sight: the opponent's can be ordered and counted wherever they are (the
        # first runs: marines spawned out of our sight never charged, or left it and were
        # counted as lost)
        await bot.client.debug_show_map()
        self.human = SyntheticHuman(bot)
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.foe_spot = spawn_spot(bot, self.center, self.fight.gap)
        bot.telemetry.emit("scenario_start", scenario=self.fight.name, trials=len(self.plan))

    def behavior(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors[self.fight.behavior]

    def casts(self, bot: CopilotBot) -> int:
        """The behavior's count so far: a cast's `cast`; auto_deploy's deploys (where they
        stopped and on the way: zerg_lurker)."""
        behavior = self.behavior(bot)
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

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, f = bot.time, self.fight
        if self.phase == "arena":
            await self._arena(bot, t)
            return
        if self.phase == "setup":
            on = self.plan[len(self.trials)]
            self.trials.append(Trial(len(self.trials), on))
            self.types, self.foe_types = {}, {}
            bot.copilot.switches.set_mode(f.behavior, "auto" if on else "off")
            self._known = {u.tag for u in bot.all_units}
            me = player(bot.player_id)
            await bot.client.debug_create_unit([(k, n, self.center, me) for k, n in f.own])
            state = (" ON" if on else " off") if self.compare else ""
            print(f"[{f.name}] trial {len(self.trials)}/{len(self.plan)}{state}", flush=True)
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            await self._settle(bot, trial)
        elif self.phase == "fight":
            await self._fight(bot, trial, t)
        elif self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) >= len(self.plan):
                self.finished = True
                await bot.client.leave()
                return
            self.phase = "setup"

    async def _arena(self, bot: CopilotBot, t: float) -> None:
        """The arena (the module docstring): pylons and tumors, then everything else killed,
        then (on creep) the creep."""
        f = self.fight
        if self._arena_step == 0:
            me, foe = player(bot.player_id), player(3 - bot.player_id)
            middle = bot.game_info.map_center
            units = [
                (UnitTypeId.PYLON, 1, bot.start_location.towards(middle, -5), me),
                (UnitTypeId.PYLON, 1, bot.enemy_start_locations[0].towards(middle, -5), foe),
            ]
            if f.creep:
                units += [
                    (UnitTypeId.CREEPTUMORBURROWED, 1, self.center.offset(d), me)
                    for d in CREEP_SPOTS
                ]
            await bot.client.debug_create_unit(units)
            await bot.client.move_camera(self.center)
            self._arena_step, self.since = 1, t
        elif self._arena_step == 1 and t - self.since >= 0.5:
            sides = (*bot.units, *bot.structures, *bot.enemy_units, *bot.enemy_structures)
            gone = [u.tag for u in sides if u.type_id not in KEEP]
            if gone:
                await bot.client.debug_kill_unit(gone)
            self._arena_step = 2
        elif self._arena_step == 2:
            on = not f.creep or all(bot.has_creep(self.center.offset(d)) for d in CREEP_CHECK)
            if on or t - self.since >= ARENA_WAIT_S:
                if not on:
                    self.notes.append(f"no creep under the arena after {ARENA_WAIT_S:.0f} s")
                self.phase = "setup"

    async def _settle(self, bot: CopilotBot, trial: Trial) -> None:
        assert self.human is not None
        f = self.fight
        if not trial.own:
            kinds = {k for k, _ in f.own}
            mine = [
                u
                for u in bot.units
                if u.tag not in self._known
                and u.type_id in kinds
                and u.distance_to(self.center) <= SPAWN_RADIUS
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
                await self.human.order(trial.own, AbilityId.HOLDPOSITION_HOLD)
            return
        if bot.time - self.since < SETTLE_S:
            return
        foe = player(3 - bot.player_id)
        await bot.client.debug_create_unit([(k, n, self.foe_spot, foe) for k, n in f.foes])
        self._casts = self.casts(bot)
        self._items = len(self.behavior(bot).report().get("items", []))
        self.phase, self.since = "fight", bot.time

    async def _fight(self, bot: CopilotBot, trial: Trial, t: float) -> None:
        f = self.fight
        if not trial.foes:
            kinds = {k for k, _ in f.foes}
            foes = [
                u
                for u in (*bot.enemy_units, *bot.enemy_structures)
                if u.tag not in self._known
                and u.type_id in kinds
                and u.distance_to(self.foe_spot) <= SPAWN_RADIUS
            ]
            trial.foes = sorted(u.tag for u in foes)
            self._spawned |= set(trial.foes)
            self.foe_types = {u.tag: u.type_id for u in foes}
            return
        own = [u for u in bot.units if u.tag in set(trial.own)]
        self.types.update({u.tag: u.type_id for u in own})
        foes = [u for u in (*bot.enemy_units, *bot.enemy_structures) if u.tag in set(trial.foes)]
        if f.charge and own and t - self._retarget >= RETARGET_S:
            self._retarget = t
            for u in foes:
                u.attack(own[0].position)  # the opponent's unit, under debug_control_enemy
        if own and foes and t - self.since < FIGHT_S:
            return
        await self._end(bot, trial, t, own, foes)

    async def _end(
        self, bot: CopilotBot, trial: Trial, t: float, own: list[Any], foes: list[Any]
    ) -> None:
        alive = {u.tag for u in own}
        trial.own_lost = len(trial.own) - len(alive)
        trial.foes_lost = len(trial.foes) - len(foes)
        standing = {u.tag for u in foes}
        trial.targets_lost = sum(
            1
            for tag, kind in self.foe_types.items()
            if kind.name in self.fight.targets and tag not in standing
        )
        trial.seconds = round(t - self.since, 1)
        pairs = [a.distance_to(b) for a in own for b in foes]
        trial.gap_end = round(min(pairs), 1) if pairs else None
        trial.own_value_lost = sum(
            self.value(bot, self.types[tag])
            for tag in trial.own
            if tag not in alive and tag in self.types
        )
        behavior = self.behavior(bot)
        trial.casts = self.casts(bot) - self._casts
        trial.items = list(behavior.report().get("items", []))[self._items :]
        # by tag, only what the trial made (the map is revealed: the opponent's base is in
        # sight too); one left over fought in the next trial (the first runs: 9 of 8 marines)
        await bot.client.debug_kill_unit(sorted(self._spawned))
        self._spawned = set()
        self.phase, self.since = "cleanup", t

    def results(self) -> dict[str, Any]:
        f = self.fight
        on = [x for x in self.trials if x.on]
        off = [x for x in self.trials if not x.on]

        def side(xs: list[Trial]) -> dict[str, float | None]:
            return {
                "own_lost": mean([x.own_lost for x in xs]),
                "own_value_lost": mean([x.own_value_lost for x in xs]),
                "foes_lost": mean([x.foes_lost for x in xs]),
                "targets_lost": mean([x.targets_lost for x in xs]),
                "casts": mean([x.casts for x in xs]),
            }

        means = {"on": side(on), "off": side(off)}
        ok = {
            "on_casts": bool(on) and all(x.casts >= 1 for x in on),
            "off_never": all(x.casts == 0 for x in off),
        }
        rows = []
        if self.compare and on and off:
            lower = f.main not in ("foes_lost", "targets_lost")
            a, b = means["on"][f.main], means["off"][f.main]
            if a is not None and b is not None:
                ok["main_no_worse"] = a <= b if lower else a >= b
            keys = [("own_value_lost", "lower"), ("own_lost", "lower"), ("foes_lost", "higher")]
            if f.targets:
                keys.append(("targets_lost", "higher"))
            for key, better in keys:
                rows.append(
                    {
                        "what": key.replace("_", " "),
                        "on": means["on"][key],
                        "off": means["off"][key],
                        "better": better,
                    }
                )
        verdict = "PASS" if len(self.trials) == len(self.plan) and all(ok.values()) else "FAIL"
        return {
            "scenario": f.name,
            "behavior": f.behavior,
            "compare": self.compare,
            "verdict": verdict,
            "ok": ok,
            "means": means,
            "value_rows": rows,
            "trials": [asdict(x) for x in self.trials],
            "notes": list(self.notes),
        }


def run_fight(cfg: Config, fight: Fight, compare: bool) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
    }
    changes["behaviors"] = {**ASSISTS_OFF["behaviors"], "unseen_fire": {"enabled": False}}
    scenario = FightScenario(fight, compare)
    planned = len(scenario.plan) * (SETTLE_S + FIGHT_S + CLEANUP_S + 2)
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix=f"scenario-{fight.name}",
        scenario=scenario,
        game_time_limit=int(30 + planned),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{fight.name}] {fight.behavior}: {results['means']}")
    for x in results["trials"]:
        state = "on " if x["on"] else "off"
        print(
            f"  trial {x['index'] + 1} {state}: own lost {x['own_lost']} ({x['own_value_lost']}), "
            f"theirs lost {x['foes_lost']} (targets {x['targets_lost']}), casts {x['casts']} "
            f"{x['items'][:6]}, {x['seconds']} s, gap at the end {x['gap_end']}"
        )
    print(f"  checks {results['ok']}  verdict: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1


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
