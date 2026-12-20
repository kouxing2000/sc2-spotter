"""teammate_attack: the defender attacks with the player and pushes on its own near max.

Seen in a played 2v4: the Terran ally only defended. 47 tanks trained, every one sieged at
home; only marines went with the player's attacks; it ended at 200/200 with 13185 minerals
banked. So now, while it joins the player's attack its whole army goes, tanks too, but
terran.home_tanks; near max supply (army.push_supply) it attacks on its own until its army out
is below army.push_until.

One game, 2v2 on Flat64_2v2_teammate (small: the tanks reach an enemy base in seconds) against
two very easy Zergs, the teammate Terran (a defender), not in real time. Debug units set it up:

  SETUP_S     the teammate gets TANKS siege tanks and MARINES marines at its front (they
              take their spots there and siege)
  JOIN_S      the player's army: PLAYER_MARINES marines near the enemy start nearest the map
              center (out, at an enemy base, winning): the teammate joins
  JOIN_END_S  the player's army killed: the join ends, its tanks come home
  PUSH_S      the teammate gets PUSH_TANKS tanks and PUSH_THORS thors: about 190 supply
              (push_supply), no join: it pushes on its own
  END_S       the end (a Tie)

Every SAMPLE_S: each tank of the teammate (home or not: Teammate.home_tank_tags), its distance
from the teammate's nearest town hall, sieged or not; joined, pushing, out. Checked: in the
join, tanks but the home ones at least OUT_FAR from its town halls, one of them sieged there
(an enemy in range), the home ones within HOME_NEAR all along; BACK_S after the join, the others
within HOME_NEAR; after PUSH_S a push with tanks out the same way. About 40 s of wall time (the push
may win the game before END_S: very easy Zergs); the verdict in scenario.json.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.teams import ALLY, enemy_starts, teammate_map
from copilot.telemetry.runlog import RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MODE = "2v2"
MAP = "Flat64_2v2"
ENEMY = {"race": "zerg", "difficulty": "VeryEasy"}
SETUP_S = 2.0
TANKS = 8
MARINES = 14
JOIN_S = 16.0
PLAYER_MARINES = 12
PLAYER_OFF = 11.0  # the player's army this far from the enemy start, toward the map center
JOIN_END_S = 46.0
BACK_S = 22.0  # after the join ends: the tanks home by then
PUSH_S = 70.0
PUSH_TANKS = 12
PUSH_THORS = 20  # with its own 50-60 supply and the 12 tanks: 206-216 (190 on 18)
END_S = 104
SAMPLE_S = 2.0
# from the teammate's nearest town hall, built or building (the front moves to a new one: in
# one run its home tanks drove to the front of a command center it started). A
# tank's spot at home: the front is rally_out + 4 = 10 out from its newest hall, the spot 3-6
# behind it and up to 4.5 aside, so at most 17.5 from that hall
OUT_FAR = 25.0  # a tank this far from every one of them: out
HOME_NEAR = 20.0  # a home tank within this of one: home
TANK_TYPES = frozenset({UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED})
HALLS = frozenset(
    {UnitTypeId.COMMANDCENTER, UnitTypeId.ORBITALCOMMAND, UnitTypeId.PLANETARYFORTRESS}
)


def _gap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class Attack:
    """The scenario's hooks: the debug units, then samples."""

    def __init__(self) -> None:
        self.done: set[str] = set()
        self.player_army: list[int] = []
        self.samples: list[dict[str, Any]] = []
        self.next_sample = SETUP_S
        self.note: str | None = None
        self.target: tuple[float, float] | None = None
        self.before_player: set[int] | None = None  # our units before the player's army came

    async def on_start(self, bot: CopilotBot) -> None:
        return None

    async def on_step(self, bot: CopilotBot) -> None:
        t = bot.time
        if "setup" not in self.done and t >= SETUP_S:
            self.done.add("setup")
            await self._setup(bot)
        if "join" not in self.done and t >= JOIN_S:
            self.done.add("join")
            await self._join(bot)
        if "join_end" not in self.done and t >= JOIN_END_S:
            self.done.add("join_end")
            mine = {u.tag for u in bot.units}
            await bot.client.debug_kill_unit([tag for tag in self.player_army if tag in mine])
        if "push" not in self.done and t >= PUSH_S:
            self.done.add("push")
            await self._push(bot)
        if t >= self.next_sample:
            self.next_sample += SAMPLE_S
            self._sample(bot)

    def _front(self, bot: CopilotBot) -> Point2 | None:
        mate = bot.teammate
        if mate is not None and mate.hold is not None:
            return Point2(mate.hold)
        halls = [
            u for u in bot.all_units if u.alliance == ALLY and u.type_id == UnitTypeId.COMMANDCENTER
        ]
        if not halls:
            return None
        return halls[0].position.towards(bot.game_info.map_center, 10)

    async def _setup(self, bot: CopilotBot) -> None:
        front = self._front(bot)
        if front is None:
            self.note = "no command center of the teammate"
            return
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SIEGETANK, TANKS, front, 2),
                (UnitTypeId.MARINE, MARINES, front.towards(bot.game_info.map_center, 3), 2),
            ]
        )

    async def _join(self, bot: CopilotBot) -> None:
        starts = enemy_starts(bot)
        if not starts:
            self.note = "no enemy start"
            return
        center = bot.game_info.map_center
        start = min(starts, key=lambda p: p.distance_to(center))
        self.target = (float(start.x), float(start.y))
        spot = start.towards(center, PLAYER_OFF)
        self.before_player = {u.tag for u in bot.units}
        await bot.client.debug_create_unit([(UnitTypeId.MARINE, PLAYER_MARINES, spot, 1)])

    async def _push(self, bot: CopilotBot) -> None:
        front = self._front(bot)
        if front is None:
            return
        back = front.towards(bot.game_info.map_center, -4)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SIEGETANK, PUSH_TANKS, back, 2),
                (UnitTypeId.THOR, PUSH_THORS, front.towards(bot.game_info.map_center, 2), 2),
            ]
        )

    def _sample(self, bot: CopilotBot) -> None:
        if not self.player_army and self.before_player is not None:
            self.player_army = [u.tag for u in bot.units if u.tag not in self.before_player]
        mate = bot.teammate
        halls = [
            (float(u.position.x), float(u.position.y))
            for u in bot.all_units
            if u.alliance == ALLY and u.type_id in HALLS
        ]
        if mate is None or not halls:
            return
        tanks = []
        for u in bot.all_units:
            if u.alliance != ALLY or u.type_id not in TANK_TYPES:
                continue
            p = (float(u.position.x), float(u.position.y))
            tanks.append(
                {
                    "tag": u.tag,
                    "home": u.tag in mate.home_tank_tags,
                    "from_hall": round(min(_gap(p, h) for h in halls), 1),
                    "sieged": u.type_id == UnitTypeId.SIEGETANKSIEGED,
                }
            )
        plan = mate.plan
        e = mate.economy
        self.samples.append(
            {
                "t": round(bot.time, 1),
                "joined": mate.joined,
                "pushing": mate.pushing,
                "out": mate.out,
                "phase": plan.phase if plan else None,
                "target": list(plan.target) if plan and plan.target else None,
                "supply": e.supply_used if e else None,
                "tanks": tanks,
            }
        )


