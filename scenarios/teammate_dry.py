"""teammate_dry: the teammate's main mined out, on a 2v4 map (deviation 350, spike S10aa).

Steven's 2v4 of 2026-12-16 on Slowdive_2v4 (Terran teammate, about 21 min): "有时候还农民又去
远程采矿去了". The replay: once the teammate's main ran dry (18:20), up to 22 of its SCVs mined
the fields of the far main where SC2 had put player 2 before the map's script moved it, 170
cells off. Player 2's campaign AI sent them: it sends an idle worker it has seen made to its
town at that start. The fix: on a 2v3 or 2v4 map the army trigger takes the workers too, and
the teammate sends idle and far workers to the base nearest them that still has minerals.

One game, 2v4 on the config's map (Slowdive_2v4) against four Medium Macro computers, the
teammate Terran, not in real time:

  SETUP_S   a finished command center for the teammate at its natural (the free expansion
            nearest its main) with NEW_SCVS SCVs mining there, so it has a base with minerals
  DRY_S     its main's fields killed, NEW_SCVS more SCVs made idle at the main (made after the
            campaign AI started: the ones it would send across the map, S10aa)
  END_S     the end (a Tie)

Checked every SAMPLE_S from DRY_S: no SCV of the teammate more than FAR_WORKER from every town
hall of its own (`far_max` 0); at the end at least MOVED_MIN of the SCVs that stood at the
main at DRY_S within NATURAL_NEAR of the natural, the natural's fields mined (`natural_mined`
at least MINED_MIN), no error. `far_sent` lists the SCVs the teammate's safety net sent back,
not a check: an SCV made idle is taken by the campaign AI in the loop it appears, before the
map's trigger, and is sent back at FAR_WORKER (in both runs of 2026-12-16 one of the four made
at the dry main; a trained SCV leaves on its rally, never idle; S10aa). About 47 s of wall
time; the verdict in scenario.json.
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
from copilot.teammate.teammate import FAR_WORKER
from copilot.teams import ALLY, teammate_map
from copilot.telemetry.runlog import RUN_LOG

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MODE = "2v4"
ENEMY = {"race": "random", "difficulty": "Medium", "ai_build": "Macro"}
SETUP_S = 2.0
DRY_S = 6.0
END_S = 66  # 60 s after the main ran dry: the replay's SCVs were 65-93 cells off by then (S10aa)
SAMPLE_S = 2.0
NEW_SCVS = 4
NATURAL_NEAR = 15.0  # an SCV mining the natural: within this of its command center
MOVED_MIN = 8  # of the main's 12 + NEW_SCVS
MINED_MIN = 200  # minerals out of the natural's fields from DRY_S to the end
FIELD_NEAR = 12.0
HALLS = frozenset(
    {
        UnitTypeId.COMMANDCENTER,
        UnitTypeId.ORBITALCOMMAND,
        UnitTypeId.PLANETARYFORTRESS,
        UnitTypeId.COMMANDCENTERFLYING,
    }
)


def _gap(a: Point2, b: Point2) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


class Dry:
    """The scenario's hooks: the natural, the dry main, then samples."""

    def __init__(self) -> None:
        self.main: Point2 | None = None
        self.natural: Point2 | None = None
        self.at_main: set[int] = set()
        self.made: list[int] = []
        self.before: set[int] | None = None  # its units when the main ran dry
        self.setup_units: set[int] | None = None  # its units before the natural was made
        self.samples: list[dict[str, Any]] = []
        self.natural_start: int | None = None
        self.natural_end: int | None = None
        self.setup = False
        self.dried = False
        self.next_sample = DRY_S
        self.note: str | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        return None

    def _mate(self, bot: CopilotBot) -> list[Any]:
        return [u for u in bot.all_units if u.alliance == ALLY]

    def _field_sum(self, bot: CopilotBot, at: Point2) -> int:
        return sum(
            int(f.mineral_contents) for f in bot.mineral_field if _gap(f.position, at) <= FIELD_NEAR
        )

    async def on_step(self, bot: CopilotBot) -> None:
        if not self.setup and bot.time >= SETUP_S:
            await self._setup(bot)
        elif self.setup and not self.dried and bot.time >= DRY_S:
            await self._dry(bot)
        elif self.dried and bot.time >= self.next_sample:
            self.next_sample += SAMPLE_S
            self._sample(bot)

    async def _setup(self, bot: CopilotBot) -> None:
        self.setup = True
        mate = self._mate(bot)
        halls = [u for u in mate if u.type_id in HALLS]
        if not halls:
            self.note = "no town hall of the teammate"
            return
        main: Point2 = halls[0].position
        self.main = main
        self.setup_units = {u.tag for u in mate}
        taken = [u.position for u in bot.all_units if u.type_id in HALLS]
        places: list[Point2] = list(bot.expansion_locations_list)
        free = [p for p in places if min(_gap(p, t) for t in taken) > 6]
        natural = min(free, key=lambda p: _gap(p, main))
        self.natural = natural
        toward = natural.towards(bot.game_info.map_center, 3)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.COMMANDCENTER, 1, natural, 2),
                (UnitTypeId.SCV, NEW_SCVS, toward, 2),
            ]
        )

    async def _dry(self, bot: CopilotBot) -> None:
        self.dried = True
        if self.main is None or self.natural is None:
            return
        fields = [f for f in bot.mineral_field if _gap(f.position, self.main) <= FIELD_NEAR]
        await bot.client.debug_kill_unit([f.tag for f in fields])
        self.at_main = {
            u.tag
            for u in self._mate(bot)
            if u.type_id == UnitTypeId.SCV and _gap(u.position, self.main) <= FIELD_NEAR
        }
        self.before = {u.tag for u in self._mate(bot)}
        spot = self.main.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit([(UnitTypeId.SCV, NEW_SCVS, spot, 2)])
        self.natural_start = self._field_sum(bot, self.natural)

    def _sample(self, bot: CopilotBot) -> None:
        mate = self._mate(bot)
        if not self.made and self.before is not None:  # the SCVs made at the main
            self.made = [
                u.tag for u in mate if u.type_id == UnitTypeId.SCV and u.tag not in self.before
            ]
            self.at_main |= set(self.made)
        halls = [u.position for u in mate if u.type_id in HALLS]
        far: list[tuple[int, float]] = []
        for u in mate:
            if u.type_id != UnitTypeId.SCV or not halls:
                continue
            d = min(_gap(u.position, h) for h in halls)
            if d > FAR_WORKER:
                far.append((u.tag, round(d, 1)))
        natural = self.natural
        at_natural = (
            sum(
                1
                for u in mate
                if u.tag in self.at_main and natural and _gap(u.position, natural) <= NATURAL_NEAR
            )
            if natural
            else 0
        )
        self.samples.append(
            {"t": round(bot.time, 1), "far": far, "from_main_at_natural": at_natural}
        )
        if natural is not None:
            self.natural_end = self._field_sum(bot, natural)


