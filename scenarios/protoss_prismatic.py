"""protoss_prismatic: void rays turn on Prismatic Alignment against roaches, not against zerglings
(auto_prismatic, Steven 2026-11-29: "可以加自动开启"; deviation 197). The rig:
scenarios/trials.py, with scenarios/protoss_casts.py's CastSpec (one game as Protoss in the
shared arena, unattended, without realtime).

Each trial: VOIDRAYS void rays at the map center, the opponent's units GAP away (all in range):
  armored   ROACHES roaches (armored; they cannot shoot up, and hold position: what differs is
            the damage). The synthetic human orders the void rays to attack one roach in the
            settle (as a player would); the run ends once every roach is dead and no void ray
            carries the buff any more (on: about 15 s, so the buff's length is seen), at most
            RUN_MAX_S.
  light     ZERGLINGS zerglings (light, not armored), auto_prismatic on: nobody may align.
Without --compare: one armored trial and one light trial, both on. --compare: armored trials
on and off alternating (`trials` a side), then the light one.

Measures: kill_s (the run's start to the last roach dead), damage_5s (the enemy's life lost
in the first WINDOW_S), aligned (void rays that got the buff), buff_s (how long it lasted),
order_kept (aligned void rays whose order, right after the cast, is the one before it: the
attack on the same roach).
Checks: the void ray can cast EFFECT_VOIDRAYPRISMATICALIGNMENT (rule 3, asked in the game);
armored, on: every void ray aligns, once (the behavior's leases), the attack goes on at the same
target, the buff lasts duration_s (the config's, unverified) within BUFF_SLACK_S, and once it
is over the game does not list the cast (the cooldown is longer: auto_prismatic waits for the
game's list); off: nobody aligns; light: nobody aligns; with --compare the roaches die sooner
with it on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import has_buff, spawn
from scenarios.protoss_casts import CastSpec, offset
from scenarios.trials import Plan, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

VOIDRAYS = 3
ROACHES = 6
ZERGLINGS = 6
GAP = 4.5  # the enemy this far from the void rays' spot: all in range (6)
RUN_MAX_S = 22.0
LIGHT_S = 4.0  # the light trial's run (the zerglings die in about 2 s)
WINDOW_S = 5.0
HOLD_AGAIN_S = 1.0  # the enemy's hold position is sent again this often
BUFF_SLACK_S = 1.0
ALIGN = AbilityId.EFFECT_VOIDRAYPRISMATICALIGNMENT
BUFF = BuffId.VOIDRAYSWARMDAMAGEBOOST.value
ATTACK = AbilityId.ATTACK_ATTACK
ARMORED, LIGHT = "armored", "light"
Order = tuple[int, int | None]  # (ability, target tag)


def order_of(u: Unit) -> Order | None:
    orders = u._proto.orders
    if not orders:
        return None
    o = orders[0]
    return (int(o.ability_id), int(o.target_unit_tag) if o.HasField("target_unit_tag") else None)


class PrismaticSpec(CastSpec):
    name = "protoss_prismatic"
    behavior = "auto_prismatic"
    duration_s = None  # done() ends each run

    def __init__(self, plan: Plan, buff_s: float) -> None:
        super().__init__(plan)
        self.buff_s = buff_s  # auto_prismatic's duration_s (unverified)
        self.start_life: dict[int, float] = {}
        self.window_life: dict[int, float] = {}
        self.killed_at: dict[int, float] = {}
        self.target: dict[int, int] = {}  # trial -> the roach the human ordered the attack on
        self.on_at: dict[int, dict[int, float]] = {}  # trial -> void ray -> buff seen
        self.off_at: dict[int, dict[int, float]] = {}  # trial -> void ray -> buff gone
        self.before: dict[int, dict[int, Order | None]] = {}  # last order without the buff
        self.after: dict[int, dict[int, Order | None]] = {}  # first order with it
        self.listed_after: dict[int, bool] = {}  # trial -> the cast listed once the buff ended
        self.sent_at = -10.0

    def game_limit_s(self) -> int:
        return int(30 + (self.settle_s + RUN_MAX_S + self.cleanup_s + 2.0) * len(self.plan))

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.VOIDRAY, rig.center, VOIDRAYS)
        enemy = UnitTypeId.ROACH if trial.kind == ARMORED else UnitTypeId.ZERGLING
        count = ROACHES if trial.kind == ARMORED else ZERGLINGS
        await spawn(bot, enemy, offset(rig.center, GAP), count, own=False)
        self.sent_at = -10.0

    def enemy_type(self, trial: Trial) -> UnitTypeId:
        return UnitTypeId.ROACH if trial.kind == ARMORED else UnitTypeId.ZERGLING

    def ours(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.own)
        return [u for u in bot.units(UnitTypeId.VOIDRAY) if u.tag in tags]

    def theirs(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.enemies)
        return [u for u in bot.enemy_units if u.tag in tags]

    def life(self, bot: CopilotBot, trial: Trial) -> float:
        return float(sum(u.health + u.shield for u in self.theirs(bot, trial)))

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The run begins (auto_prismatic's mode set): the enemy's life, and rule 3's question
        before any cast."""
        self.start_life[trial.index] = self.life(bot, trial)
        await self.ask_abilities(bot, self.ours(bot, trial)[:1])

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert rig.human is not None and rig.center is not None
        if not trial.own:
            rays = self.own_new(rig, bot, UnitTypeId.VOIDRAY)
            enemies = self.enemy_new(rig, bot, self.enemy_type(trial))
            want = ROACHES if trial.kind == ARMORED else ZERGLINGS
            if len(rays) == VOIDRAYS and len(enemies) == want:
                trial.own = [u.tag for u in rays]
                trial.enemies = [u.tag for u in enemies]
                first = min(enemies, key=lambda e: e.tag)
                self.target[trial.index] = first.tag
                await rig.human.order(trial.own, ATTACK, first.tag)
            return
        if bot.time - self.sent_at >= HOLD_AGAIN_S:
            self.sent_at = bot.time
            for e in self.theirs(bot, trial):
                e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0:
            return
        if trial.index not in self.window_life and t >= WINDOW_S:
            self.window_life[trial.index] = self.life(bot, trial)
        if trial.index not in self.killed_at and not self.theirs(bot, trial):
            self.killed_at[trial.index] = t
            self.window_life.setdefault(trial.index, 0.0)
        on_at = self.on_at.setdefault(trial.index, {})
        off_at = self.off_at.setdefault(trial.index, {})
        before = self.before.setdefault(trial.index, {})
        after = self.after.setdefault(trial.index, {})
        for u in self.ours(bot, trial):
            aligned = has_buff(u, BUFF)
            if aligned and u.tag not in on_at:
                on_at[u.tag] = t
                after[u.tag] = order_of(u)
            elif not aligned and u.tag in on_at and u.tag not in off_at:
                off_at[u.tag] = t
                if trial.index not in self.listed_after:
                    found = await bot.get_available_abilities([u])
                    self.listed_after[trial.index] = ALIGN in found[0]
            elif not aligned and u.tag not in on_at:
                before[u.tag] = order_of(u)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if t >= RUN_MAX_S:
            return True
        if trial.kind == LIGHT:
            return t >= LIGHT_S
        if trial.index not in self.killed_at:
            return False
        on_at, off_at = self.on_at.get(trial.index, {}), self.off_at.get(trial.index, {})
        return set(on_at) <= set(off_at)  # every buff seen is over (none: at once)

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        start = self.start_life.get(trial.index, 0.0)
        on_at, off_at = self.on_at.get(trial.index, {}), self.off_at.get(trial.index, {})
        lengths = [off_at[t] - on_at[t] for t in on_at if t in off_at]
        before, after = self.before.get(trial.index, {}), self.after.get(trial.index, {})
        kept = [t for t in on_at if after.get(t) is not None and after.get(t) == before.get(t)]
        out = {
            "aligned": float(len(on_at)),
            "buff_s": round(sum(lengths) / len(lengths), 2) if lengths else 0.0,
            "order_kept": float(len(kept)),
            "aligned_at_s": round(min(on_at.values()), 2) if on_at else -1.0,
        }
        if trial.kind == ARMORED:
            out["kill_s"] = round(self.killed_at.get(trial.index, RUN_MAX_S), 2)
            window = self.window_life.get(trial.index, self.life(bot, trial))
            out["damage_5s"] = round(start - window, 1)
        return out

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        if ALIGN.name not in self.abilities.get("VOIDRAY", []):
            problems.append(f"the void ray could not cast {ALIGN.name} (rule 3)")
        for t in rig.trials:
            m, n = t.measures, t.index + 1
            if not m:
                continue
            if t.kind == LIGHT or not t.on:
                if m["aligned"]:
                    problems.append(f"trial {n} ({t.kind}, on={t.on}): {m['aligned']:.0f} aligned")
                continue
            if m["aligned"] != VOIDRAYS or t.acquires != VOIDRAYS:
                problems.append(
                    f"trial {n}: {m['aligned']:.0f} of {VOIDRAYS} aligned, {t.acquires} leases"
                )
            if m["order_kept"] != m["aligned"]:
                problems.append(
                    f"trial {n}: the attack went on for {m['order_kept']:.0f} of "
                    f"{m['aligned']:.0f} (before {self.before.get(t.index)}, "
                    f"after {self.after.get(t.index)})"
                )
            if m["buff_s"] and abs(m["buff_s"] - self.buff_s) > BUFF_SLACK_S:
                problems.append(f"trial {n}: the buff lasted {m['buff_s']} s, not {self.buff_s}")
            if self.listed_after.get(t.index, True):
                problems.append(f"trial {n}: the cast was listed again as the buff ended")
        on, off = rig.side("kill_s", True, ARMORED), rig.side("kill_s", False, ARMORED)
        if off is not None and (on is None or on >= off):
            problems.append(f"roaches killed in {on} s with it on vs {off} s off: no sooner")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            **super().report(rig),
            "target": self.target,
            "orders_before": {str(k): v for k, v in self.before.items()},
            "orders_after": {str(k): v for k, v in self.after.items()},
            "listed_after": self.listed_after,
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("s to kill 6 roaches", "kill_s", "lower", ARMORED),
            rig.row("roach life lost in 5 s", "damage_5s", "higher", ARMORED),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> PrismaticSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    from copilot.races.protoss import ProtossConfig

    settings = cfg.races.get("protoss")
    buff_s = settings.auto_prismatic.duration_s if isinstance(settings, ProtossConfig) else 14.3
    plan = [*alternating(trials, compare, ARMORED), (True, LIGHT)]
    return PrismaticSpec(plan, buff_s)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
