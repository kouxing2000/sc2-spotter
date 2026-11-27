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
longer than the behavior's max_duration_s.

--compare (the value report, 2026-11-25): the trials alternate the behavior on, off, on, off...
and every trial watches the same window, COMPARE_S from the enemy's spawn (or until the victim
dies), not the lease: did the victim live, the damage it took (health and shields), how many
of the group died. The on trials are judged as above; the verdict fails when the victim lived
less often with the behavior on than off.

unseen_fire is off for the whole game, in every mode (the trial measures one behavior): the
victim's debug hurt, seen in the same observation as the enemy ENEMY_GAP away (out of its
range), reads to unseen_fire as a shot from high ground ("unseen fire (high ground; seen MARINE
7.2/5)"), and it took the victim first: once in 5 on 2026-11-25 (then only --compare turned it
off), 3 runs in 4 in the arena, which starts the scenario 4 loops later (2026-11-26).

`blink` plays Protoss and turns on debug_tech_tree and debug_upgrade so Blink is researched.

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.races import supported
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, player, spawn_spot

if TYPE_CHECKING:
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
LIFE, SHIELDS = 2, 3  # debug_set_unit_value

MODES: dict[str, tuple[UnitTypeId, str, str]] = {
    # mode -> (own unit type, expected behavior, race)
    "lowhp": (UnitTypeId.MARINE, "low_hp_retreat", "terran"),
    "blink": (UnitTypeId.STALKER, "blink_back", "protoss"),
}


@dataclass
class Trial:
    index: int
    mode: str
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
    behavior_on: bool = True  # --compare: the off trials are the control
    victim_lived: bool | None = None  # at the trial's end
    group_lost: int | None = None  # of GROUP, at the trial's end
    victim_damage: float | None = None  # health + shields lost from the fight's start


