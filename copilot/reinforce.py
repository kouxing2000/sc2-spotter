"""Reinforcements for the Computer (Steven, 2026-12-14: "每次玩家好不容易攒了一大堆兵，A 过打
过去赢了，电脑很快就投降了 ... 能不能针对现在的实力，给对手加一点兵，让他们能跟我们再来作战一次";
"别多到现在玩家自己的兵打不过了，要确保还是能打得过，但是还能再玩会儿"; deviation 264).

What the game showed first (spike S11a, docs/spike-results.md): in seven of his won games the
Computer never typed anything; its army was gone (under a tenth of his) 30 s to 4 min before
the end, and in three it left with buildings standing but no town hall or production. So "it
gives up too soon" is one decisive fight and then nothing left to fight: the moment to give it
an army is right after that fight, while it still has buildings (once it has left, nothing can
be done). S11b: the units debug_create_unit gives it are its AI's like its own.

  !reinforce [N]           send them now (N: percent of your army, for once); the hotkey too
  !reinforce off|remind|auto  the mode; the start window sets the first one
  remind                   after a won fight the coach asks "要给电脑补兵再打一波吗？敲 !reinforce"
  auto                     after a won fight it sends them
English words only (Steven, 2026-12-14: "在游戏里敲中文很别扭的，还是都统一支持英文好了").

How much: `percent` of your army (Strength.army_total: what goes out, minerals + gas by
health), less the Computer's army seen in the last enemy_memory_s: its army then comes to
`percent` of yours (70: you should still win; the start window offers 50-150, Steven
2026-12-14: "可以让用户选是 70%、100% 还是 120%"). What: the army types it showed this game, by
the value seen of each (its tech and upgrades are its own: a spawned unit has the player's
upgrades), or its race's `mixes` when it showed little. Where: behind the enemy town hall
(seen, or its start) farthest from your army, at least min_distance from every unit of it.

The pipeline decides (pure, like everything in it); the bot sends what is queued (`drain`) with
debug_create_unit, an awaited request after the step. Not through the CommandLedger: that one
orders our units (leases, take-backs, echoes); a spawn orders nobody, makes units for the other
player and is never echoed. It has its own record instead: a `reinforce` event, the summary's
reports.reinforce, the run index's `reinforced` (copilot runs keeps those games apart). Only in a
game a person plays (`allowed`, set by the bot): autotest, scenario (unless it asks), simtest and
the suite never spawn anything.

Team games too (Steven, 2026-12-18: "为什么我们的 reinforce 不能在多人对战的时候使用？能不能把它
改成也能使用？", and for the size "Your whole side"; deviation 368; only 1v1 until then). `ours`
is your army plus your allies' (a Computer ally, the copilot's teammate: Snapshot.allies), valued
the same way; `theirs` every enemy's army seen in the last enemy_memory_s; the target is ratio x
ours - theirs, as in a 1v1. One request queues one spawn per enemy still in the game, an equal
part each (`enemies`: the bot gives each enemy's player id, its pinned start and its race). Each
gets its own seen types (by the units' `owner`) or its race's mix, behind its own town hall
(seen, or its start) farthest from your side's army; never an ally (the bot sends only to enemy
ids). Still in: the API has no player's state during a game (ResponseObservation.player_result
only when the game ends; game_info's player_info never changes), so it is what our side sees:
an enemy is out once no building of its is known (in sight or remembered: SC2 keeps a building
seen as a snapshot until the spot is seen again) and its start has been in our sight with no
building of its there; in again when a building of its is seen. An enemy that left with
buildings standing still counts (S11a: the Computer leaves with next to nothing). An equal part
each: each Computer gets the same help, whatever we happened to see of its army. max_per_game
and cooldown_s count requests, not spawns. A 1v1 is as before (its one enemy is always in).

What Steven's 2v4 showed (deviation 369, runs/20261218-200948): every Computer counted out two
minutes before the game ended (one still had buildings we never saw), so two !reinforce were
refused as "enough". Now: nobody counted in but the game goes on (it would have ended with no
enemy building left): the enemy whose building we saw last gets it all (`receivers`; a tie: the
one we saw the most buildings of, then the lower id); the "nobody" line only when no enemy
building was ever seen. "Enough" only when their armies seen reach the target. The question
(remind) and auto only when a request would send something now (`outlook`, the plan without
the spots). Every request's outcome is a record (`drain_log`: sent or refused, why, the line, the
numbers, who is in and out), and so is an enemy marked out or back in. The spot keeps
min_distance from every unit of your side's army: each of its town halls is tried, farthest
first, and when all are too close (its base under attack) rings farther out from the farthest
(`_away`), never within min_distance of your side's town halls either (it gave 4.9 there).
"""  # noqa: RUF002 (his words and the coach's, full-width)

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any

from copilot.snapshot import NON_ARMY_TYPES, Point, Snapshot, UnitView, distance
from copilot.teams import NEAR_START, TOWNHALLS
from copilot.telemetry.runlog import clock_text
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.messages import Messages
    from copilot.config import ReinforceConfig, ReinforceMode
    from copilot.micro.strength import Strength

