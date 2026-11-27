"""deploy_observer: the observer's surveillance mode (Zerg: the overseer's oversight, --race
zerg) on once it stops, off for your order, on again where it got to, and not while in danger:
support_safety takes it away first (auto_deploy's detector rows; the coordinator, 2026-11-26:
"停下来就开，你移动它就关，到了再开", "挨打时先躲，部署等它安全"). Unattended, without
realtime, micro only, in the shared arena (scenarios/arena.py): about a minute of wall time.

  stop    one observer at A, idle: its surveillance by itself (settle_s 2 + the morph)
  alone   the synthetic human selects it (F2: the only army unit) and moves it to B, 12 away.
          Measured, not judged: the game drops an order to a lone deployed unit without an
          echo or an error, as a sieged tank's (auto_deploy's docstring; measured here),
          so the copilot cannot see it. With others in the order it can (group)
  group   2 zealots join it at B; F2 and an attack-move of the three to C, 12 on: off, it
          follows, on again near C (arrive_s after the group's order)
  danger  a new observer at A, on; then an enemy marine 4 from it and an enemy observer (the
          detector the marine needs) by it, held there: support_safety turns it mobile and
          takes it out of the marine's range; auto_deploy turns it on again only once it is
          safe (never while the marine has it in range + reach_margin), away from the marine
Rule 3: the game's own list of abilities for both forms (MORPH_SURVEILLANCEMODE 3741,
MORPH_OBSERVERMODE 3739; Zerg: MORPH_OVERSIGHTMODE 3743, MORPH_OVERSEERMODE 3745) is recorded.
"""  # noqa: RUF002 (the coordinator's words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable
from scenarios.protoss_rig import spawn
from scenarios.synthetic_human import SyntheticHuman
from scenarios.terran_rig import available, refusals

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
GAP = 12.0  # A -> B -> C
NEAR = 3.0  # on again this close to where it was sent
ON_LIMIT_S = 8.0  # stopped: on by now
MOVE_LIMIT_S = 16.0  # your order: on again near its point by now
UNHEARD_S = 2.0  # alone: no echo of your order and still on this long: the game dropped it
DANGER_LIMIT_S = 25.0  # the marine: out and on again by now
MARINE_FROM = 4.0
MARINE_RANGE = 5.0  # unverified: the game data's is recorded
REACH_MARGIN = 1.0  # support_safety's reach_margin


@dataclass(frozen=True)
class Detector:
    mobile: UnitTypeId
    fixed: UnitTypeId
    on: int  # the deploy ability
    off: int


KINDS = {
    "protoss": Detector(
        UnitTypeId.OBSERVER,
        UnitTypeId.OBSERVERSIEGEMODE,
        AbilityId.MORPH_SURVEILLANCEMODE.value,
        AbilityId.MORPH_OBSERVERMODE.value,
    ),
    "zerg": Detector(
        UnitTypeId.OVERSEER,
        UnitTypeId.OVERSEERSIEGEMODE,
        AbilityId.MORPH_OVERSIGHTMODE.value,
        AbilityId.MORPH_OVERSEERMODE.value,
    ),
}


@dataclass
class Trial:
    name: str
    on_s: float | None = None  # stopped / sent -> on again (where it should be)
    off_s: float | None = None  # sent (or the marine came) -> mobile
    heard: bool | None = None  # alone, group: auto_deploy saw your order (your_orders grew)
    errors: list[str] = field(default_factory=list)  # alone: the game's errors on it then
    end_from_point: float | None = None  # alone, group: where it turned on, from B / C
    hit: bool = False  # danger: it lost life
    fled: float | None = None  # danger: its farthest from where it stood
    on_from_marine: float | None = None  # danger: where it turned on again, from the marine
    on_in_danger: int = 0  # danger: steps on (or turning on) with the marine's range on it
    alive: bool = True
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    race: str
    trials: list[Trial] = field(default_factory=list)
    abilities: dict[str, list[int]] = field(default_factory=dict)  # form -> the game's list
    marine_range: float | None = None
    alone_heard: bool | None = None  # the move to it alone was seen (measured, not judged)
    stats: dict[str, int] = field(default_factory=dict)
    safety_moved: int = 0
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)


