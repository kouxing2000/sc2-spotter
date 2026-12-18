"""air_focus: an army all in the air shoots the enemy's anti-air first (Steven, 2026-12-15:
"我觉得如果我们都是空军的话，那我们应该优先打那些能防空的单位啊", then
"新行为：全空军时自动点防空"; deviation 306).

One game, unattended, not realtime, in the arena, every micro behavior off but air_focus
(switched trial by trial). The bot plays Protoss and gets 5000 minerals and fast building
(debug) at the start, so a carrier fills its hangar at once. Each trial spawns CARRIERS
carriers, waits FILL_S, then spawns the enemy east of them, all held in place and in the
carriers' range (8): ZEALOTS zealots ZEALOT_GAP away (no anti-air, the nearest: what an a-move
shoots first) and MARINES marines MARINE_GAP away, behind them. The synthetic human
attack-moves the carriers FAR east, past them all. (The first run had the marines attack-move
at the carriers: they stopped to shoot the interceptors out of the carriers' range and came in
range only once the zealots were dead, on and off alike.)

  carriers  air_focus on and off: on, the interceptors go for the marines as they come in
            range; off, the zealots in front first
  mixed     with an immortal of ours beside the carriers (a ground unit in the fight: not all
            air; it lives through the marines' fire), air_focus on: it must not take a carrier
  group     your group orders to the flyers air_focus holds (Steven, 2026-12-17: his void rays
            would not follow his right-clicks, "有时候怎么硬拉我的兵都拉不动", then "Right-click
            gives back"; deviation 355). VOIDRAYS void rays (a group: >= 3), GROUP_MARINES
            marines GROUP_MARINE_GAP east, in range, no zealots; air_focus on. The human a-moves
            them east; once air_focus leases at least GROUP_LEASED of them he a-moves them
            again (a group a-move on the ground): the leases stay, group_order_kept for each,
            the bot re-sends its attack, they still shoot the marines AMOVE_WATCH_S later. Then
            he right-clicks them RETREAT_BY west, CLICKS times CLICK_EVERY_S apart (13:05 in
            runs/20261217-083840): every lease ends human_override within RELEASE_STEPS steps
            of the first, in HUMAN_COOLDOWN, a group take-back each; no lease on any of them
            for CLICK_WATCH_S after the first click (the clicks and their cooldowns); they head
            west and are RETREATED west of where they were
  topup     carriers building interceptors as air_focus takes them and as it lets go (deviation
            362: the build stands first in a carrier's orders, your a-move after it). CARRIERS
            carriers spawned; as soon as they are there, hangars still filling, the human
            a-moves them FAR east and MARINES marines come MARINE_GAP east; air_focus on.
            TOPUP_LEASED_S after both are leased their launched interceptors die (debug), and
            the marines once both carriers build again (REFILL_MIN_S to REFILL_WAIT_S later):
            the leases end while the carriers build. Checks: every lease taken and
            let go while its carrier built (its orders the step the copilot decided, as it saw
            them), no take-back (signal B had read the build as yours), none of air_focus's
            commands refused (the build given back: NotSupported), each carrier on an a-move
            again (the restore, past the build) within RESTORE_WATCH_S of its lease's end

Per trial: when the last marine died (`marines_dead_s`, LONGEST_S when some lived), marines
and zealots killed, the damage the carriers took, air_focus's leases. LONGEST_S at most; over
RESOLVE_S after the marines or the carriers are gone.

Verdict: FAIL when a trial did not finish; carriers on with no lease, off with one, or on not
faster to kill the marines than off; mixed with a lease; group or topup with a check failed; the
game refused a command of the copilot's (no_refusals). `--matchup carriers`, `mixed`, `group` or
`topup`.

Value row: seconds until the marines were dead, on and off.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.lease.models import TagState
from copilot.micro.strength import ATTACKS
from copilot.snapshot import SELF_ORDERS
from scenarios.common import refusals, spawn, vitality
from scenarios.takeback import RELEASE_STEPS
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
BEHAVIOR = "air_focus"
KINDS = ("carriers", "mixed", "group", "topup")
COMPARED = ("carriers",)  # on and off; the others on only
SETTLE_S = 1.0
CLEANUP_S = 1.0
FILL_S = 2.0  # after the spawn: the hangars fill (fast build)
CARRIERS = 2
ZEALOTS = 4
MARINES = 4
ZEALOT_GAP = 7.0  # east of the carriers (center to center): in their launch range 8
MARINE_GAP = 9.0  # the marines this far east, behind the zealots: in range too (edge 7.4)
FAR = 30.0  # the a-move goes this far east of the carriers
IMMORTAL_SIDE = 2.0  # mixed: our immortal this far south of the carriers
HOLD_S = 0.5
LONGEST_S = 25.0
MIXED_LONGEST_S = 10.0  # long enough for the marines to be in range: a lease would be taken
RESOLVE_S = 1.0
STRAY_RADIUS = 30.0  # the computer's own units this close to the arena are removed
TRIAL_ENEMIES = frozenset({U.ZEALOT, U.MARINE})
# group (deviation 355)
VOIDRAYS = 4  # a group order: >= lease.group_order_min_units (3)
GROUP_MARINES = 6  # enough to live through the a-move and the first right-click
GROUP_MARINE_GAP = 5.0  # east of the void rays: in their range (6) at once
GROUP_LEASED = 3  # air_focus leases at least this many before the human's group a-move
LEASE_WAIT_S = 3.0
AMOVE_WATCH_S = 0.5  # after the group a-move: still leased, shooting the marines
RETREAT_BY = 14.0  # the right-click's point: this far west of the void rays
CLICKS = 3  # right-clicks, as Steven's repeated ones
CLICK_EVERY_S = 0.5
CLICK_SPREAD = (0.0, 1.0, -1.0)  # each click's point this far north of the first (_click)
CLICK_WATCH_S = 3.6  # after the first right-click: past its human_cooldown_s (3 s)
RETREATED = 5.0  # each living void ray at least this far west of where it was at the click
HEADING_NEAR = 3.0  # its order's point this close to the first click's (CLICK_SPREAD): heading
ARRIVED_NEAR = 4.0  # or it stands this close to it: there (a group stops spread out; run 2)
GROUP_LONGEST_S = LEASE_WAIT_S + AMOVE_WATCH_S + CLICK_WATCH_S + 3.0
# topup (deviation 362)
TOPUP_LEASED_S = 1.0  # both carriers leased this long: the marines die once they build
REFILL_MIN_S = 0.25  # ...their launched interceptors killed at least this long before
REFILL_WAIT_S = 1.0  # ...and at most this long, building or not
RESTORE_WATCH_S = 1.0  # a carrier on an attack again within this of its lease's end
TOPUP_LONGEST_S = 8.0


@dataclass
class FocusTrial(Trial):
    carriers: list[int] = field(default_factory=list)
    marines: list[int] = field(default_factory=list)
    zealots: list[int] = field(default_factory=list)
    start_life: float = 0.0
    marines_dead_at: float | None = None
    lease_starts: list[str] = field(default_factory=list)
    ok: bool = False
    # group (deviation 355)
    rays: list[int] = field(default_factory=list)
    amove_at: float | None = None  # game time of the human's second group a-move
    kept: list[int] = field(default_factory=list)  # leased by air_focus at that a-move
    base: dict[str, int] = field(default_factory=dict)  # the counters at the a-move
    click_at: float | None = None  # game time of the first right-click
    clicked: list[int] = field(default_factory=list)  # leased at the first right-click
    clicks: int = 0
    click_base: dict[str, int] = field(default_factory=dict)  # the counters at the click
    from_x: dict[int, float] = field(default_factory=dict)  # x of each at the click
    steps_since_click: int = 0
    release_steps: int | None = None
    leased_again: list[str] = field(default_factory=list)  # leases on them after the release
    seen: set[int] = field(default_factory=set)  # loops of his orders the copilot saw (clicks)
    checks: dict[str, bool] = field(default_factory=dict)
    extra: dict[str, float] = field(default_factory=dict)  # numbers seen along the way
    # topup (deviation 362): each lease, building as it was taken / as it ended
    built_as_taken: list[bool] = field(default_factory=list)
    built_as_let_go: list[bool] = field(default_factory=list)
    let_go_at: dict[int, float] = field(default_factory=dict)  # carrier -> its lease's end
    back_on_attack: list[int] = field(default_factory=list)  # carriers on an attack after it
    both_leased_at: float | None = None
    refill_at: float | None = None  # its launched interceptors killed then
    marines_killed: bool = False


class FocusSpec(Spec):
    name = "air_focus"
    behavior = BEHAVIOR
    race = "protoss"
    trial_type = FocusTrial
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = None
    switch_at = "never"  # air_focus is switched in setup
    gap_style = "next"
    micro_only = True
    seed = None
    arena = ArenaSetup(keep_map=True)  # what each side sees is not the test
    no_refusals = True  # a restore the game refused failed nothing (deviation 362)

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.held_at = -10.0
        self.spawned = False
        self.over = False
        self.resolving_since: float | None = None
        self._click_loop = 0  # group: the game loop of the first right-click
        # topup: the carriers air_focus held, and each one's orders (raw ability ids), last step
        self._held: set[int] = set()
        self._orders: dict[int, tuple[int, ...]] = {}
        self._refused_at: dict[str, int] = {}

    def game_limit_s(self) -> int:
        longest = max(LONGEST_S, GROUP_LONGEST_S, TOPUP_LONGEST_S)
        per = SETTLE_S + FILL_S + longest + RESOLVE_S + CLEANUP_S + 3
        return int(40 + per * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on and behavior_id != BEHAVIOR:
                bot.copilot.queue_switch(behavior_id, False)
        await bot.client.debug_all_resources()  # interceptors cost 15 minerals each
        await bot.client.debug_fast_build()  # the hangars fill at once

    # ------------------------------------------------------------ helpers

    async def _clear_strays(self, rig: TrialRig, bot: CopilotBot) -> None:
        """The computer's own units near the arena (its probes...): every enemy there but the
        trials' zealots and marines."""
        assert rig.center is not None
        strays = {
            u.tag
            for u in bot.enemy_units
            if u.type_id not in TRIAL_ENEMIES and u.distance_to(rig.center) < STRAY_RADIUS
        }
        if strays:
            await bot.client.debug_kill_unit(strays)

    @staticmethod
    def _alive(bot: CopilotBot, tags: list[int], own: bool) -> list[Unit]:
        group = bot.units if own else bot.enemy_units
        wanted = set(tags)
        return [u for u in group if u.tag in wanted]

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FocusTrial) and rig.center is not None
        if BEHAVIOR in bot.copilot.behaviors:
            bot.copilot.queue_switch(BEHAVIOR, trial.on)
        await self._clear_strays(rig, bot)
        self.over, self.resolving_since, self.spawned = False, None, False
        here = rig.center
        west = Point2((here.x - ZEALOT_GAP / 2, here.y))
        if trial.kind == "group":
            await spawn(bot, U.VOIDRAY, west, count=VOIDRAYS)
            return
        if trial.kind == "topup":
            return  # spawned at the start: the hangars fill in the fight
        await spawn(bot, U.CARRIER, west, count=CARRIERS)
        if trial.kind == "mixed":
            await spawn(bot, U.IMMORTAL, Point2((west.x, west.y - IMMORTAL_SIDE)))

    def _east(self, rig: TrialRig, gap: float) -> Point2:
        assert rig.center is not None
        return Point2((rig.center.x - ZEALOT_GAP / 2 + gap, rig.center.y))

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, FocusTrial)
        if trial.kind == "group":
            rays = rig.own_new(bot, U.VOIDRAY)
            trial.rays = sorted(u.tag for u in rays)
            return len(rays) >= VOIDRAYS and t - trial.start >= SETTLE_S
        if trial.kind == "topup":
            return True
        carriers = rig.own_new(bot, U.CARRIER)
        if len(carriers) < CARRIERS:
            return False
        if trial.kind == "mixed" and not rig.own_new(bot, U.IMMORTAL):
            return False
        trial.carriers = sorted(u.tag for u in carriers)
        # t is game time: FILL_S from the setup (the test review, 2026-12-16: t >= FILL_S waited
        # only in a game's first 2 s; a part after others fought with hangars still filling)
        return t - trial.start >= FILL_S

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FocusTrial) and rig.human is not None
        if trial.kind == "group":
            east = self._east(rig, GROUP_MARINE_GAP)
            await spawn(bot, U.MARINE, east, count=GROUP_MARINES, own=False)
            trial.own = list(trial.rays)
            await rig.human.order(trial.rays, AbilityId.ATTACK_ATTACK, self._east(rig, FAR))
            return
        if trial.kind == "topup":
            await spawn(bot, U.CARRIER, self._east(rig, 0.0), count=CARRIERS)  # setup's west
            self._held, self._orders = set(), {}
            self._refused_at = refusals(bot, BEHAVIOR)
            trial.base = self._counters(bot)
            return
        await spawn(bot, U.ZEALOT, self._east(rig, ZEALOT_GAP), count=ZEALOTS, own=False)
        await spawn(bot, U.MARINE, self._east(rig, MARINE_GAP), count=MARINES, own=False)
        carriers = self._alive(bot, trial.carriers, own=True)
        trial.start_life = sum(vitality(c) for c in carriers)
        ours = [*trial.carriers, *(u.tag for u in rig.own_new(bot, U.IMMORTAL))]
        trial.own = ours
        far = self._east(rig, FAR)
        await rig.human.order(ours, AbilityId.ATTACK_ATTACK, far)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, FocusTrial)
        await self._clear_strays(rig, bot)
        if t < 0:
            return
        if trial.kind == "group":
            await self._act_group(rig, bot, trial, t)
            return
        if trial.kind == "topup":
            await self._act_topup(rig, bot, trial, t)
            return
        if not self.spawned:
            marines, zealots = rig.enemy_new(bot, U.MARINE), rig.enemy_new(bot, U.ZEALOT)
            if len(marines) < MARINES or len(zealots) < ZEALOTS:
                return
            trial.marines = sorted(u.tag for u in marines)
            trial.zealots = sorted(u.tag for u in zealots)
            trial.enemies = [*trial.marines, *trial.zealots]
            self.spawned = True
        self._leases(bot, trial)
        carriers = self._alive(bot, trial.carriers, own=True)
        marines = self._alive(bot, trial.marines, own=False)
        zealots = self._alive(bot, trial.zealots, own=False)
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in (*zealots, *marines):
                e.hold_position()  # the opponent's units, under debug_control_enemy
        if not marines and trial.marines_dead_at is None:
            trial.marines_dead_at = bot.time
        longest = MIXED_LONGEST_S if trial.kind == "mixed" else LONGEST_S
        over = not carriers or not marines
        if over and self.resolving_since is None:
            self.resolving_since = bot.time
        resolved = self.resolving_since is not None and bot.time - self.resolving_since >= RESOLVE_S
        self.over = resolved or t >= longest

    # ------------------------------------------------------------ group (deviation 355)

    @staticmethod
    def _counters(bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "overrides": stats.releases[BEHAVIOR]["human_override"],
            "kept": stats.group_orders_kept,
            "reasserts": stats.group_order_reasserts,
            "takebacks": stats.group_order_takebacks,
        }

    @staticmethod
    def _focused(bot: CopilotBot) -> set[int]:
        return {t for t, lease in bot.copilot.manager.leases.items() if lease.behavior == BEHAVIOR}

    async def _act_group(self, rig: TrialRig, bot: CopilotBot, trial: FocusTrial, t: float) -> None:
        """The group kind's steps (the module docstring): wait for the leases, a-move again,
        then right-click west CLICKS times, watching the leases every step."""
        assert rig.human is not None
        if not self.spawned:
            marines = rig.enemy_new(bot, U.MARINE)
            if len(marines) < GROUP_MARINES:
                return
            trial.marines = sorted(u.tag for u in marines)
            trial.enemies = list(trial.marines)
            self.spawned = True
        self._leases(bot, trial, trial.rays)
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in self._alive(bot, trial.marines, own=False):
                e.hold_position()
        focused = self._focused(bot) & set(trial.rays)
        if trial.amove_at is None:
            if len(focused) >= GROUP_LEASED:  # the help is on: a-move them again (A, ground)
                trial.kept, trial.base = sorted(focused), self._counters(bot)
                trial.amove_at = bot.time
                await rig.human.order(trial.rays, AbilityId.ATTACK_ATTACK, self._east(rig, FAR))
            elif t >= LEASE_WAIT_S:
                trial.notes.append(f"air_focus leased {len(focused)} of {VOIDRAYS}")
                self.over = True
            return
        if trial.click_at is None:
            if bot.time - trial.amove_at >= AMOVE_WATCH_S:
                self._amove_checks(bot, trial, focused)
                trial.clicked, trial.click_base = sorted(focused), self._counters(bot)
                trial.from_x = {u.tag: u.position.x for u in self._alive(bot, trial.rays, True)}
                trial.click_at, self._click_loop = bot.time, bot.state.game_loop
                await self._click(rig, bot, trial)
            return
        await self._watch_click(rig, bot, trial, focused)

    def _amove_checks(self, bot: CopilotBot, trial: FocusTrial, focused: set[int]) -> None:
        """AMOVE_WATCH_S after the group a-move: the leases it reached are on, kept as group
        orders, the bot sent its attack again, and they shoot the marines."""
        delta = {k: v - trial.base[k] for k, v in self._counters(bot).items()}
        kept = set(trial.kept)
        alive = {u.tag for u in self._alive(bot, trial.rays, own=True)}
        c = trial.checks
        c["amove_kept_the_leases"] = (kept & alive) <= focused and delta["overrides"] == 0
        c["amove_group_order_kept"] = delta["kept"] >= len(kept)
        c["amove_bot_resent"] = delta["reasserts"] >= 1
        c["amove_no_group_take_back"] = delta["takebacks"] == 0
        marines = set(trial.marines)
        on_marines = [
            u.tag
            for u in self._alive(bot, trial.rays, own=True)
            if u.tag in focused and _target_tag(u) in marines
        ]
        trial.extra["on_marines_after_amove"] = float(len(on_marines))
        c["amove_shoots_the_marines"] = len(on_marines) >= 1

    async def _click(self, rig: TrialRig, bot: CopilotBot, trial: FocusTrial) -> None:
        """A right-click west, each a little off the last: SC2 does not report a repeat of the
        same order (run 1, 2026-12-17: one of the three seen), and his clicks differ too."""
        assert rig.human is not None and rig.center is not None
        off = CLICK_SPREAD[trial.clicks % len(CLICK_SPREAD)]
        west = Point2((rig.center.x - ZEALOT_GAP / 2 - RETREAT_BY, rig.center.y + off))
        await rig.human.right_click(trial.rays, west)
        trial.clicks += 1

    async def _watch_click(
        self, rig: TrialRig, bot: CopilotBot, trial: FocusTrial, focused: set[int]
    ) -> None:
        """Every step after the first right-click: the release, the cooldown, no lease again;
        the next right-clicks; at CLICK_WATCH_S the checks."""
        assert trial.click_at is not None
        manager, loop = bot.copilot.manager, bot.state.game_loop
        trial.steps_since_click += 1
        seen = manager.last_human_loop.get(trial.rays[0])
        if seen is not None and seen >= self._click_loop:
            trial.seen.add(seen)  # one of the clicks, as the copilot saw it (rule 4's note)
        held = set(manager.leases) & set(trial.rays)
        if trial.release_steps is None:
            if not held:
                trial.release_steps = trial.steps_since_click
                cooling = [manager.state(t, loop) is TagState.HUMAN_COOLDOWN for t in trial.clicked]
                trial.checks["in_human_cooldown"] = bool(cooling) and all(cooling)
        else:
            for tag in sorted(held):
                trial.leased_again.append(f"{tag}:{manager.leases[tag].behavior}")
        since = bot.time - trial.click_at
        if trial.clicks < CLICKS and since >= trial.clicks * CLICK_EVERY_S:
            await self._click(rig, bot, trial)
        if since >= CLICK_WATCH_S:
            self._click_checks(rig, bot, trial)
            self.over = True

    def _click_checks(self, rig: TrialRig, bot: CopilotBot, trial: FocusTrial) -> None:
        assert rig.center is not None
        c = trial.checks
        delta = {k: v - trial.click_base[k] for k, v in self._counters(bot).items()}
        steps = trial.release_steps
        c["clicked_while_leased"] = len(trial.clicked) >= GROUP_LEASED
        c["released_at_once"] = steps is not None and steps <= RELEASE_STEPS
        c.setdefault("in_human_cooldown", False)
        c["one_override_each"] = delta["overrides"] == len(trial.clicked)
        c["group_take_backs"] = delta["takebacks"] == len(trial.clicked)
        c["no_group_order_kept"] = delta["kept"] == 0 and delta["reasserts"] == 0
        c["not_leased_again"] = not trial.leased_again
        c["every_click_seen"] = len(trial.seen) == CLICKS
        west = Point2((rig.center.x - ZEALOT_GAP / 2 - RETREAT_BY, rig.center.y))
        rays = self._alive(bot, trial.rays, own=True)
        back = [trial.from_x[u.tag] - u.position.x for u in rays if u.tag in trial.from_x]
        heading = [_heading(u, west) for u in rays]
        trial.extra["least_retreat"] = round(min(back), 1) if back else 0.0
        trial.extra["heading_west"] = float(sum(heading))
        c["all_retreated"] = bool(back) and min(back) >= RETREATED
        c["heading_west"] = bool(heading) and all(heading)

    # ------------------------------------------------------------ topup (deviation 362)

    async def _act_topup(self, rig: TrialRig, bot: CopilotBot, trial: FocusTrial, t: float) -> None:
        """The topup kind's steps (the module docstring)."""
        assert rig.human is not None
        # your a-move first, then the marines: run 1 took the carriers standing in their range
        # before it (a standing unit is air_focus's), and your a-move took them back
        if not self.spawned:
            made = rig.own_new(bot, U.CARRIER)
            if len(made) < CARRIERS:
                return
            trial.carriers = sorted(u.tag for u in made)
            trial.own = list(trial.carriers)
            trial.start_life = sum(vitality(c) for c in made)
            trial.extra["building_at_amove"] = float(sum(_building(c) for c in made))
            await rig.human.order(trial.carriers, AbilityId.ATTACK_ATTACK, self._east(rig, FAR))
            await spawn(bot, U.MARINE, self._east(rig, MARINE_GAP), count=MARINES, own=False)
            self.spawned = True
            return
        if not trial.marines:
            came = rig.enemy_new(bot, U.MARINE)
            if len(came) < MARINES:
                return
            trial.marines = sorted(u.tag for u in came)
            trial.enemies = list(trial.marines)
        self._leases(bot, trial)
        carriers = {u.tag: u for u in self._alive(bot, trial.carriers, own=True)}
        marines = self._alive(bot, trial.marines, own=False)
        held = self._focused(bot) & set(trial.carriers)
        # the copilot's last step decided on the orders seen then (its scenario hook runs first)
        for tag in held - self._held:
            trial.built_as_taken.append(_built(self._orders.get(tag, ())))
        for tag in self._held - held:
            trial.built_as_let_go.append(_built(self._orders.get(tag, ())))
            trial.let_go_at[tag] = bot.time
        for tag in trial.let_go_at:  # the marines dead: an a-move now is the restore's
            u = carriers.get(tag)
            fresh = tag not in held and tag not in trial.back_on_attack
            if u is not None and fresh and trial.marines_killed and _amove(u):
                trial.back_on_attack.append(tag)
        self._held = held
        self._orders = {
            tag: tuple(o.ability_id for o in u._proto.orders) for tag, u in carriers.items()
        }
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in marines:
                e.hold_position()
        if trial.both_leased_at is None and held and held >= set(carriers):
            trial.both_leased_at = bot.time
        leased_for = bot.time - trial.both_leased_at if trial.both_leased_at is not None else 0.0
        if not trial.marines_killed and leased_for >= TOPUP_LEASED_S:
            # The launched interceptors die, then the marines once every carrier builds again:
            # by now the first fill is about done (runs 2 and 3: it ended in the step the marines
            # died, the carriers' orders empty as the leases ended)
            if trial.refill_at is None:
                out = {u.tag for u in rig.own_new(bot, U.INTERCEPTOR)}
                trial.extra["interceptors_killed"] = float(len(out))
                await bot.client.debug_kill_unit(out)
                trial.refill_at = bot.time
            else:
                since = bot.time - trial.refill_at
                building = bool(carriers) and all(_building(u) for u in carriers.values())
                if (building and since >= REFILL_MIN_S) or since >= REFILL_WAIT_S:
                    await bot.client.debug_kill_unit({u.tag for u in marines})
                    trial.marines_killed = True
                    trial.marines_dead_at = bot.time
                    trial.extra["refill_wait_s"] = round(since, 2)
        let_go = bool(trial.let_go_at) and not held and set(trial.let_go_at) >= set(carriers)
        if let_go and bot.time - max(trial.let_go_at.values()) >= RESTORE_WATCH_S:
            self._topup_checks(bot, trial)
            self.over = True
        elif t >= TOPUP_LONGEST_S:
            trial.notes.append(f"did not finish in {TOPUP_LONGEST_S:g} s")
            self._topup_checks(bot, trial)
            self.over = True

    def _topup_checks(self, bot: CopilotBot, trial: FocusTrial) -> None:
        delta = {k: v - trial.base[k] for k, v in self._counters(bot).items()}
        now, before = refusals(bot, BEHAVIOR), self._refused_at
        refused = {k: n - before.get(k, 0) for k, n in now.items() if n > before.get(k, 0)}
        leased = {key.partition("@")[0] for key in trial.lease_starts}
        c = trial.checks
        c["both_leased"] = len(leased) == CARRIERS
        c["building_as_taken"] = bool(trial.built_as_taken) and all(trial.built_as_taken)
        c["building_as_let_go"] = bool(trial.built_as_let_go) and all(trial.built_as_let_go)
        c["no_take_back"] = delta["overrides"] == 0
        c["not_refused"] = not refused
        c["your_amove_back"] = len(trial.back_on_attack) == CARRIERS
        trial.extra["refused"] = float(sum(refused.values()))
        trial.extra["take_backs"] = float(delta["overrides"])

    def _leases(self, bot: CopilotBot, trial: FocusTrial, tags: list[int] | None = None) -> None:
        for tag in trial.carriers if tags is None else tags:
            lease = bot.copilot.manager.leases.get(tag)
            if lease is not None and lease.behavior == BEHAVIOR:
                key = f"{tag}@{lease.start_loop}"
                if key not in trial.lease_starts:
                    trial.lease_starts.append(key)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if trial.kind == "topup" and t >= TOPUP_LONGEST_S + 1.0 and not self.over:
            trial.notes.append("the topup checks never ran")
            return True
        if trial.kind == "group" and t >= GROUP_LONGEST_S:
            trial.notes.append(f"did not finish in {GROUP_LONGEST_S:g} s")
            return True
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, FocusTrial)
        if trial.kind == "group":
            return self._measure_group(bot, trial)
        if trial.kind == "topup":
            return self._measure_topup(trial)
        carriers = self._alive(bot, trial.carriers, own=True)
        left = sum(vitality(c) for c in carriers)
        marines_left = len(self._alive(bot, trial.marines, own=False))
        zealots_left = len(self._alive(bot, trial.zealots, own=False))
        dead_s = (
            round(trial.marines_dead_at - rig.since, 1)
            if trial.marines_dead_at is not None
            else LONGEST_S
        )
        numbers: dict[str, float] = {
            "marines_dead_s": dead_s,
            "marines_killed": float(len(trial.marines) - marines_left),
            "zealots_killed": float(len(trial.zealots) - zealots_left),
            "damage_taken": round(trial.start_life - left, 1),
            "carriers_lived": float(len(carriers)),
            "leases": float(len(trial.lease_starts)),
            "fight_s": round(bot.time - rig.since, 1),
        }
        taken = bool(trial.lease_starts)
        if trial.kind == "carriers":
            trial.ok = taken if trial.on else not taken
        else:
            trial.ok = not taken  # an immortal in the fight: not all air
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[air_focus]   {trial.kind} {'on' if trial.on else 'off'}: {line}"
            f"{'' if trial.ok else '; NOT OK'}",
            flush=True,
        )
        return numbers

    def _measure_group(self, bot: CopilotBot, trial: FocusTrial) -> dict[str, float]:
        numbers: dict[str, float] = {
            "leased_at_amove": float(len(trial.kept)),
            "leased_at_click": float(len(trial.clicked)),
            "release_steps": float(trial.release_steps or -1),
            "clicks": float(trial.clicks),
            "clicks_seen": float(len(trial.seen)),
            "leased_again": float(len(trial.leased_again)),
            "rays_lived": float(len(self._alive(bot, trial.rays, own=True))),
            "leases": float(len(trial.lease_starts)),
            **trial.extra,
        }
        failed = [k for k, ok in trial.checks.items() if not ok]
        trial.ok = bool(trial.checks) and not failed and not trial.notes
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[air_focus]   group on: {line}"
            f"{'' if trial.ok else f'; NOT OK {failed} {trial.notes}'}",
            flush=True,
        )
        return numbers

    def _measure_topup(self, trial: FocusTrial) -> dict[str, float]:
        numbers: dict[str, float] = {
            "leases": float(len(trial.lease_starts)),
            "built_as_taken": float(sum(trial.built_as_taken)),
            "built_as_let_go": float(sum(trial.built_as_let_go)),
            "back_on_attack": float(len(trial.back_on_attack)),
            **trial.extra,
        }
        failed = [k for k, ok in trial.checks.items() if not ok]
        trial.ok = bool(trial.checks) and not failed and not trial.notes
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[air_focus]   topup on: {line}"
            f"{'' if trial.ok else f'; NOT OK {failed} {trial.notes}'}",
            flush=True,
        )
        return numbers

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)  # ours and theirs, what is left of them

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, FocusTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.ok:
                failed = [k for k, ok in t.checks.items() if not ok] + t.notes
                what = f" {failed}" if failed else ""
                problems.append(f"trial {t.index + 1} ({t.kind} {'on' if t.on else 'off'}){what}")
        on = rig.side("marines_dead_s", True, "carriers")
        off = rig.side("marines_dead_s", False, "carriers")
        if on is not None and off is not None and on >= off:
            problems.append(f"carriers: the marines died at {on:g} s on, {off:g} s off")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for t in rig.trials:
            if isinstance(t, FocusTrial) and t.measures:
                out[f"{t.kind} {'on' if t.on else 'off'}"] = dict(t.measures)
                if t.checks:
                    out[f"{t.kind} checks"] = dict(t.checks)
        return {"trials": out}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [rig.row("seconds until the marines died", "marines_dead_s", "lower", "carriers")]


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> FocusSpec:
    """`--trials N`: each kind N times over (carriers: on and off each time)."""
    names = list(KINDS) if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if n not in KINDS]
    if unknown:
        raise ValueError(f"[air_focus] unknown {unknown}; there are: {', '.join(KINDS)}")
    plan: Plan = []
    for name in names:
        for _round in range(max(1, trials)):
            plan.append((True, name))
            if name in COMPARED:
                plan.append((False, name))
    return FocusSpec(plan)


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)


