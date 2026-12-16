"""Spike S11a (reinforce, 2026-12-14): what did the Computer have left when it gave up?

Replays one of Steven's won games with the fog off, observed as player 2 (the Computer), and
writes every ~1 s: both sides' workers, army (count, supply, minerals + gas value), town halls,
production buildings, structures, bank; the Computer's score (lost / killed value); every chat
message with its player id. The replay ends where the Computer left, so the last samples are
what it had when it surrendered.

Run from the worktree: .venv\\Scripts\\python.exe docs\\reinforce-spikes\\s11a_surrender_replay.py RUN_DIR
Evidence: runs/spikes/s11a-surrender-<run>-<time>/samples.jsonl and result.json.
Not a registered spike; ruff and mypy do not check docs/. One replay per call (<= 4 min).
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.bot_ai import BotAI
from sc2.client import Client
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _play_replay, get_replay_version
from sc2.sc2process import SC2Process

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from copilot.game_lock import GameLockHeld, game_lock  # noqa: E402


def wait_for_lock(label: str, wait_s: float = 600.0):  # noqa: ANN201
    """game_lock, waiting while another session's game holds it (spike only)."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            lock = game_lock(label=label)
            lock.__enter__()
            return lock
        except GameLockHeld as held:
            if time.monotonic() > deadline:
                raise
            print("waiting for the game lock:", str(held)[:120], flush=True)
            time.sleep(15)

WALL_CAP_S = 220.0
STEP = 22  # game loops per observation: ~1 game second
WORKERS = {UnitTypeId.SCV, UnitTypeId.PROBE, UnitTypeId.DRONE, UnitTypeId.DRONEBURROWED}
NOT_ARMY = WORKERS | {
    UnitTypeId.MULE,
    UnitTypeId.LARVA,
    UnitTypeId.EGG,
    UnitTypeId.OVERLORD,
    UnitTypeId.OVERLORDCOCOON,
    UnitTypeId.OVERLORDTRANSPORT,
    UnitTypeId.BROODLING,
    UnitTypeId.INTERCEPTOR,
    UnitTypeId.CREEPTUMOR,
    UnitTypeId.CREEPTUMORBURROWED,
    UnitTypeId.CREEPTUMORQUEEN,
    UnitTypeId.LOCUSTMP,
    UnitTypeId.LOCUSTMPFLYING,
    UnitTypeId.AUTOTURRET,
    UnitTypeId.ADEPTPHASESHIFT,
}
HALLS = {
    UnitTypeId.COMMANDCENTER,
    UnitTypeId.COMMANDCENTERFLYING,
    UnitTypeId.ORBITALCOMMAND,
    UnitTypeId.ORBITALCOMMANDFLYING,
    UnitTypeId.PLANETARYFORTRESS,
    UnitTypeId.NEXUS,
    UnitTypeId.HATCHERY,
    UnitTypeId.LAIR,
    UnitTypeId.HIVE,
}
PRODUCTION = HALLS | {
    UnitTypeId.BARRACKS,
    UnitTypeId.BARRACKSFLYING,
    UnitTypeId.FACTORY,
    UnitTypeId.FACTORYFLYING,
    UnitTypeId.STARPORT,
    UnitTypeId.STARPORTFLYING,
    UnitTypeId.GATEWAY,
    UnitTypeId.WARPGATE,
    UnitTypeId.ROBOTICSFACILITY,
    UnitTypeId.STARGATE,
}


