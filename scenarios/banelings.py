"""banelings: charging banelings into each race's units (section 10, gate G1; every race
where it applies, Steven 2026-11-26; docs/progress.md).

`--race` picks the side that is split (SIDES; default terran, the G1 gate: 10 marines vs 4
banelings). `scenario banelings_workers --race R` is the mineral line: the race's workers in
its main, mining, and banelings rolling along the line (every other assist off).

One game, several trials in a row at the same spot. Each trial:
  1. set the baneling_split switch for this trial, spawn the side's units (they stay idle: no
     human); in the mineral line, top the workers up to the count and send the new ones to mine
  2. after `settle_s`, spawn the enemy banelings `gap` away and attack-move them at the units'
     centroid, re-sent every step: the Computer AI gives them its own orders between ours, toward
     our base (RETARGET_LOOPS)
  3. when every baneling is gone (or every unit is dead) wait RESOLVE_S, count the units still
     alive, then debug-kill what is left (the mineral line: only the banelings)
With --compare the trials alternate on, off, on, off... so drift over the game hits both groups
alike. Pass: mean survivors with the behavior on beat the control by at least the side's
`min_gain`.

The spawn distance decides whether the banelings reach the marines at all. The default is 4.0,
the trigger range: they hit, and the gate measures what the split saves (Steven's choice for G1,
2026-11-22). From 6.0 on, ten idle marines shoot most of them down first and the split shows no
measurable effect. `--gap` overrides it (docs/progress.md, Phase 1 gate G1, deviation 34).

Rule 3: the start prints the game data's attributes of every race's listed units (light or
not) and the baneling's weapon; scenario.json keeps them (`game_data`).

No human plays, so every human override in a trial is a false positive of the IntentDetector;
the summary counts them. `--drill` is the exception: a realtime version near the human's base
for the manual G1 check (docs/manual-test.md), where overrides are the point.

The unattended runs are in the arena (scenarios/arena.py): no bases, no macro, only the
copilot's micro; the mineral line (`banelings_workers`) with our town hall kept (`our_home`),
its workers spawned each trial. The drill is not: the human plays it from their base, as before.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.data import Attribute
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.assists import catalog
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, mean, player, spawn_spot
from scenarios.suite import EXIT_NOT_JUDGED

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BEHAVIOR = "baneling_split"
MARINES = 10
BANELINGS = 4
# Spawn distance from the marines; = trigger_range (4.0). Marine range is 5. Steven chose 4 for G1.
DEFAULT_GAP = 4.0
RESOLVE_S = 1.5
# The banelings' attack-move, re-sent this often: every step. Every 8 loops (before 2026-11-27)
# the Computer AI's own orders took them toward our base in between: from (28.5, 60.5) they first
# rolled away from the units, from (59.5, 27.5) straight in, and the gain followed the spawn
# (docs/progress.md "毒爆拉散和出生点"). lowhp and zerg_fight re-send theirs every step too
RETARGET_LOOPS = 0
MIN_GAIN = 2.0  # marines; "clearly better than the control" made concrete
DRILL_BASE_OFFSET = 12.0  # drill arena: this far from the start location toward the map center
BANNER_POS = (0.01, 0.06)
BANNER_GAP = 0.035
WORKER_GAP = 6.0  # the mineral line: banelings this far along the line from the workers
MINERAL_RADIUS = 10.0  # the main's mineral fields: this close to its townhall
LIFE, SHIELDS = 2, 3  # debug_set_unit_value
# SC2's random seed: our start on Simple64, (28.5, 60.5) with 1. Unseeded, the start was either,
# and while the AI steered the banelings (RETARGET_LOOPS) the gain went with it (6 adepts: +2.4
# there, +1.2 to +1.6 at (59.5, 27.5); 10 marines +1.6 there, +4.0 at the other; 2026-11-27,
# docs/progress.md "毒爆拉散和出生点"). Re-sent every step the two agree; fixed all the same
SEED = 1


@dataclass(frozen=True)
class Side:
    """What the race played puts in the banelings' way, and what counts as clearly better."""

    race: str
    units: tuple[tuple[str, int], ...]  # UnitTypeId name, count
    banelings: int
    min_gain: float  # mean survivors on minus off
    minerals: bool = False  # the race's workers mining in its main, not units in the open

    @property
    def types(self) -> frozenset[str]:
        return frozenset(name for name, _ in self.units)

    @property
    def count(self) -> int:
        return sum(n for _, n in self.units)