def _target_tag(unit: Unit) -> int | None:
    """The target unit of its first order, if any."""
    orders = unit._proto.orders
    if not orders or not orders[0].HasField("target_unit_tag"):
        return None
    return int(orders[0].target_unit_tag)


def _built(abilities: tuple[int, ...]) -> bool:
    """Building its own (SELF_ORDERS: a carrier's interceptors) among these orders."""
    return any(a in SELF_ORDERS for a in abilities)


def _building(unit: Unit) -> bool:
    return _built(tuple(o.ability_id for o in unit._proto.orders))


def _amove(unit: Unit) -> bool:
    """The order it was given (its first past SELF_ORDERS, as UnitView.order) is an attack on a
    point: an a-move."""
    given = next((o for o in unit._proto.orders if o.ability_id not in SELF_ORDERS), None)
    return (
        given is not None
        and given.ability_id in ATTACKS
        and given.HasField("target_world_space_pos")
    )


def _heading(unit: Unit, point: Point2) -> bool:
    """Its first order is on a point near `point` (the right-clicks: a move there), or it
    stands near it already (run 2, 2026-12-17: one of four stopped 2+ cells off the point)."""
    orders = unit._proto.orders
    if orders and orders[0].HasField("target_world_space_pos"):
        p = orders[0].target_world_space_pos
        return Point2((p.x, p.y)).distance_to(point) <= HEADING_NEAR
    return not orders and unit.distance_to(point) <= ARRIVED_NEAR
