"""join: idle units near an even fight join it, none join a hopeless one, units far away and
units you pulled back stay (auto_join's scenario, rule 7). Every race (Steven 2026-11-25:
"this can be a common practice for all races"): `--race terran` (default) plays marines,
`protoss` stalkers, `zerg` roaches; the enemy has the same unit. "Marines" below: that unit.

Each trial is two fights, one after the other (`--trials N`: N of each):
  1. spawn FRONT marines at the arena, MOVED marines MOVED_GAP away, NEAR marines NEAR_GAP away,
     MID marines MID_GAP away, FAR marines FAR_GAP away (all idle, no human)
  2. after SETTLE_S, spawn the enemy next to the front marines and attack-move it at the front
     (the opponent's units, under debug_control_enemy):
       even      EVEN_ENEMIES of them (against our 7-10): every NEAR and every MID marine must
                 be taken by auto_join within JOIN_WAIT_S; MID is beyond join_radius (12 from
                 the enemy) and within even_join_radius (16): even fights pull from
                 farther (Steven 2026-11-25: "if this is an even or winning trend then can join
                 battle soon")
       hopeless  HOPELESS_ENEMIES (against at most 10): no marine may be taken, and the near
                 ones are held back ("if there are too many enemies, then avoid battle")
  3. no FAR marine may be taken
  4. the MOVED marines: when the enemy appears, the synthetic human moves them MOVE_BY further
     back (one group order, a retreat). They stay within join_radius of the fight, idle once
     there, and auto_join must leave them alone (moved_hold_s; Protoss 2v2 simtests
     2026-11-25: retreats were sent straight back in; deviation 109)
Pass: every fight.

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, player, spawn_spot
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

FRONT, NEAR, MID, FAR, MOVED = 3, 4, 2, 2, 3
EVEN_ENEMIES, HOPELESS_ENEMIES = 2, 16  # of our unit type: 0.625 of theirs at most
UNIT = {"terran": UnitTypeId.MARINE, "protoss": UnitTypeId.STALKER, "zerg": UnitTypeId.ROACH}
NEAR_GAP = 9.0  # join_radius is 12 from the enemy, which is ~3 beyond the front
MID_GAP = 11.5  # ~14.5 from the enemy: only an even fight (even_join_radius 16) takes them
FAR_GAP = 25.0
LING_GAP = 3.0
MOVED_GAP = 6.5  # between the front and the near marines
MOVE_BY = 2.0  # the retreat: still within even_join_radius of the enemy (about 11.5 away)
BACK_BY = 1.5  # ... and at least this much farther from it than the moved marines' spot
SETTLE_S = 1.0
JOIN_WAIT_S = 2.0
CLEANUP_S = 1.0
KINDS = ("even", "hopeless")


@dataclass
class Trial:
    index: int
    kind: str
    front: list[int] = field(default_factory=list)
    near: list[int] = field(default_factory=list)
    mid: list[int] = field(default_factory=list)
    far: list[int] = field(default_factory=list)
    moved: list[int] = field(default_factory=list)
    joined: list[int] = field(default_factory=list)
    held: list[int] = field(default_factory=list)  # kept out of a losing fight
    odds: list[str] = field(default_factory=list)  # auto_join's weighing, as it went
    # each moved marine: where it stood and was sent, and auto_join's verdict (a retreat?)
    retreat: list[str] = field(default_factory=list)
    ok: bool = False


class JoinScenario:
    def __init__(self, trials: int, race: str = "terran") -> None:
        self.unit = UNIT[race]
        self.planned = [k for _ in range(trials) for k in KINDS]
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.center = self.near_spot = self.far_spot = self.ling_spot = Point2((0, 0))
        self.mid_spot = self.moved_spot = self.moved_to = Point2((0, 0))
        self.human: SyntheticHuman | None = None
        self.known: set[int] = set()
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.ling_spot = spawn_spot(bot, self.center, LING_GAP)
        away = self.center.towards
        self.near_spot = find_pathable(bot, away(self.ling_spot, -NEAR_GAP))
        self.mid_spot = find_pathable(bot, away(self.ling_spot, -MID_GAP))
        self.far_spot = find_pathable(bot, away(self.ling_spot, -FAR_GAP))
        self.moved_spot = find_pathable(bot, away(self.ling_spot, -MOVED_GAP))
        self.moved_to = self._back_from(bot, self.moved_spot)
        self.human = SyntheticHuman(bot)
        bot.telemetry.emit("scenario_start", scenario="join", trials=len(self.planned))

    def _back_from(self, bot: CopilotBot, spot: Point2) -> Point2:
        """The retreat's target: a pathable point at least BACK_BY farther from the enemy's
        spot than `spot`, straight back or turned to either side. Straight back was not
        pathable at the arena (2026-11-25): find_pathable put the target where the marines
        already stood, a move to nowhere, and auto_join rightly called it none."""
        ling = self.ling_spot
        dx, dy = spot.x - ling.x, spot.y - ling.y
        norm = math.hypot(dx, dy) or 1.0
        for by in (MOVE_BY, MOVE_BY + 1.0, MOVE_BY + 2.0):
            for turn in (0, 35, -35, 70, -70):
                a = math.radians(turn)
                ux = (dx * math.cos(a) - dy * math.sin(a)) / norm
                uy = (dx * math.sin(a) + dy * math.cos(a)) / norm
                to = find_pathable(bot, Point2((spot.x + ux * by, spot.y + uy * by)))
                if to.distance_to(ling) >= spot.distance_to(ling) + BACK_BY:
                    return to
        return spot.towards(ling, -MOVE_BY)

    def _new_marines(self, bot: CopilotBot, spot: Point2, count: int, taken: set[int]) -> list[int]:
        """The `count` new marines closest to `spot` not in `taken` (another group's; added to
        it): the moved marines are only 2.5 from the near ones, so a radius alone took them for
        near marines."""
        fresh = [u for u in bot.units(self.unit) if u.tag not in self.known | taken]
        close = sorted((u for u in fresh if u.distance_to(spot) < 3), key=spot.distance_to)
        picked = sorted(u.tag for u in close[:count])
        taken.update(picked)
        return picked

    def _join(self, bot: CopilotBot) -> AutoJoin | None:
        join = bot.copilot.behaviors.get("auto_join")
        return join if isinstance(join, AutoJoin) else None

    def _join_leases(self, bot: CopilotBot) -> set[int]:
        return {
            t for t, lease in bot.copilot.manager.leases.items() if lease.behavior == "auto_join"
        }

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "setup":
            kind = self.planned[len(self.trials)]
            self.trials.append(Trial(index=len(self.trials), kind=kind))
            self.known = {u.tag for u in bot.units(self.unit)}
            me = player(bot.player_id)
            await bot.client.debug_create_unit(
                [
                    (self.unit, FRONT, self.center, me),
                    (self.unit, NEAR, self.near_spot, me),
                    (self.unit, MID, self.mid_spot, me),
                    (self.unit, FAR, self.far_spot, me),
                    (self.unit, MOVED, self.moved_spot, me),
                ]
            )
            print(f"[join] fight {len(self.trials)}/{len(self.planned)}: {kind}", flush=True)
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.near:  # each group claims its own (closest first)
                taken: set[int] = set()
                trial.front = self._new_marines(bot, self.center, FRONT, taken)
                trial.moved = self._new_marines(bot, self.moved_spot, MOVED, taken)
                trial.near = self._new_marines(bot, self.near_spot, NEAR, taken)
                trial.mid = self._new_marines(bot, self.mid_spot, MID, taken)
                trial.far = self._new_marines(bot, self.far_spot, FAR, taken)
            if t - self.since >= SETTLE_S and trial.near:
                enemy = player(3 - bot.player_id)
                count = EVEN_ENEMIES if trial.kind == "even" else HOPELESS_ENEMIES
                await bot.client.debug_create_unit([(self.unit, count, self.ling_spot, enemy)])
                if self.human is not None and trial.moved:  # the retreat: one group move
                    await self.human.move(trial.moved, self.moved_to)
                self.phase, self.since = "fight", t
            return
        if self.phase == "fight":
            for e in bot.enemy_units.of_type({self.unit}):
                e.attack(self.center)  # the opponent's unit, under debug_control_enemy
            for tag in self._join_leases(bot):
                if tag not in trial.joined:
                    trial.joined.append(tag)
            join = self._join(bot)
            if join is not None:
                ours = set(trial.near) | set(trial.mid)
                trial.held = sorted(set(trial.held) | (join.held_tags & ours))
                for odds in join.odds:
                    line = f"{odds.state} {odds.ours:.0f} vs {odds.theirs:.0f}"
                    if not trial.odds or trial.odds[-1] != line:
                        trial.odds.append(line)
            if t - self.since >= JOIN_WAIT_S:
                await self._judge(bot, trial)
            return
        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < len(self.planned):
                self.phase = "setup"
            else:
                self.finished = True
                await bot.client.leave()

    async def _judge(self, bot: CopilotBot, trial: Trial) -> None:
        join = self._join(bot)
        for tag in trial.moved:
            move = join.moves.get(tag) if join is not None else None
            if move is None:
                trial.retreat.append(f"{tag}: no move noted")
                continue
            start = f"({move.start[0]:.1f}, {move.start[1]:.1f})" if move.start else "?"
            trial.retreat.append(
                f"{tag}: from {start} to ({move.to[0]:.1f}, {move.to[1]:.1f}), away {move.away}"
            )
        joined = set(trial.joined)
        counts_ok = len(trial.near) == NEAR and len(trial.mid) == MID and len(trial.moved) == MOVED
        stayed = not set(trial.far) & joined and not set(trial.moved) & joined
        if trial.kind == "even":
            fight_ok = set(trial.near) <= joined and set(trial.mid) <= joined
        else:
            fight_ok = not (set(trial.near) | set(trial.mid) | set(trial.front)) & joined
            fight_ok = fight_ok and bool(set(trial.held) & set(trial.near))
        trial.ok = counts_ok and stayed and fight_ok
        bot.telemetry.emit("trial", **asdict(trial))

        def n(group: list[int]) -> str:
            return f"{len(set(group) & joined)}/{len(group)}"

        print(
            f"[join]   {trial.kind}: near joined {n(trial.near)}, mid {n(trial.mid)}, "
            f"far {n(trial.far)}, moved away {n(trial.moved)}, held back "
            f"{len(trial.held)}; odds {', '.join(trial.odds) or 'none'}; "
            f"{'ok' if trial.ok else 'NOT OK'}",
            flush=True,
        )
        lings = ", ".join(f"({e.position.x:.1f}, {e.position.y:.1f})" for e in bot.enemy_units)
        print(f"[join]   retreat: {'; '.join(trial.retreat)}; enemy at {lings}", flush=True)
        tags = set(trial.front) | set(trial.near) | set(trial.mid) | set(trial.far)
        tags |= set(trial.moved)
        leftovers = {u.tag for u in bot.units(self.unit) if u.tag in tags}
        leftovers |= {u.tag for u in bot.enemy_units}
        if leftovers:
            await bot.client.debug_kill_unit(leftovers)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        failed = [t.index + 1 for t in self.trials if not t.ok]
        done = len(self.trials) == len(self.planned)
        verdict = "PASS" if done and not failed else f"FAIL (fights {failed or 'unfinished'})"
        return {"scenario": "join", "verdict": verdict, "trials": [asdict(t) for t in self.trials]}


def run(cfg: Config, *, trials: int, race: str | None = None, **_: object) -> int:
    race = race or "terran"
    if race not in UNIT:
        print(f"[join] --race: one of {', '.join(UNIT)}, not {race!r}", flush=True)
        return 2
    game = {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    cfg = with_overrides(cfg, {"game": game})
    scenario = JoinScenario(max(1, trials), race)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-join",
        scenario=arena(scenario),
        game_time_limit=30 + 16 * max(1, trials),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[join] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"].startswith("FAIL") else 0
