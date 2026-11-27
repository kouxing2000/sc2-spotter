"""kite_amove: do kite's commands echo when the units are under the player's attack-move?
(Steven, 2026-11-24: "can you check the kite, is it a bug"; simtest: 59 kite attacks on
roaches, by marines and hellions, never echoed.)

One game, unattended, not realtime. Each trial: six marines, then three roaches. Variants:

  idle   near the map center; the roaches spawn GAP away and attack-move at the marines (the
         opponent's units, under debug_control_enemy, re-sent every RETARGET_LOOPS); the
         marines stand where they spawned (no player command)
  amove  the same, and the synthetic human attack-moves the marines once, to a point past the
         roaches, when the roaches appear (a group order of 6: the lease keeps running)
  cliff  the marines below a cliff of the enemy's main, the roaches on top CLIFF_GAP away,
         holding position and shooting down. We have no vision up there: the roaches are in
         the observation (display Visible) but their spot is not (the visibility grid), and
         SC2 does not carry out an attack ordered on them: it turns it into an attack on a
         point, with no echo (simtest 2026-11-24: all 20 of kite's missing attacks). Kite must
         not attack them; after CLIFF_S the trial ends. unseen_fire (Steven, 2026-11-25: "Yes,
         add it") pulls the marines out of the roaches' reach
  cliff_off  the same with unseen_fire switched off: our marines' losses and damage taken to
         compare (each trial switches it; it is on again at the end)

Every kite command the ledger sends is followed: the unit's raw order (from the proto, not
burnysc2's Unit.orders), its engaged target and weapon cooldown when it was sent and in the
next observations; the raw unit commands naming that unit in the observations' actions; and
how the ledger accounted for it (echoed, dropped, refused by the game, missing, or SAME_ORDER:
not sent). A trial ends when one side is gone (then RESOLVE_S) or after TIMEOUT_S.

Verdict: FAIL when a trial did not finish, when kite leased nothing in idle or amove, when kite
attacked a target whose spot we cannot see, when a kite command went missing (sent, no echo,
no reason), when unseen_fire pulled nobody back in cliff or acted in cliff_off, or when cliff
lost more marines or took no less damage than cliff_off; otherwise PASS.

In the arena (scenarios/arena.py) on Simple64 as before (the cliff is the enemy's main): both
bases gone, no macro, only the copilot's micro; the camera follows the marines to the cliff.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, IssuedCommand
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, player, spawn_spot
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BEHAVIOR = "kite"
VARIANTS = ("idle", "amove", "cliff", "cliff_off")
CLIFFS = frozenset({"cliff", "cliff_off"})
UNSEEN = "unseen_fire"
OURS, N_OURS = UnitTypeId.MARINE, 6
THEIRS, N_THEIRS = UnitTypeId.ROACH, 3
GAP = 9.0
PAST = 8.0  # the player's attack-move point: this far past the roaches
CLIFF_GAP = 3.5  # cliff: marines this far from the roaches' spot, one level down
CLIFF_DROP = 1.5  # ... at least this much lower (terrain z)
CLIFF_S = 8.0  # cliff: the fight's length
SETTLE_S = 1.0
TIMEOUT_S = 20.0
RESOLVE_S = 1.0
CLEANUP_S = 1.0
RETARGET_LOOPS = 8
STRAY_RADIUS = 25.0
TRIALS_PER = 2  # trials per variant for each --trials
SAMPLES = 3  # observations sampled after each send
ACTION_LOOPS = 12  # raw actions naming the unit are collected this long after a send


def raw_order(unit: Unit | None) -> dict[str, Any] | None:
    """The unit's first order, engaged target and weapon cooldown, from the raw proto."""
    if unit is None:
        return None
    p = unit._proto
    orders = []
    for o in p.orders:
        row: dict[str, Any] = {"ability": o.ability_id}
        if o.HasField("target_unit_tag"):
            row["unit"] = o.target_unit_tag
        if o.HasField("target_world_space_pos"):
            row["point"] = (
                round(o.target_world_space_pos.x, 2),
                round(o.target_world_space_pos.y, 2),
            )
        orders.append(row)
    return {
        "type": unit.type_id.name,
        "orders": orders,
        "engaged": p.engaged_target_tag or None,
        "cooldown": round(p.weapon_cooldown, 1),
        "pos": (round(p.pos.x, 2), round(p.pos.y, 2), round(p.pos.z, 2)),
    }


