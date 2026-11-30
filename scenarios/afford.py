"""afford: a build step said while you cannot pay for it is said again when you can (coach
.build_afford, rule 7; Steven, 2026-11-26: "比如系统提醒你该造兵营了, 但当时还没有足够的钱.
等有了足够的钱的时候, 我们能不能再次提醒用户?"; deviation 179). Every race (Steven: "钱够了再提醒
这个是所有种族通用的"): `--race terran` (default), `zerg`, `protoss`.

On Simple64 vs a VeryEasy Zerg, nobody plays. The build (RACES below) is one building at 12
supply, due at once; the game starts with 50 minerals and it costs more. auto_worker is off
(the minerals come in at an even pace).
  - terran: an engineering bay (125); auto_supply is on, and what it holds for a depot is not
    the player's
  - zerg: an evolution chamber (75): a drone builds it
  - protoss: a forge (150). It needs power: auto_supply (on) makes the first pylon, and
    "钱够了" must wait until that pylon is finished, not only started (before deviation 179's
    every-race check the coach did not count a pylon at all while auto_supply was on)
Checks, from the coach's lines:
  1. build_next for the building at the start, while it could not be paid for
  2. build_afford ("钱够了: 工程站") once, when the money the copilot does not hold reached its
     cost (protoss: not before the first pylon is finished)
  3. build_behind for it, at least build_behind.behind_s after that (counted from the money)
  4. nothing else about it; "Can afford now: <label>" was on screen
Pass: all of them by the race's end_s.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

RULES = ("build_next", "build_afford", "build_behind")


@dataclass(frozen=True)
class Case:
    build: str
    cost: int
    label: str
    end_s: float
    power: bool = False  # protoss: the line waits for a finished pylon


RACES = {
    "terran": Case("scenarios/afford.yaml", 125, "Engineering Bay", 45.0),
    "zerg": Case("scenarios/afford_zerg.yaml", 75, "Evolution Chamber", 30.0),
    "protoss": Case("scenarios/afford_protoss.yaml", 150, "Forge", 55.0, power=True),
}


class AffordScenario:
    def __init__(self, case: Case, behind_s: float) -> None:
        self.case = case
        self.behind_s = behind_s  # coach.build_behind.behind_s: results()'s
        self.heard: list[dict[str, Any]] = []
        self.screens: list[str] = []
        self.paid_at: float | None = None  # the free money first reached the cost
        self.pylon_at: float | None = None  # our first pylon finished
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            free = coach.money_free
            minerals = free[0] if free is not None else snap.minerals
            if self.paid_at is None and minerals >= self.case.cost:
                self.paid_at = round(snap.time, 1)
            for r in out:
                if r.rule in RULES:
                    self.heard.append(
                        {
                            "t": round(snap.time, 1),
                            "rule": r.rule,
                            "text": r.text,
                            "minerals": snap.minerals,
                            "free": list(free) if free is not None else None,
                        }
                    )
            if coach.make_line and coach.make_line.startswith("Can afford now"):
                self.screens.append(coach.make_line)
            return out

        coach.step = recording  # type: ignore[method-assign]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.pylon_at is None and bot.structures(UnitTypeId.PYLON).ready:
            self.pylon_at = round(bot.time, 1)
        if bot.time >= self.case.end_s:
            self.finished = True
            await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results(self.behind_s)

    def results(self, behind_s: float) -> dict[str, Any]:
        c = self.case
        rules = [h["rule"] for h in self.heard]
        ok = rules == list(RULES)
        if ok:
            nxt, afford, behind = self.heard
            ok = (
                nxt["minerals"] < c.cost
                and afford["free"] is not None
                and afford["free"][0] >= c.cost
                and behind["t"] - afford["t"] >= behind_s - 0.5
                and any(s.startswith(f"Can afford now: {c.label}") for s in self.screens)
            )
            if c.power:  # the line waited for a finished pylon
                ok = ok and self.pylon_at is not None and self.pylon_at <= afford["t"]
        return {
            "scenario": "afford",
            "verdict": "PASS" if ok else "FAIL",
            "heard": self.heard,
            "paid_at": self.paid_at,
            "pylon_at": self.pylon_at,
            "screens": self.screens[:3],
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "terran"
    if race not in RACES:
        print(f"[afford] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    case = RACES[race]
    changes = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": case.build},
        "macro": {"auto_worker": {"mode": "off"}},
    }
    cfg = with_overrides(cfg, changes)
    scenario = AffordScenario(case, cfg.coach.build_behind.behind_s)
    limit = int(case.end_s + 15)
    prefix = f"scenario-afford-{race}"
    return run_scenario(cfg, "afford", scenario, limit, run_prefix=prefix, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what was said with the money then, the screen."""
    rows = [
        f"{h['t']:5.1f}s {h['rule']}: {h['text']} (minerals {h['minerals']}, free {h['free']})"
        for h in results.get("heard", [])
    ]
    rows.append(f"money there at {results.get('paid_at')} s, pylon at {results.get('pylon_at')} s")
    rows.append(f"screen: {results.get('screens', [])[:1]}")
    return rows
