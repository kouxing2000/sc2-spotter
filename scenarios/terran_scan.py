"""terran_scan: a burrowed widow mine no one detects fires on our marines; the orbital scans it
and the marines shoot it (auto_scan, deviation 181). Plays Terran on Simple64, unattended,
without realtime; about a minute of wall time.

Why a widow mine (run 2026-11-26): the first rig used a dark templar, and the game refused
every command to it (attack on a marine or to a point: a bare Error), so the computer walked it
away unseen. A cloaked enemy cannot be commanded by the rig; a widow mine is ordered to burrow
while it is still seen, then sits cloaked and fires by itself.

Setup (debug): an orbital command at the natural with energy for scans. Each trial: a widow
mine (the opponent's, under debug_control_enemy) spawns MINE_GAP from the map center and is
ordered to burrow (a supply depot of ours DEPOT_GAP beyond gives the rig vision; a widow mine
does not attack buildings); ARM_S after it burrowed, MARINES marines spawn APPROACH_GAP from it,
out of its reach and theirs, on hold position, and the synthetic human walks them onto it:
moving units do not shoot, so the mine fires first, then they shoot it where they stop. The
computer pulled its mine up as our marines showed (the Terran rig's old arena left it no base)
and it never fired, re-burrowed or not, Zerg or Terran computer (runs 2026-11-26): so the rig
keeps ordering it down, and when no hit came FIRE_WAIT_S after they set off, the rig takes
RIG_HIT life off the marine nearest the mine (`debug_hit` in the trial). auto_scan must scan
for that hit as for the mine's: a hit beside a hidden (burrowed) enemy, or damage nothing seen
explains.
(Burrowing next to the marines, it was not cloaked yet and they shot it. Spawned at the center,
3 from it, on hold, the six marines killed it in every first trial before it fired: the lean
run, one trial, failed each time, 2026-11-26.) A trial ends TRIAL_S after the marines set off,
or when the marines or the mine are dead.
  on    auto_scan on auto: a scan (SCANNERSWEEP_SCAN) must go down within SCAN_SLACK_S of the
        first hit; the marines then kill the mine
  off   auto_scan off (--compare): the control; the mine is never shown
Recorded: the dark templar finding above stays in the notes; what the raw observation says of
the burrowed mine (its cloak state: the snapshot's `cloaked` reads CloakState Cloaked = 1),
why auto_scan scanned (cloaked or unseen), the scan's effect radius in the game data (config
scan_radius 13, unverified).
Rule 3: the game's own list of the orbital's abilities has SCANNERSWEEP_SCAN (399).
Checks: scanned_after_hit (every on trial the mine hit in, within SCAN_SLACK_S; at least
one), no_scan_without_hit, no_scan_off (--compare), ability_listed, no_refusal.
Not a check, recorded: whether the mine died, on and off. The rig cannot show what the scan
saves: our marines target a debug-spawned enemy widow mine burrowed or not (its raw CloakState
reads NotCloaked 3, or 0; their raw orders name it, its life drops), so it dies with or without
the scan, and in some trials before it fires. The one unit that read Cloaked (1), a dark
templar, takes no command from the rig. The cloaked path is unit-tested (tests/
test_race_terran_skills.py); the value is left to a real game (docs/manual-test.md). Value rows:
the share of trials the mine died, the marines alive.

A spec of scenarios/trials.py's rig (the code audit, 2026-11-26), in the arena: the setup spawns
the mine; the settle is its burrow, the marines' spawn, hold and walk (a mine that does not
burrow, or marines that do not show: the trial is given up); the run is the fight.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import (
    ENERGY,
    LIFE,
    HitWatch,
    acquires,
    available,
    effect_radius,
    find_pathable,
    mean,
    refusals,
    spawn,
    spawn_spot,
)
from scenarios.terran_rig import TerranSpec, natural
from scenarios.trials import Trial, TrialRig, alternating, failed, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_scan"
MOST = 3  # trials a side
MARINES = 6
MINE_GAP = 3.0  # within a widow mine's reach (5) of the marines
TRIAL_S = 12.0
SCAN_SLACK_S = 3.0
SETTLE_S = 1.5
BURROW_WAIT_S = 6.0
# burrowed this long before the marines come: with 2 s the marines shot it in one trial of
# three before it fired (still burrowing; run 2026-11-26)
ARM_S = 5.0
DEPOT_GAP = 4.0  # the vision depot, this far beyond the mine
APPROACH_GAP = 9.0  # the marines spawn this far from the mine: beyond its reach (5) and theirs
FIRE_WAIT_S = 5.0  # no hit from the mine this long after they set off: the rig's own hit
RIG_HIT = 25.0  # life the rig's hit takes from the marine nearest the mine (min_damage is 20)
SCAN = AbilityId.SCANNERSWEEP_SCAN.value
MINE, MINE_BURROWED = UnitTypeId.WIDOWMINE, UnitTypeId.WIDOWMINEBURROWED
DT_NOTE = (
    "a dark templar (first rig): in the raw observation with CloakState 1, but every command "
    "to it refused with Error, so the computer walked it away"
)


@dataclass
class ScanTrial(Trial):
    marines: list[int] = field(default_factory=list)
    mine: int | None = None
    burrowed_s: float | None = None
    first_hit_s: float | None = None  # after the marines set off
    scan_after_hit_s: float | None = None
    scans: int = 0
    mine_killed: bool = False
    survivors: int | None = None
    mine_cloak_states: list[int] = field(default_factory=list)  # raw CloakState, burrowed
    burrow_cloak_states: list[int] = field(default_factory=list)  # the same, while it burrows
    mine_life: list[float] = field(default_factory=list)  # each time it changed, in the fight
    marines_on_mine: int = 0  # steps a marine's raw order targeted the mine
    mine_steps_in_observation: int = 0  # burrowed
    closest: float | None = None  # the nearest a marine came to the mine's spot, in the fight
    spawn_gap: float | None = None  # the marines' spawn from the mine's spot
    # the enemy units within 8 of the mine's spot, each second of the fight: (s, type, raw
    # CloakState, distance); and where the mine was when the marines came
    seen_near: list[tuple[float, str, int, float]] = field(default_factory=list)
    mine_at_spawn: float | None = None  # the mine's distance from its spot then
    reburrows: int = 0  # steps the rig ordered its mine back down
    debug_hit: bool = False  # the mine did not fire in FIRE_WAIT_S: the rig hit a marine


@dataclass
class Results:
    ability_listed: bool | None = None
    why: dict[str, int] = field(default_factory=dict)
    scan_effects: dict[str, float] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=lambda: [DT_NOTE])


class ScanSpec(TerranSpec):
    name = "terran_scan"
    behavior = SKILL
    trial_type = ScanTrial

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = alternating(trials, compare, "", MOST)
        self.r = Results()
        self.orbital: int | None = None
        self.orbital_spawned = False
        self.mine_spot: Point2 | None = None
        self.approach: Point2 | None = None  # where the marines spawn
        self.watch = HitWatch()
        self.base_scans = 0
        self.dead: set[int] = set()  # every unit seen dying (the raw dead_units)
        self.step = ""  # the settle's: burrow, settle, fight (the run)
        self.step_since = 0.0
        self.ours: list[Unit] = []
        self.mine_dead = False

    def game_limit_s(self) -> int:
        return int(20 + (TRIAL_S + BURROW_WAIT_S + 4) * len(self.plan) + 10)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        assert rig.center is not None
        self.mine_spot = spawn_spot(bot, rig.center, MINE_GAP)
        self.approach = find_pathable(bot, self.mine_spot.towards(rig.center, APPROACH_GAP))
        self.r.scan_effects = effect_radius(bot, "scan")
        # vision of the mine's spot for the rig, which a widow mine does not attack (a
        # building); the map is not left shown for that (the arena shows it for one step only)
        await spawn(bot, UnitTypeId.SUPPLYDEPOT, spawn_spot(bot, self.mine_spot, DEPOT_GAP))

    def _scans(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "scans", 0))

    def observe(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.dead |= set(bot.state.dead_units)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        if not self.orbital_spawned:  # on the clear field: the clear kills all ours but a depot
            await spawn(bot, UnitTypeId.ORBITALCOMMAND, natural(bot))
            self.orbital_spawned = True
            return False
        found = bot.structures(UnitTypeId.ORBITALCOMMAND)
        if not found or bot.time <= 2.0:
            return False
        self.orbital = found.first.tag
        abilities = await available(bot, [self.orbital])
        self.r.ability_listed = SCAN in abilities.get(self.orbital, [])
        return True

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert self.orbital is not None and self.mine_spot is not None
        await bot.client.debug_set_unit_value([self.orbital], ENERGY, 200)
        # the mine burrows before any marine is near: while it burrows it is not cloaked (raw
        # CloakState 3) and held marines shot it within 1.3 s (run 2026-11-26). The depot
        # (on_start) gives the rig vision to order it.
        await spawn(bot, MINE, self.mine_spot, 1, own=False)
        self.step, self.step_since = "burrow", bot.time

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.step == "fight"

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, ScanTrial)
        now = bot.time
        self.ours = [u for u in bot.units if u.tag in trial.marines]
        if self.step == "burrow":
            await self._burrow(rig, bot, trial, now)
            return
        # the computer unburrows its mine and walks it off once our marines show (run
        # 2026-11-26: mobile at the spot, then 6 away): the rig keeps it burrowed, as
        # terran_siege keeps ordering its roaches
        for m in bot.enemy_units(MINE):
            if m.tag == trial.mine:
                m(AbilityId.BURROWDOWN_WIDOWMINE)
                trial.reburrows += 1
        if t < 0:
            await self._settle(rig, bot, trial, now)
        else:
            await self._fight(rig, bot, trial, now, t)

    async def _burrow(self, rig: TrialRig, bot: CopilotBot, trial: ScanTrial, now: float) -> None:
        assert self.approach is not None and self.mine_spot is not None
        for m in bot.enemy_units(MINE):
            trial.mine = m.tag
            m(AbilityId.BURROWDOWN_WIDOWMINE)
        burrowed = [m for m in bot.enemy_units(MINE_BURROWED) if m.tag == trial.mine]
        for m in burrowed:
            if int(m._proto.cloak) not in trial.burrow_cloak_states:
                trial.burrow_cloak_states.append(int(m._proto.cloak))
        if burrowed and now - self.step_since > ARM_S:
            trial.burrowed_s = round(now - self.step_since, 2)
            trial.spawn_gap = round(self.approach.distance_to(self.mine_spot), 2)
            trial.mine_at_spawn = round(burrowed[0].distance_to(self.mine_spot), 2)
            await spawn(bot, UnitTypeId.MARINE, self.approach, MARINES)
            self.step, self.step_since = "settle", now
        elif now - self.step_since > BURROW_WAIT_S:
            self.r.notes.append(f"trial {trial.index}: the mine did not burrow and cloak")
            rig.abort(trial)

    async def _settle(self, rig: TrialRig, bot: CopilotBot, trial: ScanTrial, now: float) -> None:
        assert self.approach is not None and self.mine_spot is not None
        assert rig.human is not None
        approach = self.approach
        near = [u for u in bot.units(UnitTypeId.MARINE) if u.distance_to(approach) < 6]
        if len(near) >= MARINES and not trial.marines:
            trial.marines = [u.tag for u in near]
            await rig.human.order(trial.marines, AbilityId.HOLDPOSITION)  # nothing in range
            self.step_since = now
        elif trial.marines and now - self.step_since > 0.5:  # held: now walk them onto the mine
            await rig.human.move(trial.marines, self.mine_spot)
            self.watch = HitWatch()
            self.watch.observe(self.ours, now)
            self.base_scans = self._scans(bot)
            self.step = "fight"
        elif now - self.step_since > SETTLE_S + 2:
            self.r.notes.append(f"trial {trial.index}: the marines did not show")
            rig.abort(trial)

    async def _fight(
        self, rig: TrialRig, bot: CopilotBot, trial: ScanTrial, now: float, t: float
    ) -> None:
        assert self.mine_spot is not None
        ours = self.ours
        for m in bot.enemy_units(MINE_BURROWED):
            if m.tag == trial.mine:
                trial.mine_steps_in_observation += 1
                life = round(float(m.health), 1)
                if not trial.mine_life or trial.mine_life[-1] != life:
                    trial.mine_life.append(life)
                if int(m._proto.cloak) not in trial.mine_cloak_states:
                    trial.mine_cloak_states.append(int(m._proto.cloak))
        if any(o.target_unit_tag == trial.mine for u in ours for o in u._proto.orders):
            trial.marines_on_mine += 1
        if self.watch.first_hit is None and not trial.debug_hit and ours and t > FIRE_WAIT_S:
            spot = self.mine_spot
            hit = min(ours, key=lambda u: u.distance_to(spot))  # the rig's hit
            left = max(1.0, float(hit.health) - RIG_HIT)
            await bot.client.debug_set_unit_value([hit.tag], LIFE, left)
            trial.debug_hit = True
        self.watch.observe(ours, now)
        gaps = [u.distance_to(self.mine_spot) for u in ours]
        second = round(t)
        if not trial.seen_near or trial.seen_near[-1][0] < second:
            for e in (*bot.enemy_units, *bot.enemy_structures):
                gap = e.distance_to(self.mine_spot)
                if gap <= 8:
                    trial.seen_near.append(
                        (float(second), e.type_id.name, int(e._proto.cloak), round(gap, 1))
                    )
        if gaps and (trial.closest is None or min(gaps) < trial.closest):
            trial.closest = round(min(gaps), 2)
        if self.watch.first_hit is not None and trial.first_hit_s is None:
            trial.first_hit_s = round(self.watch.first_hit - rig.since, 2)
        scans = self._scans(bot) - self.base_scans
        if scans > trial.scans:
            if trial.scans == 0 and self.watch.first_hit is not None:
                trial.scan_after_hit_s = round(now - self.watch.first_hit, 2)
            trial.scans = scans
        self.mine_dead = trial.mine is not None and trial.mine in self.dead
        trial.mine_killed = trial.mine_killed or self.mine_dead

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return not self.ours or self.mine_dead or t > TRIAL_S

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, ScanTrial)
        trial.survivors = len(self.ours)
        return {"mine_killed": float(trial.mine_killed), "survivors": float(trial.survivors)}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        tags = [u.tag for u in bot.units(UnitTypeId.MARINE)] + [u.tag for u in bot.enemy_units]
        tags += [x.mine for x in self.trials(rig) if x.mine is not None and x.mine not in self.dead]
        if tags:
            await bot.client.debug_kill_unit(list(set(tags)))

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.why = dict(getattr(behavior, "found", {}))  # auto_scan's scans asked for, by why
        r.refusals = refusals(bot, SKILL)
        on, off = self.trials(rig, True), self.trials(rig, False)
        hit = [x for x in on if x.first_hit_s is not None]
        r.checks = {
            # every on trial the mine hit in scanned at once (some trials it never fires: the
            # marines shoot it first, module docstring); at least one did
            "scanned_after_hit": bool(hit)
            and all(
                x.scan_after_hit_s is not None and x.scan_after_hit_s <= SCAN_SLACK_S for x in hit
            ),
            "no_scan_without_hit": all(x.scans == 0 for x in on if x.first_hit_s is None),
            "ability_listed": bool(r.ability_listed),
            "no_refusal": not r.refusals,
            "acquired": acquires(bot, SKILL) >= len(hit),
        }
        if off:
            r.checks["no_scan_off"] = all(x.scans == 0 for x in off)
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_scan_results", **asdict(r), trials=trials)

    @staticmethod
    def trials(rig: TrialRig, on: bool | None = None) -> list[ScanTrial]:
        """Every trial, the given-up ones too (as the checks always counted them)."""
        return [t for t in rig.trials if isinstance(t, ScanTrial) and (on is None or t.on == on)]

    def killed(self, rig: TrialRig, on: bool) -> float | None:
        return mean([int(x.mine_killed) for x in self.trials(rig, on)])

    def gain(self, rig: TrialRig) -> float | None:
        a, b = self.killed(rig, True), self.killed(rig, False)
        return None if a is None or b is None else round(a - b, 2)

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "mine_killed_on": self.killed(rig, True),
            "mine_killed_off": self.killed(rig, False),
            "gain": self.gain(rig),  # how much more often the mine dies with the scan
            "survivors_on": mean([x.survivors or 0 for x in self.trials(rig, True)]),
            "survivors_off": mean([x.survivors or 0 for x in self.trials(rig, False)]),
            "marines": MARINES,
            **asdict(self.r),
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        mine = f"a burrowed widow mine on {MARINES} marines"
        return [
            rig.row(f"share of trials the mine died ({mine})", "mine_killed", "higher"),
            rig.row(f"marines alive of {MARINES} ({mine})", "survivors", "higher"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> ScanSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return ScanSpec(trials, compare)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