def lineup(cfg: Config) -> Config:
    game: dict[str, Any] = {
        "race": "terran",
        "behavior_errors": "isolate",
        "mode": MODE,
        "opponents": [ENEMY, ENEMY],
        "allies": [{"race": "terran", "controller": "teammate"}],
        "map": teammate_map(MAP),
    }
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, realtime: bool = False, **_: object) -> int:
    cfg = lineup(cfg)
    hooks = Attack()
    game = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix="scenario-teammate_attack",
        scenario=hooks,
        game_time_limit=END_S,
    )
    RUN_LOG.flush()
    checks = check(hooks, game.run_dir)
    verdict = judge(checks)
    report = {"scenario": "teammate_attack", "mode": MODE, "verdict": verdict, **checks}
    write_json(game.run_dir / "scenario.json", report)
    print(
        "[teammate_attack] "
        + ", ".join(f"{k} {v}" for k, v in checks.items() if k not in ("samples", "events")),
        flush=True,
    )
    print(f"[teammate_attack] {verdict}", flush=True)
    return 0 if verdict == "PASS" else 1


def window(samples: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    return [s for s in samples if start <= s["t"] < end]


def out_far(samples: list[dict[str, Any]]) -> float:
    """The farthest a tank but the home ones got from the teammate's town halls."""
    return max((k["from_hall"] for s in samples for k in s["tanks"] if not k["home"]), default=0.0)


def home_farthest(samples: list[dict[str, Any]]) -> float:
    return max((k["from_hall"] for s in samples for k in s["tanks"] if k["home"]), default=0.0)


def sieged_out(samples: list[dict[str, Any]]) -> int:
    """Samples with a tank but the home ones sieged OUT_FAR or more from the town halls."""
    return sum(
        1
        for s in samples
        if any(k["sieged"] and not k["home"] and k["from_hall"] >= OUT_FAR for k in s["tanks"])
    )


def check(hooks: Attack, folder: Path) -> dict[str, Any]:
    summary = read_json(folder / "summary.json")
    end = read_events(folder / "events.jsonl", "teammate_end")
    stats = (end[-1] if end else {}).get("stats") or {}
    samples = hooks.samples
    settled = SETUP_S + 12.0  # the tanks at their spots, sieged
    join = window(samples, JOIN_S + 2.0, JOIN_END_S)
    back = window(samples, JOIN_END_S + BACK_S, PUSH_S)
    push = window(samples, PUSH_S + 2.0, END_S + 1)
    out: dict[str, Any] = {
        "note": hooks.note,
        "result": summary.get("result"),
        "samples_n": len(samples),
        "target": hooks.target,
    }
    out["set_up"] = hooks.note is None and bool(samples)
    before = window(samples, settled, JOIN_S)
    out["home_before"] = out_far(before)
    out["held_before"] = bool(before) and out["home_before"] < OUT_FAR
    out["joined"] = any(s["joined"] for s in join)
    out["join_out_far"] = out_far(join)
    out["join_tanks_out"] = out["join_out_far"] >= OUT_FAR
    out["join_sieged_out"] = sieged_out(join)
    out["join_leapfrog"] = out["join_sieged_out"] > 0
    out["join_home_farthest"] = home_farthest(join)
    out["join_home_stayed"] = out["join_home_farthest"] <= HOME_NEAR
    out["back_farthest"] = out_far(back[:1])
    out["came_back"] = bool(back) and out["back_farthest"] <= HOME_NEAR
    out["push_supply"] = max((s["supply"] or 0 for s in push), default=0)
    out["pushed"] = any(s["pushing"] for s in push)
    out["push_joined_samples"] = sum(1 for s in push if s["joined"])  # the player's army is dead: 0
    out["push_out_far"] = out_far(push)
    out["push_tanks_out"] = out["push_out_far"] >= OUT_FAR
    out["push_home_farthest"] = home_farthest(push)
    out["push_home_stayed"] = out["push_home_farthest"] <= HOME_NEAR
    for name in ("joins", "join_ends", "pushes", "push_ends", "tanks_out", "tanks_home"):
        out[name] = stats.get(name, 0)
    out["sieges_out"] = stats.get("tank_sieges_out", 0)
    out["no_error"] = not summary.get("error") and not summary.get("behavior_errors")
    out["events"] = read_events(folder / "events.jsonl", "teammate_push") + read_events(
        folder / "events.jsonl", "teammate_tanks_out"
    )
    out["samples"] = samples
    return out


def judge(checks: dict[str, Any]) -> str:
    failed = [k for k, v in checks.items() if v is False]
    return "FAIL: " + ", ".join(failed) if failed else "PASS"


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def read_events(path: Path, kind: str) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [{k: v for k, v in r.items() if k != "wall"} for r in rows if r.get("kind") == kind]