class LowHpScenario:
    def __init__(self, mode: str, trials: int, compare: bool = False) -> None:
        self.mode = mode
        self.unit_type, self.expected, race = MODES[mode]
        # blink plays Protoss: until Protoss has a RaceProfile only the micro behaviors run (the
        # copilot would refuse the race); once it has one, everything runs, as for lowhp.
        self.micro_only = race not in supported()
        self.compare = compare
        self._victim_start = 0.0  # the victim's health + shields when the fight starts
        self.plan = [True, False] * trials if compare else [True] * trials
        self.planned = len(self.plan)
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.center = Point2((0, 0))
        self.enemy_spot = Point2((0, 0))
        self.known: set[int] = set()
        self.finished = False
        self._start_pos: Point2 | None = None
        # The scenario runs before the copilot each step, so it first sees a lease one step after
        # its first command (a blink has already happened): measure from the step before.
        self._before: tuple[Point2, float | None] | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        bot.copilot.queue_switch(ISOLATE, False)  # one behavior measured (the docstring)
        if self.mode == "blink":
            await bot.client.debug_tech_tree()
            await bot.client.debug_upgrade()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.enemy_spot = spawn_spot(bot, self.center, ENEMY_GAP)
        bot.telemetry.emit(
            "scenario_start", scenario=self.mode, trials=self.planned, center=tuple(self.center)
        )

    def _enemy_distance(self, bot: CopilotBot, pos: Point2) -> float | None:
        enemies = bot.enemy_units(UnitTypeId.MARINE)
        return round(enemies.closest_distance_to(pos), 2) if enemies else None

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, loop = bot.time, bot.state.game_loop
        if self.phase == "setup":
            on = self.plan[len(self.trials)]
            trial = Trial(index=len(self.trials), mode=self.mode, behavior_on=on)
            self._before = None
            self.trials.append(trial)
            bot.copilot.queue_switch(self.expected, on)
            self.known = {u.tag for u in bot.units(self.unit_type)}
            await bot.client.debug_create_unit(
                [(self.unit_type, GROUP, self.center, player(bot.player_id))]
            )
            state = (" ON" if on else " off") if self.compare else ""
            print(f"[{self.mode}] trial {trial.index + 1}/{self.planned}{state}", flush=True)
            self.phase, self.since = "settle", t
            return

        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.group:
                trial.group = sorted(
                    u.tag for u in bot.units(self.unit_type) if u.tag not in self.known
                )
            if t - self.since >= SETTLE_S and trial.group:
                victim = bot.units.find_by_tag(trial.group[0])
                if victim is None:
                    return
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
                self.phase, self.since = "fight", t
            return

        if self.phase == "fight":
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
                await self._finish(bot, trial)
                return
            if lease is None and trial.start_loop is None:
                self._before = (victim.position, self._enemy_distance(bot, victim.position))
            if lease is not None and trial.start_loop is None:
                trial.behavior = lease.behavior
                trial.start_loop = lease.start_loop
                trial.max_loops = lease.max_loops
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
                    await self._finish(bot, trial)
                    return
            if self.compare and t - self.since >= COMPARE_S:
                await self._finish(bot, trial)  # the same window on and off
                return
            if t - self.since > TIMEOUT_S:
                trial.timed_out = True
                await self._finish(bot, trial)
            return

        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < self.planned:
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(self.expected, True)
                bot.copilot.queue_switch(ISOLATE, True)
                await bot.client.leave()

    def _judge(self, trial: Trial) -> bool:
        if not trial.behavior_on:
            return True  # the control: nothing to judge
        if trial.behavior != self.expected or trial.duration_loops is None:
            return False
        if trial.max_loops is not None and trial.duration_loops > trial.max_loops:
            return False
        if self.mode == "blink":
            return trial.jump is not None and trial.jump >= BLINK_JUMP
        start, end = trial.start_enemy_distance, trial.end_enemy_distance
        return start is not None and end is not None and end > start

    async def _finish(self, bot: CopilotBot, trial: Trial) -> None:
        alive = {u.tag for u in bot.units(self.unit_type)}
        trial.victim_lived = trial.victim in alive
        victim = bot.units.find_by_tag(trial.victim) if trial.victim else None
        left = victim.health + victim.shield if victim is not None else 0.0
        trial.victim_damage = round(max(0.0, self._victim_start - left), 1)
        trial.group_lost = sum(1 for tag in trial.group if tag not in alive)
        trial.ok = self._judge(trial)
        bot.telemetry.emit("trial", **asdict(trial))
        print(
            f"[{self.mode}]   behavior {trial.behavior}, lease {trial.duration_loops}/"
            f"{trial.max_loops} loops, enemy distance {trial.start_enemy_distance} -> "
            f"{trial.end_enemy_distance}, moved {trial.jump}, "
            f"{'ok' if trial.ok else 'NOT OK'}"
            + (", died" if trial.died else "")
            + (", timed out" if trial.timed_out else ""),
            flush=True,
        )
        leftovers = {u.tag for u in bot.units(self.unit_type) if u.tag in set(trial.group)}
        leftovers |= {u.tag for u in bot.enemy_units(UnitTypeId.MARINE)}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.victim_lived is not None]
        failed = [t.index + 1 for t in done if not t.ok]

        def share(on: bool, key: str) -> float | None:
            rows = [float(getattr(t, key)) for t in done if t.behavior_on == on]
            return round(sum(rows) / len(rows), 2) if rows else None

        lived_on, lived_off = share(True, "victim_lived"), share(False, "victim_lived")
        if len(done) < self.planned:
            verdict = "FAIL (not every trial finished)"
        elif failed:
            verdict = f"FAIL (trials {failed})"
        elif self.compare and (lived_on or 0.0) < (lived_off or 0.0):
            verdict = (
                f"FAIL (the victim lived less with {self.expected} on: {lived_on} vs {lived_off})"
            )
        else:
            verdict = "PASS"
        return {
            "scenario": self.mode,
            "expected_behavior": self.expected,
            "trials_planned": self.planned,
            "trials_done": len(done),
            "failed_trials": failed,
            "compare": self.compare,
            # the share of trials the victim lived, and the group's mean losses, on and off
            "victim_lived": {"on": lived_on, "off": lived_off},
            "group_lost": {"on": share(True, "group_lost"), "off": share(False, "group_lost")},
            "victim_damage": {
                "on": share(True, "victim_damage"),
                "off": share(False, "victim_damage"),
            },
            "group": GROUP,
            "verdict": verdict,
            "trials": [asdict(t) for t in self.trials],
        }


def run_mode(cfg: Config, mode: str, trials: int, compare: bool = False) -> int:
    race = MODES[mode][2]
    cfg = with_overrides(
        cfg,
        {"game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}},
    )
    scenario = LowHpScenario(mode, trials, compare)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-{mode}",
        scenario=arena(scenario),
        game_time_limit=int(30 + (SETTLE_S + TIMEOUT_S + CLEANUP_S + 2) * scenario.planned),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    if compare:
        print(f"\n[{mode}] victim lived {results['victim_lived']}, lost {results['group_lost']}")
    print(f"\n[{mode}] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"].startswith("FAIL") else 0


def run(cfg: Config, *, trials: int, compare: bool = False, **_: object) -> int:
    return run_mode(cfg, "lowhp", trials, compare)