def target_view(bot: CopilotBot, tag: int | None, attacker: Unit | None) -> dict[str, Any] | None:
    """The command's target unit as the raw observation has it: type, where (and its height),
    how it is displayed, its health, and the edge distance to the attacker."""
    if tag is None:
        return None
    u = next((x for x in bot.all_units if x.tag == tag), None)
    if u is None:
        return {"seen": False}
    p = u._proto
    row: dict[str, Any] = {
        "type": u.type_id.name,
        "pos": (round(p.pos.x, 2), round(p.pos.y, 2), round(p.pos.z, 2)),
        "display": int(p.display_type),  # 1 visible, 2 snapshot, 3 hidden
        "cloak": int(p.cloak),
        "hp": round(p.health, 1),
        "burrowed": p.is_burrowed,
        "visible_spot": bot.is_visible(u.position),
    }
    if attacker is not None:
        gap = attacker.distance_to(u) - attacker.radius - u.radius
        row["gap"] = round(gap, 2)
        row["range"] = round(attacker.ground_range, 2)
        row["dz"] = round(p.pos.z - attacker._proto.pos.z, 2)
    return row


@dataclass
class Send:
    trial: int
    variant: str
    loop: int
    tag: int
    kind: str  # attack | move | other
    target: int | None
    same_order: bool  # not sent: the unit already had it (BurnySink)
    before: dict[str, Any] | None
    target_before: dict[str, Any] | None = None
    after: list[tuple[int, dict[str, Any] | None]] = field(default_factory=list)
    target_after: list[dict[str, Any] | None] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)  # raw unit commands naming it
    outcome: str = "pending"  # echoed | missing | dropped:<why> | error:<result> | same_order
    record: IssuedCommand | None = None


Label = Callable[[], "tuple[int, str] | None"]


