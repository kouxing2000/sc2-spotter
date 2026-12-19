"""reinforce: the Computer's reinforcements after a won fight (Steven, 2026-12-14: "给电脑补兵",
deviation 264). On Simple64, Terran vs a VeryEasy Zerg, not realtime, nobody plays; about 40
game seconds:

  SPAWN_AT_S   our army (OURS) in front of our main, toward the map center; FOE_AT_S later a
               small Zerg army (FOES) a few cells from it, for the Computer: the units shoot
               on their own and ours win
  the ask      the copilot asks (mode remind, the default): its question said once, a
               `reinforce_ask` event
  "!reinforce" typed in the game chat a second after it, as Steven would: the reinforcements
               go out (debug_create_unit for player 2) at the Computer's main, behind its
               hatchery, at least min_distance from our army; their types from what we saw
               (roaches and zerglings); their value close to percent x ours - theirs. The map is
               then shown (debug_show_map) and the units counted there
  again        refused: the cooldown (reinforce_wait; OVERRIDES sets cooldown_s 90, the
               default has none since deviation 314)
  "!reinforce auto"  the mode changes

Then the run folder: one `reinforce` event, two `reinforce_request` events (sent, then refused:
wait; deviation 369), summary.json's reports.reinforce (count 1, its value), runs/index.jsonl's
last line `reinforced: 1`.

The won-fight thresholds are lowered for the small fight (OVERRIDES: won_kill_min 600): the
defaults were checked on Steven's games (docs/reinforce-spikes/s11a_trigger.py), this checks
the mechanism. The scenario sets `reinforce = True`: only a person's game is allowed otherwise.

`--matchup team` (deviation 368; Steven, 2026-12-18: reinforcements in team games, sized by
"Your whole side"): a 2v2 on Flat64_2v2 (start locations pinned), we Terran with a Terran
Computer ally, against a Zerg (player 3) and a Protoss (player 4) Computer, VeryEasy, not
realtime, about 20 game seconds; reinforce.mode off (only the requests typed):

  TEAM_AT_S    our army (OURS) and the ally's (ALLY_ARMY, player 2) a few cells from each one's
               start; the map shown; then each enemy a small army of its own race by its start
               (THREE, FOUR): seen, so theirs counts both and each one's mix is its own
  "!reinforce 1"  refused: their armies seen reach 1% of ours ("enough"; deviation 369: the
               refusal is a `reinforce_request` event with its reason and line)
  "!reinforce 100"  one request: a spawn for each enemy, an equal part of 1.0 x ours - theirs,
               ours your side's (yours plus the ally's); each behind its own main, of its own
               types; counted there, by owner, LOOK_S later
  player 4 out every unit and building of player 4 killed (debug), an SCV of ours on its start
               (in sight without the map shown): it has nothing left
  "!reinforce 100"  again, with marines of ours (ON_HALL) put on player 3's only hall as it is
               typed (Steven's 2v4 gave 4.9 there; deviation 369): only player 3 gets units, all
               of the target, at least min_distance from every unit of our side (spot "away")
  all out      the map hidden again, a medivac of ours over player 3's start; a second later
               player 3 a hatchery where our side does not see (HIDDEN; made in the step the
               map was hidden, it was seen); every other thing of player 3 killed: both counted
               out while the game goes on
  "!reinforce 100"  a third time: to player 3, its building seen last (pick "last_seen"), all
               of the target; the map shown again to count them (its hidden hatchery seen too)

Then the run folder: four `reinforce` events (players 3, 4, 3, 3), four `reinforce_request`
events (enough, sent, sent, sent), `reinforce_enemy` events (4 out, 3 out first),
summary.json's reports.reinforce (count 3, what each player got, the refusal),
runs/index.jsonl `reinforced: 3`. About 35 seconds.
"""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.reinforce import AWAY_REACH, BEHIND, SEARCH_RINGS
from scenarios.common import find_pathable, spawn
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.runner import GameOutcome
    from copilot.snapshot import Snapshot

