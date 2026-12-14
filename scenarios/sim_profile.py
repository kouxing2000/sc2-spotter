"""The simulated player's settings and its seeded choices (deviation 165): config/simtest.yaml.

`Scheduler` makes every choice the player makes from one random.Random(seed): how long it
takes to react, whether it makes a mistake now. The same seed and the same questions in the
same order give the same answers (tests/test_simtest.py). Which build steps it skips comes
from the seed and the step's index alone (`Scheduler.skips`), not from that stream. `Apm`
caps its commands a minute.
"""

from __future__ import annotations

import random
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from copilot.config import REPO_ROOT

SIMTEST_PATH = REPO_ROOT / "config" / "simtest.yaml"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Profile(_Strict):
    reaction_s: tuple[float, float] = (0.8, 2.0)
    apm: int = Field(default=90, ge=1)
    skip_step: float = Field(default=0.0, ge=0.0, le=1.0)
    # a skipped step is come back to after the coach's line about it (plus the reaction), or
    # this long at most (round 2, 2026-11-25: a skipped pool was skipped for good)
    skip_return_s: float = Field(default=45.0, gt=0.0)
    # never skipped on purpose: a skipped expansion always left the 5:00 workers under the
    # benchmark (sentryblink seed 57, 23 of 24: the strict lean item failed; 2026-12-14)
    skip_never: tuple[str, ...] = ()
    spend_held: float = Field(default=0.0, ge=0.0, le=1.0)
    pull_gas_per_min: float = Field(default=0.0, ge=0.0)
    grab_leased_per_min: float = Field(default=0.0, ge=0.0)
    ignore_reminder: float = Field(default=0.0, ge=0.0, le=1.0)
    ignore_s: tuple[float, float] = (10.0, 20.0)
    # the benchmark curves (detectors.benchmarks) times this, rounded up: a sloppy player is
    # slower by design, a stalled one still far under (2026-11-25, the lean gate)
    benchmark_factor: float = Field(default=1.0, gt=0.0, le=1.0)
    # a production look that could order nothing waits this long (2026-11-25: 5 s for every
    # profile left 2840 minerals banked at 8:00 in a Protoss 2v2)
    produce_retry_s: float = Field(default=1.0, gt=0.0)
    # worker transfers while idle_worker is not on auto (simtest's TRANSFER, 2026-11-25):
    # workers a batch, seconds on top of the reaction, the chance to forget a base's rally
    transfer_batch: tuple[int, int] = (6, 8)
    transfer_late_s: tuple[float, float] = (0.0, 5.0)
    forget_rally: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _ranges(self) -> Profile:
        if not 1 <= self.transfer_batch[0] <= self.transfer_batch[1]:
            raise ValueError(f"transfer_batch: want 1 <= low <= high, got {self.transfer_batch}")
        for name in ("reaction_s", "ignore_s", "transfer_late_s"):
            lo, hi = getattr(self, name)
            if not 0 <= lo <= hi:
                raise ValueError(f"{name}: want 0 <= low <= high, got {lo}, {hi}")
        return self


class ArmyConfig(_Strict):
    """The simulated player's army (scenarios/sim_army.py)."""

    every_s: float = Field(default=5.0, gt=0.0)
    defend_radius: float = Field(default=30.0, gt=0.0)
    rally_out: float = Field(default=6.0, ge=0.0)
    attack_supply: float = Field(default=36.0, ge=0.0)  # attack with this much army
    attack_time_s: float | None = Field(default=420.0, ge=0.0)  # ... or from then on with
    attack_min_supply: float = Field(default=20.0, ge=0.0)  # ... at least this much
    engage_radius: float = Field(default=14.0, gt=0.0)  # a fight: enemy army this near ours
    retreat_below: float = Field(default=0.6, ge=0.0)  # ours worth less than this of theirs
    regroup_s: float = Field(default=25.0, ge=0.0)  # out of the fight this long after
    arrive_radius: float = Field(default=8.0, gt=0.0)  # a target this near: reached
    produce_reserve: int = Field(default=50, ge=0)  # production spends down to this
    per_cycle: int = Field(default=8, ge=1)  # orders at most in one production look
    # money floating: float_minerals or more for float_s, add a production building (the
    # race's: barracks, gateway, hatchery), up to production_per_base a base (Zerg: at most
    # max_hatcheries town halls)
    float_minerals: int = Field(default=400, ge=0)
    float_s: float = Field(default=20.0, gt=0.0)
    production_per_base: float = Field(default=3.0, ge=0.0)
    max_hatcheries: int = Field(default=6, ge=1)


class Benchmark(_Strict):
    """One race's curve: workers and army supply by game second (below it: a mark)."""

    workers: dict[float, int] = Field(default_factory=dict)
    army_supply: dict[float, float] = Field(default_factory=dict)


