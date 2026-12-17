"""abandoned_depot: a depot whose SCV died mid-build is finished, or left where it is not safe
(Steven, 2026-12-15: "两个都修"; deviation 299; copilot/macro/auto_supply.py,
macro.auto_supply.finish_abandoned); and a barracks auto_step placed is finished the same way,
one the human placed is not (Steven, 2026-12-15: "Only the copilot's"; deviation 303;
copilot/macro/auto_step.py, macro.auto_step.finish_abandoned). Plays Terran on Simple64 against a
Zerg Computer (VeryEasy), unattended, not realtime; about 30-40 s of wall time.

Found in safe_placement's run -214603: the SCV building a depot was shot, the half-built depot
counted as on the way, so auto_supply placed no other one and nobody finished it.

Setup (debug): resources, nothing else; the copilot's assists are off but auto_supply (auto) and,
from the step trials on, auto_step (auto; wait_s 0, late_s long, so the build's barracks is made
at once). The build (written to runs/): a barracks at 0:30, nothing else. auto_supply places the
opening's depot (12/15 at the start: 3 left). Six trials, one after another:

  off       finish_abandoned off. The depot's SCV is killed (debug) once the depot is KILL_AT
            built; OFF_S later: PASS if its progress has not moved, no SCV has an order on it,
            and it is not finished (as before the change: it sits)
  on        finish_abandoned on, the same depot: PASS if an SCV gets an order on it within
            RESUME_MAX_S (abandoned_after_s plus a step or two), the copilot sent one SCV, and the
            depot is finished within ON_S
  step_off  auto_step on, its finish_abandoned off: it places the build's barracks; once KILL_AT
            built its SCV is killed; OFF_S later: PASS if the barracks was auto_step's own (its
            `placed`), its progress has not moved, no SCV has an order on it, not finished
  step_on   auto_step's finish_abandoned on, the same barracks: PASS if an SCV gets an order on
            it within RESUME_MAX_S, auto_step sent one SCV, it is finished within STEP_ON_S, and
            the resume was no new try of the step (auto_step's `made`) and no new "帮你造了"
            (the coach's helped_lines)
  human     the rig (scenarios/synthetic_human.py: the human's hand) orders a mining SCV to
            build a barracks; once KILL_AT built its SCV is killed; HUMAN_S later: PASS if it was
            not auto_step's own, no SCV has an order on it, its progress has not moved and
            auto_step sent nobody (a building the human placed is never touched)
  unsafe    finish_abandoned on. Medivacs (no weapon; 2 supply) fill the supply to LEFT left, so
            auto_supply places a second depot; once KILL_AT built, its SCV is killed and an enemy
            roach is made ROACH_FROM from it, out of its weapon's range on the depot (4 + both
            radii) but within macro.placement's reach (+ threat_margin), held there
            (debug_control_enemy; hold position whenever it moved). UNSAFE_S later: PASS if no
            SCV was sent to the shell, and a new depot was placed (the shell is not on the way,
            and 3 left wants one) out of the roach's reach
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.macro.auto_step import AutoStep
from copilot.macro.auto_supply import AutoSupply
from copilot.runner import RUNS_DIR, run_copilot_game, write_json
from copilot.snapshot import Point
from scenarios.cancel_refunds import ASSISTS_OFF
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

DEPOTS = {UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}
RAXES = {UnitTypeId.BARRACKS}
DEPOT_HALF = 1.0  # a depot is 2 x 2
KILL_AT = 0.25  # the builder dies once the building is this far built
OFF_S = 10.0  # game seconds the building sits with finish_abandoned off
RESUME_MAX_S = 6.0  # on: an SCV's order on it within this (abandoned_after_s 3, then a step)
ON_S = 35.0  # on: the depot finished within this (the rest of 21 s of building, and the walk)
STEP_ON_S = 50.0  # step_on: the barracks finished within this (the rest of 46 s, and the walk)
HUMAN_S = 10.0  # human: game seconds its barracks sits with nobody sent
UNSAFE_S = 25.0  # unsafe: the new depot's walk and a good part of its building
WAIT_DEPOT_S = 25.0  # a trial's depot placed and KILL_AT built within this, or the trial fails
WAIT_RAX_S = 40.0  # a barracks: the spot, the walk and 25 % of 46 s
STILL = 0.01  # off: its progress moved less than this
LEFT = 2  # unsafe: supply left after the fillers (the opening wants a depot at 3)
FILLERS_BACK = 5.0  # the fillers behind the command center
HUMAN_RAX_OUT = 8.0  # the human's barracks: near this far from the start toward the middle
SHOOTER = UnitTypeId.ROACH
ROACH_FROM = 6.5  # from the shell's center: out of 4 + 0.625 + 1, within 4 + 0.625 + 2 + 1
ROACH_FROM_START = 9.0  # out of the command center's reach (4 + both radii: 7.4) and the miners'
LEVEL_GAP = 0.5  # terrain z within this of the start location's: the main's level
DRIFT_MAX = 0.75  # the roach this far off its spot: it walks back
MOVED = 0.05  # the roach moved this much since the last step: hold position again
END_S = 300.0
ORDER = ("off", "on", "step_off", "step_on", "human", "unsafe")
STEP_MODES = ("step_off", "step_on", "human")  # a barracks; auto_step's numbers


@dataclass
class Trial:
    mode: str  # one of ORDER
    building: int | None = None  # its tag (a depot, or a barracks in the step trials)
    kind: str = "SUPPLYDEPOT"
    spot: Point | None = None
    own: bool | None = None  # step trials: in auto_step's `placed` when its SCV was killed
    killed_at: float | None = None  # game seconds since the game began
    progress_killed: float | None = None
    progress_end: float | None = None
    scvs_on_it: list[int] = field(default_factory=list)  # SCVs seen with an order on it
    first_order_s: float | None = None  # since the trial began: an SCV's first order on it
    orders_seen: list[str] = field(default_factory=list)  # that SCV's orders (ability names)
    finished_s: float | None = None  # since the trial began
    sent: int = 0  # SCVs the copilot sent to finish a building in the trial (Finisher.resumes)
    made: int = 0  # step trials: auto_step's orders for build steps during the trial
    helped_lines: int = 0  # step trials: the coach's "帮你造了" lines during the trial
    human_order: dict[str, Any] | None = None  # human: the rig's build order
    fillers: list[str] = field(default_factory=list)
    roach: Point | None = None
    roach_from: float | None = None
    roach_seen: bool = False  # in the copilot's snapshot (a visible enemy) after it was made
    roach_drift: float | None = None
    new_depots: list[dict[str, Any]] = field(default_factory=list)  # placed after the kill
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    reach: float | None = None  # unsafe: the roach's reach on a depot's center (the copilot's)
    trials: list[Trial] = field(default_factory=list)
    ok: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def build_file() -> str:
    """The build: a barracks at 0:30 and nothing else (no step at the start supply, so the
    opening's depot does not wait for its minerals: Z46)."""
    path = RUNS_DIR / "abandoned-depot-build-terran.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "name: abandoned_depot test (terran)",
        "key: abandoneddepottest",
        "race: terran",
        "steps:",
        '  - { time: "0:30", item: BARRACKS, say: 兵营 }',
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


class AbandonedDepotScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.phase = "start"
        self.since = 0.0
        self.trial: Trial | None = None
        self._sent_before = 0
        self._made_before = 0
        self._helped_before = 0
        self._before: set[int] = set()  # depot tags standing when the trial's kill came
        self._roach_at: Point | None = None
        self._roach_last: Point | None = None
        self._human_spot: Point | None = None  # where the rig's SCV builds its barracks
        self.human: SyntheticHuman | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="abandoned_depot")
        self.human = SyntheticHuman(bot)

    def supply(self, bot: CopilotBot) -> AutoSupply:
        s = bot.copilot.behaviors["auto_supply"]
        assert isinstance(s, AutoSupply)
        return s

    def step(self, bot: CopilotBot) -> AutoStep:
        s = bot.copilot.behaviors["auto_step"]
        assert isinstance(s, AutoStep)
        return s

    def finish(self, bot: CopilotBot, on: bool) -> None:
        s = self.supply(bot)
        s.supply = s.supply.model_copy(update={"finish_abandoned": on})

    def step_finish(self, bot: CopilotBot, on: bool) -> None:
        s = self.step(bot)
        s.step_cfg = s.step_cfg.model_copy(update={"finish_abandoned": on})

    def resumes(self, bot: CopilotBot, mode: str) -> int:
        """SCVs sent to finish a building so far: auto_step's in its trials, auto_supply's else."""
        if mode in STEP_MODES:
            return self.step(bot).finisher.resumes
        return self.supply(bot).resumes

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        self._hold(bot)
        trial = self.trial
        if self.phase == "start":
            await bot.client.debug_all_resources()
            await bot.client.debug_control_enemy()
            self.finish(bot, False)
            self._open(bot, "off")
        elif self.phase == "wait":  # the trial's building placed and KILL_AT built: kill its SCV
            assert trial is not None
            wait = WAIT_RAX_S if trial.mode in STEP_MODES else WAIT_DEPOT_S
            if await self._kill(bot, trial):
                self.phase, self.since = "run", t
            elif t - self.since > wait:
                trial.notes.append("no building to kill the builder of")
                await self._end(bot)
                return
        elif self.phase == "run":
            assert trial is not None
            self._watch(bot, trial, t - self.since)
            if self._over(trial, t - self.since):
                self._close(bot, trial)
                if not await self._after(bot, trial):
                    return
        if t >= END_S and not self.finished:
            self.results.notes.append("out of time")
            await self._end(bot)

    def _close(self, bot: CopilotBot, trial: Trial) -> None:
        trial.sent = self.resumes(bot, trial.mode) - self._sent_before
        if trial.mode in STEP_MODES:
            trial.made = self.step(bot).made - self._made_before
            trial.helped_lines = bot.copilot.coach.helped_lines - self._helped_before

    async def _after(self, bot: CopilotBot, trial: Trial) -> bool:
        """The next trial; False once the last one ended (the game is left)."""
        if trial.mode == "off":  # the same depot, now finished
            self.finish(bot, True)
            self._next(bot, "on", trial)
        elif trial.mode == "on":  # auto_step places its barracks
            self.step_finish(bot, False)
            bot.copilot.switches.set_mode("auto_step", "auto")
            self._open(bot, "step_off")
        elif trial.mode == "step_off":  # the same barracks, now finished
            self.step_finish(bot, True)
            self._next(bot, "step_on", trial)
        elif trial.mode == "step_on":
            await self._open_human(bot)
        elif trial.mode == "human":
            await self._open_unsafe(bot)
        else:
            await self._end(bot)
            return False
        return True

    def _begin(self, bot: CopilotBot, trial: Trial) -> None:
        self.trial = trial
        self.results.trials.append(trial)
        self._sent_before = self.resumes(bot, trial.mode)
        self._made_before = self.step(bot).made
        self._helped_before = bot.copilot.coach.helped_lines

    def _open(self, bot: CopilotBot, mode: str) -> None:
        kind = "BARRACKS" if mode in STEP_MODES else "SUPPLYDEPOT"
        self._begin(bot, Trial(mode, kind=kind))
        self.phase, self.since = "wait", bot.time

    def _next(self, bot: CopilotBot, mode: str, last: Trial) -> None:
        """The next trial on the same building, from now."""
        trial = Trial(
            mode,
            building=last.building,
            kind=last.kind,
            spot=last.spot,
            own=last.own,
            progress_killed=last.progress_end,
        )
        self._begin(bot, trial)
        self.phase, self.since = "run", bot.time

    async def _open_human(self, bot: CopilotBot) -> None:
        """The rig's SCV (the human's hand) builds a barracks near the main."""
        self._open(bot, "human")
        trial = self.trial
        assert trial is not None and self.human is not None
        start = bot.start_location
        near = Point2(start.towards(bot.game_info.map_center, HUMAN_RAX_OUT))
        at = await bot.find_placement(UnitTypeId.BARRACKS, near=near, max_distance=14)
        miners = [w for w in bot.workers if w.is_gathering and not w.is_carrying_resource]
        if at is None or not miners:
            trial.notes.append(f"no spot ({at}) or no miner ({len(miners)}) for the human")
            return
        scv = min(miners, key=lambda w: w.distance_to(at))
        self._human_spot = (at.x, at.y)
        await self.human.order([scv.tag], AbilityId.TERRANBUILD_BARRACKS, at)
        trial.human_order = {
            "scv": scv.tag,
            "spot": (round(at.x, 1), round(at.y, 1)),
            "result": self.human.last_result,
        }

    async def _open_unsafe(self, bot: CopilotBot) -> None:
        """Medivacs fill the supply to LEFT left: auto_supply places another depot."""
        self._open(bot, "unsafe")
        trial = self.trial
        assert trial is not None
        fill = max(0, int(bot.supply_left) - LEFT)
        start = bot.start_location
        toward = bot.game_info.map_center
        back = Point2(start.towards(toward, -FILLERS_BACK))
        made = [(UnitTypeId.MEDIVAC, fill // 2), (UnitTypeId.SCV, fill % 2)]
        made = [(kind, n) for kind, n in made if n]
        trial.fillers = [f"{n} {kind.name}" for kind, n in made]
        if made:
            me = player(bot.player_id)
            spot = find_pathable(bot, back)
            await bot.client.debug_create_unit([(kind, n, spot, me) for kind, n in made])

    def _building(self, bot: CopilotBot, trial: Trial) -> Unit | None:
        if trial.building is None:
            return None
        return bot.structures.find_by_tag(trial.building)

    def _candidates(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        """The trial's building being built, one not in an earlier trial: a depot; auto_step's
        own barracks (step_off); the barracks at the rig's spot (human)."""
        done = {x.building for x in self.results.trials if x is not trial and x.building}
        types = RAXES if trial.mode in STEP_MODES else DEPOTS
        building = [
            s for s in bot.structures if s.type_id in types and not s.is_ready and s.tag not in done
        ]
        if trial.mode == "step_off":
            placed = self.step(bot).placed
            building = [s for s in building if s.tag in placed]
        elif trial.mode == "human":
            at = self._human_spot
            building = [
                s for s in building if at is not None and s.position.distance_to(Point2(at)) < 1.0
            ]
        return building

    async def _kill(self, bot: CopilotBot, trial: Trial) -> bool:
        """A building of the trial (`_candidates`), KILL_AT built: its SCV dies (and for unsafe,
        the roach comes). False while there is none yet."""
        ready = [s for s in self._candidates(bot, trial) if s.build_progress >= KILL_AT]
        if not ready:
            return False
        d = ready[0]
        builders = [
            w for w in bot.units(UnitTypeId.SCV) if w.is_constructing_scv and self._on(w, d)
        ]
        if not builders:
            return False
        await bot.client.debug_kill_unit([w.tag for w in builders])
        trial.building, trial.spot = d.tag, (d.position.x, d.position.y)
        trial.killed_at, trial.progress_killed = round(bot.time, 1), round(d.build_progress, 3)
        if trial.mode in STEP_MODES:
            trial.own = d.tag in self.step(bot).placed
        self._before = {s.tag for s in bot.structures if s.type_id in DEPOTS}
        if trial.mode == "unsafe":
            await self._roach(bot, trial, d)
        return True

    @staticmethod
    def _on(worker: Unit, building: Unit) -> bool:
        """The worker's order is on this building: its tag, or a point at its spot. A plain
        move is not: no resume is one, and the game gives them on its own (2026-12-16 lean: the
        step trial's SCV, idle next to the unsafe trial's shell, had a MOVE to it 0.4 s in with
        no lease or command from the copilot, most likely pushed off the shell's spot, and
        failed "nobody sent")."""
        for o in worker.orders:
            if o.ability.id == AbilityId.MOVE:
                continue
            target = o.target
            if target == building.tag:
                return True
            if isinstance(target, Point2) and target.distance_to(building.position) < 1.0:
                return True
        return False

    async def _roach(self, bot: CopilotBot, trial: Trial, d: Unit) -> None:
        """An enemy roach ROACH_FROM from the shell (a little nearer or farther if need be), at
        the main's level, at least ROACH_FROM_START from the start location (out of the command
        center's reach and the mineral line's): the way out from the start first, then turning
        each way around the shell."""
        start = bot.start_location
        level = bot.get_terrain_z_height(start)
        out = math.atan2(d.position.y - start.y, d.position.x - start.x)
        spot = None
        turns = [0, *(k * s for k in range(1, 12) for s in (1, -1)), 12]  # 24 directions
        for r in (ROACH_FROM, ROACH_FROM - 0.2, ROACH_FROM + 0.3):
            for k in turns:
                a = out + k * math.pi / 12
                p = Point2((d.position.x + r * math.cos(a), d.position.y + r * math.sin(a)))
                if (
                    bot.in_pathing_grid(p)
                    and abs(bot.get_terrain_z_height(p) - level) <= LEVEL_GAP
                    and p.distance_to(start) >= ROACH_FROM_START
                ):
                    spot = p
                    break
            if spot is not None:
                break
        if spot is None:
            trial.notes.append(f"no spot for the roach at the main's level (start {start})")
            return
        self._roach_at = (spot.x, spot.y)
        trial.roach = (round(spot.x, 2), round(spot.y, 2))
        trial.roach_from = round(spot.distance_to(d.position), 2)
        await bot.client.debug_create_unit([(SHOOTER, 1, spot, player(3 - bot.player_id))])
        placement = bot.copilot.danger.cfg
        # the copilot's reach on a depot's center: the roach's range, its radius, the margin and
        # the depot's half (the game data's range and radius: 4, 0.625)
        self.results.reach = 4.0 + 0.625 + placement.threat_margin + DEPOT_HALF

    def _hold(self, bot: CopilotBot) -> None:
        """Each step: the roach on hold position at its spot (as safe_placement's: the Computer
        orders it too, and an enemy's orders are not in the observation)."""
        at = self._roach_at
        if at is None:
            return
        for e in bot.enemy_units(SHOOTER):
            here = (e.position.x, e.position.y)
            drift = math.dist(here, at)
            if self.trial is not None:
                self.trial.roach_drift = round(max(self.trial.roach_drift or 0.0, drift), 2)
            moved = self._roach_last is None or math.dist(here, self._roach_last) > MOVED
            self._roach_last = here
            if drift > DRIFT_MAX:
                e.move(Point2(at))  # the opponent's unit, under debug_control_enemy
                e.hold_position(queue=True)
            elif moved:
                e.hold_position()  # the opponent's unit, under debug_control_enemy

    def _watch(self, bot: CopilotBot, trial: Trial, dt: float) -> None:
        d = self._building(bot, trial)
        if d is not None:
            trial.progress_end = round(d.build_progress, 3)
            if d.is_ready and trial.finished_s is None:
                trial.finished_s = round(dt, 1)
        for w in bot.units(UnitTypeId.SCV):
            if d is not None and self._on(w, d):
                if w.tag not in trial.scvs_on_it:
                    trial.scvs_on_it.append(w.tag)
                if trial.first_order_s is None:
                    trial.first_order_s = round(dt, 1)
                    trial.orders_seen = [o.ability.id.name for o in w.orders]
        snap = bot.copilot.last_snapshot
        if snap is not None and any(e.type_name == SHOOTER.name for e in snap.enemies):
            trial.roach_seen = True
        if trial.mode != "unsafe":
            return
        known = {x["tag"] for x in trial.new_depots}
        for s in bot.structures:
            if s.type_id not in DEPOTS or s.tag in self._before or s.tag in known:
                continue
            spot = (round(s.position.x, 1), round(s.position.y, 1))
            far = math.dist(spot, self._roach_at) if self._roach_at is not None else None
            reach = self.results.reach
            trial.new_depots.append(
                {
                    "tag": s.tag,
                    "t": round(dt, 1),
                    "spot": spot,
                    "from_roach": round(far, 2) if far is not None else None,
                    "out_of_reach": far is not None and reach is not None and far > reach,
                }
            )

    def _over(self, trial: Trial, dt: float) -> bool:
        if trial.mode in ("off", "step_off"):
            return dt >= OFF_S
        if trial.mode == "on":
            return trial.finished_s is not None or dt >= ON_S
        if trial.mode == "step_on":
            return trial.finished_s is not None or dt >= STEP_ON_S
        if trial.mode == "human":
            return dt >= HUMAN_S
        return dt >= UNSAFE_S

    async def _end(self, bot: CopilotBot) -> None:
        self._finish()
        await bot.client.leave()

    @staticmethod
    def _sits(trial: Trial) -> bool:
        """Its SCV killed, it has not moved since, nobody has an order on it, not finished."""
        moved = (trial.progress_end or 0.0) - (trial.progress_killed or 0.0)
        return (
            trial.building is not None
            and moved < STILL
            and trial.finished_s is None
            and not trial.scvs_on_it
        )

    def _finish(self) -> None:
        r = self.results
        by = {x.mode: x for x in r.trials}
        if all(m in by for m in ORDER):
            off, on, unsafe = by["off"], by["on"], by["unsafe"]
            step_off, step_on, human = by["step_off"], by["step_on"], by["human"]
            r.ok = {
                "off_sits": self._sits(off),
                "off_nobody_sent": off.sent == 0,
                "on_resumed": on.first_order_s is not None and on.first_order_s <= RESUME_MAX_S,
                "on_one_scv": on.sent == 1 and len(on.scvs_on_it) == 1,
                "on_finished": on.finished_s is not None,
                "step_off_own": step_off.own is True,
                "step_off_sits": self._sits(step_off),
                "step_off_nobody_sent": step_off.sent == 0,
                "step_on_resumed": step_on.first_order_s is not None
                and step_on.first_order_s <= RESUME_MAX_S,
                "step_on_one_scv": step_on.sent == 1 and len(step_on.scvs_on_it) == 1,
                "step_on_finished": step_on.finished_s is not None,
                "step_on_no_new_try": step_on.made == 0,
                "step_on_said_nothing": step_on.helped_lines == 0,
                "human_not_own": human.building is not None and human.own is False,
                "human_left": self._sits(human) and human.sent == 0,
                "unsafe_roach_seen": unsafe.roach_seen,
                "unsafe_nobody_sent": unsafe.building is not None
                and not unsafe.scvs_on_it
                and unsafe.sent == 0,
                "unsafe_new_depot": bool(unsafe.new_depots)
                and all(x["out_of_reach"] for x in unsafe.new_depots),
            }
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = bool(r.ok) and all(r.ok.values())
        return {"scenario": "abandoned_depot", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
        "coach": {"build": build_file()},
        "macro": {
            **ASSISTS_OFF["macro"],
            "auto_supply": {"mode": "auto"},
            "auto_cancel": {"mode": "off"},
            # off until the step trials (the scenario switches it on); then the build's barracks
            # at once, however long it has been due
            "auto_step": {"mode": "off", "wait_s": 0.0, "late_s": 900.0},
        },
    }
    scenario = AbandonedDepotScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-abandoned_depot",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[abandoned_depot] result")
    for x in results["trials"]:
        print(
            f"  {x['mode']}: {x['kind']} {x['building']} at {x['spot']} (own {x['own']}), killed "
            f"at {x['killed_at']} ({x['progress_killed']} built), now {x['progress_end']}; SCVs "
            f"on it {x['scvs_on_it']} (first order {x['first_order_s']} s: {x['orders_seen']}), "
            f"copilot sent {x['sent']}, finished {x['finished_s']} s, steps made {x['made']}, "
            f"helped lines {x['helped_lines']} {x['notes'] or ''}"
        )
        if x["human_order"]:
            print(f"    human order {x['human_order']}")
        if x["mode"] == "unsafe":
            print(
                f"    roach {x['roach']} ({x['roach_from']} from the shell, seen "
                f"{x['roach_seen']}, drift {x['roach_drift']}), fillers {x['fillers']}, reach "
                f"{results['reach']}"
            )
            for d in x["new_depots"]:
                print(f"    new depot {d}")
    print(f"  checks {results['ok']}")
    print(f"  verdict: {results['verdict']}  notes {results['notes']}")
    print(f"  game_error: {results['game_error']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
