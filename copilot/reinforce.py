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
game a person plays (`allowed`, set by the bot) and only 1v1: autotest, scenario (unless it
asks), simtest and the suite never spawn anything.
"""  # noqa: RUF002 (his words and the coach's, full-width)

from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any

from copilot.snapshot import Point, Snapshot, UnitView, distance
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
SOURCES = ("chat", "hotkey", "auto", "scenario")


@dataclass(frozen=True)
class Spawn:
    """One reinforcement: what, where, why, and the numbers it came from."""

    units: tuple[tuple[str, int], ...]  # (UnitTypeId name, count), most value first
    at: Point
    where: str  # main | base: the Computer's start or another town hall of its
    value: float  # minerals + gas of what is sent
    target: float  # what was to be sent: ratio x ours - theirs
    ours: float  # your army's value then
    theirs: float  # the Computer's army seen then
    ratio: float
    source: str  # chat | hotkey | auto | scenario
    time: float
    loop: int
    mix: str  # seen | race: where the types came from
    nearest: float  # from the spot to the nearest unit of your army (inf: no army)

    def record(self) -> dict[str, Any]:
        return {
            "clock": clock_text(self.time),
            "time": round(self.time, 1),
            "loop": self.loop,
            "source": self.source,
            "units": dict(self.units),
            "value": round(self.value),
            "target": round(self.target),
            "ours": round(self.ours),
            "theirs": round(self.theirs),
            "ratio": round(self.ratio, 2),
            "at": [round(self.at[0], 1), round(self.at[1], 1)],
            "where": self.where,
            "mix": self.mix,
            "nearest": None if math.isinf(self.nearest) else round(self.nearest, 1),
        }


@dataclass
class Fight:
    """The score over the last window_s: what you killed of its army and lost of yours."""

    killed: float = 0.0
    lost: float = 0.0
    ours: float = 0.0
    theirs: float = 0.0
    won: bool = False


@dataclass
class _Seen:
    most: dict[str, int] = field(default_factory=dict)  # base type -> most seen at once


class Reinforce:
    def __init__(
        self,
        cfg: ReinforceConfig,
        strength: Strength,
        messages: Messages,
        enemy_names: Mapping[str, str] | None = None,
        one_vs_one: bool = True,
        enemy_race: str = "random",
    ) -> None:
        """`strength` weighs both armies (its value_of: the game data, wired by the pipeline);
        `enemy_names`: unit names in the game's language for every race (the chat line)."""
        self.cfg = cfg
        self.strength = strength
        self.messages = messages
        self.enemy_names = dict(enemy_names or {})
        self.one_vs_one = one_vs_one
        self.enemy_race = enemy_race  # the bot keeps it current (random: once it is seen)
        self.mode: ReinforceMode = cfg.mode
        self.allowed = False  # the bot: a person's game, or a scenario that asks for it
        self.sent: list[Spawn] = []
        self.asks = 0  # remind: the times the coach asked
        self._pending: list[Spawn] = []
        self._score: deque[tuple[float, float, float]] = deque()  # (time, killed, lost)
        self._enemies: dict[int, tuple[UnitView, float]] = {}  # army seen, with when
        self._seen = _Seen()
        self._last_ask: float | None = None
        self.fight = Fight()
        self.notice: tuple[str, float] | None = None  # the overlay's line, until a game time

    # ------------------------------------------------------------ every step

    def observe(self, snap: Snapshot) -> None:
        """The score's window, the Computer's army seen (memory), the types it showed."""
        now = snap.time
        self._score.append((now, snap.killed_army, snap.lost_army))
        while len(self._score) > 1 and now - self._score[1][0] >= self.cfg.window_s:
            self._score.popleft()
        here: dict[str, int] = {}
        for e in snap.enemies:
            if not self.strength.counts(e, snap.enemy_non_army):
                continue
            self._enemies[e.tag] = (e, now)
            kind = base_form(e.type_name)
            here[kind] = here.get(kind, 0) + 1
        for kind, n in here.items():
            if n > self._seen.most.get(kind, 0):
                self._seen.most[kind] = n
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

    def ours(self, snap: Snapshot) -> float:
        own = [u for u in snap.own.values() if snap.alive(u.tag)]
        return self.strength.army_total(own, snap.non_army)

    def theirs(self) -> float:
        return sum(self.strength.of(u) for u, _ in self._enemies.values())

    def weigh(self, snap: Snapshot) -> Fight:
        """The last window_s: killed and lost army value (the score), both armies now, and
        whether that was a won fight (ReinforceConfig's won_* and enemy_left_max)."""
        cfg = self.cfg
        _, killed0, lost0 = self._score[0] if self._score else (0.0, 0.0, 0.0)
        killed = max(0.0, snap.killed_army - killed0)
        lost = max(0.0, snap.lost_army - lost0)
        ours, theirs = self.ours(snap), self.theirs()
        won = (
            ours >= cfg.min_army_value
            and killed >= max(cfg.won_kill_min, cfg.won_kill_share * ours)
            and lost <= cfg.won_trade * killed
            and theirs <= cfg.enemy_left_max * ours
        )
        self.fight = Fight(killed, lost, ours, theirs, won)
        return self.fight

    def step(self, snap: Snapshot) -> str | None:
        """Remind / auto after a won fight: the line to say (the question, or what was sent),
        None when there is nothing to say. Always remembers what it sees (a later !reinforce)."""
        if not self.allowed:
            return None
        self.observe(snap)
        if self.mode == "off" or not self.one_vs_one or self.blocked(snap) is not None:
            return None
        fight = self.weigh(snap)
        if not fight.won:
            return None
        last = self._last_ask  # auto too: no cooldown_s now, and what it sent shows a step late
        if last is not None and snap.time - last < self.cfg.ask_every_s:
            return None
        if self.mode == "remind":
            self._last_ask = snap.time
            self.asks += 1
            return self.messages.reminder("reinforce_ask")
        return self.request(snap, "auto")

    # ------------------------------------------------------------ one reinforcement

    def blocked(self, snap: Snapshot) -> str | None:
        """Why none may be sent now (a line to say), or None."""
        line = self.messages.reminder
        if not self.allowed or not self.one_vs_one:
            return line("reinforce_not_here")
        cap = self.cfg.max_per_game
        if cap and len(self.sent) >= cap:
            return line("reinforce_limit").format(count=len(self.sent))
        if self.sent:
            wait = self.cfg.cooldown_s - (snap.time - self.sent[-1].time)
            if wait > 0:
                return line("reinforce_wait").format(seconds=math.ceil(wait))
        return None

    def request(self, snap: Snapshot, source: str, percent: float | None = None) -> str:
        """!reinforce (chat, hotkey) or auto: plan one now and queue it for the bot; the line to
        say either way (what was sent, or why not)."""
        why = self.blocked(snap)
        if why is not None:
            return why
        cfg = self.cfg
        asked = cfg.percent if percent is None else percent
        asked = max(asked, cfg.percent_min)
        if cfg.percent_max:  # 0: no cap (deviation 314)
            asked = min(asked, cfg.percent_max)
        ratio = asked / 100.0
        spawn = self.plan(snap, ratio, source)
        if spawn is None:
            return self.messages.reminder("reinforce_enough")
        self._pending.append(spawn)
        self.sent.append(spawn)
        self._last_ask = snap.time  # remind: no question right after one
        self.notice = (
            f"{self.cfg.label}: {round(spawn.value)} ({round(ratio * 100)}%) at {spawn.where}",
            snap.time + self.cfg.notice_s,
        )
        where = self.messages.reminder(f"reinforce_where_{spawn.where}")
        return self.messages.reminder("reinforce_sent").format(
            value=round(spawn.value), percent=round(ratio * 100), where=where
        )

    def plan(self, snap: Snapshot, ratio: float, source: str) -> Spawn | None:
        """What to send for `ratio` of your army: None when it comes to less than min_value
        (its army seen is enough already) or nothing can be bought with it."""
        ours, theirs = self.ours(snap), self.theirs()
        target = ratio * ours - theirs
        if target < self.cfg.min_value:
            return None
        weights, mix = self.mix()
        units = self.composition(target, weights)
        if not units:
            return None
        value = sum(n * self.value(kind) for kind, n in units)
        at, where, nearest = self.spot(snap)
        return Spawn(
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
        )

    def value(self, kind: str) -> float:
        value_of = self.strength.value_of
        v = value_of(kind) if value_of is not None else None
        return v if v is not None and v > 0 else self.strength.unknown_value

    def mix(self) -> tuple[dict[str, float], str]:
        """Type -> share of the value: what the Computer showed (most seen at once x value),
        or its race's mix when that comes to less than mix_seen_min."""
        skip = set(self.cfg.skip_types)
        seen = {
            kind: n * self.value(kind)
            for kind, n in self._seen.most.items()
            if kind not in skip and self.strength.value_of is not None
        }
        if sum(seen.values()) >= self.cfg.mix_seen_min:
            return seen, "seen"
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

    def spot(self, snap: Snapshot) -> tuple[Point, str, float]:
        """Behind the Computer's town hall (seen, else its start) farthest from your army,
        pushed further while it is under min_distance of it; a pathable spot near that."""
        army = [
            u.position
            for u in snap.own.values()
            if snap.alive(u.tag) and self.strength.army(u, snap.non_army)
        ]
        starts = list(snap.enemy_starts)
        candidates = list(dict.fromkeys([*snap.enemy_halls, *starts]))
        if not candidates:
            candidates = [snap.base.start if snap.base is not None else (0.0, 0.0)]

        def nearest(p: Point) -> float:
            return min((distance(p, a) for a in army), default=math.inf)

        hall = max(candidates, key=nearest)
        where = "main" if any(distance(hall, s) < 3 for s in starts) else "base"
        middle = _middle(army)
        away = _unit(hall, middle) if middle is not None else (0.0, 0.0)
        at = (hall[0] + away[0] * BEHIND, hall[1] + away[1] * BEHIND)
        while nearest(at) < self.cfg.min_distance and middle is not None:
            ahead = (at[0] + away[0] * 2, at[1] + away[1] * 2)
            if not snap.terrain.is_pathable(ahead):  # a cliff or the map's edge
                break
            if distance(ahead, hall) > self.cfg.min_distance + BEHIND:
                break
            at = ahead
        return _pathable(snap, at), where, nearest(at)

    def drain(self) -> list[Spawn]:
        """What to send now (the bot, after the step)."""
        out, self._pending = self._pending, []
        return out

    def set_mode(self, mode: ReinforceMode) -> None:
        self.mode = mode

    def chat_line(self, spawn: Spawn) -> str:
        """The game chat line (reinforce_chat): the value, the percent, each type with its
        count (the names in the game's language)."""
        names = self.messages.joined(
            [f"{n} {self.enemy_names.get(k, k)}" for k, n in spawn.units], pause=True
        )
        return self.messages.reminder("reinforce_chat").format(
            value=round(spawn.value), percent=round(spawn.ratio * 100), units=names
        )

    def notice_line(self, now: float) -> str | None:
        if self.notice is None or now > self.notice[1]:
            return None
        return self.notice[0]

    def report(self) -> dict[str, Any]:
        """The summary's reports.reinforce (and its line)."""
        items = [s.record() for s in self.sent]
        value = round(sum(s.value for s in self.sent))
        parts = [
            f"{i['clock']} {i['value']} ({round(i['ratio'] * 100)}% of yours, {i['source']}: "
            + ", ".join(f"{n} {k}" for k, n in i["units"].items())
            + ")"
            for i in items
        ]
        line = (
            f"{len(items)} sent to the Computer ({self.mode}), {value} minerals + gas in all"
            + (f": {'; '.join(parts)}" if parts else "")
            + (f"; asked {self.asks} times" if self.asks else "")
        )
        return {
            "mode": self.mode,
            "allowed": self.allowed,
            "count": len(items),
            "value": value,
            "asks": self.asks,
            "items": items,
            "line": line,
        }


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
