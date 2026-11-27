"""auto_cancel: on and off, what a cancel keeps when enemies destroy work in progress (Steven,
2026-11-25: "比如说马上被打爆了, Copilot 可以做吗"; copilot/macro/auto_cancel.py, deviation 150).
Plays Zerg on Simple64, unattended, not realtime; about 40 s.

Setup (debug): 5000 / 5000, the starting drones killed (no income: the bank moves only by the
trials), a roach warren, overlords, the copilot's other assists off. Two trials, auto_cancel on
then off, each at its own spot by the main:

  build     a drone builds an evolution chamber (75) there
  cocoon    a roach (debug) morphs into a ravager (25 / 75)
  research  a spawning pool (debug) researches zergling speed (100 / 100)

Once each runs (the cocoon: COCOON_WAIT_S, past your human_hold_s after the morph order), ATTACKERS
enemy roaches (debug, under debug_control_enemy) attack each target until it is gone (cancelled
or destroyed), or TRIAL_S. Per trial: the bank's change, drones back, the roach back (counted the
step its cocoon is a roach again: the attackers may kill it after, which is not the cancel's
doing; lean 2026-11-26 failed 1 in 3 so, "roaches 1 -> 0"), what auto_cancel sent, and the
cocoon's hit points while attacked and the roach's when it came back.

PASS: on, the evolution chamber and the cocoon are cancelled (the drone and the roach come back)
and the research is not (the game refunds it when the pool dies); off, nothing is; on keeps at
least MIN_SAVED more minerals + gas (the bank, a drone at 50, a roach at 100).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.cancel_refunds import ASSISTS_OFF
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

ATTACKERS = 6
# roaches: run 1's zerglings hardly hurt a cocoon (its armor); it hatched first
ATTACKER = UnitTypeId.ROACH
COCOON_WAIT_S = 6.0  # human_hold_s (5) after the morph order, and a step
BUILD_WAIT_S = 1.0  # the chamber's construction has begun
TRIAL_S = 35.0
SETTLE_S = 2.0
MIN_SAVED = 150
DRONE_VALUE = 50
ROACH_VALUE = 100
RETARGET_S = 0.5
END_S = 150.0


@dataclass
class Trial:
    mode: str  # on | off
    spot: tuple[float, float] = (0.0, 0.0)
    bank_before: list[int] = field(default_factory=list)
    bank_after: list[int] = field(default_factory=list)
    drones_before: int = 0
    drones_after: int = 0
    roaches_before: int = 0
    roaches_after: int = 0  # at the trial's end (the attackers may have killed it since)
    roach_back: bool = False  # its cocoon became the roach again (a cancel)
    roach_back_hp: float = 0.0  # its hit points then
    cocoon_hp: list[str] = field(default_factory=list)  # "s.s hp" while attacked, each change
    chamber: str = ""  # cancelled | destroyed | ""
    cocoon: str = ""
    research: str = ""
    sent: list[str] = field(default_factory=list)  # auto_cancel's items in this trial
    kept: float = 0.0  # the bank's change + drones and roaches back, minerals + gas
    notes: list[str] = field(default_factory=list)


@dataclass
class Results:
    trials: list[Trial] = field(default_factory=list)
    saved: float = 0.0  # on's kept less off's
    ok: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class AutoCancelScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.phase = "start"
        self.since = 0.0
        self.trial: Trial | None = None
        self.targets: dict[str, int] = {}  # what -> tag
        self.attacking: set[str] = set()
        self._retarget = 0.0
        self._items_before = 0
        self._spot = Point2((0.0, 0.0))
        self._roach = 0

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="auto_cancel")
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()

    def cancel(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors["auto_cancel"]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            await self._prepare(bot)
            self.phase, self.since = "settle", t
        elif self.phase == "settle" and t - self.since >= SETTLE_S:
            await self._begin(bot, "on" if not self.results.trials else "off")
        elif self.phase in ("orders", "run"):
            await self._run(bot, t)
        if t >= END_S and not self.finished:
            self.results.notes.append("out of time")
            self._finish()
            await bot.client.leave()

    async def _prepare(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        await bot.client.debug_kill_unit([u.tag for u in bot.workers])
        await bot.client.debug_all_resources()
        start, center = bot.start_location, bot.game_info.map_center
        warren = await bot.find_placement(
            UnitTypeId.ROACHWARREN, near=start.towards(center, -7), max_distance=12
        )
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.ROACHWARREN, 1, warren or start.towards(center, -7), me),
                (UnitTypeId.OVERLORD, 3, start, me),
            ]
        )

    async def _begin(self, bot: CopilotBot, mode: str) -> None:
        """A trial: auto_cancel `mode`, a drone, a roach and a pool at its spot, then the work."""
        assert self.human is not None
        me = player(bot.player_id)
        bot.copilot.switches.set_mode("auto_cancel", "auto" if mode == "on" else "off")
        start, center = bot.start_location, bot.game_info.map_center
        side = 1 if mode == "on" else -1
        toward = start.towards(center, 3)
        spot = Point2((toward.x + side * 6, toward.y - side * 2))
        trial = Trial(mode, (round(spot.x, 1), round(spot.y, 1)))
        self.results.trials.append(trial)
        self.trial = trial
        pool = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=spot.towards(start, -6), max_distance=10
        )
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.DRONE, 1, spot, me),
                (UnitTypeId.ROACH, 1, spot.towards(center, 3), me),
                (UnitTypeId.SPAWNINGPOOL, 1, pool or spot.towards(start, -6), me),
            ]
        )
        self.targets, self.attacking = {}, set()
        self._items_before = len(self.cancel(bot).saved_items)
        self.phase, self.since = "orders", bot.time
        self._spot = spot

    async def _run(self, bot: CopilotBot, t: float) -> None:
        trial = self.trial
        assert trial is not None and self.human is not None
        since = t - self.since
        if "orders" not in self.targets:
            await self._orders(bot)
            return
        self._find(bot)
        if not trial.bank_before and {"chamber", "cocoon", "research"} <= set(self.targets):
            trial.bank_before = [bot.minerals, bot.vespene]
            trial.drones_before = len(bot.units(UnitTypeId.DRONE))
            trial.roaches_before = 1  # this trial's roach, in its cocoon
        if trial.bank_before:
            self._watch_cocoon(bot, t)
            await self._attack(bot, t)
        done = trial.bank_before and all(
            self._gone(bot, w) for w in ("chamber", "cocoon", "research")
        )
        if done or since >= TRIAL_S:
            if not done:
                trial.notes.append("not all gone by TRIAL_S")
            await self._end_trial(bot)

    async def _orders(self, bot: CopilotBot) -> None:
        """The work: the drone builds, the roach morphs, the pool researches (your orders)."""
        assert self.human is not None
        drone = min(
            (u for u in bot.units(UnitTypeId.DRONE)),
            key=lambda u: u.distance_to(self._spot),
            default=None,
        )
        roach = min(
            (u for u in bot.units(UnitTypeId.ROACH)),
            key=lambda u: u.distance_to(self._spot),
            default=None,
        )
        pools = [p for p in bot.structures(UnitTypeId.SPAWNINGPOOL).ready if not p._proto.orders]
        if drone is None or roach is None or not pools:
            return
        pool = min(pools, key=lambda p: p.distance_to(self._spot))
        at = await bot.find_placement(UnitTypeId.EVOLUTIONCHAMBER, near=self._spot, max_distance=8)
        if at is None:
            self.results.notes.append("no spot for the evolution chamber")
            at = self._spot
        await self.human.order([drone.tag], AbilityId.ZERGBUILD_EVOLUTIONCHAMBER, at)
        await self.human.order([roach.tag], AbilityId.MORPHTORAVAGER_RAVAGER)
        await self.human.order([pool.tag], AbilityId.RESEARCH_ZERGLINGMETABOLICBOOST)
        self.targets["orders"] = 0
        self.targets["research"] = pool.tag
        self._roach = roach.tag
        self.phase = "run"
        self.since = bot.time

    def _find(self, bot: CopilotBot) -> None:
        t = bot.time - self.since
        if "chamber" not in self.targets:
            building = [s for s in bot.structures(UnitTypeId.EVOLUTIONCHAMBER) if not s.is_ready]
            if building and t >= BUILD_WAIT_S:
                self.targets["chamber"] = building[0].tag
        if "cocoon" not in self.targets and t >= COCOON_WAIT_S:
            cocoon = bot.units.find_by_tag(self._roach)
            if cocoon is not None and cocoon.type_id == UnitTypeId.RAVAGERCOCOON:
                self.targets["cocoon"] = cocoon.tag

    def _watch_cocoon(self, bot: CopilotBot, t: float) -> None:
        """The cocoon's hit points while attacked, and the roach the step it is one again."""
        trial = self.trial
        assert trial is not None
        u = bot.units.find_by_tag(self._roach)
        if u is None or trial.roach_back:
            return
        if u.type_id == UnitTypeId.RAVAGERCOCOON:
            hp = round(u.health)
            last = trial.cocoon_hp[-1].split()[1] if trial.cocoon_hp else None
            if str(hp) != last:
                trial.cocoon_hp.append(f"{t - self.since:.1f} {hp}")
        elif u.type_id == UnitTypeId.ROACH:
            trial.roach_back, trial.roach_back_hp = True, round(u.health)

    def _gone(self, bot: CopilotBot, what: str) -> bool:
        tag = self.targets.get(what)
        if tag is None:
            return False
        u = bot.all_own_units.find_by_tag(tag)
        if what == "chamber":
            return u is None
        if what == "cocoon":
            return u is None or u.type_id != UnitTypeId.RAVAGERCOCOON
        return u is None  # the pool

    async def _attack(self, bot: CopilotBot, t: float) -> None:
        """Enemy roaches at each target still there; told to attack it every RETARGET_S."""
        foe = player(3 - bot.player_id)
        new = []
        for what in ("chamber", "cocoon", "research"):
            if what in self.attacking or self._gone(bot, what):
                continue
            u = bot.all_own_units.find_by_tag(self.targets[what])
            if u is not None:
                new.append(
                    (
                        ATTACKER,
                        ATTACKERS,
                        u.position.towards(bot.game_info.map_center, 3),
                        foe,
                    )
                )
                self.attacking.add(what)
        if new:
            await bot.client.debug_create_unit(new)
        if t - self._retarget < RETARGET_S:
            return
        self._retarget = t
        alive = [
            bot.all_own_units.find_by_tag(self.targets[w])
            for w in ("chamber", "cocoon", "research")
            if not self._gone(bot, w)
        ]
        targets = [u for u in alive if u is not None]
        for foe_unit in bot.enemy_units(ATTACKER):
            if targets:
                goal = min(targets, key=lambda u: u.distance_to(foe_unit))
                foe_unit.attack(goal)  # the opponent's unit, under debug_control_enemy

    async def _end_trial(self, bot: CopilotBot) -> None:
        trial = self.trial
        assert trial is not None
        trial.bank_after = [bot.minerals, bot.vespene]
        trial.drones_after = len(bot.units(UnitTypeId.DRONE))
        mine = bot.units.find_by_tag(self._roach)  # this trial's: a roach back (or a ravager)
        trial.roaches_after = int(mine is not None and mine.type_id == UnitTypeId.ROACH)
        if mine is not None and mine.type_id == UnitTypeId.RAVAGER:
            trial.notes.append("the cocoon hatched")
        items = self.cancel(bot).saved_items[self._items_before :]
        trial.sent = list(items)
        sent = " ".join(items)
        trial.chamber = "cancelled" if "EVOLUTIONCHAMBER" in sent else "destroyed"
        trial.cocoon = "cancelled" if "RAVAGERCOCOON" in sent else "destroyed"
        trial.research = "cancelled" if "SPAWNINGPOOL" in sent else "not cancelled"
        bank = sum(trial.bank_after) - sum(trial.bank_before) if trial.bank_before else 0
        drones = trial.drones_after - trial.drones_before
        trial.kept = float(bank + DRONE_VALUE * drones + ROACH_VALUE * int(trial.roach_back))
        foes = [u.tag for u in bot.enemy_units(ATTACKER)]
        if foes:
            await bot.client.debug_kill_unit(foes)
        if len(self.results.trials) >= 2:
            self._finish()
            await bot.client.leave()
            return
        self.phase, self.since = "settle", bot.time

    def _finish(self) -> None:
        r = self.results
        by = {x.mode: x for x in r.trials}
        on, off = by.get("on"), by.get("off")
        if on is not None and off is not None:
            r.saved = on.kept - off.kept
            r.ok = {
                "on_cancels_the_chamber": on.chamber == "cancelled"
                and on.drones_after == on.drones_before + 1,  # its drone back
                "on_cancels_the_cocoon": on.cocoon == "cancelled" and on.roach_back,
                "never_the_research": on.research == "not cancelled"
                and off.research == "not cancelled",
                "off_cancels_nothing": not off.sent,
                "saved": r.saved >= MIN_SAVED,
            }
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = bool(r.ok) and all(r.ok.values())
        return {"scenario": "auto_cancel", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        **ASSISTS_OFF,
        "macro": {**ASSISTS_OFF["macro"], "auto_cancel": {"mode": "auto"}},
    }
    scenario = AutoCancelScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-auto_cancel",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[auto_cancel] result")
    for x in results["trials"]:
        print(
            f"  {x['mode']}: kept {x['kept']:.0f} (bank {x['bank_before']} -> {x['bank_after']}, "
            f"drones {x['drones_before']} -> {x['drones_after']}, roaches {x['roaches_before']} -> "
            f"{x['roaches_after']}, back {x['roach_back']} at {x['roach_back_hp']:.0f} hp); "
            f"chamber {x['chamber']}, cocoon {x['cocoon']}, research {x['research']}; "
            f"sent {x['sent']} {x['notes'] or ''}"
        )
        print(f"    cocoon hp (s since the orders, hp): {x['cocoon_hp']}")
    print(f"  saved (on - off): {results['saved']:.0f}  checks {results['ok']}")
    print(f"  verdict: {results['verdict']}  notes {results['notes']}")
    print(f"  game_error: {results['game_error']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