class DetectorScenario:
    micro_only = True  # the arena: no base, no workers

    def __init__(self, race: str) -> None:
        self.kind = KINDS[race]
        self.r = Results(race)
        self.plan = ["stop", "alone", "group", "danger"]
        self.phase = "next"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.a = Point2((0.0, 0.0))
        self.b = Point2((0.0, 0.0))
        self.c = Point2((0.0, 0.0))
        self.tag: int | None = None
        self.mobile_seen = False
        self.heard_before = 0
        self.stood = Point2((0.0, 0.0))
        self.marine: Point2 | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.copilot.auto_group.enabled = False  # its feature layer is for the F2 only
        await bot.client.debug_control_enemy()
        center = bot.game_info.map_center
        self.a = find_pathable(bot, center)
        self.b = self.a + Point2((GAP, 0.0))
        self.c = self.b + Point2((0.0, GAP if self.b.y < center.y else -GAP))
        data = bot.game_data.units.get(UnitTypeId.MARINE.value)
        weapons = list(data._proto.weapons) if data is not None else []
        self.r.marine_range = float(weapons[0].range) if weapons else None
        self.since = bot.time

    # ------------------------------------------------------------ helpers

    def unit(self, bot: CopilotBot) -> Unit | None:
        return next((u for u in bot.units if u.tag == self.tag), None)

    def fixed(self, u: Unit) -> bool:
        return u.type_id == self.kind.fixed and not self.busy(u)

    def busy(self, u: Unit) -> bool:
        return any(o.ability_id in (self.kind.on, self.kind.off) for o in u._proto.orders)

    def heard(self, bot: CopilotBot) -> int:
        return int(getattr(bot.copilot.behaviors[SKILL], "stats", {}).get("your_orders", 0))

    async def _abilities(self, bot: CopilotBot, u: Unit) -> None:
        if u.type_id.name not in self.r.abilities and not self.busy(u):
            lists = await available(bot, [u.tag])
            self.r.abilities[u.type_id.name] = lists.get(u.tag, [])

    async def _cleanup(self, bot: CopilotBot) -> None:
        tags = [u.tag for u in bot.units] + [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)
        self.tag, self.marine = None, None
        self.phase, self.since = "next", bot.time

    # ------------------------------------------------------------ the steps

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "next":
            if t - self.since < 1.0:  # the last trial's units gone
                return
            if len(self.r.trials) == len(self.plan):
                await self._end(bot)
                return
            trial = Trial(self.plan[len(self.r.trials)])
            self.r.trials.append(trial)
            if trial.name in ("stop", "danger") or self.tag is None:
                await spawn(bot, self.kind.mobile, self.a)
            self.phase, self.since = "spawned", t
            return
        trial = self.r.trials[-1]
        u = self.unit(bot)
        if self.phase == "spawned":
            if u is None:
                found = [x for x in bot.units if x.type_id == self.kind.mobile]
                if not found:
                    return
                self.tag, u = found[0].tag, found[0]
                self.since = t
            await self._abilities(bot, u)
            self.phase = "wait_on"
            return
        if u is None:
            trial.alive = False
            trial.notes.append(f"lost in {self.phase}")
            await self._cleanup(bot)
            return
        await self._abilities(bot, u)
        if self.phase == "wait_on":
            await self._wait_on(bot, trial, u, t)
        elif self.phase == "sent":
            await self._sent(bot, trial, u, t)
        elif self.phase == "danger":
            await self._danger(bot, trial, u, t)

    async def _wait_on(self, bot: CopilotBot, trial: Trial, u: Unit, t: float) -> None:
        """Stopped: on by itself; then the trial's own part."""
        if not self.fixed(u):
            if t - self.since > ON_LIMIT_S:
                trial.notes.append(f"not on in {ON_LIMIT_S} s")
                await self._cleanup(bot)
            return
        if trial.name == "stop":
            trial.on_s = round(t - self.since, 2)
            self.phase, self.since = "next", t  # the same one goes on to "alone"
            return
        assert self.human is not None
        if trial.name == "danger":
            self.stood = u.position
            self.marine = u.position.towards(self.b, MARINE_FROM)
            await spawn(bot, UnitTypeId.MARINE, self.marine, 1, own=False)
            await spawn(bot, UnitTypeId.OBSERVER, u.position.towards(self.b, 1.0), 1, own=False)
            self.mobile_seen, self.phase, self.since = False, "danger", t
            return
        tags = [u.tag]
        point = self.b
        if trial.name == "group":
            point = self.c
            tags += [z.tag for z in bot.units(UnitTypeId.ZEALOT)]
        await self.human.select_army()  # F2: what it orders is selected, as Steven's would be
        ability = AbilityId.MOVE_MOVE if trial.name == "alone" else AbilityId.ATTACK_ATTACK
        await self.human.order(tags, ability, point)
        self.heard_before = self.heard(bot)
        self.mobile_seen, self.phase, self.since = False, "sent", t

    async def _sent(self, bot: CopilotBot, trial: Trial, u: Unit, t: float) -> None:
        point = self.b if trial.name == "alone" else self.c
        if trial.heard is None and t - self.since >= 0.5:
            trial.heard = self.heard(bot) > self.heard_before
        if t - self.since <= 1.0:  # does the game say anything about an order it drops?
            for e in bot.state.action_errors:
                if e.unit_tag == u.tag:
                    trial.errors.append(f"{e.ability_id}:{e.result}")
        if u.type_id == self.kind.mobile and not self.mobile_seen:
            self.mobile_seen = True
            trial.off_s = round(t - self.since, 2)
        if self.mobile_seen and self.fixed(u):
            trial.on_s = round(t - self.since, 2)
            trial.end_from_point = round(u.position.distance_to(point), 2)
            await self._after(bot, trial)
        elif trial.heard is False and not self.mobile_seen and t - self.since > UNHEARD_S:
            trial.notes.append("the order was not seen: it stays on")  # nothing to wait for
            trial.end_from_point = round(u.position.distance_to(point), 2)
            await self._after(bot, trial)
        elif t - self.since > MOVE_LIMIT_S:
            trial.notes.append(f"not on again in {MOVE_LIMIT_S} s ({u.type_id.name})")
            trial.end_from_point = round(u.position.distance_to(point), 2)
            await self._after(bot, trial)

    async def _after(self, bot: CopilotBot, trial: Trial) -> None:
        if trial.name == "alone":  # the group joins it where it is (B, or wherever it got)
            u = self.unit(bot)
            await spawn(bot, UnitTypeId.ZEALOT, u.position if u is not None else self.b, 2)
            self.phase, self.since = "next", bot.time
            return
        await self._cleanup(bot)

    async def _danger(self, bot: CopilotBot, trial: Trial, u: Unit, t: float) -> None:
        marines = bot.enemy_units(UnitTypeId.MARINE)
        for e in bot.enemy_units:
            e.hold_position()  # the rig's (debug_control_enemy): they stay where they are
        if u.health < u.health_max or (u.shield_max > 0 and u.shield < u.shield_max):
            trial.hit = True
        trial.fled = round(max(trial.fled or 0.0, u.position.distance_to(self.stood)), 2)
        if u.type_id == self.kind.mobile and not self.mobile_seen:
            self.mobile_seen = True
            trial.off_s = round(t - self.since, 2)
        reach = (self.r.marine_range or MARINE_RANGE) + REACH_MARGIN
        exposed = any(m.distance_to(u) - m.radius - u.radius <= reach for m in marines)
        turning_on = any(o.ability_id == self.kind.on for o in u._proto.orders)
        if self.mobile_seen and exposed and (u.type_id == self.kind.fixed or turning_on):
            trial.on_in_danger += 1
        if self.mobile_seen and self.fixed(u):
            trial.on_s = round(t - self.since, 2)
            if marines:
                trial.on_from_marine = round(float(min(m.distance_to(u) for m in marines)), 2)
            await self._cleanup(bot)
        elif t - self.since > DANGER_LIMIT_S:
            trial.notes.append(f"not out and on again in {DANGER_LIMIT_S} s ({u.type_id.name})")
            await self._cleanup(bot)

    # ------------------------------------------------------------ the verdict

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        r.stats = dict(getattr(bot.copilot.behaviors[SKILL], "stats", {}))
        r.safety_moved = int(getattr(bot.copilot.behaviors["support_safety"], "moved", 0))
        r.refusals = {
            **refusals(bot, SKILL),
            **{f"safety/{k}": n for k, n in refusals(bot, "support_safety").items()},
        }
        by = {x.name: x for x in r.trials}
        k = self.kind
        listed = r.abilities
        reach = (r.marine_range or MARINE_RANGE) + REACH_MARGIN
        # alone is measured, not judged: the game drops an order to a lone deployed unit
        # without an echo or an error (`errors`), as a sieged tank's
        r.alone_heard = by["alone"].heard
        r.checks = {
            "on_when_stopped": by["stop"].on_s is not None,
            "group_off_and_on_there": by["group"].on_s is not None
            and _within(by["group"].end_from_point, NEAR),
            "danger_out_first": by["danger"].off_s is not None and by["danger"].alive,
            "danger_on_only_when_safe": by["danger"].on_in_danger == 0
            and by["danger"].on_s is not None
            and (by["danger"].on_from_marine or -1.0) > reach,  # None: -1, not safe
            "abilities_listed": k.on in listed.get(k.mobile.name, [])
            and k.off in listed.get(k.fixed.name, []),
            "no_refusal": not r.refusals,
        }
        bot.telemetry.emit("deploy_observer_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "deploy_observer",
            "verdict": verdict,
            **asdict(self.r),
            "checks": checks,
        }


def _within(value: float | None, most: float) -> bool:
    """Measured and at most `most` (0.0 is a value: not "or" it away)."""
    return value is not None and value <= most


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "protoss"
    if race not in KINDS:
        print(f"[deploy_observer] --race protoss or zerg, not {race}")
        return 2
    scenario = DetectorScenario(race)
    limit = int(30 + ON_LIMIT_S * 2 + MOVE_LIMIT_S * 2 + DANGER_LIMIT_S + 10)
    played = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {SKILL: {"mode": "auto"}},
            "auto_group": {"enabled": True},  # its feature layer: the synthetic human's F2
        },
    )
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix=f"scenario-deploy_observer-{race}",
        scenario=arena(scenario, keep=(SKILL,), keep_map=True),
        game_time_limit=limit,
        random_seed=1,
    )
    results = scenario.report(outcome.error)
    results["wall_s"] = outcome.wall_seconds
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[deploy_observer] {race}: {results['verdict']}")
    shown = ("checks", "alone_heard", "abilities", "stats", "safety_moved", "refusals")
    for key in (*shown, "marine_range"):
        print(f"  {key}: {results[key]}")
    for trial in results["trials"]:
        print(f"  trial: {trial}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