MODE_WORDS = {"off": "off", "remind": "remind", "auto": "auto"}
LOOK = 7.0  # an enemy remembered is gone when one of ours is this close to where it was
BEHIND = 5.0  # the spawn point: this far behind the town hall, away from your army
SEARCH_RINGS = 10  # a pathable spot within this many rings of the point
# every town hall of it too close to your side's army: rings this far apart out from the
# farthest one, a point every RING_SPACING along each, up to AWAY_REACH x min_distance + BEHIND
RING_STEP = 3.0
RING_SPACING = 4.0
AWAY_REACH = 2.0
SOURCES = ("chat", "hotkey", "auto", "scenario")
# why a request sent nothing (its record's `reason`; "sent" when it did)
REFUSALS = ("not_here", "limit", "wait", "enough", "nobody")
THE_ENEMY = 2  # a 1v1's enemy until the bot says (tests; the bot gives the ids at the start)
RACES = ("terran", "zerg", "protoss")


@dataclass(frozen=True)
class Spawn:
    """One reinforcement for one enemy: what, where, why, and the numbers it came from. A
    request makes one per enemy still in (a 1v1: one), all with the same `request` number."""

    units: tuple[tuple[str, int], ...]  # (UnitTypeId name, count), most value first
    at: Point
    where: str  # main | base: its start or another town hall of its
    value: float  # minerals + gas of what is sent
    target: float  # what the request was to send: ratio x ours - theirs
    ours: float  # your side's army then: yours plus your allies'
    theirs: float  # every enemy's army seen then
    ratio: float
    source: str  # chat | hotkey | auto | scenario
    time: float
    loop: int
    mix: str  # seen | race: where the types came from
    nearest: float  # from the spot to the nearest unit of your side's army (inf: no army)
    player: int = THE_ENEMY  # the enemy's player id: the units are its
    request: int = 1  # the request's number this game (max_per_game, cooldown_s count these)
    part: float | None = None  # its part of the target (None: all of it)
    split: int = 1  # the enemies the request was split over
    yours: float | None = None  # your own army then (None: ours)
    allies: float = 0.0  # your allies' army then
    hall: Point | None = None  # the town hall (or start) it is behind
    # who: in (an enemy still in) | last_seen (nobody in: the one whose building we saw last)
    pick: str = "in"
    # the spot: behind (a town hall of it) | away (rings out: every one too close to your side's
    # army) | closest (nowhere far enough: the farthest tried)
    spot: str = "behind"

    def record(self) -> dict[str, Any]:
        return {
            "clock": clock_text(self.time),
            "time": round(self.time, 1),
            "loop": self.loop,
            "source": self.source,
            "player": self.player,
            "request": self.request,
            "units": dict(self.units),
            "value": round(self.value),
            "target": round(self.target),
            "part": round(self.target if self.part is None else self.part),
            "split": self.split,
            "ours": round(self.ours),
            "yours": round(self.ours if self.yours is None else self.yours),
            "allies": round(self.allies),
            "theirs": round(self.theirs),
            "ratio": round(self.ratio, 2),
            "at": [round(self.at[0], 1), round(self.at[1], 1)],
            "where": self.where,
            "hall": None if self.hall is None else [round(self.hall[0], 1), round(self.hall[1], 1)],
            "mix": self.mix,
            "nearest": None if math.isinf(self.nearest) else round(self.nearest, 1),
            "pick": self.pick,
            "spot": self.spot,
        }


@dataclass(frozen=True)
class Outlook:
    """What a request would send now, before the spots (`plan` adds them): the numbers, who
    gets a part and what. `reason`: None when it sends something, else enough | nobody."""

    ratio: float
    yours: float
    allies: float
    theirs: float
    target: float
    players: tuple[int, ...]  # who gets a part (an equal one each)
    pick: str  # in | last_seen | nobody (Reinforce.receivers)
    parts: tuple[tuple[int, tuple[tuple[str, int], ...], str], ...]  # (player, units, mix)
    reason: str | None

    @property
    def ours(self) -> float:
        return self.yours + self.allies

    @property
    def part(self) -> float:
        return self.target / len(self.players) if self.players else 0.0


@dataclass
class Fight:
    """The score over the last window_s: what you killed of its army and lost of yours; your
    side's army (`ours`: yours plus your allies') and yours alone."""

    killed: float = 0.0
    lost: float = 0.0
    ours: float = 0.0
    theirs: float = 0.0
    won: bool = False
    yours: float = 0.0


@dataclass
class Enemy:
    """One enemy player (the bot gives them at the start: Reinforce.set_enemies)."""

    player: int
    start: Point | None = None  # its start location (a team game's pin; None: not known)
    race: str = "random"  # random: not known yet (the bot keeps it current once seen)
    out: bool = False  # our side saw it has nothing left (Reinforce._mark_out)
    start_clear: bool = False  # its start seen with none of its buildings there
    start_seen: bool = False  # its start in our side's sight at the last step
    most: dict[str, int] = field(default_factory=dict)  # base type -> most seen at once
    # a building of its last in our side's sight: when (game seconds), where and what; the tags
    # of its buildings seen this game (nobody in: Reinforce.receivers)
    seen_at: float | None = None
    seen_where: Point | None = None
    seen_type: str = ""
    seen_tags: set[int] = field(default_factory=set)
    clear_at: float | None = None  # when its start was seen clear (start_clear set)