class Observer(BotAI):
    def __init__(self, out: Path) -> None:
        super().__init__()
        self.out = out
        self.samples = (out / "samples.jsonl").open("w", encoding="utf-8")
        self.chat: list[dict[str, Any]] = []
        self.last: dict[str, Any] = {}
        self.started = time.monotonic()
        self.capped = False
        self.peak: dict[str, float] = {}

    def _prepare_start(self, client, player_id, game_info, game_data, realtime=False, base_build=-1):  # noqa: ANN001
        super()._prepare_start(client, 2, game_info, game_data, realtime=realtime, base_build=base_build)

    async def on_start(self) -> None:
        self.client.game_step = STEP

    def side(self, units: Any, structures: Any, value_of: Any) -> dict[str, Any]:
        army = [u for u in units if u.type_id not in NOT_ARMY]
        value = 0.0
        supply = 0.0
        kinds: dict[str, int] = {}
        for u in army:
            v = value_of(u.type_id)
            value += v.minerals + v.vespene
            supply += self.game_data.units[u.type_id.value]._proto.food_required
            kinds[u.type_id.name] = kinds.get(u.type_id.name, 0) + 1
        done = [s for s in structures if s.build_progress >= 1]
        built: dict[str, int] = {}
        for s in structures:
            built[s.type_id.name] = built.get(s.type_id.name, 0) + 1
        return {
            "structure_kinds": built,
            "workers": sum(1 for u in units if u.type_id in WORKERS),
            "army_n": len(army),
            "army_supply": round(supply, 1),
            "army_value": round(value),
            "halls": sum(1 for s in done if s.type_id in HALLS),
            "production": sum(1 for s in done if s.type_id in PRODUCTION),
            "structures": len(structures),
            "kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])[:8]),
        }

    async def on_step(self, iteration: int) -> None:
        if time.monotonic() - self.started > WALL_CAP_S:
            self.capped = True
            raise RuntimeError("wall cap")
        value_of = self.calculate_unit_value
        me = self.side(self.units, self.structures, value_of)
        them = self.side(self.enemy_units, self.enemy_structures, value_of)
        sd = self.state.score
        score = {
            "lost_army": round(sd.lost_minerals_army + sd.lost_vespene_army),
            "killed_army": round(sd.killed_minerals_army + sd.killed_vespene_army),
            "lost_economy": round(sd.lost_minerals_economy + sd.lost_vespene_economy),
            "lost_tech": round(sd.lost_minerals_technology + sd.lost_vespene_technology),
        }
        for m in self.state.chat:
            self.chat.append({"t": round(self.time, 1), "player": m.player_id, "message": m.message})
        for k in ("army_value", "workers", "halls", "production"):
            self.peak[k] = max(self.peak.get(k, 0), me[k])
        row = {
            "t": round(self.time, 1),
            "loop": self.state.game_loop,
            "computer": me,
            "human": them,
            "computer_bank": [self.minerals, self.vespene],
            "computer_supply": [self.supply_used, self.supply_cap],
            "score": score,
        }
        self.last = row
        self.samples.write(json.dumps(row) + "\n")

    async def on_end(self, game_result: Any) -> None:
        self.samples.flush()


async def host(replay: Path, ai: Observer) -> Any:
    base_build, data_version = get_replay_version(str(replay))
    async with SC2Process(fullscreen=False, base_build=base_build, data_hash=data_version) as server:
        ifopts = sc_pb.InterfaceOptions(
            raw=True, score=True, show_cloaked=True, raw_affects_selection=True, raw_crop_to_playable_area=False
        )
        req = sc_pb.RequestStartReplay(
            replay_path=str(replay), observed_player_id=2, realtime=False, disable_fog=True, options=ifopts
        )
        result = await server._execute(start_replay=req)
        assert result.status == 4, result
        client = Client(server._ws)
        try:
            return await _play_replay(client, ai, False)
        except (KeyError, RuntimeError) as e:  # burnysc2's replay end (player 0), or the cap
            return repr(e)


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = REPO / "runs" / "spikes" / f"s11a-surrender-{run.name}-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    ai = Observer(out)
    t0 = time.monotonic()
    lock = wait_for_lock("reinforce: S11a surrender replay")
    ai.started = time.monotonic()
    try:
        end = asyncio.run(host(run / "replay.SC2Replay", ai))
    finally:
        lock.__exit__(None, None, None)
    ai.samples.close()
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    result = {
        "run": run.name,
        "game_result": summary.get("result"),
        "game_seconds": summary.get("game_seconds"),
        "replay_end": str(end),
        "capped": ai.capped,
        "wall_s": round(time.monotonic() - t0, 1),
        "last": ai.last,
        "computer_peak": ai.peak,
        "chat": ai.chat,
    }
    (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False)[:3000])
    print("evidence", out)


if __name__ == "__main__":
    main()
