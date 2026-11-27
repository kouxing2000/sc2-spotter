"""afford: a build step said while you cannot pay for it is said again when you can (coach
.build_afford, rule 7; Steven, 2026-11-26: "比如系统提醒你该造兵营了, 但当时还没有足够的钱.
等有了足够的钱的时候, 我们能不能再次提醒用户?"; deviation 179).

Terran on Simple64 vs a VeryEasy Zerg, nobody plays. The build (scenarios/afford.yaml) is one
engineering bay at 12 supply: due at once, and the game starts with 50 minerals (it costs 125).
auto_worker is off (the minerals come in at an even pace); auto_supply is on, and what it holds
for a depot is not the player's. Checks, from the coach's lines:
  1. build_next for the bay at the start, while it could not be paid for
  2. build_afford ("钱够了: 工程站") once, when the money the copilot does not hold reached 125
  3. build_behind for it, at least build_behind.behind_s after that (counted from the money)
  4. nothing else about the bay; "Can afford now: Engineering Bay" was on screen
Pass: all of them by END_S.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

BUILD = "scenarios/afford.yaml"
COST = 125
END_S = 45.0
RULES = ("build_next", "build_afford", "build_behind")


class AffordScenario:
    def __init__(self) -> None:
        self.heard: list[dict[str, Any]] = []
        self.screens: list[str] = []
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule in RULES:
                    free = coach.money_free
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
        if not self.finished and bot.time >= END_S:
            self.finished = True
            await bot.client.leave()

    def results(self, behind_s: float) -> dict[str, Any]:
        rules = [h["rule"] for h in self.heard]
        ok = rules == list(RULES)
        if ok:
            nxt, afford, behind = self.heard
            ok = (
                nxt["minerals"] < COST
                and afford["free"] is not None
                and afford["free"][0] >= COST
                and behind["t"] - afford["t"] >= behind_s - 0.5
                and any(s.startswith("Can afford now: Engineering Bay") for s in self.screens)
            )
        verdict = "PASS" if ok else "FAIL"
        return {
            "scenario": "afford",
            "verdict": verdict,
            "heard": self.heard,
            "screens": self.screens[:3],
        }


def run(cfg: Config, **_: object) -> int:
    changes = {
        "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": BUILD},
        "macro": {"auto_worker": {"mode": "off"}},
    }
    cfg = with_overrides(cfg, changes)
    scenario = AffordScenario()
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-afford", scenario=scenario, game_time_limit=60
    )
    results = scenario.results(cfg.coach.build_behind.behind_s)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    for h in results["heard"]:
        money = f"minerals {h['minerals']}, free {h['free']}"
        print(f"[afford] {h['t']:5.1f}s {h['rule']}: {h['text']} ({money})")
    print(f"[afford] screen: {results['screens'][:1]}")
    print(f"\n[afford] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
