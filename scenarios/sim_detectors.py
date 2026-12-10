"""Automatic marks: the simulated player's `!bug` (deviation 165). Each detector looks at one
`Observation` a step (made by scenarios/simtest.py from the game and the copilot) and returns
the notes to mark; the simtest writes each as the same mark as `!bug` (Copilot.mark with the
detector's name: auto true). Thresholds: config/simtest.yaml `detectors`. Pure, so each is
tested without SC2 (tests/test_simtest.py).

  supply_blocked     supply blocked for supply_blocked_s (the first block at opening_cap, Zerg's
                     14/14 opening, for opening_block_s), while supply is the copilot's job
                     (auto_supply on auto). A block is the summary's (copilot/telemetry/
                     summary.py `supply_blocked`, deviation 213): something waits for supply
                     (the coach's supply_waiting, named in the note), not only 0 supply left,
                     so the marks and the summary's blocks agree (deviation 225; before, 15/15
                     with the SCV still in production was a block here and none there). When
                     the player builds the supply (remind, off) a
                     block is counted (`player_blocked_s`), not marked: the copilot's part is
                     the line, and reminder_missing marks a late one (2026-11-25, the lean gate).
                     Nor within took_held_s after the player spent the money the copilot held
                     for it (the sloppy profile's spend_held: the nightly of 2026-12-01, an
                     8 s Protoss block at 0:29 after the pylon's money went on a probe at 0:09)
  idle_banked        a building the copilot should be using (a townhall while auto_worker is on
                     auto and short of its target) idle while idle_banked_minerals are banked,
                     for idle_banked_s; it names the building and the assist. The player's own
                     idle production (the army: the simulated player's) is only counted
                     (`player_idle_s`), not marked (round 1, 2026-11-24: most marks were that)
  refused / missing  a copilot command the game refused, or one never echoed
  tug_of_war         the copilot's lease on one unit taken back tug_of_war_n times within
                     tug_of_war_s (the copilot and the player ordering it back and forth)
  stale_line         a coach line about a build step already started, or "behind" while it
                     cannot be done (its building not finished)
  base_imbalance     a base over its ideal by more than base_slack while another has
                     base_room or more, for base_s
  gas_wait_empty     something waits on gas for gas_wait_empty_s with a gas building emptied
                     (auto_gas on auto) while auto_gas does not call gas short (it is not
                     putting workers back; round 2, 2026-11-25: 8 on gas and rising at the mark)
  player_stalled     the player does nothing: supply has not grown for stall_s while
                     stall_minerals or more were banked all that time, before 200 supply
                     (2026-11-25: sim-p-sentryblink passed strict for days on 12 workers)
  below_benchmark    workers or army supply under the race's curve (`benchmarks`: what a human
                     still has by 3:00, 5:00, 6:00) times the profile's benchmark_factor
                     (sloppy 0.85), rounded up; checked once at each time
  reminder_missing   a remind-mode line the player waits for (supply, workers, idle workers)
                     not said since the need began, reminder_wait_s after it was due (a line
                     said before the player's own "due" counts: the coach's worker_idle
                     speaks after 3 s idle, the simulated player waits 5; 2026-11-24 sloppy
                     run, a false mark at 5:46)
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from copilot.telemetry.summary import supply_blocked
from scenarios.sim_profile import Benchmark, DetectorConfig

# a line that answers what the player waits for (reminder_missing)
SAME_AS = {"supply_blocked": "supply_soon", "gas_needed": "gas_short"}


@dataclass
class CoachLine:
    rule: str
    text: str
    started: bool = False  # its build step was already started (or done) then
    blocked: bool = False  # its build step could not be done then (its building)


@dataclass
class Observation:
    t: float
    supply_left: float = 10.0
    supply_cap: float = 200.0
    minerals: int = 0
    # finished production buildings with nothing to do: (building, whose job: an assist's id,
    # or "player")
    idle: list[tuple[str, str]] = field(default_factory=list)
    refused: int = 0  # the ledger's counts so far
    missing: int = 0
    missing_by: dict[str, int] = field(default_factory=dict)  # behavior -> never echoed so far
    overrides: list[int] = field(default_factory=list)  # unit tags taken back this step
    lines: list[CoachLine] = field(default_factory=list)  # coach lines said this step
    bases: list[tuple[int, int]] = field(default_factory=list)  # finished: (assigned, ideal)
    gas_waiting: str | None = None  # what waits on gas (Coach.gas_wait)
    gas_empty: int = 0  # finished gas buildings with no worker
    gas_auto: bool = False  # auto_gas on auto
    gas_short: bool = False  # auto_gas calls gas short (it puts workers back)
    # remind mode: what the player waits to hear about (rule -> (need began, due))
    expected: dict[str, tuple[float, float]] = field(default_factory=dict)
    said: list[str] = field(default_factory=list)  # every coach rule spoken this step
    # how the game goes (None: not known; player_stalled and below_benchmark skip it)
    supply_used: float | None = None
    workers: int | None = None
    army_supply: float | None = None
    supply_auto: bool | None = None  # auto_supply on auto (None: not known, marked as before)
    # what waits for supply (the coach's supply_waiting, what the summary's blocks count by:
    # deviation 213); supply_waits is the summary's `waiting`: None (not asked) is the old
    # rule, 0 supply left
    supply_waiting: str | None = None
    supply_waits: bool | None = None
    took_held_at: float | None = None  # the player's last spend_held mistake (game seconds)


def curve(cfg: DetectorConfig, race: str, build: str | None = None) -> Benchmark | None:
    """The race's benchmark, with the build's points over it ("protoss/3gatestalker": a
    1-base pressure build has fewer workers at 5:00 by plan)."""
    base = cfg.benchmarks.get(race)
    special = cfg.benchmarks.get(f"{race}/{build}") if build else None
    if base is None or special is None:
        return special or base
    return Benchmark(
        workers={**base.workers, **special.workers},
        army_supply={**base.army_supply, **special.army_supply},
    )


class Detectors:
    def __init__(
        self, cfg: DetectorConfig, race: str = "", build: str | None = None, factor: float = 1.0
    ) -> None:
        self.cfg = cfg
        self.benchmark = curve(cfg, race, build)  # None: no curve for this race
        self.factor = factor  # the profile's benchmark_factor
        self.player_blocked_s = 0.0  # supply blocked while the player builds the supply
        self._player_blocked_at: float | None = None
        self._peak: float | None = None  # the most supply so far, and since when
        self._peak_since = 0.0
        self._banked_since: float | None = None
        self._stall_marked = False
        self._checked: set[tuple[str, float]] = set()  # benchmark points already looked at
        self._blocked_since: float | None = None
        self._blocked_marked = False
        self._idle_since: float | None = None
        self._idle_marked = False
        self._opening_done = False  # the first block at opening_cap is over
        self._player_idle_at: float | None = None
        self.player_idle_s = 0.0  # the player's production idle while banked, in all
        self._refused = 0
        self._missing = 0
        self._missing_by: dict[str, int] = {}
        self._overrides: dict[int, deque[float]] = {}
        self._base_since: float | None = None
        self._base_marked = False
        self._gas_since: float | None = None
        self._gas_marked = False
        self._heard: dict[str, float] = {}  # rule -> when it was last said
        self._expected_marked: set[tuple[str, float]] = set()  # (rule, need began)
        self._last_mark: dict[str, float] = {}
        self.marks = 0

    def step(self, o: Observation) -> list[tuple[str, str]]:
        """(detector, note) to mark now, at most one per detector every min_gap_s and
        max_marks in all."""
        found = [
            *self._supply(o),
            *self._idle(o),
            *self._ledger(o),
            *self._tug(o),
            *self._lines(o),
            *self._bases(o),
            *self._gas(o),
            *self._reminders(o),
            *self._stalled(o),
            *self._benchmarks(o),
        ]
        out = []
        for name, note in found:
            if self.marks >= self.cfg.max_marks:
                break
            last = self._last_mark.get(name)
            if last is not None and o.t - last < self.cfg.min_gap_s:
                continue
            self._last_mark[name] = o.t
            self.marks += 1
            out.append((name, note))
        return out

    # ------------------------------------------------------------ each detector

    def _supply(self, o: Observation) -> list[tuple[str, str]]:
        blocked = supply_blocked(o.supply_left, o.supply_cap, o.supply_waits)  # the summary's
        took = o.took_held_at is not None and o.t - o.took_held_at <= self.cfg.took_held_s
        players = blocked and (o.supply_auto is False or took)
        if players and self._player_blocked_at is not None:
            self.player_blocked_s += o.t - self._player_blocked_at
        self._player_blocked_at = o.t if players else None
        if players:
            self._blocked_since, self._blocked_marked = None, False
            return []  # the player's own block: counted
        opening = not self._opening_done and o.supply_cap == self.cfg.opening_cap
        if o.supply_cap > self.cfg.opening_cap or (not blocked and self._blocked_since):
            self._opening_done = self._opening_done or o.supply_cap >= self.cfg.opening_cap
        if not blocked:
            self._blocked_since, self._blocked_marked = None, False
            return []
        if self._blocked_since is None:
            self._blocked_since = o.t
        long = o.t - self._blocked_since
        limit = self.cfg.opening_block_s if opening else self.cfg.supply_blocked_s
        if long >= limit and not self._blocked_marked:
            self._blocked_marked = True
            what = f", {o.supply_waiting} waits" if o.supply_waiting else ""
            note = f"supply blocked {long:.0f} s ({o.supply_cap:.0f} cap{what})"
            return [("supply_blocked", note)]
        return []

    def _stalled(self, o: Observation) -> list[tuple[str, str]]:
        if o.supply_used is None:
            return []
        if self._peak is None or o.supply_used > self._peak:
            self._peak, self._peak_since, self._stall_marked = o.supply_used, o.t, False
        if o.minerals < self.cfg.stall_minerals:
            self._banked_since = None
            return []
        if self._banked_since is None:
            self._banked_since = o.t
        flat = o.t - max(self._peak_since, self._banked_since)
        if flat < self.cfg.stall_s or self._stall_marked or self._peak >= 200:
            return []
        self._stall_marked = True
        note = f"supply {self._peak:.0f} for {flat:.0f} s with {o.minerals} banked"
        return [("player_stalled", note)]

    def _benchmarks(self, o: Observation) -> list[tuple[str, str]]:
        b = self.benchmark
        if b is None:
            return []
        out = []
        for what, curve, have in (
            ("workers", b.workers, o.workers),
            ("army supply", b.army_supply, o.army_supply),
        ):
            if have is None:
                continue
            for at, base in sorted(curve.items()):
                if o.t < at or (what, at) in self._checked:
                    continue
                self._checked.add((what, at))
                want = math.ceil(base * self.factor)
                if have < want:
                    clock = f"{int(at // 60)}:{int(at % 60):02d}"
                    out.append(("below_benchmark", f"{what} {have:g} at {clock} (want {want:g})"))
        return out

    def _idle(self, o: Observation) -> list[tuple[str, str]]:
        banked = o.minerals >= self.cfg.idle_banked_minerals
        players = banked and any(who == "player" for _, who in o.idle)
        if players and self._player_idle_at is not None:
            self.player_idle_s += o.t - self._player_idle_at
        self._player_idle_at = o.t if players else None
        mine = sorted({f"{b} ({who})" for b, who in o.idle if who != "player"})
        if not (mine and banked):
            self._idle_since, self._idle_marked = None, False
            return []
        if self._idle_since is None:
            self._idle_since = o.t
        long = o.t - self._idle_since
        if long >= self.cfg.idle_banked_s and not self._idle_marked:
            self._idle_marked = True
            note = f"{', '.join(mine)} idle {long:.0f} s with {o.minerals} banked"
            return [("idle_banked", note)]
        return []

    def _ledger(self, o: Observation) -> list[tuple[str, str]]:
        out = []
        if o.refused > self._refused:
            out.append(("refused", f"the game refused {o.refused - self._refused} command(s)"))
        if o.missing > self._missing:
            who = sorted(b for b, n in o.missing_by.items() if n > self._missing_by.get(b, 0))
            by = f" ({', '.join(who)})" if who else ""
            out.append(("missing", f"{o.missing - self._missing} command(s) never echoed{by}"))
        self._refused, self._missing, self._missing_by = o.refused, o.missing, dict(o.missing_by)
        return out

    def _tug(self, o: Observation) -> list[tuple[str, str]]:
        out = []
        for tag in o.overrides:
            times = self._overrides.setdefault(tag, deque())
            times.append(o.t)
            while times and o.t - times[0] > self.cfg.tug_of_war_s:
                times.popleft()
            if len(times) >= self.cfg.tug_of_war_n:
                within = f"{self.cfg.tug_of_war_s:.0f} s"
                note = f"unit {tag}: lease taken back {len(times)} times in {within}"
                out.append(("tug_of_war", note))
                times.clear()
        return out

    def _lines(self, o: Observation) -> list[tuple[str, str]]:
        for rule in o.said:
            self._heard[SAME_AS.get(rule, rule)] = o.t
        out = []
        for line in o.lines:
            if line.started:
                out.append(("stale_line", f"{line.rule} about a step already started: {line.text}"))
            elif line.blocked and line.rule == "build_behind":
                out.append(("stale_line", f"behind while it cannot be done: {line.text}"))
        return out

    def _bases(self, o: Observation) -> list[tuple[str, str]]:
        over = [a - i for a, i in o.bases if a > i + self.cfg.base_slack]
        room = [i - a for a, i in o.bases if i - a >= self.cfg.base_room]
        if not (over and room):
            self._base_since, self._base_marked = None, False
            return []
        if self._base_since is None:
            self._base_since = o.t
        if o.t - self._base_since >= self.cfg.base_s and not self._base_marked:
            self._base_marked = True
            return [
                ("base_imbalance", f"a base {max(over)} over its ideal, another {max(room)} short")
            ]
        return []

    def _gas(self, o: Observation) -> list[tuple[str, str]]:
        waiting = o.gas_auto and o.gas_waiting is not None and o.gas_empty > 0 and not o.gas_short
        if not waiting:
            self._gas_since, self._gas_marked = None, False
            return []
        if self._gas_since is None:
            self._gas_since = o.t
        long = o.t - self._gas_since
        if long >= self.cfg.gas_wait_empty_s and not self._gas_marked:
            self._gas_marked = True
            note = f"{o.gas_waiting} waits on gas {long:.0f} s, {o.gas_empty} gas building(s) empty"
            return [("gas_wait_empty", note)]
        return []

    def _reminders(self, o: Observation) -> list[tuple[str, str]]:
        out = []
        for rule, (began, due) in o.expected.items():
            heard = self._heard.get(rule)
            if heard is not None and heard >= began - 1.0:
                continue  # said since the need began (or just before)
            key = (rule, began)
            if o.t - due >= self.cfg.reminder_wait_s and key not in self._expected_marked:
                self._expected_marked.add(key)
                out.append(
                    ("reminder_missing", f"no {rule} line {o.t - due:.0f} s after it was due")
                )
        return out
