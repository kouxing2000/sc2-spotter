"""S8 teams: our Terran bot and three Computers on a four-start map, fast (Steven, 2026-11-25:
"can we support 2 V2 OR 3 V3 , OR 4V 4", then "start 2 v2 is fine").

The API has no team setting. RequestCreateGame's PlayerSetup is type, race, difficulty,
player_name and ai_build (checked in s2clientprotocol), and burnysc2 sends just those, so who is
on whose side can only come from the map. This spike records what SC2 does:

  1. on_start: each player's id, type, race and difficulty (game_info.player_info), our start
     location, the map's other start locations and game_info.player_start_location.
  2. the first observations (fog on): every unit we see, by owner and alliance (Self, Ally,
     Neutral, Enemy). An ally shares its vision, so its base would show at once.
  3. debug_show_map, then the same census with everything visible, and which start location
     each player got (its town hall).
  4. who attacks whom, one trial at a time (`trials`), from TRIALS_FROM_S on: a unit for each
     of two players, 3 apart at the map center; after HOSTILE_WAIT_S, a damaged or dead one was
     attacked by the other.
     - two Computers, a marine each (every pair of Computers);
     - a Computer's SCV and another Computer's marine: does a Computer's marine shoot a worker;
     - our SCV and a Computer's marine (it cannot shoot first, so a hit means that Computer
       attacks us); and our marine and a Computer's marine (who fires).
     A Computer's units follow its AI's orders, and early in the game a new unit does not fire
     even when it is hit (runs 3 and 4: none fired from 2 to 70 s; run 1, where our marine had
     just shot theirs, they did). So a hit is evidence of hostility and no hit proves nothing:
     only the late trials (step 6) count for the verdict, the early ones are recorded.
  5. watch: where each player's army is, every WATCH_EVERY_S game seconds, until WATCH_UNTIL_S
     or the wall-clock budget: near whose base (an attack) or at home.
  6. our SCV and each Computer's marine again ("late"), to see whether the time matters.
  7. the end: kill every unit of the players the lineup calls enemies; with teams the game ends
     in our Victory. If it goes on, kill the rest and see when it ends.

Pass: the lineup's ally is Ally to us, does not attack our SCV late, and gets our result at
the end; the two enemies are Enemy to us, attack our SCV late and do not fight each other; and
the game ends in our Victory once the enemy team is gone. Otherwise FAIL with what SC2 did
instead (for example, free-for-all).

Unattended, fast, one game slot (copilot/game_lock.py), under limits.max_wall_s.
  uv run copilot spike s8                       # Flat64, lineup us, ally, enemy, enemy
  uv run python -m spikes.s8_teams --map Flat96 --order us,enemy,enemy,ally   # we come first
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import asdict, dataclass, field
from itertools import combinations
from typing import Any, cast

from sc2.data import AIBuild, Difficulty, Race, Result
from sc2.ids.unit_typeid import UnitTypeId
from sc2.player import Bot, Computer, Human
from sc2.position import Point2

from copilot import compat
from spikes._harness import VERDICT_FAIL, VERDICT_PASS, SpikeBot, run_spike

ALLIANCE = {1: "Self", 2: "Ally", 3: "Neutral", 4: "Enemy"}
PLAYER_TYPE = {1: "Participant", 2: "Computer", 3: "Observer"}
TOWNHALLS = {
    UnitTypeId.COMMANDCENTER,
    UnitTypeId.NEXUS,
    UnitTypeId.HATCHERY,
}
WORKERS = {UnitTypeId.SCV, UnitTypeId.PROBE, UnitTypeId.DRONE, UnitTypeId.MULE}
KINDS = {"SCV": UnitTypeId.SCV, "MARINE": UnitTypeId.MARINE}  # a pair's units
FOG_CENSUS_S = 1.0  # the census with fog on, after the first step's units are in
REVEAL_WAIT_S = 1.0
TRIALS_FROM_S = 30.0  # game seconds: the Computers' units fight by then
GAP = 3.0  # between the two marines of a pair
HOSTILE_WAIT_S = 3.0
PAIR_FIND_S = 2.0  # both marines must show up by then
CLEAN_S = 0.5
WATCH_EVERY_S = 10.0
WATCH_UNTIL_S = 240.0  # game seconds
NEAR_BASE = 25.0  # an army unit this close to a start location is at that base
WALL_BUDGET_S = 150.0  # wall seconds from the first step before the end phase must start
END_WAIT_S = 6.0  # game seconds after the kills for the game to end
WALL_LIMIT_S = 175.0  # leave the game past this (limits.max_wall_s is 180)

OUR_RACE = Race.Terran
ALLY_RACE = Race.Protoss
ENEMY_RACES = [Race.Zerg, Race.Terran]  # the two enemies differ, so the races tell them apart


@dataclass
class Pair:
    a: int
    b: int
    kinds: dict[int, str]  # owner -> MARINE or SCV
    when: str = "early"  # early: before the watch; late: after it
    tags: dict[int, int] = field(default_factory=dict)  # owner -> its unit's tag
    life: dict[int, float | None] = field(default_factory=dict)  # owner -> life after the wait
    attacked: list[int] = field(default_factory=list)  # owners whose unit was hit
    hostile: bool | None = None
    note: str = ""

    def attacks(self) -> list[tuple[int, int]]:
        """(attacker, victim): the other unit of the trial hit this one (nothing else near)."""
        return [(self.b if v == self.a else self.a, v) for v in self.attacked]

    def name(self) -> str:
        return f"{self.when} {self.a} {self.kinds[self.a]} - {self.b} {self.kinds[self.b]}"


def trials(us: int, computers: list[int], when: str = "early") -> list[Pair]:
    """The trials, in order (step 4 of the docstring; "late": step 6)."""
    if when == "late":
        return [Pair(us, c, {us: "SCV", c: "MARINE"}, "late") for c in computers]
    out = [Pair(a, b, {a: "MARINE", b: "MARINE"}) for a, b in combinations(computers, 2)]
    if len(computers) >= 2:
        a, b = computers[:2]
        out.append(Pair(a, b, {a: "SCV", b: "MARINE"}))
    out += [Pair(us, c, {us: "SCV", c: "MARINE"}) for c in computers]
    out += [Pair(us, c, {us: "MARINE", c: "MARINE"}) for c in computers]
    return out


class S8Teams(SpikeBot):
    spike_id = "s8"

    def __init__(self, order: list[str], races: list[str] | None = None) -> None:
        super().__init__()
        compat.install()  # type 2009 on Battle.net maps: type_id must not raise (deviation 107)
        self.order = order  # slot labels in player-list order: us, ally, enemy, enemy
        self.races = races or []  # the race asked for in each slot, in the same order
        self.phase = "fog"
        self.since = 0.0
        self.wall_start: float | None = None
        self.players: list[dict[str, Any]] = []
        self.starts: dict[str, Any] = {}
        self.census: dict[str, dict[str, int]] = {}
        self.alliance_of: dict[int, list[str]] = {}  # owner -> alliances seen (to us)
        self.start_of: dict[int, list[float] | None] = {}  # owner -> its town hall
        self.pairs: list[Pair] = []  # every trial, run or to run
        self.queue: list[Pair] = []  # the trials still to run
        self.after_pairs = "watch"
        self.watch: list[dict[str, Any]] = []
        self.end: dict[str, Any] = {}
        self.results: dict[int, str] = {}
        self.known: set[int] = set()
        self._next_watch = 0.0
        self._kill: set[int] = set()  # owners whose every unit is being killed
        self._center = Point2((0, 0))

    # ------------------------------------------------------------ who is who

    def labels(self) -> dict[int, str]:
        """Player id -> lineup label, if SC2 numbers the players in player-list order (the
        verdict checks it: game_info.player_info's types and races against the lineup)."""
        return {i + 1: label for i, label in enumerate(self.order)}

    def ids_in_list_order(self) -> bool:
        if len(self.players) != len(self.order):
            return False
        for p in self.players:
            slot = p["player_id"] - 1
            if not 0 <= slot < len(self.order):
                return False
            participant = self.order[slot] == "us"
            if (p["type"] == "Participant") != participant:
                return False
            if self.races and p["race_requested"] != self.races[slot]:
                return False
        return True

    async def on_start(self) -> None:
        await super().on_start()
        self.wall_start = time.monotonic()
        info = self.game_info._proto
        self.players = [
            {
                "player_id": p.player_id,
                "type": PLAYER_TYPE.get(p.type, p.type),
                "race_requested": Race(p.race_requested).name,
                "race_actual": Race(p.race_actual).name if p.race_actual else None,
                "difficulty": Difficulty(p.difficulty).name if p.difficulty else None,
                "ai_build": AIBuild(p.ai_build).name if p.ai_build else None,
                "label": self.labels().get(p.player_id),
            }
            for p in info.player_info
        ]
        self.starts = {
            "ours": list(self.start_location),
            "player_start_location": (
                list(self.game_info.player_start_location)
                if self.game_info.player_start_location is not None
                else None
            ),
            "others": [list(p) for p in self.game_info.start_locations],
        }
        self._center = self._open_spot(self.game_info.map_center)
        self.log.emit(
            "players",
            our_id=self.player_id,
            players=self.players,
            starts=self.starts,
            center=list(self._center),
        )
        print(f"[s8] we are player {self.player_id}; players {self.players}", flush=True)
        print(f"[s8] start locations {self.starts}", flush=True)

    def _open_spot(self, p: Point2) -> Point2:
        grid = self.game_info.pathing_grid
        for r in range(0, 12):
            for dx in range(-r, r + 1):
                for dy in (-r, r):
                    q = Point2((p.x + dx, p.y + dy))
                    if grid[q.rounded] and grid[Point2((q.x - GAP, q.y)).rounded]:
                        return q
        return p

    def take_census(self, name: str) -> None:
        counts: dict[str, int] = {}
        for u in self.all_units:
            alliance = ALLIANCE.get(u.alliance, str(u.alliance))
            key = f"owner {u.owner_id} {alliance}"
            counts[key] = counts.get(key, 0) + 1
            if alliance != "Neutral":
                seen = self.alliance_of.setdefault(u.owner_id, [])
                if alliance not in seen:
                    seen.append(alliance)
            if u.type_id in TOWNHALLS and u.owner_id not in self.start_of:
                self.start_of[u.owner_id] = [round(u.position.x, 1), round(u.position.y, 1)]
        self.census[name] = dict(sorted(counts.items()))
        self.log.emit("census", name=name, counts=self.census[name])
        print(f"[s8] census {name}: {self.census[name]}", flush=True)

    # ------------------------------------------------------------ the steps

    async def spike_step(self, iteration: int) -> None:
        t = self.time
        wall = time.monotonic() - (self.wall_start or time.monotonic())
        if wall > WALL_LIMIT_S and self.phase != "left":
            self.end["left"] = f"wall {wall:.0f} s in phase {self.phase}"
            self.phase = "left"
            await self.client.leave()
            return
        if self.phase == "fog":
            if t >= FOG_CENSUS_S:
                self.take_census("fog")
                await self.client.debug_show_map()
                self.phase, self.since = "reveal", t
            return
        if self.phase == "reveal":
            if t - self.since >= REVEAL_WAIT_S and t >= TRIALS_FROM_S:
                self.take_census("revealed")
                self.queue = trials(self.player_id, self.computers())
                self.pairs = list(self.queue)
                self.after_pairs, self.phase = "watch", "pair_spawn"
            return
        if self.phase.startswith("pair"):
            await self._pairs(t)
            return
        if self.phase == "watch":
            if t >= self._next_watch:
                self._watch_sample(t)
                self._next_watch = t + WATCH_EVERY_S
            if t >= WATCH_UNTIL_S or wall > WALL_BUDGET_S:
                self.end["watch_stopped"] = f"game {t:.0f} s, wall {wall:.0f} s"
                self.queue = trials(self.player_id, self.computers(), "late")
                self.pairs += self.queue
                self.after_pairs, self.phase = "end", "pair_spawn"
            return
        if self.phase in ("end_enemies", "end_rest"):
            await self._kill_step()
            if t - self.since >= END_WAIT_S and self.phase == "end_enemies":
                alive = sorted({u.owner_id for u in self.all_units if u.alliance != 3})
                self.end["after_enemy_team_killed"] = f"game goes on; owners with units {alive}"
                print(f"[s8] {self.end['after_enemy_team_killed']}", flush=True)
                self._kill = {o for o in self.labels() if o != self.player_id}
                self.phase, self.since = "end_rest", t
            elif t - self.since >= END_WAIT_S * 2 and self.phase == "end_rest":
                self.end["after_everyone_killed"] = "game still goes on"
                await self.client.leave()
                self.phase = "left"

    def computers(self) -> list[int]:
        return sorted(p["player_id"] for p in self.players if p["player_id"] != self.player_id)

    async def _pairs(self, t: float) -> None:
        if not self.queue:
            print(f"[s8] attacks: {self.hostility()}", flush=True)
            if self.after_pairs == "watch":
                self.phase = "watch"
            else:
                self._start_end(t)
            return
        pair = self.queue[0]
        if self.phase == "pair_spawn":
            self.known = {u.tag for u in self.all_units}
            left = Point2((self._center.x - GAP, self._center.y))
            await self.client.debug_create_unit(
                [
                    (KINDS[pair.kinds[pair.a]], 1, left, cast(Any, pair.a)),
                    (KINDS[pair.kinds[pair.b]], 1, self._center, cast(Any, pair.b)),
                ]
            )
            self.phase, self.since = "pair_find", t
            return
        if self.phase == "pair_find":
            for u in self.all_units:
                if u.tag in self.known or u.owner_id not in (pair.a, pair.b):
                    continue
                if u.type_id.name == pair.kinds[u.owner_id] and u.owner_id not in pair.tags:
                    pair.tags[u.owner_id] = u.tag
            if len(pair.tags) == 2:
                self.phase, self.since = "pair_wait", t
            elif t - self.since > PAIR_FIND_S:
                pair.note = f"marines not seen: {pair.tags}"
                self.phase = "pair_clean"
            return
        if self.phase == "pair_wait" and t - self.since >= HOSTILE_WAIT_S:
            by_tag = {u.tag: u for u in self.all_units}
            for owner, tag in pair.tags.items():
                unit = by_tag.get(tag)
                pair.life[owner] = round(unit.health, 1) if unit is not None else None
                if unit is None or unit.health < unit.health_max:
                    pair.attacked.append(owner)
            pair.hostile = bool(pair.attacked)
            self.log.emit("pair", **asdict(pair))
            hits = [f"{x}->{y}" for x, y in pair.attacks()] or "none"
            print(f"[s8] {pair.name()}: life {pair.life}, attacks {hits}", flush=True)
            self.phase, self.since = "pair_clean", t
            return
        if self.phase == "pair_clean":
            tags = set(pair.tags.values()) & {u.tag for u in self.all_units}
            if tags:
                await self.client.debug_kill_unit(tags)
            self.phase, self.since = "pair_cleaning", t
            return
        if self.phase == "pair_cleaning" and t - self.since >= CLEAN_S:
            self.queue.pop(0)
            self.phase = "pair_spawn"

    def _watch_sample(self, t: float) -> None:
        bases = {o: Point2(tuple(p)) for o, p in self.start_of.items() if p}
        sample: dict[str, Any] = {"t": round(t, 1)}
        for owner in sorted(self.labels()):
            army = [
                u
                for u in self.all_units
                if u.owner_id == owner
                and not u.is_structure
                and u.type_id not in WORKERS
                and u.type_id not in {UnitTypeId.LARVA, UnitTypeId.EGG, UnitTypeId.OVERLORD}
            ]
            where: dict[str, int] = {}
            for u in army:
                near = min(bases, key=lambda o: u.position.distance_to(bases[o]), default=None)
                if near is None or u.position.distance_to(bases[near]) > NEAR_BASE:
                    key = "field"
                elif near == owner:
                    key = "home"
                else:
                    key = f"at {near}"
                where[key] = where.get(key, 0) + 1
            sample[str(owner)] = {"army": len(army), "where": where}
        self.watch.append(sample)
        self.log.emit("watch", **sample)
        print(f"[s8] watch {sample}", flush=True)

    def _start_end(self, t: float) -> None:
        enemies = {o for o, label in self.labels().items() if label == "enemy"}
        self.end["killing"] = sorted(enemies)
        print(f"[s8] killing every unit of players {sorted(enemies)}", flush=True)
        self._kill = enemies
        self.phase, self.since = "end_enemies", t

    async def _kill_step(self) -> None:
        tags = {u.tag for u in self.all_units if u.owner_id in self._kill}
        if tags:
            await self.client.debug_kill_unit(tags)

    async def on_end(self, game_result: Result) -> None:
        await super().on_end(game_result)
        results = self.client._game_result or {}
        self.results = {int(k): v.name for k, v in results.items()}
        self.end["ended_in_phase"] = self.phase
        self.end["game_time"] = round(self.time, 1)
        print(f"[s8] the end: {game_result.name}; every player's result {self.results}")

    # ------------------------------------------------------------ the verdict

    def hostility(self) -> dict[str, list[str]]:
        """Each trial run so far: who attacked whom in it."""
        return {
            p.name(): [f"{x}->{y}" for x, y in p.attacks()]
            for p in self.pairs
            if p.hostile is not None
        }

    def summary(self) -> dict[str, Any]:
        labels = self.labels()
        us = self.player_id
        problems = []
        if not self.ids_in_list_order():
            problems.append("player ids are not in player-list order (the labels are wrong)")
        for owner, label in labels.items():
            if owner == us:
                continue
            want = "Ally" if label == "ally" else "Enemy"
            seen = self.alliance_of.get(owner, [])
            if seen != [want]:
                problems.append(f"player {owner} ({label}) is {seen or 'unseen'} to us")
        problems += judge_trials(self.pairs, labels, us)
        for owner, label in labels.items():
            if label == "ally" and self.results and self.results.get(owner) != self.results.get(us):
                problems.append(
                    f"player {owner} (ally) got {self.results.get(owner)}, "
                    f"we got {self.results.get(us)}"
                )
        victory_early = self.result == Result.Victory and self.end.get("ended_in_phase") == (
            "end_enemies"
        )
        if not victory_early:
            problems.append(
                f"the game did not end in our Victory when the enemy team was gone "
                f"({self.result.name if self.result else None}, {self.end})"
            )
        return {
            "order": self.order,
            "our_player_id": us,
            "players": self.players,
            "starts": self.starts,
            "start_of": {str(k): v for k, v in self.start_of.items()},
            "census": self.census,
            "alliance_to_us": {str(k): v for k, v in self.alliance_of.items()},
            "hostility": self.hostility(),
            "attacks": sorted({f"{x}->{y}" for p in self.pairs for x, y in p.attacks()}),
            "pairs": [asdict(p) for p in self.pairs],
            "watch": self.watch,
            "end": self.end,
            "results": {str(k): v for k, v in self.results.items()},
            "problems": problems,
            "verdict": VERDICT_PASS if not problems else VERDICT_FAIL,
            "verdict_rule": (
                "the ally is Ally to us and attacks nobody on our side, the enemies are Enemy, "
                "attack our SCV and not each other, and the game ends in our Victory once the "
                "enemy team is gone"
            ),
        }


def judge_trials(pairs: list[Pair], labels: dict[int, str], us: int) -> list[str]:
    """What the trials say against teams (us and the ally against the two enemies). A hit
    anywhere counts (a unit only fires at a hostile one); a miss counts only late, when the
    Computers' units fight (the docstring's step 4)."""
    side = {o: ("us" if label in ("us", "ally") else "them") for o, label in labels.items()}
    problems = []
    for p in pairs:
        if p.hostile is None:
            problems.append(f"{p.name()}: not run ({p.note or 'the game ended first'})")
            continue
        for attacker, victim in p.attacks():
            if side[attacker] == side[victim]:
                problems.append(f"{p.name()}: {attacker} attacked {victim}, on its own side")
    for c, label in labels.items():
        if c == us or label != "enemy":
            continue
        late = [p for p in pairs if p.when == "late" and {c, us} == {p.a, p.b}]
        ran = bool(late) and all(p.hostile is not None for p in late)
        if ran and not any((c, us) in p.attacks() for p in late):
            problems.append(f"player {c} (enemy) did not attack our SCV late")
    return problems


def races(order: list[str]) -> list[Race]:
    out, enemies = [], 0
    for label in order:
        if label == "enemy":
            out.append(ENEMY_RACES[enemies % len(ENEMY_RACES)])
            enemies += 1
        else:
            out.append(OUR_RACE if label == "us" else ALLY_RACE)
    return out


def lineup(order: list[str], bot: S8Teams) -> list[Human | Bot | Computer]:
    """Us, a Medium Macro ally, Medium Rush enemies (they attack early), in this order."""
    players: list[Human | Bot | Computer] = []
    for label, race in zip(order, races(order), strict=True):
        if label == "us":
            players.append(Bot(race, bot))
        elif label == "ally":
            players.append(Computer(race, Difficulty.Medium, AIBuild.Macro))
        else:
            players.append(Computer(race, Difficulty.Medium, AIBuild.Rush))
    return players


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spikes.s8_teams", description=__doc__.split("\n")[0])
    parser.add_argument("--map", default="Flat64", help="a four-start map in Maps/ (Flat64)")
    parser.add_argument(
        "--order", default="us,ally,enemy,enemy", help="the player list, in order (labels)"
    )
    args = parser.parse_args([] if argv is None else argv)  # `copilot spike s8`: the defaults
    order = [w.strip() for w in args.order.split(",")]
    if sorted(order) != ["ally", "enemy", "enemy", "us"] or order[0] != "us":
        # burnysc2's run_game: "First player needs to be a Human or a Bot" (an assert)
        print("[s8] --order: us first, then ally and two enemies in any order", file=sys.stderr)
        return 2
    bot = S8Teams(order, [r.name for r in races(order)])
    return run_spike(
        bot,
        map_name=args.map,
        players=lineup(order, bot),
        realtime=False,
        game_slot=True,
        game_time_limit=int(WATCH_UNTIL_S + 60),
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