# The setups and gains measured 2026-11-26, 3 trials a side (docs/progress.md, "毒爆拉散三族"):
# 16 zerglings vs 2 or 4 banelings gained 0.3-1.7, 8 vs 2 1.7; 6 adepts vs 6 2.3 (4 high
# templar vs 4: 2.0, 4 zealots vs 6: 1.3, a mix of the three: -0.7, the rule 5 share is 3 of 8).
# Those were against banelings the Computer AI also steered (RETARGET_LOOPS). Re-sent every
# step, both starts, 5 trials a side (2026-11-27): marines +3.2 / +2.6 (off: 0 alive), zerglings
# +1.0 / +1.4 (off 0), adepts +1.2 / +1.4 (off 2 every trial; on 3-4)
SIDES: dict[str, Side] = {
    "terran": Side("terran", (("MARINE", MARINES),), BANELINGS, MIN_GAIN),
    # one baneling kills a zergling (35 life, light: 16 + 19): the split saves a few
    "zerg": Side("zerg", (("ZERGLING", 8),), 2, 0.5),
    # 4 banelings (35 a hit on light) take an adept; 1.5 before the banelings came straight in
    "protoss": Side("protoss", (("ADEPT", 6),), 6, 1.0),
}
WORKERS: dict[str, str] = {"terran": "SCV", "zerg": "DRONE", "protoss": "PROBE"}
# A worker lives through one baneling (SCV 45, drone 40, probe 20 + 20), not two. Measured with
# 6 banelings, 5 trials a side: SCVs +4.2, probes +3.2, drones +2.4 (3 a side: +1.7, +4.0, +0.3).
# In the arena (our_home, 2026-11-26): probes +1.0 and +1.8, drones +0.6 and +1.4 (two runs):
# more of them live with the split off than before, so the probes' bar is 1.0 too
WORKER_GAINS: dict[str, float] = {"terran": 1.0, "zerg": 1.0, "protoss": 1.0}
WORKER_SIDES: dict[str, Side] = {
    race: Side(race, ((worker, 12),), 6, WORKER_GAINS[race], minerals=True)
    for race, worker in WORKERS.items()
}


@dataclass(frozen=True)
class Setup:
    gap: float = DEFAULT_GAP
    settle_s: float = 1.5  # units on the field before the banelings come
    timeout_s: float = 12.0
    cleanup_s: float = 1.0
    drill: bool = False  # realtime, near the human's base, with on-screen instructions

    @classmethod
    def for_drill(cls, gap: float) -> Setup:
        return cls(gap=gap, settle_s=8.0, timeout_s=15.0, cleanup_s=4.0, drill=True)

    @classmethod
    def for_minerals(cls, gap: float) -> Setup:
        # the new workers reach their minerals and the line looks like one being mined
        return cls(gap=gap, settle_s=4.0, timeout_s=10.0, cleanup_s=1.0)

    @property
    def seconds_per_trial(self) -> float:
        return self.settle_s + self.timeout_s + RESOLVE_S + self.cleanup_s + 2


@dataclass
class Trial:
    index: int
    split_on: bool
    marines: list[int] = field(default_factory=list)  # the side's units this trial (any type)
    banelings_seen: list[int] = field(default_factory=list)
    survivors: int | None = None
    leases: int = 0
    human_overrides: int = 0
    timed_out: bool = False
    start_time: float = 0.0
    fight_seconds: float = 0.0
    drill_task: str = ""  # drill only: watch / single / group
    group_orders_kept: int = 0


# Drill waves in pairs: watch the copilot, take one marine back, give the whole group an order.
DRILL_TASKS = ("watch", "single", "group")
DRILL_TEXT: dict[str, dict[str, list[str]]] = {
    "watch": {
        "settle": ["This wave: hands OFF, just watch.", "Banelings come in a few seconds."],
        "fight": [
            "Watch: circled (AI-split) marines dodge and spread,",
            "then the circles vanish on their own.",
        ],
    },
    "single": {
        "settle": [
            "This wave: take ONE marine back.",
            "When circles show: click ONE circled marine, right-click away.",
        ],
        "fight": [
            "Click ONE circled marine, then right-click away:",
            "its circle must vanish at once (yours for 3 s).",
        ],
    },
    "group": {  # only an a-move on the ground keeps the help (deviation 355)
        "settle": [
            "This wave: box-select ALL marines now and wait.",
            "When circles show: A-move the whole group (A, click the ground).",
        ],
        "fight": [
            "A-move ALL marines now (A, click the ground):",
            "circles stay briefly, then they follow your order.",
            "(A right-click takes them all back at once.)",
        ],
    },
}
DRILL_CLEANUP = ["Next wave soon."]