class KiteWatch:
    """Follows every kite command the ledger sends (the test rig watching, nothing changed):
    wraps the ledger's issue, split and events, and samples the unit and its target in the
    observations after it. `label()` names the send (trial, variant), None: not recorded.
    `sample(bot)` goes first in the scenario's on_step (the new observation, before the
    pipeline reads it). Used by this scenario and by a simtest run with the watch attached."""

    def __init__(self, label: Label) -> None:
        self.label = label
        self.sends: list[Send] = []

    def attach(self, bot: CopilotBot) -> None:
        ledger = bot.copilot.ledger
        issue, split, on_event = ledger.issue, ledger.split, ledger._on_event

        def watched_issue(tag: int, command: Any, loop: int, step: int, *a: Any, **k: Any) -> Any:
            same_before = ledger.stats.same_order
            record = issue(tag, command, loop, step, *a, **k)
            label = self.label() if k.get("behavior") == BEHAVIOR else None
            if record is not None and label is not None:
                same = ledger.stats.same_order > same_before
                kind = {ATTACK_ATTACK: "attack", MOVE_MOVE: "move"}.get(command.ability_id, "other")
                unit = next((u for u in bot.all_own_units if u.tag == tag), None)
                self.sends.append(
                    Send(
                        label[0],
                        label[1],
                        loop,
                        tag,
                        kind,
                        command.target_tag,
                        same,
                        raw_order(unit),
                        target_view(bot, command.target_tag, unit),
                        outcome="same_order" if same else "pending",
                        record=None if same else record,
                    )
                )
            return record

        def watched_split(observed: Any, positions: Any = None) -> Any:
            before = list(ledger._pending)
            result = split(observed, positions)
            gone = {id(r) for r in before} - {id(r) for r in ledger._pending}
            if gone:
                for s in self.sends:
                    if s.record is not None and id(s.record) in gone and s.outcome == "pending":
                        s.outcome = "echoed"
            return result

        def watched_event(kind: str, /, **fields: Any) -> None:
            on_event(kind, **fields)
            if fields.get("behavior") != BEHAVIOR:
                return
            if kind not in ("echo_missing", "command_dropped", "command_error"):
                return
            for s in self.sends:
                if (
                    s.outcome == "pending"
                    and s.tag == fields.get("tag")
                    and s.loop == fields.get("sent_loop")
                ):
                    if kind == "echo_missing":
                        s.outcome = "missing"
                    elif kind == "command_dropped":
                        s.outcome = f"dropped:{fields.get('reason')}"
                    else:
                        s.outcome = f"error:{fields.get('result')}"
                    break

        ledger.issue = watched_issue  # type: ignore[method-assign]
        ledger.split = watched_split  # type: ignore[method-assign]
        ledger._on_event = watched_event

    def sample(self, bot: CopilotBot) -> None:
        """Each recent send's unit and target, and the raw unit commands that name the unit."""
        loop = bot.state.game_loop
        recent = [s for s in self.sends if loop - s.loop <= ACTION_LOOPS]
        if not recent:
            return
        units = {u.tag: u for u in bot.all_own_units}
        raw = []
        for a in bot.state.response_observation.actions:
            if not a.action_raw.HasField("unit_command"):
                continue
            c = a.action_raw.unit_command
            raw.append((a.game_loop, c))
        for s in recent:
            if len(s.after) < SAMPLES and loop > s.loop:
                unit = units.get(s.tag)
                s.after.append((loop, raw_order(unit)))
                s.target_after.append(target_view(bot, s.target, unit))
            for game_loop, c in raw:
                if s.tag in c.unit_tags and game_loop >= s.loop:
                    row: dict[str, Any] = {
                        "loop": game_loop,
                        "ability": c.ability_id,
                        "n_tags": len(c.unit_tags),
                    }
                    if c.HasField("target_unit_tag"):
                        row["unit"] = c.target_unit_tag
                    if c.HasField("target_world_space_pos"):
                        p = c.target_world_space_pos
                        row["point"] = (round(p.x, 2), round(p.y, 2))
                    if row not in s.actions:
                        s.actions.append(row)

    def counts(self, variant: str | None = None) -> dict[str, Any]:
        rows = [s for s in self.sends if variant is None or s.variant == variant]
        return {
            kind: dict(sorted(Counter(s.outcome for s in rows if s.kind == kind).items()))
            for kind in ("attack", "move")
        }


@dataclass
class Trial:
    index: int
    variant: str
    ours: list[int] = field(default_factory=list)
    theirs: list[int] = field(default_factory=list)
    own_lost: int | None = None
    enemy_lost: int | None = None
    leases: int = 0
    timed_out: bool = False
    fight_s: float = 0.0
    human_sent: int = 0
    unseen_on: bool = True  # unseen_fire switched on for this trial
    unseen_leases: int = 0
    damage_taken: float = 0.0  # our marines' life + shields lost (a dead one: all of it)