SPAWN_AT_S = 0.5
FOE_AT_S = 2.0
OURS = ((UnitTypeId.MARINE, 20), (UnitTypeId.MARAUDER, 6), (UnitTypeId.MEDIVAC, 2))  # 2150
FOES = ((UnitTypeId.ROACH, 5), (UnitTypeId.ZERGLING, 12))  # 800: killed >= 600
ARMY_OUT = 22.0  # our army: this far from our start, toward the map center
FOE_GAP = 6.0  # the Zerg army: this far from ours, toward the center
TYPE_AFTER_S = 1.0  # "!reinforce" this long after the question
LOOK_S = 2.0  # the map shown, then the units counted this long after
NEAR = 14.0  # counted within this of the spot (the Computer moves them a few cells)
GIVE_UP_S = 45.0  # game seconds; the game's limit is GAME_LIMIT_S
GAME_LIMIT_S = 60
OVERRIDES: dict[str, Any] = {
    "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    # small fight: lower thresholds (the defaults: S11a); ours is health-scaled after it
    # cooldown_s: no gap by default (deviation 314); the scenario still checks the mechanism
    "reinforce": {
        "mode": "remind",
        "won_kill_min": 600,
        "min_army_value": 1500,
        "cooldown_s": 90.0,
    },
}


class ReinforceScenario:
    reinforce = True  # CopilotBot: Reinforce.allowed in this game (deviation 264)

    def __init__(self, min_distance: float, wait_line: str, percent: int) -> None:
        self.min_distance = min_distance  # reinforce.min_distance
        self.wait_line = wait_line  # reinforce_wait's text before its number
        self.share = percent / 100  # reinforce.percent
        self.asked: list[dict[str, Any]] = []  # the question, when and why
        self.answers: list[dict[str, Any]] = []  # each request: its source and line
        self.typed: list[tuple[float, str]] = []
        self.spawn: dict[str, Any] | None = None
        self.counted: dict[str, int] = {}
        self.mode_after: str | None = None
        self.shown_at: float | None = None
        self.stage = "spawn"
        self.finished = False
        self.after: dict[str, Any] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        reinforce = bot.copilot.reinforce
        step, request = reinforce.step, reinforce.request

        def stepping(snap: Snapshot) -> str | None:
            line = step(snap)
            if line is not None and not reinforce.sent:
                f = reinforce.fight
                self.asked.append(
                    {
                        "t": round(snap.time, 1),
                        "line": line,
                        "killed": round(f.killed),
                        "lost": round(f.lost),
                        "ours": round(f.ours),
                        "theirs": round(f.theirs),
                    }
                )
            return line

        def requesting(snap: Snapshot, source: str, percent: float | None = None) -> str:
            line = request(snap, source, percent)
            self.answers.append(
                {
                    "t": round(snap.time, 1),
                    "source": source,
                    "line": line,
                    "sent": len(reinforce.sent),
                }
            )
            return line

        reinforce.step = stepping  # type: ignore[method-assign]
        reinforce.request = requesting  # type: ignore[method-assign]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        now = bot.time
        center = bot.game_info.map_center
        army_at = find_pathable(bot, bot.start_location.towards(center, ARMY_OUT))
        if self.stage == "spawn" and now >= SPAWN_AT_S:
            for type_id, count in OURS:
                await spawn(bot, type_id, army_at, count)
            self.stage = "foes"
        elif self.stage == "foes" and now >= FOE_AT_S:
            foe_at = find_pathable(bot, army_at.towards(center, FOE_GAP))
            for type_id, count in FOES:
                await spawn(bot, type_id, foe_at, count, own=False)
            self.stage = "fight"
        elif self.stage == "fight" and self.asked and now >= self.asked[0]["t"] + TYPE_AFTER_S:
            await self._type(bot, "!reinforce")
            self.stage = "sent"
        elif self.stage == "sent" and bot.copilot.reinforce.sent:
            self.spawn = bot.copilot.reinforce.sent[0].record()
            await bot.client.debug_show_map()
            self.shown_at = now
            self.stage = "look"
        elif self.stage == "look" and self.shown_at is not None and now >= self.shown_at + LOOK_S:
            self.counted = self._count(bot)
            await self._type(bot, "!reinforce")  # within the cooldown: refused
            self.stage = "again"
        elif self.stage == "again" and len(self.answers) >= 2:
            await self._type(bot, "!reinforce auto")
            self.stage = "mode"
        elif self.stage == "mode" and bot.copilot.reinforce.mode == "auto":
            self.mode_after = bot.copilot.reinforce.mode
            self.stage = "done"
        if self.stage == "done" or now >= GIVE_UP_S:
            self.finished = True
            await bot.client.leave()

    async def _type(self, bot: CopilotBot, text: str) -> None:
        self.typed.append((round(bot.time, 1), text))
        await bot.chat_send(text)

    def _count(self, bot: CopilotBot) -> dict[str, int]:
        """The Computer's units of the spawned types near the spot, the map shown."""
        if self.spawn is None:
            return {}
        spot = Point2(self.spawn["at"])
        out: dict[str, int] = {}
        for name in self.spawn["units"]:
            type_id = UnitTypeId[name]
            near = [u for u in bot.enemy_units(type_id) if u.distance_to(spot) <= NEAR]
            out[name] = len(near)
        return out

    def read_run(self, outcome: GameOutcome) -> None:
        """run_scenario's `after`: the run folder's events, summary and the index's line."""
        self.after = read_after(outcome)

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the checks and what they were made from."""
        checks = judge(self)
        failed = [k for k, v in checks.items() if v is False]
        return {
            "scenario": "reinforce",
            "verdict": "FAIL: " + ", ".join(failed) if failed else "PASS",
            "checks": checks,
            "asked": self.asked[:2],
            "answers": self.answers,
            "typed": self.typed,
            "spawn": self.spawn,
            "counted": self.counted,
            "after": self.after,
        }


def judge(s: ReinforceScenario) -> dict[str, bool]:
    spawn_ = s.spawn or {}
    units: dict[str, int] = spawn_.get("units") or {}
    summary = s.after.get("summary_reinforce") or {}
    first = s.answers[0] if s.answers else {}
    again = s.answers[1] if len(s.answers) > 1 else {}
    target = float(spawn_.get("target") or 0)
    return {
        "asked_once": len(s.asked) == 1,
        "won_fight": bool(s.asked) and s.asked[0]["killed"] >= 600,
        "sent_by_chat": first.get("source") == "chat" and first.get("sent") == 1,
        "at_its_main": spawn_.get("where") == "main",
        "away_from_us": (spawn_.get("nearest") or 0) >= s.min_distance,
        "seen_types": spawn_.get("mix") == "seen" and set(units) <= {"ROACH", "ZERGLING"},
        "value_near_target": target > 0 and abs(float(spawn_.get("value", 0)) - target) <= 100,
        "target_is_ratio": abs(
            target - (s.share * float(spawn_.get("ours", 0)) - float(spawn_.get("theirs", 0)))
        )
        <= 2,
        "units_there": bool(units) and all(s.counted.get(n, 0) >= c for n, c in units.items()),
        "refused_in_cooldown": again.get("sent") == 1
        and str(again.get("line", "")).startswith(s.wait_line),
        "mode_changed": s.mode_after == "auto",
        "event": s.after.get("events_reinforce") == 1 and s.after.get("events_ask", 0) >= 1,
        # every request's outcome in the run folder (deviation 369): sent, then the cooldown's
        "request_events": [r["reason"] for r in s.after.get("requests", [])] == ["sent", "wait"],
        "summary": summary.get("count") == 1 and summary.get("value") == spawn_.get("value"),
        "index": bool(s.after.get("index_this_run")) and s.after.get("index_reinforced") == 1,
    }


def read_after(outcome: GameOutcome) -> dict[str, Any]:
    """The run folder's events, summary and the index's line (both matchups)."""
    from copilot.runner import RUNS_DIR
    from copilot.telemetry.runs import INDEX_NAME, load_runs

    run_dir = outcome.run_dir
    events = []
    path = run_dir / "events.jsonl"
    if path.is_file():
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    summary_path = run_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    records = load_runs(RUNS_DIR / INDEX_NAME)
    last = records[-1] if records else {}
    keep = ("reason", "sent", "source", "line", "pick", "to", "target", "still_in", "out")
    return {
        "events_reinforce": sum(1 for e in events if e.get("kind") == "reinforce"),
        "event_players": [e.get("player") for e in events if e.get("kind") == "reinforce"],
        "events_ask": sum(1 for e in events if e.get("kind") == "reinforce_ask"),
        # each request's outcome and each enemy out or back in (deviation 369)
        "requests": [
            {k: e.get(k) for k in keep} for e in events if e.get("kind") == "reinforce_request"
        ],
        "enemy_events": [
            [e.get("player"), e.get("out"), e.get("why")]
            for e in events
            if e.get("kind") == "reinforce_enemy"
        ],
        "summary_reinforce": (summary.get("reports") or {}).get("reinforce"),
        "index_this_run": str(last.get("run", "")).endswith(run_dir.name),
        "index_reinforced": last.get("reinforced"),
    }


# ---------------------------------------------------------------- --matchup team (dev. 368)

TEAM_AT_S = 0.5
FOES_AT_S = 1.0
FIRST_AT_S = 3.0  # "!reinforce 1", then "!reinforce 100": both enemies' armies seen by then
KILL_WAIT_S = 2.0  # player 4 killed, then the second request this long after
HIDE_WAIT_S = 1.0  # (dev. 369) the hidden hatchery made, then player 3's other things killed
TEAM_GIVE_UP_S = 40.0
TEAM_LIMIT_S = 50
TEAM_OUT = 8.0  # our and the ally's army: this far from each one's start, toward the center
FOE_OUT = 6.0  # each enemy's army: this far from its start, toward the center
ALLY_ARMY = ((UnitTypeId.MARINE, 10), (UnitTypeId.MARAUDER, 4))  # 1000
THREE = ((UnitTypeId.ROACH, 5), (UnitTypeId.ZERGLING, 8))  # 700: its mix seen (>= 600)
FOUR = ((UnitTypeId.STALKER, 3), (UnitTypeId.ZEALOT, 3))  # 825
OWN_TYPES = {3: {"ROACH", "ZERGLING"}, 4: {"STALKER", "ZEALOT"}}
ALLY_ID, ENEMY_IDS = 2, (3, 4)
TEAM_PERCENT = 100
ENOUGH_PERCENT = 1  # (dev. 369) "!reinforce 1": refused, their armies seen reach it
# (dev. 369) ours on player 3's only hall as the second request is typed: the spot keeps
# min_distance from them too (Steven's 2v4: 4.9)
ON_HALL = ((UnitTypeId.MARINE, 10),)
ON_HALL_NEAR = 8.0  # counted on the hall within this of its pin
EYES = ((UnitTypeId.MEDIVAC, 1),)  # over player 3's start: its zerg cannot shoot it
HIDDEN = UnitTypeId.HATCHERY  # player 3's building out of our side's sight
HIDE_FROM_US = 15.0  # at least this far from every unit and building of our side, and the starts
HIDE_FROM_RESOURCES = 10.0  # and this far from minerals and geysers (a hatchery is moved off them)
HIDE_GRID = 2  # the spots tried for it: every this many cells
TEAM_OVERRIDES: dict[str, Any] = {
    "game": {
        "race": "terran",
        "mode": "2v2",
        "map": "Flat64_2v2",
        "allies": [{"race": "terran", "difficulty": "VeryEasy"}],
        "opponents": [
            {"race": "zerg", "difficulty": "VeryEasy"},
            {"race": "protoss", "difficulty": "VeryEasy"},
        ],
    },
    "reinforce": {"mode": "off"},  # only the requests typed
}


class TeamScenario:
    """The team game's hooks: armies placed, four requests typed (one refused), player 4
    killed, then player 3 counted out with a building hidden from us."""

    reinforce = True  # CopilotBot: Reinforce.allowed in this game

    def __init__(self, min_distance: float, enough_line: str) -> None:
        self.min_distance = min_distance
        self.enough_line = enough_line  # reinforce_enough's text
        self.pins: dict[int, tuple[float, float]] = {}
        self.enemies: list[int] = []  # the ids the bot gave Reinforce
        self.typed: list[tuple[float, str]] = []
        self.answers: list[dict[str, Any]] = []
        self.spawns: list[list[dict[str, Any]]] = []  # each request's spawn records
        self.counted: list[dict[str, dict[str, int]]] = []  # by request: player -> type -> n
        self.still_in: list[int] | None = None  # after player 4 was killed
        self.killed = 0
        self.on_hall = 0  # our marines on player 3's hall as the second request was planned
        self.hidden_at: list[float] | None = None  # player 3's hidden hatchery
        self.hidden_from_us = 0.0  # how far from our side's nearest unit or building
        self.killed_3 = 0
        self.out_3: dict[str, Any] = {}  # both out: still_in and receivers then
        self.hidden_seen: list[list[Any]] = []  # player 3's structures once the map is shown again
        self.ally_got: dict[str, int] = {}  # spawned types owned by us or the ally
        self.stage = "spawn"
        self.look_at: float | None = None
        self.before: set[int] = set()  # every unit's tag as a request is typed: only new ones count
        self.tags_3: list[int] = []
        self.finished = False
        self.after: dict[str, Any] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        if bot.start_pins is not None:
            self.pins = {k: (float(p[0]), float(p[1])) for k, p in bot.start_pins.players.items()}
        reinforce = bot.copilot.reinforce
        self.enemies = sorted(reinforce.enemies)
        request = reinforce.request

        def requesting(snap: Snapshot, source: str, percent: float | None = None) -> str:
            line = request(snap, source, percent)
            self.answers.append(
                {
                    "t": round(snap.time, 1),
                    "source": source,
                    "line": line,
                    "sent": len(reinforce.sent),
                }
            )
            return line

        reinforce.request = requesting  # type: ignore[method-assign]

    def _pin(self, bot: CopilotBot, player: int) -> Point2:
        return Point2(self.pins.get(player, bot.start_location))

    def _near(self, bot: CopilotBot, player: int, out: float) -> Point2:
        return find_pathable(bot, self._pin(bot, player).towards(bot.game_info.map_center, out))

    async def _place(self, bot: CopilotBot, owner: int, units: Any, at: Point2) -> None:
        orders = [(type_id, count, at, owner) for type_id, count in units]
        await bot.client.debug_create_unit(orders)  # type: ignore[arg-type]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        now = bot.time
        reinforce = bot.copilot.reinforce
        due = self.look_at is not None and now >= self.look_at
        if self.stage == "spawn" and now >= TEAM_AT_S:
            await self._place(bot, bot.player_id, OURS, self._near(bot, bot.player_id, TEAM_OUT))
            await self._place(bot, ALLY_ID, ALLY_ARMY, self._near(bot, ALLY_ID, TEAM_OUT))
            await bot.client.debug_show_map()
            self.stage = "foes"
        elif self.stage == "foes" and now >= FOES_AT_S:
            for owner, units in ((3, THREE), (4, FOUR)):
                await self._place(bot, owner, units, self._near(bot, owner, FOE_OUT))
            self.stage = "first"
        elif self.stage == "first" and now >= FIRST_AT_S:
            await self._type(bot, f"!reinforce {ENOUGH_PERCENT}")
            self.stage = "refused"
        elif self.stage == "refused" and self.answers:
            self.before = {u.tag for u in bot.all_units}
            await self._type(bot, f"!reinforce {TEAM_PERCENT}")
            self.stage = "sent1"
        elif self.stage.startswith("sent") and reinforce.requests >= len(self.spawns) + 1:
            number = len(self.spawns) + 1
            self.spawns.append([s.record() for s in reinforce.sent if s.request == number])
            if number == 2:
                pin = self._pin(bot, 3)
                ours = bot.all_units.filter(lambda u: u.owner_id == bot.player_id)
                self.on_hall = len(ours.of_type(UnitTypeId.MARINE).closer_than(ON_HALL_NEAR, pin))
            if number == 3:
                await bot.client.debug_show_map()  # shown again: count them
            self.look_at = now + LOOK_S
            self.stage = f"look{number}"
        elif self.stage == "look1" and due:
            self.counted.append(self._count(bot, self.spawns[0]))
            fourth = [u.tag for u in bot.all_units if u.owner_id == 4]
            self.killed = len(fourth)
            if fourth:
                await bot.client.debug_kill_unit(fourth)
            scv = self._pin(bot, 4)  # our eyes on its start
            await self._place(bot, bot.player_id, ((UnitTypeId.SCV, 1),), find_pathable(bot, scv))
            self.look_at = now + KILL_WAIT_S
            self.stage = "kill"
        elif self.stage == "kill" and due:
            self.still_in = reinforce.still_in()
            self.before = {u.tag for u in bot.all_units}
            hall = find_pathable(bot, self._pin(bot, 3))  # beside its hatchery
            await self._place(bot, bot.player_id, ON_HALL, hall)
            await self._type(bot, f"!reinforce {TEAM_PERCENT}")
            self.stage = "sent2"
        elif self.stage == "look2" and due:
            self.counted.append(self._count(bot, self.spawns[1]))
            await self._hide(bot)
            self.look_at = now + HIDE_WAIT_S
            self.stage = "make"
        elif self.stage == "make" and due:  # the map hidden a step before: never seen
            if self.hidden_at is not None:
                await self._place(bot, 3, ((HIDDEN, 1),), Point2(self.hidden_at))
            self.look_at = now + HIDE_WAIT_S
            self.stage = "kill3"
        elif self.stage == "kill3" and due:
            self.killed_3 = len(self.tags_3)
            if self.tags_3:
                await bot.client.debug_kill_unit(self.tags_3)
            self.look_at = now + KILL_WAIT_S
            self.stage = "out3"
        elif self.stage == "out3" and due:
            players, pick = reinforce.receivers()
            self.out_3 = {"still_in": reinforce.still_in(), "receivers": players, "pick": pick}
            self.before = {u.tag for u in bot.all_units}
            await self._type(bot, f"!reinforce {TEAM_PERCENT}")
            self.stage = "sent3"
        elif self.stage == "look3" and due:
            self.counted.append(self._count(bot, self.spawns[2]))
            self.hidden_seen = [
                [_type_name(u), round(u.position.x, 1), round(u.position.y, 1)]
                for u in bot.enemy_structures
                if u.owner_id == 3
            ]
            kinds = set().union(*OWN_TYPES.values())
            mine = [u for u in bot.all_units if u.owner_id in (bot.player_id, ALLY_ID)]
            for u in mine:
                name = _type_name(u)
                if name in kinds:
                    self.ally_got[name] = self.ally_got.get(name, 0) + 1
            self.stage = "done"
        if self.stage == "done" or now >= TEAM_GIVE_UP_S:
            self.finished = True
            await bot.client.leave()

    async def _hide(self, bot: CopilotBot) -> None:
        """Every thing of player 3's noted and the hidden hatchery's spot chosen (the map still
        shown), the map hidden, a medivac of ours over its start. The hatchery is made a stage
        later: made in the step the map was hidden, it was seen (the first run)."""
        self.tags_3 = [u.tag for u in bot.all_units if u.owner_id == 3]
        spot, gap = self._hidden_spot(bot)
        if spot is not None:
            self.hidden_at, self.hidden_from_us = [spot.x, spot.y], round(gap, 1)
        await bot.client.debug_show_map()  # hidden: nothing made from now on is seen
        await self._place(bot, bot.player_id, EYES, self._pin(bot, 3))

    def _hidden_spot(self, bot: CopilotBot) -> tuple[Point2 | None, float]:
        """A placeable spot for a hatchery farthest from every unit and building of our side,
        at least HIDE_FROM_US from them and from every start (out of our sight), at least
        HIDE_FROM_RESOURCES from minerals and geysers (where the game puts it)."""
        area = bot.game_info.playable_area
        ours = [u.position for u in bot.all_units if u.owner_id in (bot.player_id, ALLY_ID)]
        pins = [Point2(p) for p in self.pins.values()] or [self._pin(bot, 3)]
        resources = [u.position for u in (*bot.mineral_field, *bot.vespene_geyser)]
        best: tuple[float, Point2] | None = None
        x0, x1 = int(area.x) + 4, int(area.x + area.width) - 4
        y0, y1 = int(area.y) + 4, int(area.y + area.height) - 4
        for x in range(x0, x1, HIDE_GRID):
            for y in range(y0, y1, HIDE_GRID):
                p = Point2((x + 0.5, y + 0.5))
                if any(p.distance_to(q) < HIDE_FROM_US for q in pins):
                    continue
                if any(p.distance_to(q) < HIDE_FROM_RESOURCES for q in resources):
                    continue
                corners = [Point2((p.x + dx, p.y + dy)) for dx in (-2, 0, 2) for dy in (-2, 0, 2)]
                if not all(bot.in_placement_grid(c) for c in corners):
                    continue
                gap = min((p.distance_to(q) for q in ours), default=math.inf)
                if gap >= HIDE_FROM_US and (best is None or gap > best[0]):
                    best = (gap, p)
        return (best[1], best[0]) if best is not None else (None, 0.0)

    async def _type(self, bot: CopilotBot, text: str) -> None:
        self.typed.append((round(bot.time, 1), text))
        await bot.chat_send(text)

    def _count(self, bot: CopilotBot, spawns: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
        """Each spawn's player's new units (not there when it was typed) of its types near its
        spot (the map shown), by owner."""
        out: dict[str, dict[str, int]] = {}
        for s in spawns:
            spot, player = Point2(s["at"]), int(s["player"])
            got = out.setdefault(str(player), {})
            for name in s["units"]:
                type_id = UnitTypeId[name]
                near = [
                    u
                    for u in bot.all_units(type_id)
                    if u.owner_id == player
                    and u.tag not in self.before
                    and u.distance_to(spot) <= NEAR
                ]
                got[name] = len(near)
        return out

    def read_run(self, outcome: GameOutcome) -> None:
        self.after = read_after(outcome)

    def report(self, error: str | None) -> dict[str, Any]:
        checks = judge_team(self)
        failed = [k for k, v in checks.items() if v is False]
        return {
            "scenario": "reinforce",
            "matchup": "team",
            "verdict": "FAIL: " + ", ".join(failed) if failed else "PASS",
            "checks": checks,
            "pins": {str(k): list(v) for k, v in sorted(self.pins.items())},
            "enemies": self.enemies,
            "answers": self.answers,
            "typed": self.typed,
            "spawns": self.spawns,
            "counted": self.counted,
            "still_in_after_kill": self.still_in,
            "killed_of_4": self.killed,
            "on_hall": self.on_hall,
            "hidden_at": self.hidden_at,
            "hidden_from_us": self.hidden_from_us,
            "killed_of_3": self.killed_3,
            "out_3": self.out_3,
            "hidden_seen": self.hidden_seen,
            "ally_got": self.ally_got,
            "after": self.after,
        }


def _type_name(u: Any) -> str:
    try:
        return str(u.type_id.name)
    except ValueError:  # a type burnysc2 does not know
        return ""


def judge_team(s: TeamScenario) -> dict[str, bool]:
    first, second, third = (s.spawns[i] if len(s.spawns) > i else [] for i in range(3))
    summary = s.after.get("summary_reinforce") or {}
    players = summary.get("players") or {}
    requests = s.after.get("requests") or []
    reach = AWAY_REACH * s.min_distance + BEHIND  # copilot/reinforce.py's rings

    def own_base(spawn: dict[str, Any]) -> bool:
        pin = s.pins.get(int(spawn["player"]))
        hall = spawn.get("hall")
        far = reach if spawn.get("spot") == "away" else s.min_distance + BEHIND
        return (
            pin is not None
            and hall is not None
            and math.dist(hall, pin) <= 3
            and spawn.get("where") == "main"
            and math.dist(spawn["at"], pin) <= far + SEARCH_RINGS + 1
        )

    def sized(spawns: list[dict[str, Any]]) -> bool:
        if not spawns:
            return False
        a = spawns[0]
        target = float(a["target"])
        total = sum(float(x["value"]) for x in spawns)
        return (
            abs(target - (TEAM_PERCENT / 100 * float(a["ours"]) - float(a["theirs"]))) <= 2
            and abs(total - target) <= 100 * len(spawns)
            and all(abs(float(x["part"]) - target / len(spawns)) <= 1 for x in spawns)
        )

    def there(spawns: list[dict[str, Any]], counted: dict[str, dict[str, int]]) -> bool:
        return bool(spawns) and all(
            counted.get(str(x["player"]), {}).get(n, 0) >= c
            for x in spawns
            for n, c in x["units"].items()
        )

    def only_3(spawns: list[dict[str, Any]], number: int, pick: str) -> bool:
        return (
            [x["player"] for x in spawns] == [3]
            and spawns[0]["split"] == 1
            and spawns[0]["request"] == number
            and spawns[0]["pick"] == pick
        )

    a = first[0] if first else {}
    every = first + second + third
    refused = requests[0] if requests else {}
    last = requests[-1] if requests else {}
    return {
        "enemies_only": s.enemies == list(ENEMY_IDS) and set(s.pins) >= {1, 2, 3, 4},
        # (c) the refusal: said, and in the run folder with its reason (deviation 369)
        "refused_enough": bool(s.answers)
        and s.answers[0]["line"] == s.enough_line
        and s.answers[0]["sent"] == 0
        and refused.get("reason") == "enough"
        and refused.get("sent") is False
        and refused.get("line") == s.enough_line,
        "first_split_two": [x["player"] for x in first] == list(ENEMY_IDS)
        and all(x["split"] == 2 and x["request"] == 1 for x in first),
        "ours_has_ally": float(a.get("allies", 0)) >= 800
        and abs(float(a.get("ours", 0)) - float(a.get("yours", 0)) - float(a.get("allies", 0)))
        <= 2,
        "theirs_both": 1200 <= float(a.get("theirs", 0)) <= 1700,
        "first_sized": sized(first),
        "own_types": bool(first)
        and all(
            x["mix"] == "seen" and set(x["units"]) <= OWN_TYPES[int(x["player"])] for x in first
        ),
        "own_base": bool(first) and all(own_base(x) for x in every),
        "away_from_us": bool(first)
        and all((x.get("nearest") or 0) >= s.min_distance for x in every),
        "first_there": there(first, s.counted[0] if s.counted else {}),
        "player_4_out": s.killed > 0 and s.still_in == [3],
        "second_only_3": bool(second) and only_3(second, 2, "in"),
        # (b) ours on its only hall: rings farther out, min_distance from every unit of ours
        "second_away": s.on_hall >= 5
        and bool(second)
        and second[0]["spot"] == "away"
        and (second[0].get("nearest") or 0) >= s.min_distance,
        "second_sized": sized(second),
        "second_there": there(second, s.counted[1] if len(s.counted) > 1 else {}),
        # (a) both counted out while player 3 still has a hatchery out of our sight
        "hidden_made": s.hidden_at is not None and s.hidden_from_us >= HIDE_FROM_US,
        "all_out": s.killed_3 > 0
        and s.out_3.get("still_in") == []
        and s.out_3.get("receivers") == [3]
        and s.out_3.get("pick") == "last_seen",
        "third_last_seen": bool(third) and only_3(third, 3, "last_seen"),
        "third_sized": sized(third),
        "third_there": there(third, s.counted[2] if len(s.counted) > 2 else {}),
        "hidden_still_there": s.hidden_at is not None
        and any(
            name == HIDDEN.name and math.dist((x, y), s.hidden_at) <= 3
            for name, x, y in s.hidden_seen
        ),
        "never_an_ally": s.ally_got == {} and all(int(x["player"]) in ENEMY_IDS for x in every),
        "events": s.after.get("event_players") == [3, 4, 3, 3],
        "request_events": [r.get("reason") for r in requests] == ["enough", "sent", "sent", "sent"]
        and last.get("pick") == "last_seen"
        and last.get("still_in") == []
        and last.get("out") == [3, 4],
        "enemy_events": [e[:2] for e in (s.after.get("enemy_events") or [])[:2]]
        == [[4, True], [3, True]],
        "summary": summary.get("count") == 3
        and players.get("3", {}).get("count") == 3
        and players.get("4", {}).get("count") == 1
        and [r.get("reason") for r in summary.get("refused") or []] == ["enough"],
        "index": bool(s.after.get("index_this_run")) and s.after.get("index_reinforced") == 3,
    }


def run_team(cfg: Config) -> int:
    from copilot.coach.messages import load_messages

    cfg = with_overrides(cfg, TEAM_OVERRIDES)
    enough = load_messages(race="terran", language=cfg.game.language).reminder("reinforce_enough")
    scenario = TeamScenario(cfg.reinforce.min_distance, enough)
    return run_scenario(
        cfg,
        "reinforce",
        scenario,
        TEAM_LIMIT_S,
        after=scenario.read_run,
        run_prefix="scenario-reinforce-team",
        show=show_team,
    )


def show_team(results: dict[str, Any]) -> list[str]:
    rows = [f"pins: {results.get('pins')}", f"enemies: {results.get('enemies')}"]
    rows += [f"answer: {a}" for a in results.get("answers", [])]
    for i, spawns in enumerate(results.get("spawns", []), 1):
        for x in spawns:
            rows.append(
                f"request {i}: player {x['player']} {x['value']} of part {x['part']} "
                f"(target {x['target']} = {TEAM_PERCENT}% x ours {x['ours']} "
                f"[yours {x['yours']} + allies {x['allies']}] - theirs {x['theirs']}): "
                f"{x['units']} at {x['at']} behind {x['hall']} ({x['where']}, "
                f"nearest {x['nearest']}, spot {x.get('spot')}, pick {x.get('pick')})"
            )
    rows.append(f"counted there: {results.get('counted')}")
    rows.append(
        f"player 4 killed ({results.get('killed_of_4')} units): still in "
        f"{results.get('still_in_after_kill')}"
    )
    rows.append(f"our marines on player 3's hall at request 2: {results.get('on_hall')}")
    rows.append(
        f"player 3's hidden hatchery at {results.get('hidden_at')} "
        f"({results.get('hidden_from_us')} from our side); {results.get('killed_of_3')} other "
        f"things of it killed; then {results.get('out_3')}; seen once the map was shown: "
        f"{results.get('hidden_seen')}"
    )
    rows.append(f"spawned types of ours or the ally's: {results.get('ally_got')}")
    rows.append(f"run folder: {results.get('after')}")
    failed = [k for k, v in (results.get("checks") or {}).items() if v is False]
    rows.append(f"checks failed: {failed or 'none'}")
    return rows


def run(cfg: Config, matchup: str | None = None, **_: object) -> int:
    from copilot.coach.messages import load_messages

    if matchup == "team":
        return run_team(cfg)
    if matchup not in (None, "1v1"):
        print(f"[reinforce] --matchup: 1v1 (the default) or team, not {matchup!r}", flush=True)
        return 2
    cfg = with_overrides(cfg, OVERRIDES)
    wait = load_messages(race="terran", language=cfg.game.language).reminder("reinforce_wait")
    r = cfg.reinforce
    scenario = ReinforceScenario(r.min_distance, wait.split("{")[0], r.percent)
    return run_scenario(
        cfg,
        "reinforce",
        scenario,
        GAME_LIMIT_S,
        after=scenario.read_run,
        show=show,
    )


def show(results: dict[str, Any]) -> list[str]:
    rows = [f"asked: {a}" for a in results.get("asked", [])]
    rows += [f"answer: {a}" for a in results.get("answers", [])]
    rows.append(f"spawn: {results.get('spawn')}")
    rows.append(f"counted there: {results.get('counted')}")
    rows.append(f"run folder: {results.get('after')}")
    failed = [k for k, v in (results.get("checks") or {}).items() if v is False]
    rows.append(f"checks failed: {failed or 'none'}")
    return rows
