"""xelnaga: the copilot runs on at a Xel'Naga tower (2026-11-25, deviation 107). Spike S8 died
on a Battle.net map with "2009 is not a valid UnitTypeId": SC2 5.0.17's
XELNAGATOWERRANGEINDICATORDUMMY is newer than burnysc2 7.3.0, whose Unit.type_id raises for
it, and burnysc2 reads type_id for every own unit every step. copilot/compat.py now gives such
a type a stable UNKNOWN_<id>, and the snapshot leaves those units out.

One game, unattended, not realtime, on a ladder map with towers (`--matchup MAP`, default
AcropolisLE), against a VeryEasy Zerg. The copilot runs as in a real game (macro on auto).
Phases, PHASE_S each, at the tower nearest the map center:

  ours    one of our marines next to the tower
  theirs  our marine gone, one enemy zergling there (the opponent's, under debug_control_enemy,
          held in place)
  both    a marine and a zergling

Each step: every raw unit whose type burnysc2 does not know (its owner and alliance, per
phase), the tower's owner, and whether a copilot snapshot ever held an UNKNOWN_ type.

Verdict: FAIL when the game had an error, a behavior failed, a snapshot held an unknown type,
or no tower was found; otherwise PASS. Whether the indicator appeared, and whose it was, is
reported (the proof is weaker without it).
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.compat import unknown_unit
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

DEFAULT_MAP = "AcropolisLE"
PHASES = ("ours", "theirs", "both")
SETTLE_S = 3.0  # game seconds before the first phase
PHASE_S = 8.0
NEAR_TOWER = 1.5  # spawn this far from the tower (its own radius is about 1)
CLEAR_RADIUS = 6.0  # a phase's units are removed within this of the tower
PARKED = {UnitTypeId.MARINE, UnitTypeId.ZERGLING}
ALLIANCE = {1: "Self", 2: "Ally", 3: "Neutral", 4: "Enemy"}


class XelNagaScenario:
    def __init__(self) -> None:
        self.phase = "settle"
        self.index = -1
        self.since = 0.0
        self.tower: Point2 | None = None
        self.finished = False
        self.known_types = frozenset(UnitTypeId._value2member_map_)  # burnysc2's, at start
        self.seen: dict[str, Counter[str]] = {p: Counter() for p in PHASES}  # phase -> "id owner"
        self.tower_owner: dict[str, Counter[str]] = {p: Counter() for p in PHASES}
        self.unknown_in_snapshot = 0
        self.held: set[int] = set()  # enemy zerglings told to hold position
        self.steps = 0
        self.notes: list[str] = []

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        towers = list(bot.watchtowers)
        if not towers:
            self.notes.append("no Xel'Naga tower in the observation")
            self.finished = True
            await bot.client.leave()
            return
        center = bot.game_info.map_center
        tower = min(towers, key=lambda t: t.distance_to(center))
        self.tower = tower.position
        self.notes.append(
            f"{len(towers)} towers; using the one at {tower.position.rounded} "
            f"({tower.distance_to(center):.0f} from the center)"
        )
        bot.telemetry.emit("scenario_start", scenario="xelnaga", map=bot.game_info.map_name)

    def _record(self, bot: CopilotBot) -> None:
        phase = PHASES[self.index] if 0 <= self.index < len(PHASES) else None
        snap = bot.copilot.last_snapshot
        if snap is not None and any(
            unknown_unit(u.type_name) for u in (*snap.own.values(), *snap.enemies)
        ):
            self.unknown_in_snapshot += 1
        if phase is None:
            return
        for u in bot.state.observation_raw.units:
            if u.unit_type == 149:  # XELNAGATOWER (burnysc2's watchtowers)
                self.tower_owner[phase][f"owner {u.owner} {ALLIANCE.get(u.alliance)}"] += 1
            elif u.unit_type not in self.known_types:
                key = f"{u.unit_type} owner {u.owner} {ALLIANCE.get(u.alliance, u.alliance)}"
                self.seen[phase][key] += 1

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.steps += 1
        self._record(bot)
        t = bot.time
        assert self.tower is not None
        if self.phase == "settle":
            if t >= SETTLE_S:
                await self._next(bot)
            return
        for e in bot.enemy_units(UnitTypeId.ZERGLING):
            if e.tag not in self.held and e.distance_to(self.tower) < CLEAR_RADIUS:
                e.hold_position()  # stay at the tower (debug_control_enemy)
                self.held.add(e.tag)
        if t - self.since >= PHASE_S:
            await self._next(bot)

    async def _next(self, bot: CopilotBot) -> None:
        assert self.tower is not None
        tower = self.tower
        here = {
            u.tag
            for u in bot.all_units
            if u.type_id in PARKED and u.distance_to(tower) < CLEAR_RADIUS
        }
        if here:
            await bot.client.debug_kill_unit(here)
        self.index += 1
        if self.index >= len(PHASES):
            self.finished = True
            await bot.client.leave()
            return
        phase = PHASES[self.index]
        self.phase, self.since = phase, bot.time
        spot = find_pathable(bot, self.tower.towards(bot.game_info.map_center, NEAR_TOWER))
        create = []
        if phase in ("ours", "both"):
            create.append((UnitTypeId.MARINE, 1, spot, player(bot.player_id)))
        if phase in ("theirs", "both"):
            other = find_pathable(bot, self.tower.towards(bot.start_location, -NEAR_TOWER))
            create.append((UnitTypeId.ZERGLING, 1, other, player(3 - bot.player_id)))
        await bot.client.debug_create_unit(create)
        print(f"[xelnaga] phase {phase} at {spot.rounded}", flush=True)

    def results(self, bot_errors: dict[str, int], error: str | None) -> dict[str, Any]:
        problems = []
        if error:
            problems.append(f"game error: {error}")
        if bot_errors:
            problems.append(f"behavior errors: {bot_errors}")
        if self.unknown_in_snapshot:
            problems.append(f"{self.unknown_in_snapshot} snapshots held an unknown type")
        if self.tower is None:
            problems.append("no tower")
        if self.index < len(PHASES):
            problems.append(f"stopped in phase {self.index}")
        seen_any = any(self.seen[p] for p in PHASES)
        return {
            "scenario": "xelnaga",
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "indicator_seen": seen_any,
            "unknown_units_by_phase": {p: dict(self.seen[p]) for p in PHASES},
            "tower_owner_by_phase": {p: dict(self.tower_owner[p]) for p in PHASES},
            "unknown_in_snapshot": self.unknown_in_snapshot,
            "steps": self.steps,
            "notes": self.notes,
        }


def run(cfg: Config, *, matchup: str | None = None, **_: object) -> int:
    """`--matchup MAP`: the ladder map (default AcropolisLE)."""
    map_name = matchup or DEFAULT_MAP
    cfg = with_overrides(
        cfg,
        {"game": {"map": map_name, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}},
    )
    scenario = XelNagaScenario()
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-xelnaga",
        scenario=scenario,
        game_time_limit=int(SETTLE_S + PHASE_S * len(PHASES) + 20),
        random_seed=1,
    )
    errors = dict((outcome.summary or {}).get("behavior_errors") or {})
    results = scenario.results(errors, outcome.error)
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[xelnaga] map {map_name}; notes: {'; '.join(results['notes'])}")
    for phase in PHASES:
        print(
            f"  {phase:6} unknown types {results['unknown_units_by_phase'][phase] or 'none'}; "
            f"tower {results['tower_owner_by_phase'][phase]}"
        )
    print(f"[xelnaga] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