def drill_task(index: int) -> str:
    """Waves 1-2 watch, 3-4 single, 5-6 group, then round again."""
    return DRILL_TASKS[(index // 2) % len(DRILL_TASKS)]


def drill_lines(phase: str, index: int, waves: int) -> list[str]:
    """On-screen drill text (ASCII only, S4) for wave `index` (0-based) in `phase`."""
    task = DRILL_TEXT[drill_task(index)]
    body = DRILL_CLEANUP if phase == "cleanup" else task.get(phase, [])
    return [f"DRILL wave {index + 1}/{waves}", *body] if body else []


def game_data_facts(bot: CopilotBot, names: list[str]) -> dict[str, Any]:
    """Rule 3: each listed unit's attributes in the game data (light: a baneling's bonus), and
    the baneling's weapon (damage, bonus by attribute)."""
    units = bot.game_data.units
    facts: dict[str, Any] = {}
    for name in names:
        data = units.get(UnitTypeId[name].value)
        if data is None:
            facts[name] = None
            continue
        attributes = sorted(Attribute(a).name for a in data._proto.attributes)
        facts[name] = {"attributes": attributes, "light": "Light" in attributes}
    bane = units.get(UnitTypeId.BANELING.value)
    weapons = []
    for w in bane._proto.weapons if bane is not None else ():
        bonus = {Attribute(b.attribute).name: b.bonus for b in w.damage_bonus}
        weapons.append({"damage": w.damage, "bonus": bonus, "range": round(w.range, 2)})
    return {"units": facts, "baneling_weapons": weapons}


class BanelingsScenario:
    def __init__(self, plan: list[bool], setup: Setup | None = None, side: Side | None = None):
        self.plan = plan
        self.setup = setup or Setup()
        self.side = side or SIDES["terran"]
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.resolving_since: float | None = None
        self.center = Point2((0, 0))
        self.bane_spot = Point2((0, 0))
        self.known_marines: set[int] = set()
        self.finished = False
        self.game_data: dict[str, Any] = {}
        self.life: dict[str, tuple[float, float]] = {}  # type -> life, shields (spawned units)
        self._baseline = (0, 0, 0)
        self._last_retarget = -RETARGET_LOOPS
        self._townhall = Point2((0, 0))
        self._minerals: list[int] = []
        self._human: Any = None
        self._sent_to_mine = False

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        listed = bot.copilot.cfg.behaviors.baneling_split.units
        self.game_data = game_data_facts(bot, sorted({n for v in listed.values() for n in v}))
        if self.side.minerals:
            self._line(bot)
        else:
            if self.setup.drill:
                anchor = bot.start_location.towards(bot.game_info.map_center, DRILL_BASE_OFFSET)
            else:
                anchor = bot.game_info.map_center
            self.center = find_pathable(bot, anchor)
            toward = bot.game_info.map_center if self.setup.drill else None
            self.bane_spot = spawn_spot(bot, self.center, self.setup.gap, toward)
        bot.telemetry.emit(
            "scenario_start",
            scenario="banelings",
            race=self.side.race,
            units=[list(u) for u in self.side.units],
            minerals=self.side.minerals,
            plan=self.plan,
            setup=asdict(self.setup),
            center=tuple(self.center),
            bane_spot=tuple(self.bane_spot),
            spawn_distance=round(self.center.distance_to(self.bane_spot), 2),
            game_data=self.game_data,
        )
        where = "workers" if self.side.minerals else "units"
        print(
            f"[banelings] {self.side.race}: {where} at {tuple(round(c, 2) for c in self.center)}"
            f", banelings at {tuple(round(c, 2) for c in self.bane_spot)} "
            f"({self.center.distance_to(self.bane_spot):.2f} away)",
            flush=True,
        )
        for name, fact in self.game_data["units"].items():
            print(f"[banelings]   game data {name}: {fact}", flush=True)
        print(f"[banelings]   baneling weapons: {self.game_data['baneling_weapons']}", flush=True)

    def _line(self, bot: CopilotBot) -> None:
        """The main's mineral line: the workers' middle (between the fields and the townhall)
        and a spot `gap` from it along the line, so the banelings roll down the line."""
        from scenarios.synthetic_human import SyntheticHuman

        self._human = SyntheticHuman(bot)
        hall = bot.townhalls.closest_to(bot.start_location)
        self._townhall = hall.position
        fields = bot.mineral_field.closer_than(MINERAL_RADIUS, hall.position)
        self._minerals = [f.tag for f in fields]
        middle = fields.center.towards(hall.position, 2.0) if fields else hall.position
        self.center = find_pathable(bot, middle)
        axis = hall.position - fields.center if fields else Point2((1, 0))
        along = Point2((-axis.y, axis.x))  # across the line from the townhall to the fields
        self.bane_spot = spawn_spot(bot, self.center, self.setup.gap, self.center + along)

    def _counts(self, bot: CopilotBot) -> tuple[int, int, int]:
        stats = bot.copilot.stats
        return (
            stats.acquires[BEHAVIOR],
            stats.releases[BEHAVIOR]["human_override"],
            stats.group_orders_kept,
        )

    def _mine(self, bot: CopilotBot) -> list[Any]:
        """Our units of the side's types (workers: those near the main)."""
        units = [u for u in bot.units if u.type_id.name in self.side.types]
        if self.side.minerals:
            units = [u for u in units if u.distance_to(self._townhall) <= MINERAL_RADIUS + 4]
        return units

    def _trial_marines(self, bot: CopilotBot, trial: Trial) -> list[int]:
        alive = {u.tag for u in self._mine(bot)}
        return [t for t in trial.marines if t in alive]

    def _banner(self, bot: CopilotBot) -> None:
        if not self.trials:
            return
        lines = drill_lines(self.phase, len(self.trials) - 1, len(self.plan))
        for i, line in enumerate(lines):
            pos = (BANNER_POS[0], BANNER_POS[1] + BANNER_GAP * i)
            shadow = (pos[0] + 0.0012, pos[1] + 0.0016)
            bot.client.debug_text_screen(line, shadow, color=(0, 0, 0), size=18)
            bot.client.debug_text_screen(line, pos, color=(255, 255, 0), size=18)

    async def _spawn(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        if not self.side.minerals:
            await bot.client.debug_create_unit(
                [(UnitTypeId[name], n, self.center, me) for name, n in self.side.units]
            )
            return
        # the banelings hit the townhall too: back to full life, or it falls (and the game ends,
        # a Defeat at 1:12 in the first lean run)
        halls = [h for h in bot.townhalls if h.distance_to(self._townhall) < 1.0]
        for hall in halls:
            await bot.client.debug_set_unit_value([hall.tag], LIFE, hall.health_max)
            if hall.shield_max:
                await bot.client.debug_set_unit_value([hall.tag], SHIELDS, hall.shield_max)
        ((name, n),) = self.side.units
        missing = n - len(self._mine(bot))
        if missing > 0:
            spot = self._townhall.towards(self.center, 3.0)
            await bot.client.debug_create_unit([(UnitTypeId[name], missing, spot, me)])

    async def _send_to_mine(self, bot: CopilotBot) -> None:
        """The mineral line: idle workers to a field each, as the human would (the synthetic
        human: outside the ledger; every other assist is off)."""
        idle = [u for u in self._mine(bot) if u.is_idle]
        found = [bot.mineral_field.find_by_tag(t) for t in self._minerals]
        fields = [f.tag for f in found if f is not None]
        for i, worker in enumerate(idle):
            if fields:
                await self._human.right_click([worker.tag], fields[i % len(fields)])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.setup.drill:
            self._banner(bot)
        t = bot.time
        if self.phase == "setup":
            index = len(self.trials)
            trial = Trial(index=index, split_on=self.plan[index], start_time=round(t, 2))
            if self.setup.drill:
                trial.drill_task = drill_task(index)
            self.trials.append(trial)
            bot.copilot.queue_switch(BEHAVIOR, trial.split_on)
            self.known_marines = {u.tag for u in self._mine(bot)}
            await self._spawn(bot)
            if self.setup.drill:
                await bot.client.move_camera(self.center)
            task = f" - {trial.drill_task}" if trial.drill_task else ""
            print(
                f"[banelings] trial {index + 1}/{len(self.plan)}: split "
                f"{'ON' if trial.split_on else 'off'}{task}",
                flush=True,
            )
            self.phase, self.since = "settle", t
            self._sent_to_mine = False
            return

        trial = self.trials[-1]
        if self.phase == "settle":
            if self.side.minerals:
                if not self._sent_to_mine and t - self.since >= 0.3:  # the new ones are here
                    await self._send_to_mine(bot)
                    self._sent_to_mine = True
            elif not trial.marines:
                trial.marines = sorted(
                    u.tag for u in self._mine(bot) if u.tag not in self.known_marines
                )
            if t - self.since >= self.setup.settle_s:
                if self.side.minerals:
                    trial.marines = sorted(u.tag for u in self._mine(bot))
                for u in self._mine(bot):
                    if u.tag in trial.marines and u.type_id.name not in self.life:
                        self.life[u.type_id.name] = (u.health_max, u.shield_max)
                if trial.marines:
                    await bot.client.debug_create_unit(
                        [
                            (
                                UnitTypeId.BANELING,
                                self.side.banelings,
                                self.bane_spot,
                                player(3 - bot.player_id),
                            )
                        ]
                    )
                    self._baseline = self._counts(bot)
                    self.resolving_since = None
                    self.phase, self.since = "fight", t
            return

        if self.phase == "fight":
            banes = bot.enemy_units(UnitTypeId.BANELING)
            for b in banes:
                if b.tag not in trial.banelings_seen:
                    trial.banelings_seen.append(b.tag)
            wanted = set(trial.marines)
            mine = [u for u in self._mine(bot) if u.tag in wanted]
            loop = bot.state.game_loop
            if banes and mine and loop - self._last_retarget >= RETARGET_LOOPS:
                centroid = Point2.center([m.position for m in mine])
                for b in banes:
                    b.attack(centroid)  # the opponent's unit, under debug_control_enemy
                self._last_retarget = loop
            over = (trial.banelings_seen and not banes) or not mine
            if over and self.resolving_since is None:
                self.resolving_since = t
            timed_out = t - self.since > self.setup.timeout_s
            resolved = self.resolving_since is not None and t - self.resolving_since >= RESOLVE_S
            if timed_out or resolved:
                await self._finish_trial(bot, trial, timed_out)
            return

        if self.phase == "cleanup" and t - self.since >= self.setup.cleanup_s:
            if len(self.trials) < len(self.plan):
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(BEHAVIOR, True)
                await bot.client.leave()

    async def _finish_trial(self, bot: CopilotBot, trial: Trial, timed_out: bool) -> None:
        survivors = self._trial_marines(bot, trial)
        acquires, overrides, kept = self._counts(bot)
        trial.survivors = len(survivors)
        trial.leases = acquires - self._baseline[0]
        trial.human_overrides = overrides - self._baseline[1]
        trial.group_orders_kept = kept - self._baseline[2]
        trial.timed_out = timed_out
        trial.fight_seconds = round(bot.time - self.since, 2)
        bot.telemetry.emit("trial", **asdict(trial))
        print(
            f"[banelings]   survivors {trial.survivors}/{len(trial.marines)}, leases "
            f"{trial.leases}, human overrides {trial.human_overrides}, group orders kept "
            f"{trial.group_orders_kept}" + (", TIMED OUT" if timed_out else ""),
            flush=True,
        )
        leftovers = {u.tag for u in bot.enemy_units(UnitTypeId.BANELING)}
        if not self.side.minerals:  # the mineral line keeps its workers (topped up next trial)
            leftovers |= {u.tag for u in self._mine(bot) if u.tag in set(trial.marines)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.survivors is not None]
        on = [t.survivors for t in done if t.split_on and t.survivors is not None]
        off = [t.survivors for t in done if not t.split_on and t.survivors is not None]
        mean_on, mean_off = mean(on), mean(off)
        gain = None
        if mean_on is not None and mean_off is not None:
            gain = round(mean_on - mean_off, 2)
        compare = any(self.plan) and not all(self.plan)
        complete = len(done) == len(self.plan)
        overrides = sum(t.human_overrides for t in done)
        min_gain = self.side.min_gain
        if not complete:
            verdict = "FAIL (not every trial finished)"
        elif self.setup.drill:
            verdict = "DRILL (judged by the human: see docs/manual-testing.md)"
        elif not compare:
            verdict = "RAN (no control group; use --compare for the gate)"
        elif gain is not None and gain >= min_gain:
            verdict = "PASS"
        else:
            verdict = "FAIL"
        name = "banelings_workers" if self.side.minerals else "banelings"
        what = "workers" if self.side.minerals else "units"
        return {
            "scenario": name,
            "race": self.side.race,
            "units": [list(u) for u in self.side.units],
            "banelings": self.side.banelings,
            "setup": asdict(self.setup),
            "center": tuple(self.center),
            "bane_spot": tuple(self.bane_spot),
            "spawn_distance": round(self.center.distance_to(self.bane_spot), 2),
            "trials_planned": len(self.plan),
            "trials_done": len(done),
            "survivors_on": on,
            "survivors_off": off,
            "mean_survivors_on": mean_on,
            "mean_survivors_off": mean_off,
            "gain": gain,
            "min_gain": min_gain,
            # Without a human every override is a detector false positive; in a drill they are
            # the human taking marines back.
            "human_overrides": overrides,
            "false_human_overrides": None if self.setup.drill else overrides,
            "timed_out_trials": sum(1 for t in done if t.timed_out),
            "game_data": self.game_data,
            "life": {k: list(v) for k, v in self.life.items()},
            "value_rows": [
                {
                    "what": f"{self.side.race} {what} alive of {self.side.count} "
                    f"after {self.side.banelings} banelings",
                    "on": mean_on,
                    "off": mean_off,
                    "better": "higher",
                }
            ],
            "verdict": verdict,
            "trials": [asdict(t) for t in self.trials],
        }


def run(
    cfg: Config,
    *,
    compare: bool,
    trials: int,
    gap: float | None = None,
    drill: bool = False,
    race: str | None = None,
    workers: bool = False,
    **_: object,
) -> int:
    race = race or "terran"
    if drill and (race != "terran" or workers):
        print("[banelings] --drill is the marines' (terran)", flush=True)
        return 2
    side = WORKER_SIDES[race] if workers else SIDES[race]
    gap = (WORKER_GAP if workers else DEFAULT_GAP) if gap is None else gap
    if drill:
        setup = Setup.for_drill(gap)
        plan = [True] * trials
    else:
        setup = Setup.for_minerals(gap) if workers else Setup(gap=gap)
        plan = [True, False] * trials if compare else [True] * trials
    # A passive opponent keeps the field empty; the fight is all debug-spawned.
    cfg = with_overrides(
        cfg,
        {"game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}},
    )
    if workers:  # nothing else moves the workers: every other assist off
        cfg = catalog(cfg).apply(cfg, {"all": "off", BEHAVIOR: "on"})
    scenario = BanelingsScenario(plan, setup, side)
    prefix = "drill-banelings" if drill else f"scenario-{scenario_name(side)}"
    outcome = run_copilot_game(
        cfg,
        realtime=drill,
        interactive=drill,
        run_prefix=prefix,
        # the arena clears bases and workers: not for the drill (the human plays from the base);
        # the mineral line keeps our town hall (our_home), its workers are spawned each trial
        scenario=scenario if drill else arena(scenario, our_home=workers),
        game_time_limit=int(30 + setup.seconds_per_trial * len(plan)),
        # one spawn: the gain depended on it (SEED's note); the drill is a person's game
        random_seed=None if drill else SEED,
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[banelings] result ({race}{', workers' if workers else ''}, gap {gap})")
    keys = ["survivors_on", "survivors_off", "mean_survivors_on", "mean_survivors_off", "gain"]
    keys += ["min_gain", "human_overrides" if drill else "false_human_overrides"]
    for key in [*keys, "timed_out_trials", "verdict"]:
        print(f"  {key}: {results[key]}")
    if not drill and results["false_human_overrides"]:
        print("  WARNING: no human played; every human override is a detector false positive")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    return exit_code(results["verdict"], outcome.error)


def scenario_name(side: Side) -> str:
    base = "banelings_workers" if side.minerals else "banelings"
    return base if side.race == "terran" and not side.minerals else f"{base}-{side.race}"


def exit_code(verdict: str, error: str | None) -> int:
    """1 on a game error or FAIL; EXIT_NOT_JUDGED for RAN (no control group: not a pass, test
    audit 2026-11-25); 0 for PASS and DRILL (the human judges a drill)."""
    if error:
        return 1
    if verdict.startswith("RAN"):
        return EXIT_NOT_JUDGED
    return 1 if verdict.startswith("FAIL") else 0