def lineup(cfg: Config) -> Config:
    game: dict[str, Any] = {
        "race": "terran",
        "behavior_errors": "isolate",
        "mode": MODE,
        "opponents": [ENEMY] * 4,
        "allies": [{"race": "terran", "controller": "teammate"}],
        "map": teammate_map(cfg.game.team_maps[MODE]),
    }
    return with_overrides(cfg, {"game": game})


def run(cfg: Config, realtime: bool = False, **_: object) -> int:
    cfg = lineup(cfg)
    hooks = Dry()
    game = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix="scenario-teammate_dry",
        scenario=hooks,
        game_time_limit=END_S,
    )
    RUN_LOG.flush()
    checks = check(hooks, game.run_dir)
    verdict = judge(checks)
    report = {"scenario": "teammate_dry", "mode": MODE, "verdict": verdict, **checks}
    write_json(game.run_dir / "scenario.json", report)
    print(
        "[teammate_dry] "
        + ", ".join(f"{k} {v}" for k, v in checks.items() if k not in ("samples", "far_seen")),
        flush=True,
    )
    print(f"[teammate_dry] {verdict}", flush=True)
    return 0 if verdict == "PASS" else 1


def check(hooks: Dry, folder: Path) -> dict[str, Any]:
    summary = read_json(folder / "summary.json")
    end = read_mate_end(folder / "events.jsonl")
    stats = end.get("stats") or {}
    samples = hooks.samples
    last = samples[-1] if samples else {}
    out: dict[str, Any] = {
        "note": hooks.note,
        "main": [hooks.main.x, hooks.main.y] if hooks.main else None,
        "natural": [hooks.natural.x, hooks.natural.y] if hooks.natural else None,
        "result": summary.get("result"),
        "samples_n": len(samples),
        "scvs_from_main": len(hooks.at_main),
        "made_at_main": len(hooks.made),
    }
    out["set_up"] = hooks.note is None and hooks.natural is not None
    out["sampled"] = len(samples) >= (END_S - DRY_S) / SAMPLE_S - 3
    out["made_ok"] = len(hooks.made) == NEW_SCVS
    out["far_max"] = max((len(s["far"]) for s in samples), default=0)
    out["far_seen"] = [s for s in samples if s["far"]][:5]
    out["none_far"] = out["far_max"] == 0
    out["from_main_at_natural"] = last.get("from_main_at_natural", 0)
    out["moved_ok"] = out["from_main_at_natural"] >= MOVED_MIN
    mined = (
        hooks.natural_start - hooks.natural_end
        if hooks.natural_start is not None and hooks.natural_end is not None
        else 0
    )
    out["natural_mined"] = mined
    out["mined_ok"] = mined >= MINED_MIN
    out["idle_probes"] = stats.get("idle_probes", 0)
    out["far_workers"] = stats.get("far_workers", 0)
    out["far_sent"] = [  # the safety net's (copilot/teammate/teammate.py, _far_workers)
        {**e, "made": group(hooks, e.get("tag"))}
        for e in read_events(folder / "events.jsonl", "teammate_far_worker")
    ]
    out["no_error"] = not summary.get("error") and not summary.get("behavior_errors")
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


def group(hooks: Dry, tag: Any) -> str:
    """Which SCVs a tag was among: made at the main when it ran dry, at the natural, else from
    the start or trained."""
    if tag in hooks.made:
        return "at the dry main"
    setup, before = hooks.setup_units, hooks.before
    if setup is not None and before is not None and tag in before and tag not in setup:
        return "at the natural"
    return "start or trained"


def read_events(path: Path, kind: str) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [
        {k: v for k, v in row.items() if k != "wall"} for row in rows if row.get("kind") == kind
    ]


def read_mate_end(path: Path) -> dict[str, Any]:
    """The teammate's summary at the end (its `teammate_end` event)."""
    if not path.is_file():
        return {}
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        if '"teammate_end"' in line:
            data: dict[str, Any] = json.loads(line)
            return data
    return {}