class Reinforce:
    def __init__(
        self,
        cfg: ReinforceConfig,
        strength: Strength,
        messages: Messages,
        enemy_names: Mapping[str, str] | None = None,
        enemy_race: str = "random",
        ally_non_army: frozenset[str] = NON_ARMY_TYPES,
    ) -> None:
        """`strength` weighs the armies (its value_of: the game data, wired by the pipeline);
        `enemy_names`: unit names in the game's language for every race (the chat line);
        `enemy_race`: the race of an enemy whose own is not known (the bot keeps a 1v1's
        current); `ally_non_army`: never army among the allies' units (every race's)."""
        self.cfg = cfg
        self.strength = strength
        self.messages = messages
        self.enemy_names = dict(enemy_names or {})
        self.enemy_race = enemy_race
        self.ally_non_army = ally_non_army
        self.mode: ReinforceMode = cfg.mode
        self.allowed = False  # the bot: a person's game, or a scenario that asks for it
        self.enemies: dict[int, Enemy] = {THE_ENEMY: Enemy(THE_ENEMY)}  # the bot: set_enemies
        self.sent: list[Spawn] = []
        self.asks = 0  # remind: the times the coach asked
        self._pending: list[Spawn] = []
        self._score: deque[tuple[float, float, float]] = deque()  # (time, killed, lost)
        self._enemies: dict[int, tuple[UnitView, float]] = {}  # army seen, with when
        self._last_ask: float | None = None
        self._last_skip: float | None = None  # a won fight with nothing to send, recorded
        self.fight = Fight()
        self.notice: tuple[str, float] | None = None  # the overlay's line, until a game time
        # records for the run folder (the pipeline's events, drain_log): each request's outcome
        # (reinforce_request), an enemy out or in (reinforce_enemy), a question not asked
        # (reinforce_ask_skipped); deviation 369
        self._log: list[tuple[str, dict[str, Any]]] = []
        self.refused: list[dict[str, Any]] = []  # the requests refused (the summary)

    # ------------------------------------------------------------ the enemies

    def set_enemies(self, enemies: Mapping[int, tuple[Point | None, str]]) -> None:
        """The bot at the start: each enemy's player id -> (its start or None, its race; random
        while not known). Never an ally."""
        self.enemies = {
            player: Enemy(player, start, race) for player, (start, race) in sorted(enemies.items())
        }

    @property
    def team(self) -> bool:
        """More than one enemy: a team game's lines (how many it was split over)."""
        return len(self.enemies) > 1

    def unknown_races(self) -> list[int]:
        """The enemies whose race is not known yet (random: the bot looks at their units)."""
        return [p for p, e in self.enemies.items() if e.race not in RACES]

    def set_race(self, player: int, race: str) -> None:
        enemy = self.enemies.get(player)
        if enemy is not None:
            enemy.race = race

    def still_in(self) -> list[int]:
        """The enemies still in the game, by player id (a 1v1's one always)."""
        return [p for p, e in self.enemies.items() if not e.out]

    def counted_out(self) -> list[int]:
        return [p for p, e in self.enemies.items() if e.out]

    def receivers(self) -> tuple[list[int], str]:
        """Who a request goes to, and why: the enemies still in ("in"); nobody in while the game
        goes on (it ends when no enemy has a building left, so one still has some we do not
        know): the one whose building our side saw last ("last_seen": the last one we were
        taking apart, the likeliest to have one left; Steven's 2v4, deviation 369), on a tie the
        one we saw the most buildings of (a bigger base), then the lower id; no enemy building
        ever seen: nobody ("nobody")."""
        players = self.still_in()
        if players:
            return players, "in"
        seen = [
            (e.seen_at, len(e.seen_tags), -p)
            for p, e in self.enemies.items()
            if e.seen_at is not None
        ]
        if not seen:
            return [], "nobody"
        return [-max(seen)[2]], "last_seen"

    def _owner(self, u: UnitView) -> int | None:
        """Which enemy `u` is: its owner, or the one enemy of a 1v1 (a test's stand-in has no
        owner); None: none of them."""
        if u.owner in self.enemies:
            return u.owner
        return next(iter(self.enemies)) if len(self.enemies) == 1 else None

    def _mark_out(self, snap: Snapshot) -> None:
        """A team game: an enemy is out while none of its buildings is known (in sight or
        remembered) and its start has been seen without one of its buildings there (since the
        last one seen there; in sight two steps running, deviation 369); a building of its seen
        anywhere: in again. Each change a reinforce_enemy record; when each enemy's building
        was last in sight (receivers)."""
        if not self.team:
            return
        for b in snap.enemy_structures:  # in sight now: when each enemy's was seen last
            seen = self.enemies.get(b.owner)
            if seen is not None:
                seen.seen_at, seen.seen_where, seen.seen_type = snap.time, b.position, b.type_name
                seen.seen_tags.add(b.tag)
        has: dict[int, list[UnitView]] = {}
        for b in snap.enemy_buildings:
            has.setdefault(b.owner, []).append(b)
        for player, enemy in self.enemies.items():
            mine, start = has.get(player, []), enemy.start
            if start is not None:
                visible = snap.sight.visible(start)
                if any(distance(b.position, start) <= NEAR_START for b in mine):
                    enemy.start_clear = False
                elif visible and enemy.start_seen and not enemy.start_clear:
                    # in sight a step before too: the buildings there have shown (the scenario
                    # saw both enemies counted out for one step as the map was revealed)
                    enemy.start_clear, enemy.clear_at = True, snap.time
                enemy.start_seen = visible
            out = not mine and enemy.start_clear
            if out != enemy.out:
                enemy.out = out
                self._log.append(("reinforce_enemy", self._enemy_record(snap, enemy, mine)))

    def _enemy_record(self, snap: Snapshot, enemy: Enemy, mine: list[UnitView]) -> dict[str, Any]:
        """An enemy marked out or back in (deviation 369): why, for the run folder."""
        record: dict[str, Any] = {
            "loop": snap.loop,
            "clock": clock_text(snap.time),
            "player": enemy.player,
            "out": enemy.out,
            "still_in": self.still_in(),
        }
        if enemy.out:
            record["why"] = "no building of its known, its start seen clear"
            record["start_clear_since"] = (
                None if enemy.clear_at is None else clock_text(enemy.clear_at)
            )
        else:
            b = mine[0]
            record["why"] = "a building of its known"
            record["building"] = b.type_name
            record["at"] = [round(b.position[0], 1), round(b.position[1], 1)]
        record["last_seen"] = None if enemy.seen_at is None else clock_text(enemy.seen_at)
        record["last_seen_type"] = enemy.seen_type or None
        record["last_seen_at"] = _rounded(enemy.seen_where)
        return record

    # ------------------------------------------------------------ every step

    def observe(self, snap: Snapshot) -> None:
        """The score's window, the enemies' army seen (memory), the types each showed, which
        enemies are still in."""
        now = snap.time
        self._score.append((now, snap.killed_army, snap.lost_army))
        while len(self._score) > 1 and now - self._score[1][0] >= self.cfg.window_s:
            self._score.popleft()
        here: dict[int, dict[str, int]] = {}
        for e in snap.enemies:
            if not self.strength.counts(e, snap.enemy_non_army):
                continue
            self._enemies[e.tag] = (e, now)
            player = self._owner(e)
            if player is None:
                continue
            kinds = here.setdefault(player, {})
            kind = base_form(e.type_name)
            kinds[kind] = kinds.get(kind, 0) + 1
        for player, kinds in here.items():
            most = self.enemies[player].most
            for kind, n in kinds.items():
                if n > most.get(kind, 0):
                    most[kind] = n
        self._mark_out(snap)
        visible = {e.tag for e in snap.enemies}
        eyes = [u.position for u in snap.own.values()]

        def gone(tag: int, u: UnitView) -> bool:
            if tag in visible:
                return False
            return any(distance(u.position, p) <= LOOK for p in eyes)

        keep = self.cfg.enemy_memory_s
        self._enemies = {
            t: (u, at)
            for t, (u, at) in self._enemies.items()
            if t not in snap.dead and now - at <= keep and not gone(t, u)
        }

    def yours(self, snap: Snapshot) -> float:
        """Your army (what goes out), by the health left."""
        own = [u for u in snap.own.values() if snap.alive(u.tag)]
        return self.strength.army_total(own, snap.non_army)

    def allied(self, snap: Snapshot) -> float:
        """Your allies' army (a Computer ally, the copilot's teammate), valued as yours."""
        return self.strength.army_total(snap.allies, self.ally_non_army)

    def ours(self, snap: Snapshot) -> float:
        """Your side's army: yours plus your allies' (Steven, 2026-12-18: "Your whole side")."""
        return self.yours(snap) + self.allied(snap)

    def theirs(self) -> float:
        """Every enemy's army seen in the last enemy_memory_s."""
        return sum(self.strength.of(u) for u, _ in self._enemies.values())

    def weigh(self, snap: Snapshot) -> Fight:
        """The last window_s: killed and lost army value (the score: yours), the armies now,
        and whether that was a won fight (ReinforceConfig's won_* and enemy_left_max): your own
        army against what you killed, your side's against what the enemies have left."""
        cfg = self.cfg
        _, killed0, lost0 = self._score[0] if self._score else (0.0, 0.0, 0.0)
        killed = max(0.0, snap.killed_army - killed0)
        lost = max(0.0, snap.lost_army - lost0)
        yours, theirs = self.yours(snap), self.theirs()
        ours = yours + self.allied(snap)
        won = (
            yours >= cfg.min_army_value
            and killed >= max(cfg.won_kill_min, cfg.won_kill_share * yours)
            and lost <= cfg.won_trade * killed
            and theirs <= cfg.enemy_left_max * ours
        )
        self.fight = Fight(killed, lost, ours, theirs, won, yours)
        return self.fight

    def step(self, snap: Snapshot) -> str | None:
        """Remind / auto after a won fight: the line to say (the question, or what was sent),
        None when there is nothing to say. Always remembers what it sees (a later !reinforce)."""
        if not self.allowed:
            return None
        self.observe(snap)
        if self.mode == "off" or self.blocked(snap) is not None:
            return None
        fight = self.weigh(snap)
        if not fight.won:
            return None
        last = self._last_ask  # auto too: no cooldown_s now, and what it sent shows a step late
        if last is not None and snap.time - last < self.cfg.ask_every_s:
            return None
        look = self.outlook(snap, self.ratio())
        if look.reason is not None:  # a request now would send nothing: no question (dev. 369)
            skipped = self._last_skip
            if skipped is None or snap.time - skipped >= self.cfg.ask_every_s:
                self._last_skip = snap.time
                record = self._numbers(snap, look)
                self._log.append(("reinforce_ask_skipped", {"mode": self.mode, **record}))
            return None
        if self.mode == "remind":
            self._last_ask = snap.time
            self.asks += 1
            return self.messages.reminder("reinforce_ask")
        return self.request(snap, "auto")

    # ------------------------------------------------------------ one reinforcement

    @property
    def requests(self) -> int:
        """The requests sent this game (each one spawn per enemy still in)."""
        return self.sent[-1].request if self.sent else 0

    def blocked(self, snap: Snapshot) -> str | None:
        """Why none may be sent now (a line to say), or None."""
        refusal = self._refusal(snap)
        return None if refusal is None else refusal[1]

    def _refusal(self, snap: Snapshot) -> tuple[str, str] | None:
        """blocked's reason (REFUSALS) and line."""
        line = self.messages.reminder
        if not self.allowed:
            return "not_here", line("reinforce_not_here")
        cap = self.cfg.max_per_game
        if cap and self.requests >= cap:
            return "limit", line("reinforce_limit").format(count=self.requests)
        if self.sent:
            wait = self.cfg.cooldown_s - (snap.time - self.sent[-1].time)
            if wait > 0:
                return "wait", line("reinforce_wait").format(seconds=math.ceil(wait))
        return None

    def ratio(self, percent: float | None = None) -> float:
        """The share of your side's army asked: `percent` (None: the configured one), within
        percent_min and percent_max."""
        cfg = self.cfg
        asked = cfg.percent if percent is None else percent
        asked = max(asked, cfg.percent_min)
        if cfg.percent_max:  # 0: no cap (deviation 314)
            asked = min(asked, cfg.percent_max)
        return asked / 100.0

    def request(self, snap: Snapshot, source: str, percent: float | None = None) -> str:
        """!reinforce (chat, hotkey) or auto: plan one now (a spawn for each enemy still in, or
        the one seen last: receivers) and queue it for the bot; the line to say either way (what
        was sent, or why not). Either way a reinforce_request record (drain_log)."""
        ratio = self.ratio(percent)
        look = self.outlook(snap, ratio)
        refusal = self._refusal(snap)
        if refusal is None and look.reason is not None:
            key = "reinforce_enough" if look.reason == "enough" else "reinforce_nobody"
            refusal = look.reason, self.messages.reminder(key)
        if refusal is not None:
            reason, why = refusal
            self._request_record(snap, source, look, reason, why, [])
            return why
        spawns = self.plan(snap, ratio, source, look)
        self._pending.extend(spawns)
        self.sent.extend(spawns)
        self._last_ask = snap.time  # remind: no question right after one
        value, percent_ = round(sum(s.value for s in spawns)), round(ratio * 100)
        if self.team:  # how many it went to (ASCII on the screen: S4)
            ais = f"{len(spawns)} AIs" if len(spawns) > 1 else "1 AI"
            text = f"{self.cfg.label}: {value} ({percent_}%) to {ais}"
        else:
            text = f"{self.cfg.label}: {value} ({percent_}%) at {spawns[0].where}"
        self.notice = (text, snap.time + self.cfg.notice_s)
        if self.team:
            line = self.messages.reminder("reinforce_sent_team").format(
                value=value, percent=percent_, count=len(spawns)
            )
        else:
            where = self.messages.reminder(f"reinforce_where_{spawns[0].where}")
            line = self.messages.reminder("reinforce_sent").format(
                value=value, percent=percent_, where=where
            )
        self._request_record(snap, source, look, "sent", line, spawns)
        return line

    def _numbers(self, snap: Snapshot, look: Outlook) -> dict[str, Any]:
        """A record's common part: when, the armies, the target, who is in and out."""
        return {
            "loop": snap.loop,
            "clock": clock_text(snap.time),
            "time": round(snap.time, 1),
            "reason": look.reason or "sent",
            "percent": round(look.ratio * 100),
            "yours": round(look.yours),
            "allies": round(look.allies),
            "ours": round(look.ours),
            "theirs": round(look.theirs),
            "target": round(look.target),
            "min_value": round(self.cfg.min_value),
            "still_in": self.still_in(),
            "out": self.counted_out(),
            "to": list(look.players),
            "pick": look.pick,
        }

    def _request_record(
        self,
        snap: Snapshot,
        source: str,
        look: Outlook,
        reason: str,
        line: str,
        spawns: list[Spawn],
    ) -> None:
        """A request's outcome for the run folder (deviation 369): sent or refused, why, the
        line said, the numbers; a refused one is kept for the summary too."""
        record = {
            **self._numbers(snap, look),
            "source": source,
            "sent": bool(spawns),
            "reason": reason,
            "line": line,
            "request": spawns[0].request if spawns else None,
            "value": round(sum(s.value for s in spawns)),
            "to": [s.player for s in spawns] if spawns else list(look.players),
        }
        self._log.append(("reinforce_request", record))
        if not spawns:
            self.refused.append(
                {"clock": record["clock"], "source": source, "reason": reason, "line": line}
            )

    def drain_log(self) -> list[tuple[str, dict[str, Any]]]:
        """The records since the last call (the pipeline makes each an event)."""
        out, self._log = self._log, []
        return out

    def outlook(self, snap: Snapshot, ratio: float) -> Outlook:
        """What a request for `ratio` of your side's army would send now, without the spots:
        the target (ratio x ours - theirs), who gets a part (receivers) and what. Nothing
        ("enough") when the target is under min_value (their armies seen reach it) or no part
        buys a unit; nothing ("nobody") when there is no enemy to give it to."""
        yours, allies, theirs = self.yours(snap), self.allied(snap), self.theirs()
        target = ratio * (yours + allies) - theirs
        players, pick = self.receivers()
        parts: list[tuple[int, tuple[tuple[str, int], ...], str]] = []
        reason: str | None = None
        if target < self.cfg.min_value:
            reason = "enough"
        elif not players:
            reason = "nobody"
        else:
            part = target / len(players)
            for player in players:
                weights, mix = self.mix(player)
                units = self.composition(part, weights)
                if units:
                    parts.append((player, tuple(units), mix))
            if not parts:
                reason = "enough"
        return Outlook(
            ratio, yours, allies, theirs, target, tuple(players), pick, tuple(parts), reason
        )

    def plan(
        self, snap: Snapshot, ratio: float, source: str, look: Outlook | None = None
    ) -> list[Spawn]:
        """What to send for `ratio` of your side's army (the outlook, and a spot for each part):
        an equal part to each enemy still in, or all of it to the one seen last; none when the
        outlook sends nothing."""
        look = self.outlook(snap, ratio) if look is None else look
        yours, allies, theirs, target = look.yours, look.allies, look.theirs, look.target
        ours, players, part = look.ours, look.players, look.part
        number = self.requests + 1
        out: list[Spawn] = []
        for player, units, mix in look.parts:
            value = sum(n * self.value(kind) for kind, n in units)
            at, where, nearest, hall, spot = self._place(snap, player)
            out.append(
                Spawn(
                    units=tuple(units),
                    at=at,
                    where=where,
                    value=value,
                    target=target,
                    ours=ours,
                    theirs=theirs,
                    ratio=ratio,
                    source=source,
                    time=snap.time,
                    loop=snap.loop,
                    mix=mix,
                    nearest=nearest,
                    player=player,
                    request=number,
                    part=part,
                    split=len(players),
                    yours=yours,
                    allies=allies,
                    hall=hall,
                    pick=look.pick,
                    spot=spot,
                )
            )
        return out

    def value(self, kind: str) -> float:
        value_of = self.strength.value_of
        v = value_of(kind) if value_of is not None else None
        return v if v is not None and v > 0 else self.strength.unknown_value

    def mix(self, player: int | None = None) -> tuple[dict[str, float], str]:
        """Type -> share of the value for one enemy (None: a 1v1's): what it showed (most seen
        at once x value), or its race's mix when that comes to less than mix_seen_min."""
        enemy = self.enemies.get(next(iter(self.enemies)) if player is None else player)
        skip = set(self.cfg.skip_types)
        most = enemy.most if enemy is not None else {}
        seen = {
            kind: n * self.value(kind)
            for kind, n in most.items()
            if kind not in skip and self.strength.value_of is not None
        }
        if sum(seen.values()) >= self.cfg.mix_seen_min:
            return seen, "seen"
        race = enemy.race if enemy is not None else "random"
        if race not in self.cfg.mixes:
            race = self.enemy_race if self.enemy_race in self.cfg.mixes else "zerg"
        return dict(self.cfg.mixes[race]), "race"

    def composition(self, target: float, weights: Mapping[str, float]) -> list[tuple[str, int]]:
        """Whole units close to `target` by the weights' shares (largest remainder), at most
        max_units, most value first."""
        total = sum(w for w in weights.values() if w > 0)
        if total <= 0:
            return []
        want = {k: target * w / total for k, w in weights.items() if w > 0}
        count = {k: int(want[k] // self.value(k)) for k in want}
        left = target - sum(n * self.value(k) for k, n in count.items())
        while True:
            # the type furthest under its share that still fits (half a unit over is fine)
            short = sorted(
                (want[k] - count[k] * self.value(k), k)
                for k in want
                if self.value(k) <= left + self.value(k) / 2
            )
            if not short or short[-1][0] <= 0:
                break
            k = short[-1][1]
            count[k] += 1
            left -= self.value(k)
        cap = self.cfg.max_units  # 0: no cap (deviation 314)
        while cap and sum(count.values()) > cap:  # too many: one fewer of the most numerous
            k = max(count, key=lambda name: count[name])
            count[k] -= 1
        out = [(k, n) for k, n in count.items() if n > 0]
        return sorted(out, key=lambda kn: (-kn[1] * self.value(kn[0]), kn[0]))

    def spot(self, snap: Snapshot, player: int | None = None) -> tuple[Point, str, float]:
        """`place` without the town hall."""
        at, where, nearest, _ = self.place(snap, player)
        return at, where, nearest

    def halls(self, snap: Snapshot, player: int | None) -> tuple[list[Point], list[Point]]:
        """One enemy's town halls known (seen or remembered) and its start; a 1v1 (or an enemy
        not known): every enemy hall and start, as before team games."""
        enemy = self.enemies.get(player) if player is not None else None
        if not self.team or enemy is None:
            return list(snap.enemy_halls), list(snap.enemy_starts)
        halls = [
            b.position
            for b in snap.enemy_buildings
            if b.owner == player and b.type_name in TOWNHALLS
        ]
        starts = [enemy.start] if enemy.start is not None else []
        return halls, starts

    def place(self, snap: Snapshot, player: int | None = None) -> tuple[Point, str, float, Point]:
        """The spot, where (main | base), how far from your side's army, and the hall: _place
        without how it was found."""
        at, where, nearest, hall, _ = self._place(snap, player)
        return at, where, nearest, hall

    def _place(
        self, snap: Snapshot, player: int | None = None
    ) -> tuple[Point, str, float, Point, str]:
        """Behind the enemy's town hall (seen, else its start) farthest from your side's army,
        pushed further while it is under min_distance of it, a pathable spot near that; when
        that one is still too close, the next hall of it ("behind"). Every one too close (its
        bases under attack: Steven's 2v4 gave 4.9, deviation 369): rings farther out from the
        farthest, the first ring with a spot min_distance from your side's army and town halls
        ("away"); none: the farthest tried ("closest"). Also where (main | base: the hall's), how
        far the spot is from your side's army (the spot sent, after the pathable search), the
        hall, and which of the three."""
        army = [
            u.position
            for u in snap.own.values()
            if snap.alive(u.tag) and self.strength.army(u, snap.non_army)
        ]
        army += [a.position for a in snap.allies if self.strength.army(a, self.ally_non_army)]
        halls, starts = self.halls(snap, player)
        candidates = list(dict.fromkeys([*halls, *starts]))
        if not candidates:  # nothing of it known: every enemy's, as before
            starts = list(snap.enemy_starts)
            candidates = list(dict.fromkeys([*snap.enemy_halls, *starts]))
        if not candidates:
            candidates = [snap.base.start if snap.base is not None else (0.0, 0.0)]

        def nearest(p: Point) -> float:
            return min((distance(p, a) for a in army), default=math.inf)

        def where(hall: Point) -> str:
            return "main" if any(distance(hall, s) < 3 for s in starts) else "base"

        floor = self.cfg.min_distance
        middle = _middle(army)
        tried: list[tuple[float, Point, Point]] = []  # (nearest, spot, hall)
        for hall in sorted(candidates, key=nearest, reverse=True):  # farthest first
            at = _pathable(snap, self._behind(snap, hall, middle, nearest))
            d = nearest(at)
            if d >= floor:
                return at, where(hall), d, hall, "behind"
            tried.append((d, at, hall))
        far = tried[0][2]
        found = self._away(snap, far, nearest, self._our_halls(snap))
        if found is not None:
            return found, where(far), nearest(found), far, "away"
        d, at, hall = max(tried)
        return at, where(hall), d, hall, "closest"

    def _behind(
        self, snap: Snapshot, hall: Point, middle: Point | None, nearest: Callable[[Point], float]
    ) -> Point:
        """BEHIND past `hall`, away from your side's army's middle, pushed on 2 at a time while
        under min_distance of the army (not over a cliff, not past min_distance + BEHIND)."""
        away = _unit(hall, middle) if middle is not None else (0.0, 0.0)
        at = (hall[0] + away[0] * BEHIND, hall[1] + away[1] * BEHIND)
        while nearest(at) < self.cfg.min_distance and middle is not None:
            ahead = (at[0] + away[0] * 2, at[1] + away[1] * 2)
            if not snap.terrain.is_pathable(ahead):  # a cliff or the map's edge
                break
            if distance(ahead, hall) > self.cfg.min_distance + BEHIND:
                break
            at = ahead
        return at

    def _our_halls(self, snap: Snapshot) -> list[Point]:
        """Your side's town halls (yours and your allies'): the rings keep away from them."""
        mine = [u.position for u in snap.own.values() if u.type_name in TOWNHALLS]
        return mine + [a.position for a in snap.allies if a.type_name in TOWNHALLS]

    def _away(
        self,
        snap: Snapshot,
        hall: Point,
        nearest: Callable[[Point], float],
        homes: list[Point],
    ) -> Point | None:
        """Rings RING_STEP apart out from `hall` (from BEHIND + RING_STEP to AWAY_REACH x
        min_distance + BEHIND), a point every RING_SPACING along each: on the first ring with a
        pathable point min_distance from every unit of your side's army and from your side's
        town halls, the one farthest from the army (the closest to its base that is far
        enough). None: no ring has one."""
        floor = self.cfg.min_distance
        reach = AWAY_REACH * floor + BEHIND
        r = BEHIND + RING_STEP
        while r <= reach:
            best: tuple[float, Point] | None = None
            n = max(16, round(2 * math.pi * r / RING_SPACING))
            for i in range(n):
                a = 2 * math.pi * i / n
                p = (hall[0] + r * math.cos(a), hall[1] + r * math.sin(a))
                if not snap.terrain.is_pathable(p):
                    continue
                if any(distance(p, h) < floor for h in homes):
                    continue
                d = nearest(p)
                if d >= floor and (best is None or d > best[0]):
                    best = (d, p)
            if best is not None:
                return best[1]
            r += RING_STEP
        return None

    def drain(self) -> list[Spawn]:
        """What to send now (the bot, after the step)."""
        out, self._pending = self._pending, []
        return out

    def set_mode(self, mode: ReinforceMode) -> None:
        self.mode = mode

    def chat_line(self, *spawns: Spawn) -> str:
        """The game chat line of one request (its spawns): the value, the percent, each type
        with its count (the names in the game's language); a team game's says how many
        enemies it went to (reinforce_chat_team), the units of them all together."""
        units: dict[str, int] = {}
        for spawn in spawns:
            for kind, n in spawn.units:
                units[kind] = units.get(kind, 0) + n
        most = sorted(units.items(), key=lambda kn: (-kn[1] * self.value(kn[0]), kn[0]))
        names = self.messages.joined(
            [f"{n} {self.enemy_names.get(k, k)}" for k, n in most], pause=True
        )
        value = round(sum(s.value for s in spawns))
        percent = round(spawns[0].ratio * 100) if spawns else 0
        if self.team:
            return self.messages.reminder("reinforce_chat_team").format(
                value=value, percent=percent, units=names, count=len(spawns)
            )
        return self.messages.reminder("reinforce_chat").format(
            value=value, percent=percent, units=names
        )

    def notice_line(self, now: float) -> str | None:
        if self.notice is None or now > self.notice[1]:
            return None
        return self.notice[0]

    def report(self) -> dict[str, Any]:
        """The summary's reports.reinforce (and its line): `count` the requests, `items` each
        spawn (its enemy's player id, its request's number), `players` what each enemy got,
        `refused` each request that sent nothing (when, from where, why; deviation 369)."""
        items = [s.record() for s in self.sent]
        value = round(sum(s.value for s in self.sent))
        players: dict[str, dict[str, int]] = {}
        for i in items:
            got = players.setdefault(str(i["player"]), {"count": 0, "value": 0})
            got["count"] += 1
            got["value"] += i["value"]
        parts = [_request_text(group, self.team) for group in _by_request(items)]
        whom = "the Computers" if self.team else "the Computer"
        refused = ", ".join(f"{r['clock']} {r['reason']}" for r in self.refused)
        line = (
            f"{self.requests} sent to {whom} ({self.mode}), {value} minerals + gas in all"
            + (f": {'; '.join(parts)}" if parts else "")
            + (f"; asked {self.asks} times" if self.asks else "")
            + (f"; refused {len(self.refused)} ({refused})" if self.refused else "")
        )
        return {
            "mode": self.mode,
            "allowed": self.allowed,
            "count": self.requests,
            "value": value,
            "asks": self.asks,
            "items": items,
            "players": players,
            "refused": list(self.refused),
            "line": line,
        }


def _by_request(items: Iterable[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Spawn records grouped by their request, in order."""
    groups: dict[int, list[dict[str, Any]]] = {}
    for i in items:
        groups.setdefault(int(i["request"]), []).append(i)
    return [groups[k] for k in sorted(groups)]


def _request_text(group: list[dict[str, Any]], team: bool) -> str:
    """One request in the summary's line: when, how much, why; in a team game what each enemy
    (player id) got."""
    first = group[0]

    def kinds(i: dict[str, Any]) -> str:
        return ", ".join(f"{n} {k}" for k, n in i["units"].items())

    percent, source = round(first["ratio"] * 100), first["source"]
    if not team:
        return f"{first['clock']} {first['value']} ({percent}% of yours, {source}: {kinds(first)})"
    each = "; ".join(f"player {i['player']} {i['value']}: {kinds(i)}" for i in group)
    total = sum(i["value"] for i in group)
    seen = ", nobody in: the one seen last" if first.get("pick") == "last_seen" else ""
    return f"{first['clock']} {total} ({percent}% of your side, {source}{seen}; {each})"


def parse_args(args: list[str]) -> tuple[str, float | None] | None:
    """!reinforce's words after it: () now; (N) now with N percent; (mode) the mode. None: not
    understood. Returns ("now", percent) or ("mode", None) with the mode in MODE_WORDS."""
    if not args:
        return ("now", None)
    if len(args) != 1:
        return None
    word = args[0].rstrip("%")
    if word in MODE_WORDS:
        return (MODE_WORDS[word], None)
    try:
        percent = float(word)
    except ValueError:
        return None
    return ("now", percent) if percent > 0 else None


def _rounded(p: Point | None) -> list[float] | None:
    return None if p is None else [round(p[0], 1), round(p[1], 1)]


def _middle(points: list[Point]) -> Point | None:
    if not points:
        return None
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def _unit(a: Point, b: Point) -> Point:
    """From b toward a, length 1 (none when they are one point)."""
    dx, dy = a[0] - b[0], a[1] - b[1]
    d = math.hypot(dx, dy)
    return (dx / d, dy / d) if d > 1e-6 else (0.0, 0.0)


def _pathable(snap: Snapshot, near: Point) -> Point:
    """`near` when units can stand there, else the closest pathable point in rings around it."""
    if snap.terrain.is_pathable(near):
        return near
    for r in range(1, SEARCH_RINGS + 1):
        for i in range(16):
            a = 2 * math.pi * i / 16
            p = (near[0] + r * math.cos(a), near[1] + r * math.sin(a))
            if snap.terrain.is_pathable(p):
                return p
    return near


@cache
def _unit_names(language: str) -> tuple[tuple[str, str], ...]:
    from copilot.coach.messages import load_messages
    from copilot.config import RACE_NAMES

    out: dict[str, str] = {}
    for race in RACE_NAMES:
        out.update(load_messages(race=race, language=language).unit_names)
    return tuple(out.items())


def all_unit_names(language: str) -> dict[str, str]:
    """Every race's unit names in `language` (the Computer's units in the chat line), read
    once a process."""
    return dict(_unit_names(language))