class DetectorConfig(_Strict):
    min_gap_s: float = Field(default=30.0, ge=0.0)
    max_marks: int = Field(default=30, ge=0)
    supply_blocked_s: float = Field(default=8.0, gt=0.0)
    # Zerg's opening: 14/14 before the 13 overlord lands, the normal LotV opening (round 1,
    # 2026-11-24: 6 of 7 Zerg games): the first block at this cap is allowed this long
    opening_cap: int = Field(default=14, ge=0)
    opening_block_s: float = Field(default=15.0, gt=0.0)  # round 2: 13.6-14.0 s in all 6
    # a block this soon after the player spent the money held for the supply building (the
    # sloppy profile's spend_held) is the player's: counted, not marked. A supply building
    # takes 18-21 s, the copilot saves again within max_hold_s
    took_held_s: float = Field(default=30.0, ge=0.0)
    idle_banked_minerals: int = Field(default=500, ge=0)
    idle_banked_s: float = Field(default=20.0, gt=0.0)
    tug_of_war_n: int = Field(default=3, ge=2)
    tug_of_war_s: float = Field(default=30.0, gt=0.0)
    base_slack: int = Field(default=2, ge=0)
    base_room: int = Field(default=4, ge=1)
    base_s: float = Field(default=20.0, gt=0.0)
    gas_wait_empty_s: float = Field(default=15.0, gt=0.0)
    reminder_wait_s: float = Field(default=15.0, gt=0.0)
    # the player does nothing (2026-11-25: sim-p-sentryblink passed strict for days on 12
    # workers and 5295 minerals): supply flat this long with this much banked all along
    stall_s: float = Field(default=90.0, gt=0.0)
    stall_minerals: int = Field(default=400, ge=0)
    # what a sloppy human still has, by race: game second -> at least this many
    benchmarks: dict[str, Benchmark] = Field(default_factory=dict)


class SimtestConfig(_Strict):
    minutes: float = Field(default=8.0, gt=0.0)
    profile: str = "careful"
    seed: int = 1
    think_s: float = Field(default=0.25, gt=0.0)
    step_give_up_s: float = Field(default=60.0, gt=0.0)
    # remind mode: a need (supply, workers, gas) with no line about it this long: the player
    # does it anyway (a player looks at the screen too; reminder_missing marks the line)
    remind_fallback_s: float = Field(default=20.0, gt=0.0)
    # the player's transfers: a base this many over its ideal while another has this much room
    transfer_over: int = Field(default=4, ge=1)
    transfer_room: int = Field(default=4, ge=1)
    profiles: dict[str, Profile] = {"careful": Profile()}
    army: ArmyConfig = ArmyConfig()
    detectors: DetectorConfig = DetectorConfig()

    @model_validator(mode="after")
    def _known_profile(self) -> SimtestConfig:
        if self.profile not in self.profiles:
            raise ValueError(f"profile {self.profile!r}: not one of {sorted(self.profiles)}")
        return self


def load_simtest(path: Path | None = None) -> SimtestConfig:
    data = yaml.safe_load((path or SIMTEST_PATH).read_text(encoding="utf-8")) or {}
    return SimtestConfig.model_validate(data)


class Scheduler:
    """Every choice of the player, from one seed."""

    def __init__(self, profile: Profile, seed: int) -> None:
        self.profile = profile
        self.seed = seed
        self.rng = random.Random(seed)

    def skips(self, index: int) -> bool:
        """Whether the player skips build step `index`: from the seed and the index alone, not
        from `rng`. How many questions came before depends on the game's timing, so a shared
        draw put the skip on another step from one run to the next: seed 57's sentryblink
        skipped its NEXUS in some lean runs only (2026-12-14)."""
        p = self.profile.skip_step
        return p > 0 and random.Random(f"{self.seed}/skip/{index}").random() < p

    def reaction(self) -> float:
        lo, hi = self.profile.reaction_s
        return self.rng.uniform(lo, hi)

    def ignore_for(self) -> float:
        lo, hi = self.profile.ignore_s
        return self.rng.uniform(lo, hi)

    def uniform(self, bounds: tuple[float, float]) -> float:
        return self.rng.uniform(*bounds)

    def chance(self, p: float) -> bool:
        return p > 0 and self.rng.random() < p

    def per_minute(self, rate: float, dt: float) -> bool:
        """Something that happens `rate` times a minute, over the last dt seconds."""
        return rate > 0 and self.rng.random() < rate * dt / 60.0

    def pick(self, items: list[int]) -> int | None:
        return self.rng.choice(items) if items else None


class Apm:
    """At most `apm` commands a minute (a bucket of a few seconds' worth, refilled steadily)."""

    def __init__(self, apm: int, burst_s: float = 3.0) -> None:
        self.rate = apm / 60.0
        self.capacity = max(1.0, self.rate * burst_s)
        self.tokens = self.capacity
        self.last: float | None = None

    def take(self, now: float, n: int = 1) -> bool:
        if self.last is not None:
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens < n:
            return False
        self.tokens -= n
        return True


class NeverCame:
    """A unit ordered `tries` times without its count going up (built, in production, an egg
    or a cocoon) is left alone for `pause_s`: a person who sees an order do nothing stops
    repeating it. (The Zerg baneling morph: 285 orders, none came, every other unit starved.)"""

    def __init__(self, tries: int = 6, pause_s: float = 60.0) -> None:
        self.tries = tries
        self.pause_s = pause_s
        self._have: dict[str, int] = {}
        self._orders: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def seen(self, name: str, have: int) -> None:
        if have > self._have.get(name, 0):
            self._orders[name] = 0
        self._have[name] = have

    def ordered(self, name: str, now: float) -> bool:
        """Count one order; True when this one makes it a unit that never came."""
        self._orders[name] = self._orders.get(name, 0) + 1
        if self._orders[name] < self.tries:
            return False
        self._orders[name] = 0
        self._until[name] = now + self.pause_s
        return True

    def paused(self, name: str, now: float) -> bool:
        return now < self._until.get(name, -1.0)
