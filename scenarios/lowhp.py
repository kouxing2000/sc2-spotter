"""lowhp / blink: a hurt unit under attack backs off (section 10: "lowhp").

Each trial:
  1. spawn GROUP own units (marines for `lowhp`, stalkers for `blink`) at the arena
  2. after SETTLE_S, hurt one of them (the victim): health to HURT_FRACTION of its maximum; for
     `blink` its shields to 0 as well
  3. spawn ENEMIES enemy marines ENEMY_GAP away and attack-move them at the group (the opponent's
     units, under debug_control_enemy)
  4. watch the victim's lease: the behavior it got, where the victim was when the lease started
     and ended, how long it lasted; finish when the lease ends, the victim dies, or TIMEOUT_S

Pass (section 10): in every trial the victim was taken by the expected behavior, ended further
from the enemy than it started (blink: it jumped at least BLINK_JUMP), and the lease lasted no
longer than the behavior's max_duration_s, give or take one step: the scenario runs before the
copilot each step, so it sees a lease end a step after the manager released it (2026-11-27: a
lease the manager let go after 44 loops of 45 measured 46 here). A victim killed under the
behavior's lease passes the trial when it was the enemy's first target as the lease began (the
group's unit nearest an enemy, `victim_rank` 0): three marines' first shots (18) take its 13.5
life wherever it turns (2026-11-27: 2 of 55 on-trials, both 36 loops into the lease, both from
6.62 away); killed while another unit was nearer, it fails (a retreat that should have saved it).

--compare (the value report, 2026-11-25): the trials alternate the behavior on, off, on, off...
and every trial watches the same window, COMPARE_S from the enemy's spawn (or until the victim
dies), not the lease: did the victim live, the damage it took (health and shields), how many
of the group died. The on trials are judged as above; the verdict fails when the victim lived
in fewer than MIN_LIVED_ON of the on trials, or less often on than off (measured 2026-11-27, 11
runs of 5 + 5: on 0.8-1.0 a run, 0.96 in all; off 0.69; on minus off 0 to 0.6 a run).

unseen_fire is off for the whole game, in every mode (the trial measures one behavior): the
victim's debug hurt, seen in the same observation as the enemy ENEMY_GAP away (out of its
range), reads to unseen_fire as a shot from high ground ("unseen fire (high ground; seen MARINE
7.2/5)"), and it took the victim first: once in 5 on 2026-11-25 (then only --compare turned it
off), 3 runs in 4 in the arena, which starts the scenario 4 loops later (2026-11-26).

`blink` plays Protoss and turns on debug_tech_tree and debug_upgrade so Blink is researched.

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.

A spec of scenarios/trials.py's rig (the code audit's second batch, 2026-11-27), each step as
its own loop ran it (gap_style "next", auto_group on, no fixed seed). Value rows: the hurt unit
lived, the group's losses, the hurt unit's damage, on and off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.races import supported
from scenarios.common import LIFE, SHIELDS, player, spawn_spot
from scenarios.trials import Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

GROUP = 5
ENEMIES = 3
ENEMY_GAP = 8.0
SETTLE_S = 1.0
HURT_FRACTION = 0.3
TIMEOUT_S = 8.0
COMPARE_S = 6.0  # --compare: each trial watches this long from the enemy's spawn
ISOLATE = "unseen_fire"  # off for the whole game (the docstring)
CLEANUP_S = 1.0
BLINK_JUMP = 5.0
MIN_LIVED_ON = 0.8  # --compare: the victim lived in at least this share of the on trials
TRACK_MAX = 40  # steps of the victim's track kept from its lease's start

MODES: dict[str, tuple[UnitTypeId, str, str]] = {
    # mode -> (own unit type, expected behavior, race)
    "lowhp": (UnitTypeId.MARINE, "low_hp_retreat", "terran"),
    "blink": (UnitTypeId.STALKER, "blink_back", "protoss"),
}


@dataclass
class LowHpTrial(Trial):
    mode: str = "lowhp"
    group: list[int] = field(default_factory=list)
    victim: int | None = None
    behavior: str | None = None  # behavior holding the victim's first lease
    start_loop: int | None = None
    end_loop: int | None = None
    duration_loops: int | None = None
    max_loops: int | None = None
    start_enemy_distance: float | None = None
    end_enemy_distance: float | None = None
    jump: float | None = None  # how far the victim moved during the lease
    died: bool = False
    timed_out: bool = False
    ok: bool = False
    victim_shield: float | None = None  # when the fight starts
    upgrades: list[str] = field(default_factory=list)  # our researched upgrades then
    victim_lived: bool | None = None  # at the trial's end
    group_lost: int | None = None  # of GROUP, at the trial's end
    victim_damage: float | None = None  # health + shields lost from the fight's start
    step_loops: int = 2  # the game step: the lease's end is seen this late
    # as the lease began: the victim's place among the group by distance to the nearest enemy
    # (0: nearest, the enemy's first target); and its track under the lease, each step: (loop,
    # x, y, distance to the nearest enemy, life)
    victim_rank: int | None = None
    track: list[tuple[int, float, float, float | None, float]] = field(default_factory=list)

    @property
    def behavior_on(self) -> bool:  # --compare: the off trials are the control
        return self.on


class LowHpSpec(Spec):
    """The lowhp / blink trials (the module docstring) as a spec of scenarios/trials.py: the
    setup spawns the group, the settle waits SETTLE_S, the run is the fight from the hurt."""

    behavior = ""
    trial_type = LowHpTrial
    settle_s = 0.0  # ready(): SETTLE_S, the group there and its first unit seen
    cleanup_s = CLEANUP_S
    switch_at = "setup"
    gap_style = "next"
    group_off = False
    seed = None
    micro_off = (ISOLATE,)  # one behavior measured (the docstring)

    def __init__(self, mode: str, trials: int, compare: bool = False) -> None:
        self.mode = self.name = mode
        self.unit_type, self.expected, self.race = MODES[mode]
        self.behavior = self.expected
        # blink plays Protoss: until Protoss has a RaceProfile only the micro behaviors run (the
        # copilot would refuse the race); once it has one, everything runs, as for lowhp.
        self.micro_only = self.race not in supported()
        self.compare = compare
        self.plan = alternating(trials, compare)
        self._victim_start = 0.0  # the victim's health + shields when the fight starts
        self.enemy_spot = Point2((0, 0))
        self.known: set[int] = set()
        self._start_pos: Point2 | None = None
        # The scenario runs before the copilot each step, so it first sees a lease one step after
        # its first command (a blink has already happened): measure from the step before.
        self._before: tuple[Point2, float | None] | None = None
        self.over = False

    def game_limit_s(self) -> int:
        return int(30 + (SETTLE_S + TIMEOUT_S + CLEANUP_S + 2) * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        if self.mode == "blink":
            await bot.client.debug_tech_tree()
            await bot.client.debug_upgrade()
        assert rig.center is not None
        self.enemy_spot = spawn_spot(bot, rig.center, ENEMY_GAP)

    def _enemy_distance(self, bot: CopilotBot, pos: Point2) -> float | None:
        enemies = bot.enemy_units(UnitTypeId.MARINE)
        return round(enemies.closest_distance_to(pos), 2) if enemies else None

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, LowHpTrial) and rig.center is not None
        trial.mode = self.mode
        self._before, self.over = None, False
        self.known = {u.tag for u in bot.units(self.unit_type)}
        await bot.client.debug_create_unit(
            [(self.unit_type, GROUP, rig.center, player(bot.player_id))]
        )

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, LowHpTrial)
        if t - rig.since < SETTLE_S or not trial.group:
            return False
        return bot.units.find_by_tag(trial.group[0]) is not None

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, LowHpTrial)
        victim = bot.units.find_by_tag(trial.group[0])
        assert victim is not None
        trial.victim = victim.tag
        await bot.client.debug_set_unit_value(
            [victim.tag], LIFE, max(1.0, victim.health_max * HURT_FRACTION)
        )
        if self.mode == "blink":
            # The game ignores a debug value of exactly 0 for shields.
            await bot.client.debug_set_unit_value([victim.tag], SHIELDS, 0.5)
        await bot.client.debug_create_unit(
            [(UnitTypeId.MARINE, ENEMIES, self.enemy_spot, player(3 - bot.player_id))]
        )

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, LowHpTrial)
        if t < 0:  # the settle
            if not trial.group:
                trial.group = sorted(
                    u.tag for u in bot.units(self.unit_type) if u.tag not in self.known
                )
            return
        loop = bot.state.game_loop
        group = [u for u in bot.units(self.unit_type) if u.tag in set(trial.group)]
        for enemy in bot.enemy_units(UnitTypeId.MARINE):
            if group:
                enemy.attack(Point2.center([u.position for u in group]))  # opponent's unit
        victim = bot.units.find_by_tag(trial.victim) if trial.victim else None
        lease = bot.copilot.manager.leases.get(trial.victim or -1)
        if victim is not None and trial.victim_shield is None:
            trial.victim_shield = victim.shield
            self._victim_start = victim.health + victim.shield
            trial.upgrades = sorted(u.name for u in bot.state.upgrades)
        if victim is None:
            trial.died = True
            self.over = True
            return
        if lease is None and trial.start_loop is None:
            self._before = (victim.position, self._enemy_distance(bot, victim.position))
        if lease is not None and trial.start_loop is None:
            trial.behavior = lease.behavior
            trial.start_loop = lease.start_loop
            trial.max_loops = lease.max_loops
            trial.victim_rank = self._rank(bot, victim, group)
            if self._before is not None:
                self._start_pos, trial.start_enemy_distance = self._before
            else:
                self._start_pos = victim.position
                trial.start_enemy_distance = self._enemy_distance(bot, victim.position)
        elif lease is None and trial.start_loop is not None and trial.end_loop is None:
            trial.end_loop = loop
            trial.duration_loops = loop - trial.start_loop
            trial.end_enemy_distance = self._enemy_distance(bot, victim.position)
            if self._start_pos is not None:
                trial.jump = round(victim.position.distance_to(self._start_pos), 2)
            if not self.compare:
                self.over = True
                return
        if trial.start_loop is not None and trial.end_loop is None and len(trial.track) < TRACK_MAX:
            p, gap = victim.position, self._enemy_distance(bot, victim.position)
            trial.track.append((loop, round(p.x, 2), round(p.y, 2), gap, round(victim.health, 1)))
        if self.compare and t >= COMPARE_S:
            self.over = True  # the same window on and off
            return
        if t > TIMEOUT_S:
            trial.timed_out = True
            self.over = True

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def _rank(self, bot: CopilotBot, victim: Unit, group: list[Unit]) -> int | None:
        """The victim's place in the group by distance to the nearest enemy (0: nearest)."""
        enemies = bot.enemy_units(UnitTypeId.MARINE)
        if not enemies:
            return None
        order = sorted(group, key=lambda u: enemies.closest_distance_to(u.position))
        return next((i for i, u in enumerate(order) if u.tag == victim.tag), None)

    def _judge(self, trial: LowHpTrial) -> bool:
        if not trial.on:
            return True  # the control: nothing to judge
        if trial.behavior != self.expected:
            return False
        if trial.died and trial.duration_loops is None:  # killed under the behavior's lease
            return trial.victim_rank == 0  # the enemy's first target: the averages judge it
        if trial.duration_loops is None:
            return False
        # the lease's end is seen a step late (the module docstring)
        if (
            trial.max_loops is not None
            and trial.duration_loops > trial.max_loops + trial.step_loops
        ):
            return False
        if self.mode == "blink":
            return trial.jump is not None and trial.jump >= BLINK_JUMP
        start, end = trial.start_enemy_distance, trial.end_enemy_distance
        return start is not None and end is not None and end > start

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, LowHpTrial)
        alive = {u.tag for u in bot.units(self.unit_type)}
        trial.victim_lived = trial.victim in alive
        victim = bot.units.find_by_tag(trial.victim) if trial.victim else None
        left = victim.health + victim.shield if victim is not None else 0.0
        trial.victim_damage = round(max(0.0, self._victim_start - left), 1)
        trial.group_lost = sum(1 for tag in trial.group if tag not in alive)
        trial.step_loops = bot.client.game_step
        trial.ok = self._judge(trial)
        print(
            f"[{self.mode}]   behavior {trial.behavior}, lease {trial.duration_loops}/"
            f"{trial.max_loops} loops, enemy distance {trial.start_enemy_distance} -> "
            f"{trial.end_enemy_distance}, moved {trial.jump}, "
            f"{'ok' if trial.ok else 'NOT OK'}"
            + (f", died (first target: {trial.victim_rank == 0})" if trial.died else "")
            + (", timed out" if trial.timed_out else ""),
            flush=True,
        )
        return {
            "victim_lived": float(trial.victim_lived),
            "group_lost": float(trial.group_lost),
            "victim_damage": trial.victim_damage,
        }

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, LowHpTrial)
        leftovers = {u.tag for u in bot.units(self.unit_type) if u.tag in set(trial.group)}
        leftovers |= {u.tag for u in bot.enemy_units(UnitTypeId.MARINE)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        bot.copilot.queue_switch(ISOLATE, True)

    # ------------------------------------------------------------ the verdict

    @staticmethod
    def done_trials(rig: TrialRig) -> list[LowHpTrial]:
        return [t for t in rig.trials if isinstance(t, LowHpTrial) and t.victim_lived is not None]

    def share(self, rig: TrialRig, on: bool, key: str) -> float | None:
        rows = [float(getattr(t, key)) for t in self.done_trials(rig) if t.on == on]
        return round(sum(rows) / len(rows), 2) if rows else None

    def verdict(self, rig: TrialRig) -> list[str]:
        done = self.done_trials(rig)
        failed = [t.index + 1 for t in done if not t.ok]
        lived_on, lived_off = (
            self.share(rig, True, "victim_lived"),
            self.share(rig, False, "victim_lived"),
        )
        if len(done) < len(self.plan):
            return ["not every trial finished"]
        if failed:
            return [f"trials {failed}"]
        if self.compare and (lived_on or 0.0) < MIN_LIVED_ON:
            return [f"the victim lived in {lived_on} of the trials with {self.expected} on"]
        if self.compare and (lived_on or 0.0) < (lived_off or 0.0):
            return [f"the victim lived less with {self.expected} on: {lived_on} vs {lived_off}"]
        return []

    def report(self, rig: TrialRig) -> dict[str, Any]:
        done = self.done_trials(rig)

        def pair(key: str) -> dict[str, float | None]:
            return {"on": self.share(rig, True, key), "off": self.share(rig, False, key)}

        return {
            "expected_behavior": self.expected,
            "trials_planned": len(self.plan),
            "trials_done": len(done),
            "failed_trials": [t.index + 1 for t in done if not t.ok],
            # the share of trials the victim lived, and the group's mean losses, on and off
            "victim_lived": pair("victim_lived"),
            "group_lost": pair("group_lost"),
            "victim_damage": pair("victim_damage"),
            "group": GROUP,
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        # blink_back off: low_hp_retreat walks the stalker back instead (2026-11-25)
        label = "blink (off: walks)" if self.mode == "blink" else self.mode
        return [
            rig.row("hurt unit lived (share)", "victim_lived", "higher", scenario=label),
            rig.row(f"group lost (of {GROUP})", "group_lost", "lower", scenario=label),
            rig.row("hurt unit's damage taken", "victim_damage", "lower", scenario=label),
        ]


def run_mode(cfg: Config, mode: str, trials: int, compare: bool = False) -> int:
    return run_trials(cfg, LowHpSpec(mode, trials, compare), run_prefix=f"scenario-{mode}")


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> LowHpSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return LowHpSpec("lowhp", trials, compare)


def run(cfg: Config, *, trials: int, compare: bool = False, **_: object) -> int:
    return run_mode(cfg, "lowhp", trials, compare)