class KiteAmoveScenario:
    def __init__(self, plan: list[str]) -> None:
        self.plan = plan
        self.trials: list[Trial] = []
        self.watch = KiteWatch(self._label)
        self.phase = "setup"
        self.since = 0.0
        self.resolving_since: float | None = None
        self.center = Point2((0, 0))
        self.enemy_spot = Point2((0, 0))
        self.finished = False
        self.known: set[int] = set()
        self.held: set[int] = set()  # cliff: roaches told to hold position
        self._leases_before = 0
        self._last_retarget = -RETARGET_LOOPS
        self.human: SyntheticHuman | None = None
        self.cliff: tuple[Point2, Point2] | None = None  # (roaches on top, marines below)
        self.no_cliff = False  # no cliff found: unseen_fire not tested (FAIL; test audit)
        self.start_hp: dict[int, float] = {}
        self.last_hp: dict[int, float] = {}
        self._unseen_before = 0

    def _label(self) -> tuple[int, str] | None:
        return (self.trials[-1].index, self.trials[-1].variant) if self.trials else None

    # ------------------------------------------------------------ the trials

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.enemy_spot = spawn_spot(bot, self.center, GAP)
        self.human = SyntheticHuman(bot)
        self.cliff = find_cliff(bot)
        if self.cliff is None:  # the only test of unseen_fire: not run is a failure
            print("[kite_amove] no cliff near the enemy's main: cliff trials not run", flush=True)
            self.plan[:] = [v for v in self.plan if v not in CLIFFS]
            self.no_cliff = True
        self.watch.attach(bot)
        bot.telemetry.emit("scenario_start", scenario="kite_amove", plan=self.plan)

    def _mine(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.ours)
        return [u for u in bot.units if u.tag in tags]

    def _theirs(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.theirs)
        return [u for u in bot.enemy_units if u.tag in tags]

    def _spots(self, variant: str) -> tuple[Point2, Point2]:
        """(where our marines spawn, where the roaches spawn)."""
        if variant in CLIFFS and self.cliff is not None:
            return self.cliff[1], self.cliff[0]
        return self.center, self.enemy_spot

    async def on_step(self, bot: CopilotBot) -> None:
        self.watch.sample(bot)
        if self.finished:
            return
        t = bot.time
        if self.phase == "setup":
            if len(self.trials) == len(self.plan):
                self.finished = True
                await bot.client.leave()
                return
            ours_at, _ = self._spots(self.plan[len(self.trials)])
            strays = {u.tag for u in bot.enemy_units if u.distance_to(ours_at) < STRAY_RADIUS}
            if strays:
                await bot.client.debug_kill_unit(strays)
            trial = Trial(len(self.trials), self.plan[len(self.trials)])
            trial.unseen_on = trial.variant != "cliff_off"
            bot.copilot.queue_switch(UNSEEN, trial.unseen_on)
            self.trials.append(trial)
            self.known = {u.tag for u in bot.all_units}
            await bot.client.debug_create_unit([(OURS, N_OURS, ours_at, player(bot.player_id))])
            print(
                f"[kite_amove] trial {trial.index + 1}/{len(self.plan)}: {trial.variant}",
                flush=True,
            )
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            if not trial.ours:
                trial.ours = sorted(u.tag for u in bot.units(OURS) if u.tag not in self.known)
            if t - self.since >= SETTLE_S and trial.ours:
                self.known = {u.tag for u in bot.all_units}
                enemy = player(3 - bot.player_id)
                _, theirs_at = self._spots(trial.variant)
                await bot.client.debug_create_unit([(THEIRS, N_THEIRS, theirs_at, enemy)])
                if trial.variant == "amove" and self.human is not None:
                    past = self.enemy_spot + (self.enemy_spot - self.center).normalized * PAST
                    trial.human_sent = await self.human.order(trial.ours, AbilityId.ATTACK, past)
                self._leases_before = bot.copilot.stats.acquires[BEHAVIOR]
                self._unseen_before = bot.copilot.stats.acquires[UNSEEN]
                self.resolving_since = None
                self.phase, self.since = "fight", t
            return
        if self.phase == "fight":
            if not trial.theirs:
                trial.theirs = sorted(
                    u.tag for u in bot.enemy_units(THEIRS) if u.tag not in self.known
                )
            mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
            for u in mine:
                value = float(u.health + u.shield)
                self.start_hp.setdefault(u.tag, float(u.health_max + u.shield_max))
                self.last_hp[u.tag] = value
            loop = bot.state.game_loop
            if trial.variant in CLIFFS:
                for e in theirs:
                    if e.tag not in self.held:
                        e.hold_position()  # stay on top and shoot down (debug_control_enemy)
                        self.held.add(e.tag)
                if t - self.since >= CLIFF_S or (trial.theirs and not mine):
                    await self._finish(bot, trial, False)
                return
            if theirs and mine and loop - self._last_retarget >= RETARGET_LOOPS:
                target = Point2.center([u.position for u in mine])
                for e in theirs:
                    e.attack(target)  # the opponent's units, under debug_control_enemy
                self._last_retarget = loop
            over = bool(trial.theirs) and (not theirs or not mine)
            if over and self.resolving_since is None:
                self.resolving_since = t
            # a trial already over (one side gone) waits out RESOLVE_S: not a timeout (the arena
            # run, 2026-11-26: the last marine died at 19.1 s, the wait ran past TIMEOUT_S)
            timed_out = self.resolving_since is None and t - self.since > TIMEOUT_S
            resolved = self.resolving_since is not None and t - self.resolving_since >= RESOLVE_S
            if timed_out or resolved:
                await self._finish(bot, trial, timed_out)
            return
        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < len(self.plan):
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(UNSEEN, True)
                await bot.client.leave()

    async def _finish(self, bot: CopilotBot, trial: Trial, timed_out: bool) -> None:
        mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
        trial.own_lost = len(trial.ours) - len(mine)
        trial.enemy_lost = len(trial.theirs) - len(theirs)
        trial.leases = bot.copilot.stats.acquires[BEHAVIOR] - self._leases_before
        trial.unseen_leases = bot.copilot.stats.acquires[UNSEEN] - self._unseen_before
        alive_ours = {u.tag for u in mine}
        trial.damage_taken = round(
            sum(
                self.start_hp.get(t, 0.0) - (self.last_hp.get(t, 0.0) if t in alive_ours else 0.0)
                for t in trial.ours
            ),
            1,
        )
        trial.timed_out = timed_out
        trial.fight_s = round(bot.time - self.since, 1)
        bot.telemetry.emit("kite_amove_trial", **asdict(trial))
        sent = [s for s in self.watch.sends if s.trial == trial.index]
        print(
            f"[kite_amove]   lost {trial.own_lost}/{len(trial.ours)}, killed "
            f"{trial.enemy_lost}/{len(trial.theirs)}, damage taken {trial.damage_taken:g}, kite "
            f"leases {trial.leases}, kite commands {len(sent)}, unseen_fire "
            f"{'on' if trial.unseen_on else 'off'} leases {trial.unseen_leases}, "
            f"{trial.fight_s:g} s" + (", TIMED OUT" if timed_out else ""),
            flush=True,
        )
        alive = {u.tag for u in mine + theirs}
        if alive:
            await bot.client.debug_kill_unit(alive)
        self.phase, self.since = "cleanup", bot.time

    # ------------------------------------------------------------ results

    @staticmethod
    def _unseen_fire_problems(per: dict[str, dict[str, Any]]) -> list[str]:
        """cliff (unseen_fire on) against cliff_off: it must act, and lose no more marines and
        take less damage; off, it must not act."""
        on, off = per.get("cliff"), per.get("cliff_off")
        out = []
        if on is not None and not on["unseen_fire_leases"]:
            out.append("cliff: unseen_fire pulled nobody back")
        if off is not None and off["unseen_fire_leases"]:
            out.append("cliff_off: unseen_fire acted while off")
        if on is not None and off is not None:
            if (on["own_lost"] or 0) > (off["own_lost"] or 0):
                out.append(f"cliff: lost {on['own_lost']} with unseen_fire, {off['own_lost']} off")
            if (on["damage_taken"] or 0) >= (off["damage_taken"] or 0):
                out.append(
                    f"cliff: took {on['damage_taken']} with unseen_fire, {off['damage_taken']} off"
                )
        return out

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.own_lost is not None]
        problems = []
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials finished")
        if any(t.timed_out for t in done):
            problems.append("a trial timed out")
        if self.no_cliff:
            problems.append("no cliff near the enemy's main: unseen_fire not tested")
        per = {}
        for variant in dict.fromkeys(self.plan):
            counts = self.watch.counts(variant)
            leases = sum(t.leases for t in done if t.variant == variant)
            missing = sum(c.get("missing", 0) for c in counts.values())
            unseen = sum(
                1
                for s in self.watch.sends
                if s.variant == variant
                and s.kind == "attack"
                and not s.same_order
                and (s.target_before or {}).get("visible_spot") is False
            )
            rows = [t for t in done if t.variant == variant]
            per[variant] = {
                "kite_leases": leases,
                "unseen_attacks": unseen,
                "unseen_fire_leases": sum(t.unseen_leases for t in rows),
                "own_lost": _mean([float(t.own_lost or 0) for t in rows]),
                "damage_taken": _mean([t.damage_taken for t in rows]),
                **counts,
            }
            if not leases and variant not in CLIFFS:
                problems.append(f"{variant}: kite leased nothing")
            if unseen:
                problems.append(f"{variant}: kite attacked {unseen} times a target we cannot see")
            if missing:
                problems.append(f"{variant}: {missing} kite commands missing")
        problems += self._unseen_fire_problems(per)
        sends = self.watch.sends
        lost = [s for s in sends if s.outcome != "echoed"]
        return {
            "scenario": "kite_amove",
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "variants": per,
            "trials": [asdict(t) for t in self.trials],
            # every command that did not echo, and the first echoed attacks for comparison
            "not_echoed": [_row(s) for s in lost],
            "echoed_sample": [_row(s) for s in sends if s.outcome == "echoed"][:12],
        }


