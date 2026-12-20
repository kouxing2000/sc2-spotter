"""zerg_deploy: the shared auto_deploy with Zerg's rows (copilot/micro/behaviors/auto_deploy.py:
crawlers uproot when you A-move or move them, walk, and root again on creep; lurkers burrow with
the army's front). Plays Zerg on Simple64, unattended, not realtime, micro only, in the
shared arena (scenarios/arena.py Clearing, the map shown, `our_home`: our hatchery and its creep
stay, the crawlers root on it; debug creep tumors spread too little). About a minute of wall time.

  facts        rule 3, auto_deploy off: the game's own ability lists of each form (rooted,
               uprooted, burrowed, up), whether it is a structure, the game data's ranges, and
               what the game does with the synthetic human's command to a lone rooted crawler, a
               lone burrowed lurker, two uprooted crawlers, and a group of a rooted crawler, a
               burrowed lurker and a zergling (its echo with their tags, an action error).
               Seen: no echo and no error for the lone ones; the group's echo has the
               zergling only; the two uprooted crawlers' has the spine only (the spore stays)
  crawlers     a rooted spine and spore on our main's creep (A); the synthetic human moves both
               to B (creep, the other side of the hatchery). The game drops it (facts): the
               human uproots them itself and moves each (one command each) to B: they root on
               creep near B, apart. Then the human uproots them and moves them to C (no creep
               within OFF_CREEP_CLEAR): they stay uprooted there (no_creep), and moved back to
               A they root again. `heard` says whether your move to the rooted ones uprooted them
  lurkers      2 lurkers and 6 zerglings in the middle, idle: the lurkers burrow by themselves.
               The human selects the army (F2) and A-moves it 16 away: they come up, go, and
               burrow at the zerglings' front: the place auto_deploy planned is ahead of their
               front, and each lurker begins its burrow at most FRONT behind it (the zerglings
               are in its way). --compare: off, the human burrows them, the same A-move: they
               stay; scenario.json's `value_rows` (value_rows) compares where they end up
  way          lurkers and zerglings A-moved 16 away as they spawn, 4 marines held beyond the
               point: the lurkers burrow on the way (farther than `far` from it); the marines
               are removed, and they go on and burrow near the point (resume_quiet_s)
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.arena import Clearing
from scenarios.common import (
    available,
    find_pathable,
    player,
    refusals,
    set_mode,
    spawn_spot,
    weapon_range,
)
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import Spec, Trial, TrialRig, alternating, failed, run_trials
from scenarios.value import value_row
from scenarios.zerg_common import MICRO_OFF

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
MOST = 1  # lurker move trials a side (--compare)
LURKER_GAP = 16.0  # the lurkers' A-move
LINGS, LURKERS, MARINES = 6, 2, 4
WATCH_STEPS = 4  # a probe's echo and error are looked for this many steps
HEARD_S = 3.0  # crawlers: your move uprooted them by then, or it was not heard
HAND_S = 1.0  # crawlers: the human moves them this long after they are uprooted
RESEND_S = 2.0  # crawlers: one that has not set off this long after the move is moved again
OFF_CREEP_CLEAR = 9.0  # C: no creep this near (max_adjust 6 + the footprint + a margin)
# lurkers: the place auto_deploy plans is ahead of the zerglings' front; the lurker may stop in
# them on its way there (they are in its way, twice: MAX_WALKS) and burrow at most this far behind
FRONT = -2.5
DEPLOY_WAIT_S = 10.0  # spawned: deployed by now (settle_s 2 + the burrow)
MOVE_LIMIT_S = 60.0  # an order: deployed again by now (an uprooted crawler off creep is slow)
OFF_WATCH_S = 6.0  # off: watched this long after the A-move
OFF_CREEP_WAIT_S = 6.0  # at C: still uprooted this long after they stopped (settle_s 2)
NEAR = 7.0  # deployed "near" the point
STAYED = 1.0  # off: a lurker moved less than this stayed
CREEP_RINGS = (6.0, 7.0, 8.0, 9.0)  # crawler spots on our main's creep, from the hatchery
SPINE, SPINE_UP = UnitTypeId.SPINECRAWLER, UnitTypeId.SPINECRAWLERUPROOTED
SPORE, SPORE_UP = UnitTypeId.SPORECRAWLER, UnitTypeId.SPORECRAWLERUPROOTED
LURKER, LURKER_DOWN = UnitTypeId.LURKERMP, UnitTypeId.LURKERMPBURROWED
ZERGLING, MARINE = UnitTypeId.ZERGLING, UnitTypeId.MARINE
FORMS = (SPINE, SPINE_UP, SPORE, SPORE_UP, LURKER, LURKER_DOWN)
ROOTED, UPROOTED = frozenset({SPINE, SPORE}), frozenset({SPINE_UP, SPORE_UP})
UPROOT = {
    SPINE: AbilityId.SPINECRAWLERUPROOT_SPINECRAWLERUPROOT,
    SPORE: AbilityId.SPORECRAWLERUPROOT_SPORECRAWLERUPROOT,
}
BURROW = AbilityId.BURROWDOWN_LURKER
# orders while changing form (raw ids: root, uproot, burrow, up, their generic ones)
BUSY = frozenset({1725, 1727, 1729, 1731, 3680, 3681, 2108, 2110, 3661, 3662})


@dataclass
class Probe:
    """One synthetic human command and what the game showed of it."""

    name: str
    ability: str
    units: list[str]
    echo_tags: list[list[str]] = field(default_factory=list)  # each echo's own units, by type
    echo_abilities: list[int] = field(default_factory=list)
    errors: list[list[int]] = field(default_factory=list)  # [ability, result] with its tags
    heard_by_deploy: list[str] = field(default_factory=list)  # units auto_deploy took as ordered


@dataclass
class DeployTrial(Trial):
    """`kind`: crawlers | lurkers | way."""

    tags: list[int] = field(default_factory=list)
    heard: bool | None = None  # crawlers: your move to them uprooted them
    # crawlers: the human's move to B, each step after it (the echo, the orders), and how many
    # never set off and were moved again
    move_watch: list[dict[str, Any]] = field(default_factory=list)
    resent: int = 0
    default_deploy_s: float | None = None
    undeploy_s: float | None = None
    redeploy_s: float | None = None
    spots: list[list[float]] = field(default_factory=list)  # where they deployed
    on_creep: list[bool] = field(default_factory=list)  # crawlers: each footprint on creep
    from_point: list[float] = field(default_factory=list)  # from the order's point
    spread: float | None = None
    # lurkers: each one's along A -> B minus the lings' front, as it began to burrow (the
    # lings are pushed about after: the end's own numbers are `end_front_gap`)
    burrow_gaps: list[float] = field(default_factory=list)
    middle_gaps: list[float] = field(default_factory=list)  # the same against the lings' middle
    planned_gaps: list[float] = field(default_factory=list)  # its place auto_deploy planned
    front_gap: float | None = None  # the nearest of burrow_gaps
    end_front_gap: float | None = None
    moved: float | None = None  # off: the most a lurker moved
    stayed_off_creep: bool | None = None  # crawlers at C: still uprooted
    no_creep: int = 0  # crawlers at C: auto_deploy's count
    rooted_back_s: float | None = None
    on_way_from_b: list[float] = field(default_factory=list)
    resumed_s: float | None = None


@dataclass
class Results:
    abilities: dict[str, list[int]] = field(default_factory=dict)  # form -> the game's list
    ranges: dict[str, float | None] = field(default_factory=dict)  # the game data's
    structure: dict[str, bool] = field(default_factory=dict)  # form -> is_structure (the game's)
    probes: list[Probe] = field(default_factory=list)
    spots: dict[str, list[float]] = field(default_factory=dict)  # A, B, C, the lurkers'
    stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _p(p: Point2) -> list[float]:
    return [round(p.x, 2), round(p.y, 2)]


def _busy(u: Unit) -> bool:
    return any(o.ability_id in BUSY for o in u._proto.orders)


def _spread(units: list[Unit]) -> float | None:
    gaps = [a.position.distance_to(b.position) for i, a in enumerate(units) for b in units[i + 1 :]]
    return round(min(gaps), 2) if gaps else None


class DeploySpec(Spec):
    """The scenario on scenarios/trials.py's rig: the arena and the facts are its begin(), the
    trials its plan (crawlers, lurkers on / off, way), each trial's steps its act(); a trial's
    own steps say when it is over (`_cleanup`), and everything it made dies then."""

    name = "zerg_deploy"
    behavior = SKILL
    race = "zerg"
    trial_type = DeployTrial
    switch_at = "setup"
    settle_s = 0.0  # each trial's own steps wait for what they need
    cleanup_s = 0.0  # the next trial is set up the step after the last one's end
    micro_only = True  # no macro (auto_deploy runs in micro_only: registry._deploy_alone)
    micro_off = (*MICRO_OFF, "unseen_fire")
    arena = None  # the spec's own Clearing (begin): our town hall and its creep stay
    feature_layer = True  # auto_group's feature layer: the synthetic human's F2
    needs_start = True  # our town hall at our start and its creep: first in a group

    def __init__(self, compare: bool) -> None:
        self.compare = compare
        self.plan = [(True, "crawlers"), *alternating(1, compare, "lurkers", MOST), (True, "way")]
        self.r = Results()
        self.stage = "arena"  # begin(): arena, facts, then the trials
        self.over = False  # the trial's steps are done
        self.step_name = ""
        self.since = 0.0
        self.order_t = 0.0
        self.human: SyntheticHuman | None = None
        self.field = Clearing(keep_map=True, our_home=True)
        self.a = self.b = self.c = Point2((0.0, 0.0))  # crawlers: on creep, on creep, off it
        self.a2 = self.b2 = Point2((0.0, 0.0))  # the spore's spots beside them
        self.la = self.lb = Point2((0.0, 0.0))  # the lurkers' A -> B
        self.tags: dict[str, int] = {}  # facts: type name -> tag
        self._probes: list[tuple[str, AbilityId, list[str]]] = []
        self._probe: Probe | None = None
        self._probe_tags: set[int] = set()
        self._watch = 0
        self.mobile_seen: set[int] = set()
        self.first: dict[int, Point2] = {}
        self._no_creep0 = 0
        self._burrowed: set[int] = set()  # lurkers whose burrow's start was measured
        self._mobile_at: float | None = None  # crawlers: all uprooted since then
        self._move_from: dict[int, Point2] = {}  # crawlers: where each was at the move to B
        self._move_steps = 0
        self._move_t = 0.0
        self._resent = False
        self._planned_at: dict[int, Point2] = {}  # lurkers: the last place auto_deploy planned

    def game_limit_s(self) -> int:
        return 300

    @staticmethod
    def trials(rig: TrialRig) -> list[DeployTrial]:
        return [t for t in rig.trials if isinstance(t, DeployTrial)]

    # ------------------------------------------------------------ the field

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.human = rig.human
        await self.field.start(bot)
        for t in (SPINE, SPORE, LURKER_DOWN):
            self.r.ranges[t.name] = weapon_range(bot, t)

    def _places(self, bot: CopilotBot) -> None:
        """The crawlers' spots on our main's creep (2 x 2 centers, clear of the minerals), the
        off-creep spot toward the middle, and the lurkers' line in the middle."""
        home = bot.start_location
        middle = bot.game_info.map_center
        resources = [*bot.mineral_field, *bot.vespene_geyser]
        spots: list[Point2] = []
        for r in CREEP_RINGS:
            for i in range(24):
                a = 2 * math.pi * i / 24
                p = Point2((round(home.x + r * math.cos(a)), round(home.y + r * math.sin(a))))
                cells = [p.offset((dx, dy)) for dx in (-0.5, 0.5) for dy in (-0.5, 0.5)]
                if not all(bot.has_creep(c) and bot.in_placement_grid(c) for c in cells):
                    continue
                if any(m.distance_to(p) < 4.0 for m in resources):
                    continue
                spots.append(p)
        if len(spots) < 4:
            raise RuntimeError(f"only {len(spots)} creep spots in our main")
        spots.sort(key=lambda p: p.distance_to(middle))
        self.a = spots[0]
        self.a2 = next(p for p in spots if 3.0 <= p.distance_to(self.a) <= 4.5)
        self.b = max(spots, key=lambda p: p.distance_to(self.a))
        self.b2 = min(
            (p for p in spots if p.distance_to(self.b) >= 3.0 and p != self.a and p != self.a2),
            key=lambda p: p.distance_to(self.b),
        )
        self.c = self._off_creep(bot)
        self.la = find_pathable(bot, middle)
        self.lb = spawn_spot(bot, self.la, LURKER_GAP)
        self.r.spots = {
            "A": _p(self.a),
            "A2": _p(self.a2),
            "B": _p(self.b),
            "B2": _p(self.b2),
            "C": _p(self.c),
            "lurkers_A": _p(self.la),
            "lurkers_B": _p(self.lb),
        }
        if not bot.has_creep(self.b) or bot.has_creep(self.c):
            self.r.notes.append("the creep spots are not as planned")

    def _off_creep(self, bot: CopilotBot) -> Point2:
        """C: the pathable point nearest A, on our half of the map, with no creep within
        OFF_CREEP_CLEAR (a crawler there finds no creep spot within max_adjust)."""
        import numpy as np

        creep = np.argwhere(bot.state.creep.data_numpy > 0)  # [y, x]
        cells = creep[:, ::-1] + 0.5 if len(creep) else np.zeros((0, 2))
        enemy = bot.enemy_start_locations[0] if bot.enemy_start_locations else None
        best: Point2 | None = None
        area = bot.game_info.playable_area
        for x in range(int(area.x), int(area.x + area.width), 2):
            for y in range(int(area.y), int(area.y + area.height), 2):
                p = Point2((x + 0.5, y + 0.5))
                if not bot.in_pathing_grid(p):
                    continue
                if enemy is not None and p.distance_to(enemy) < p.distance_to(bot.start_location):
                    continue
                if len(cells):
                    nearest = float(np.min(np.hypot(cells[:, 0] - p.x, cells[:, 1] - p.y)))
                    if nearest < OFF_CREEP_CLEAR:
                        continue
                if best is None or p.distance_to(self.a) < best.distance_to(self.a):
                    best = p
        return best if best is not None else self.a

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        """The arena (our town hall and its creep kept), then the facts; True: the trials."""
        t = bot.time
        if self.stage == "arena":
            if await self.field.step(bot, bot.start_location):
                if self.field.note:
                    self.r.notes.append(self.field.note)
                self._places(bot)
                set_mode(bot, SKILL, False)
                await self._spawn_facts(bot)
                self.stage, self.since = "facts", t
            return False
        if self.stage == "facts":
            await self._facts(bot, t)
        return self.stage == "trials"

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if t < 0 or self.over:
            return
        assert isinstance(trial, DeployTrial)
        now = bot.time  # the trial's own steps count in game time (since, order_t)
        if trial.kind == "crawlers":
            await self._crawlers(bot, trial, now)
        elif trial.kind == "lurkers":
            await self._lurkers(bot, trial, now)
        else:
            await self._way(bot, trial, now)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    # ------------------------------------------------------------ facts

    async def _spawn_facts(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        units = [
            (SPINE, 1, self.a, me),
            (SPORE, 1, self.a2, me),
            (LURKER_DOWN, 1, self.b, me),
            (LURKER, 1, self.b.towards(self.a, 2.0), me),
            (SPINE_UP, 1, self.b.towards(self.a, 4.0), me),
            (SPORE_UP, 1, self.b.towards(self.a, 5.0), me),
            (ZERGLING, 1, self.b.towards(self.a, 6.0), me),
        ]
        await bot.client.debug_create_unit(units)
        await bot.client.move_camera(self.a)
        self._probes = [
            ("spine_move", AbilityId.MOVE_MOVE, ["SPINECRAWLER"]),
            ("spine_smart", AbilityId.SMART, ["SPINECRAWLER"]),
            ("spine_attack", AbilityId.ATTACK_ATTACK, ["SPINECRAWLER"]),
            ("lurker_down_move", AbilityId.MOVE_MOVE, ["LURKERMPBURROWED"]),
            # one move to two uprooted crawlers (the trials' first runs: the spore never went)
            (
                "crawlers_up_move",
                AbilityId.MOVE_MOVE,
                ["SPINECRAWLERUPROOTED", "SPORECRAWLERUPROOTED"],
            ),
            ("group_move", AbilityId.MOVE_MOVE, ["SPINECRAWLER", "LURKERMPBURROWED", "ZERGLING"]),
        ]

    async def _facts(self, bot: CopilotBot, t: float) -> None:
        assert self.human is not None
        if not self.tags:
            seen = {u.type_id.name: u.tag for u in bot.all_own_units if u.type_id in FORMS}
            seen.update({u.type_id.name: u.tag for u in bot.units if u.type_id == ZERGLING})
            if len(seen) < len(FORMS) + 1:
                if t - self.since > 3.0:
                    self.r.notes.append(f"facts: only {sorted(seen)} spawned")
                    await self._facts_done(bot)
                return
            self.tags = seen
            lists = await available(bot, [seen[f.name] for f in FORMS])
            for f in FORMS:
                self.r.abilities[f.name] = lists.get(seen[f.name], [])
            self.r.structure = {
                u.type_id.name: bool(u.is_structure)
                for u in bot.all_own_units
                if u.type_id in FORMS
            }
            return
        if self._probe is not None:
            self._look(bot)
            self._watch += 1
            if self._watch < WATCH_STEPS:
                return
            names = {tag: name for name, tag in self.tags.items()}
            tracks = getattr(bot.copilot.behaviors[SKILL], "tracks", {})
            self._probe.heard_by_deploy = sorted(
                names[tag]
                for tag in self._probe_tags
                if getattr(tracks.get(tag), "yours", None) is not None
            )
            self.r.probes.append(self._probe)
            self._probe = None
            await self.human.order(self._probe_tags, AbilityId.STOP_STOP)
            return
        if not self._probes:
            await self._facts_done(bot)
            return
        name, ability, units = self._probes.pop(0)
        self._probe = Probe(name, ability.name, units)
        self._probe_tags = {self.tags[u] for u in units}
        self._watch = 0
        if name == "group_move":  # auto_deploy on: does it take the deployed ones as ordered?
            set_mode(bot, SKILL, True)
        await self.human.order(self._probe_tags, ability, self.c)

    def _look(self, bot: CopilotBot) -> None:
        """This step's echoes and errors with the probe's tags (raw protos: burnysc2's lookup
        fails on newer ids)."""
        probe, tags = self._probe, self._probe_tags
        assert probe is not None
        names = {tag: name for name, tag in self.tags.items()}
        obs = bot.state.response_observation
        for action in obs.actions:
            if not action.HasField("action_raw") or not action.action_raw.HasField("unit_command"):
                continue
            cmd = action.action_raw.unit_command
            mine = sorted(names[x] for x in set(cmd.unit_tags) & tags)
            if mine or (not cmd.unit_tags and cmd.ability_id == AbilityId[probe.ability].value):
                probe.echo_tags.append(mine)
                probe.echo_abilities.append(int(cmd.ability_id))
        for error in obs.action_errors:
            if error.unit_tag in tags:
                probe.errors.append([int(error.ability_id), int(error.result)])

    # ------------------------------------------------------------ trials

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The trial's units (the rig set auto_deploy's mode for it)."""
        kind = trial.kind
        self.over = False
        self.mobile_seen, self.first = set(), {}
        me = player(bot.player_id)
        if kind == "crawlers":
            await bot.client.debug_create_unit([(SPINE, 1, self.a, me), (SPORE, 1, self.a2, me)])
            await bot.client.move_camera(bot.start_location)
        else:
            back = self.la.towards(self.lb, -1.5)
            units = [(LURKER, LURKERS, back, me), (ZERGLING, LINGS, self.la, me)]
            if kind == "way":
                foe = player(3 - bot.player_id)
                units.append((MARINE, MARINES, self.lb.towards(self.la, -3.0), foe))
            await bot.client.debug_create_unit(units)
            await bot.client.move_camera(self.la.towards(self.lb, LURKER_GAP / 2))
        self.step_name, self.since = "spawned", bot.time

    def mine(self, bot: CopilotBot, trial: DeployTrial) -> list[Unit]:
        return [u for u in bot.all_own_units if u.tag in trial.tags]

    async def _crawlers(self, bot: CopilotBot, trial: DeployTrial, t: float) -> None:
        assert self.human is not None
        if self.step_name == "spawned":
            crawlers = [u for u in bot.structures if u.type_id in ROOTED]
            if len(crawlers) < 2:
                if t - self.since > 3.0:
                    trial.notes.append("the crawlers did not spawn")
                    await self._cleanup(bot)
                return
            trial.tags = [u.tag for u in crawlers]
            await self.human.move(trial.tags, self.b)
            self.step_name, self.order_t = "heard", t
            return
        units = self.mine(bot, trial)
        self.mobile_seen |= {u.tag for u in units if u.type_id in UPROOTED}
        if self.step_name == "heard":
            if len(self.mobile_seen) == len(trial.tags):
                trial.heard, trial.undeploy_s = True, round(t - self.order_t, 2)
                self.step_name = "walk"
            elif t - self.order_t > HEARD_S and not any(_busy(u) for u in units):
                trial.heard = False  # the game dropped it: the human uproots them itself
                for u in units:
                    if u.type_id in UPROOT:
                        await self.human.order([u.tag], UPROOT[u.type_id])
                self.step_name = "uprooting"
            return
        self._watch_move(bot, trial, units)
        if self.step_name == "uprooting":
            if self._uprooted(trial, units, t):
                await self._move_each(trial.tags, self.b)
                self._move_from = {u.tag: u.position for u in units}
                self._move_steps, self._move_t, self._resent = 0, t, False
                self.step_name = "walk"
            elif t - self.order_t > MOVE_LIMIT_S:
                trial.notes.append("not uprooted by the human")
                await self._cleanup(bot)
            return
        going = {"walk": self.b, "to_c": self.c, "back": self.a}.get(self.step_name)
        if going is not None and not self._resent and t - self._move_t >= RESEND_S:
            # one that never set off (the game dropped the move): the human clicks again
            still = [
                u.tag
                for u in units
                if u.type_id in UPROOTED
                and not u._proto.orders
                and u.tag in self._move_from
                and u.position.distance_to(self._move_from[u.tag]) < 0.5
            ]
            self._resent = True
            if still:
                trial.resent += len(still)
                await self.human.move(still, going)
        if self.step_name == "walk":
            done = [u for u in units if u.type_id in ROOTED and u.tag in self.mobile_seen]
            if units and len(done) == len(units) and not any(_busy(u) for u in units):
                trial.redeploy_s = round(t - self.order_t, 2)
                trial.spots = [_p(u.position) for u in units]
                trial.on_creep = [self._footprint_creep(bot, u.position) for u in units]
                trial.from_point = sorted(round(u.distance_to(self.b), 2) for u in units)
                trial.spread = _spread(units)
                for u in units:  # yours: uproot, then C (off creep)
                    if u.type_id in UPROOT:
                        await self.human.order([u.tag], UPROOT[u.type_id])
                self.mobile_seen = set()
                self.step_name, self.order_t = "uproot_for_c", t
            elif t - self.order_t > MOVE_LIMIT_S:
                trial.notes.append(f"not rooted near B in {MOVE_LIMIT_S} s")
                await self._cleanup(bot)
            return
        if self.step_name == "uproot_for_c":
            if self._uprooted(trial, units, t):
                self._no_creep0 = self._stat(bot, "no_creep")
                await self._move_each(trial.tags, self.c)
                self._move_from = {u.tag: u.position for u in units}
                self._move_steps, self._move_t, self._resent = 0, t, False
                self.step_name, self.order_t = "to_c", t
            elif t - self.order_t > MOVE_LIMIT_S:
                trial.notes.append("not uprooted for C")
                await self._cleanup(bot)
            return
        if self.step_name == "to_c":
            idle = [u for u in units if not u._proto.orders and u.distance_to(self.c) <= 5.0]
            if units and len(idle) == len(units) and all(u.type_id in UPROOTED for u in units):
                self.step_name, self.since = "at_c", t
            elif any(u.type_id in ROOTED for u in units) or t - self.order_t > MOVE_LIMIT_S:
                trial.stayed_off_creep = False
                trial.notes.append("rooted on the way to C, or never stopped there")
                await self._cleanup(bot)
            return
        if self.step_name == "at_c":
            if any(u.type_id in ROOTED or _busy(u) for u in units):
                trial.stayed_off_creep = False
            if t - self.since >= OFF_CREEP_WAIT_S:
                if trial.stayed_off_creep is None:
                    trial.stayed_off_creep = True
                trial.no_creep = self._stat(bot, "no_creep") - self._no_creep0
                await self._move_each(trial.tags, self.a)
                self._move_from = {u.tag: u.position for u in units}
                self._move_steps, self._move_t, self._resent = 0, t, False
                self.mobile_seen = set()
                self.step_name, self.order_t = "back", t
            return
        # back to A, on creep: rooted again
        if all(u.type_id in ROOTED for u in units) and not any(_busy(u) for u in units):
            trial.rooted_back_s = round(t - self.order_t, 2)
            await self._cleanup(bot)
        elif t - self.order_t > MOVE_LIMIT_S:
            trial.notes.append(f"not rooted back at A in {MOVE_LIMIT_S} s")
            for u in units:
                creep = self._footprint_creep(
                    bot, Point2((round(u.position.x), round(u.position.y)))
                )
                trial.notes.append(
                    f"{u.type_id.name} at {_p(u.position)}, {u.distance_to(self.a):.1f} from A, "
                    f"orders {[o.ability_id for o in u._proto.orders]}, creep under it {creep}"
                )
            await self._cleanup(bot)

    async def _move_each(self, tags: list[int], point: Point2) -> None:
        """The human moves each crawler with its own command: one move to an uprooted spine and
        spore together, the game carried out for the spine only (no echo, no order for the
        spore; facts' crawlers_up_move)."""
        assert self.human is not None
        for tag in tags:
            await self.human.move([tag], point)

    def _watch_move(self, bot: CopilotBot, trial: DeployTrial, units: list[Unit]) -> None:
        """For WATCH_STEPS after the human's move to B: each step's echo (its crawlers, by
        type) and each crawler's orders (raw ids)."""
        if not self._move_from or self._move_steps >= WATCH_STEPS:
            return
        self._move_steps += 1
        tags = set(trial.tags)
        names = {u.tag: u.type_id.name for u in units}
        echoed: list[str] = []
        for action in bot.state.response_observation.actions:
            if action.HasField("action_raw") and action.action_raw.HasField("unit_command"):
                cmd = action.action_raw.unit_command
                echoed += [names.get(x, str(x)) for x in cmd.unit_tags if x in tags]
        orders = {names[u.tag]: [o.ability_id for o in u._proto.orders] for u in units}
        trial.move_watch.append({"echoed": sorted(echoed), "orders": orders})

    def _uprooted(self, trial: DeployTrial, units: list[Unit], t: float) -> bool:
        """Every crawler uprooted, done with it, for HAND_S: a move sent as the uproot ends is
        dropped (the first runs' spore stayed, and rooted again where it was)."""
        if (
            len(self.mobile_seen) == len(trial.tags)
            and all(u.type_id in UPROOTED for u in units)
            and not any(_busy(u) for u in units)
        ):
            if self._mobile_at is None:
                self._mobile_at = t
            return t - self._mobile_at >= HAND_S
        self._mobile_at = None
        return False

    def _footprint_creep(self, bot: CopilotBot, p: Point2) -> bool:
        cells = [p.offset((dx, dy)) for dx in (-0.5, 0.5) for dy in (-0.5, 0.5)]
        return all(bot.has_creep(c) for c in cells)

    def _stat(self, bot: CopilotBot, key: str) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "stats", {}).get(key, 0))

    def along(self, p: Point2) -> float:
        d = (self.lb - self.la) / max(self.la.distance_to(self.lb), 1e-6)
        return float((p.x - self.la.x) * d.x + (p.y - self.la.y) * d.y)

    async def _a_move(self, bot: CopilotBot, trial: DeployTrial, t: float) -> None:
        """The synthetic human: F2 (all the army selected), then an A-move of it all to B."""
        assert self.human is not None
        await self.human.select_army()
        army = [u.tag for u in bot.units if u.type_id in (LURKER, LURKER_DOWN, ZERGLING)]
        await self.human.order(army, AbilityId.ATTACK_ATTACK, self.lb)
        self.order_t = t
        self.first = {u.tag: u.position for u in bot.units if u.tag in trial.tags}

    def _lurker_units(self, bot: CopilotBot) -> list[Unit]:
        return [u for u in bot.units if u.type_id in (LURKER, LURKER_DOWN)]

    async def _lurkers(self, bot: CopilotBot, trial: DeployTrial, t: float) -> None:
        assert self.human is not None
        if self.step_name == "spawned":
            lurkers = self._lurker_units(bot)
            if len(lurkers) < LURKERS:
                return
            trial.tags = [u.tag for u in lurkers]
            if not trial.on:
                await self.human.order(trial.tags, BURROW)
            self.step_name = "deploying"
            return
        units = [u for u in bot.units if u.tag in trial.tags]
        if self.step_name == "deploying":
            if units and all(u.type_id == LURKER_DOWN and not _busy(u) for u in units):
                if trial.on:
                    trial.default_deploy_s = round(t - self.since, 2)
                await self._a_move(bot, trial, t)
                self.step_name = "go"
            elif t - self.since > DEPLOY_WAIT_S:
                trial.notes.append(f"not burrowed in {DEPLOY_WAIT_S} s")
                await self._cleanup(bot)
            return
        self.mobile_seen |= {u.tag for u in units if u.type_id == LURKER}
        if trial.undeploy_s is None and len(self.mobile_seen) == len(trial.tags):
            trial.undeploy_s = round(t - self.order_t, 2)
        if not trial.on:
            if t - self.order_t >= OFF_WATCH_S:
                moved = [u.position.distance_to(self.first[u.tag]) for u in units]
                trial.moved = round(max(moved, default=0.0), 2)
                trial.from_point = sorted(round(u.distance_to(self.lb), 2) for u in units)
                await self._cleanup(bot)
            return
        lings = bot.units(ZERGLING)
        for u in units:  # its burrow begins: where it is against the lings' front now
            planned = self._planned(bot, u)  # its place, while auto_deploy still has it
            if planned is not None:
                self._planned_at[u.tag] = planned
            starting = u.type_id == LURKER_DOWN or any(
                o.ability_id in (BURROW.value, 3661) for o in u._proto.orders
            )
            if starting and u.tag in self.mobile_seen and u.tag not in self._burrowed and lings:
                self._burrowed.add(u.tag)
                alongs = [self.along(z.position) for z in lings]
                trial.burrow_gaps.append(round(self.along(u.position) - max(alongs), 2))
                middle = sum(alongs) / len(alongs)
                trial.middle_gaps.append(round(self.along(u.position) - middle, 2))
                spot = self._planned_at.get(u.tag)
                if spot is not None:
                    trial.planned_gaps.append(round(self.along(spot) - max(alongs), 2))
        done = [u for u in units if u.type_id == LURKER_DOWN and u.tag in self.mobile_seen]
        if units and len(done) == len(units) and not any(_busy(u) for u in units):
            trial.redeploy_s = round(t - self.order_t, 2)
            trial.front_gap = min(trial.burrow_gaps, default=None)
            self._where(bot, trial, units)
            await self._cleanup(bot)
        elif t - self.order_t > MOVE_LIMIT_S:
            trial.notes.append(f"not burrowed again in {MOVE_LIMIT_S} s")
            self._where(bot, trial, units)
            await self._cleanup(bot)

    def _planned(self, bot: CopilotBot, u: Unit) -> Point2 | None:
        """The place auto_deploy planned for this lurker (its march's line and slot), if any."""
        track = getattr(bot.copilot.behaviors[SKILL], "tracks", {}).get(u.tag)
        march = getattr(track, "march", None)
        if march is None or LURKER.name not in march.frames or u.tag not in march.across:
            return None
        spot = march.frames[LURKER.name].spot((u.position.x, u.position.y), march.across[u.tag])
        return Point2(spot)

    def _where(self, bot: CopilotBot, trial: DeployTrial, units: list[Unit]) -> None:
        lings = bot.units(ZERGLING)
        trial.spots = [_p(u.position) for u in units]
        trial.from_point = sorted(round(u.distance_to(self.lb), 2) for u in units)
        trial.spread = _spread(units)
        if lings and units:
            front = max(self.along(z.position) for z in lings)
            trial.end_front_gap = round(min(self.along(u.position) for u in units) - front, 2)

    async def _way(self, bot: CopilotBot, trial: DeployTrial, t: float) -> None:
        for e in bot.enemy_units:
            e.hold_position()  # the rig's (debug_control_enemy): they stay where they are
        if self.step_name == "spawned":
            lurkers = self._lurker_units(bot)
            if len(lurkers) < LURKERS or len(bot.enemy_units(MARINE)) < MARINES:
                return
            trial.tags = [u.tag for u in lurkers]
            await self._a_move(bot, trial, t)  # at once: before they burrow by themselves
            self.step_name = "way"
            return
        units = [u for u in bot.units if u.tag in trial.tags]
        if self.step_name == "way":
            done = [u for u in units if u.type_id == LURKER_DOWN]
            if units and len(done) == len(units) and not any(_busy(u) for u in units):
                trial.on_way_from_b = sorted(round(u.distance_to(self.lb), 2) for u in units)
                marines = [e.tag for e in bot.enemy_units]
                if marines:
                    await bot.client.debug_kill_unit(marines)
                self.mobile_seen = set()
                self.step_name, self.since = "resume", t
            elif t - self.order_t > MOVE_LIMIT_S:
                trial.notes.append(f"not burrowed on the way in {MOVE_LIMIT_S} s")
                await self._cleanup(bot)
            return
        self.mobile_seen |= {u.tag for u in units if u.type_id == LURKER}
        there = [
            u
            for u in units
            if u.type_id == LURKER_DOWN
            and u.tag in self.mobile_seen
            and u.distance_to(self.lb) <= NEAR
        ]
        if units and len(there) == len(units) and not any(_busy(u) for u in units):
            trial.resumed_s = round(t - self.since, 2)
            trial.from_point = sorted(round(u.distance_to(self.lb), 2) for u in units)
            await self._cleanup(bot)
        elif t - self.since > MOVE_LIMIT_S:
            trial.from_point = sorted(round(u.distance_to(self.lb), 2) for u in units)
            trial.notes.append(f"not burrowed again near B in {MOVE_LIMIT_S} s")
            await self._cleanup(bot)

    async def _cleanup(self, bot: CopilotBot) -> None:
        """The trial's steps are done: the rig ends it in this step (done), and cleanup kills
        what it made."""
        self.over = True

    async def _facts_done(self, bot: CopilotBot) -> None:
        await self._kill_all(bot)
        self.stage = "trials"

    async def _kill_all(self, bot: CopilotBot) -> None:
        """Every unit of ours and theirs but the arena's keepers (our hatchery, the depot, the
        enemy's town hall) and the crawlers of a finished trial."""
        tags = [u.tag for u in bot.units]
        tags += [u.tag for u in bot.structures if u.type_id in ROOTED | UPROOTED]
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)
        self.step_name = ""

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await self._kill_all(bot)

    # ------------------------------------------------------------ the verdict

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        r.stats = dict(getattr(bot.copilot.behaviors[SKILL], "stats", {}))
        r.refusals = refusals(bot, SKILL)
        listed = r.abilities
        done = self.trials(rig)
        crawlers = [x for x in done if x.kind == "crawlers"]
        on = [x for x in done if x.kind == "lurkers" and x.on]
        off = [x for x in done if x.kind == "lurkers" and not x.on]
        way = [x for x in done if x.kind == "way"]
        far = bot.copilot.cfg.macro.auto_deploy.far
        r.checks = {
            "facts": len(r.probes) == 6,
            "abilities_listed": AbilityId.SPINECRAWLERUPROOT_SPINECRAWLERUPROOT.value
            in listed.get("SPINECRAWLER", [])
            and AbilityId.SPINECRAWLERROOT_SPINECRAWLERROOT.value
            in listed.get("SPINECRAWLERUPROOTED", [])
            and AbilityId.SPORECRAWLERUPROOT_SPORECRAWLERUPROOT.value
            in listed.get("SPORECRAWLER", [])
            and AbilityId.SPORECRAWLERROOT_SPORECRAWLERROOT.value
            in listed.get("SPORECRAWLERUPROOTED", [])
            and BURROW.value in listed.get("LURKERMP", [])
            and AbilityId.BURROWUP_LURKER.value in listed.get("LURKERMPBURROWED", []),
            "crawlers_rooted_on_creep_at_b": bool(crawlers)
            and all(
                x.redeploy_s is not None
                and x.on_creep
                and all(x.on_creep)
                and max(x.from_point, default=99.0) <= NEAR
                for x in crawlers
            ),
            "crawlers_apart": bool(crawlers) and all((x.spread or 0.0) >= 2.0 for x in crawlers),
            "crawlers_stayed_off_creep": bool(crawlers)
            and all(x.stayed_off_creep and x.no_creep >= 1 for x in crawlers),
            "crawlers_rooted_back": bool(crawlers)
            and all(x.rooted_back_s is not None for x in crawlers),
            "lurkers_burrowed": bool(on) and all(x.default_deploy_s is not None for x in on),
            "lurkers_burrowed_again": bool(on) and all(x.redeploy_s is not None for x in on),
            "lurkers_at_the_front": bool(on)
            and all(
                x.planned_gaps
                and min(x.planned_gaps) >= 0.0
                and x.burrow_gaps
                and min(x.burrow_gaps) >= FRONT
                for x in on
            ),
            "on_the_way": bool(way)
            and all(x.on_way_from_b and min(x.on_way_from_b) > far for x in way),
            "resumed": bool(way) and all(x.resumed_s is not None for x in way),
        }
        if off:
            r.checks["off_stays"] = all(x.moved is not None and x.moved < STAYED for x in off)
        trials = [asdict(t) for t in self.trials(rig)]
        bot.telemetry.emit("zerg_deploy_results", **asdict(r), trials=trials)

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)  # the rig adds a game error and trials not finished

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return asdict(self.r)

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return value_rows(self.trials(rig))


def value_rows(trials: list[DeployTrial]) -> list[dict[str, Any]]:
    """--compare's row for the value report (scenarios/value.py): the lurkers' distance from
    your A-move's point at the end of a lurker trial, the mean of every lurker (on: where they
    burrowed again; off: where they stayed burrowed). None without an off trial."""

    def side(on: bool) -> float | None:
        far = [d for x in trials if x.kind == "lurkers" and x.on == on for d in x.from_point]
        return round(sum(far) / len(far), 2) if far else None

    on, off = side(True), side(False)
    if on is None or off is None:
        return []
    return [value_row("lurkers from your A-move's point (cells)", on, off, "lower")]


def spec(cfg: Config, *, compare: bool = False, **_: object) -> DeploySpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return DeploySpec(compare)


def run(cfg: Config, *, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, compare=compare))