def find_cliff(bot: CopilotBot) -> tuple[Point2, Point2] | None:
    """A spot on the enemy's main plateau and one CLIFF_GAP away, at least CLIFF_DROP lower,
    with a cliff between (no ramp: every point between is at one of the two heights)."""
    start = bot.enemy_start_locations[0]
    z = bot.get_terrain_z_height
    top = z(start)

    def ground(p: Point2) -> bool:
        return bool(bot.in_map_bounds(p) and bot.in_pathing_grid(p))

    for r in range(6, 24):
        for i in range(48):
            a = 2 * math.pi * i / 48
            p = Point2((start.x + r * math.cos(a), start.y + r * math.sin(a)))
            if not ground(p) or abs(z(p) - top) > 0.2:
                continue
            for j in range(16):
                b = 2 * math.pi * j / 16
                q = Point2((p.x + CLIFF_GAP * math.cos(b), p.y + CLIFF_GAP * math.sin(b)))
                if not ground(q) or top - z(q) < CLIFF_DROP:
                    continue
                low = z(q)
                between = [p + (q - p) * (k / 8) for k in range(1, 8)]
                if all(abs(z(m) - top) < 0.2 or abs(z(m) - low) < 0.2 for m in between):
                    return p, q
    return None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _row(s: Send) -> dict[str, Any]:
    row = asdict(s)
    row.pop("record", None)
    return row


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    """`--matchup idle|amove|cliff` runs one variant (default all); `--trials N`: N x TRIALS_PER
    trials per variant, alternating."""
    names = list(VARIANTS) if matchup in (None, "all") else [matchup]
    if any(n not in VARIANTS for n in names):
        print(f"[kite_amove] unknown variant {matchup}; there are: {', '.join(VARIANTS)}, all")
        return 2
    plan = [name for _ in range(trials * TRIALS_PER) for name in names]
    off = {"mode": "off"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {k: off for k in ("auto_repair", "auto_supply", "auto_worker", "idle_worker")},
        },
    )
    scenario = KiteAmoveScenario(plan)
    per_trial = SETTLE_S + TIMEOUT_S + RESOLVE_S + CLEANUP_S + 2
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-kite_amove",
        scenario=arena(scenario),
        game_time_limit=int(30 + per_trial * len(plan)),
        random_seed=1,
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[kite_amove] kite commands per variant (outcome counts)")
    for name, row in results["variants"].items():
        print(
            f"  {name:9} lost {row['own_lost']}, damage taken {row['damage_taken']}, kite leases "
            f"{row['kite_leases']}, attacks on unseen targets {row['unseen_attacks']}, "
            f"unseen_fire leases {row['unseen_fire_leases']}, attack {row['attack']}, "
            f"move {row['move']}"
        )
    print(f"[kite_amove] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
