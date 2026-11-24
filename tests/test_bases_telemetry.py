"""Workers per base over the game (copilot/telemetry/bases.py; Steven, 2026-11-23: "not works
for 2nd, 3rd bases?"): the `bases` events and the post-game summary's "bases over time"."""

from __future__ import annotations

from typing import Any

from fakes import Game, config, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.races import get_race
from copilot.snapshot import OrderView
from copilot.telemetry.bases import base_sample, bases_summary, format_bases
from copilot.telemetry.summary import RunStats, format_summary

GATHER = AbilityId.HARVEST_GATHER_SCV.value
TERRAN = get_race("terran")


def hall(tag: int, pos: tuple[float, float], assigned: int, progress: float = 1.0) -> Any:
    return unit(
        tag,
        "COMMANDCENTER",
        pos=pos,
        is_structure=True,
        build_progress=progress,
        assigned_harvesters=assigned,
        ideal_harvesters=16 if progress >= 1.0 else 0,
    )


def refinery(tag: int, pos: tuple[float, float], assigned: int, progress: float = 1.0) -> Any:
    return unit(
        tag,
        "REFINERY",
        pos=pos,
        is_structure=True,
        build_progress=progress,
        assigned_harvesters=assigned,
        ideal_harvesters=3,
    )


def test_one_sample_counts_bases_gas_and_idle_workers() -> None:
    own = [
        hall(100, (30.2, 30.0), 14),
        hall(200, (70.0, 70.0), 0, progress=0.42),
        refinery(300, (37.0, 30.0), 2),
        refinery(301, (77.0, 70.0), 0),  # at the unfinished natural: no base yet
        unit(1, "SCV", orders=(OrderView(GATHER, target_tag=900),)),
        unit(2, "SCV"),  # idle
        unit(3, "MARINE"),
    ]
    sample = base_sample(snapshot(own, loop=224), TERRAN)
    assert sample["t"] == 10.0
    assert sample["bases"] == [[100, 30, 30, 1.0, 14, 16, None], [200, 70, 70, 0.42, 0, 0, None]]
    assert sample["gas"] == [[300, 100, 1.0, 2, 3], [301, 0, 1.0, 0, 3]]
    assert (sample["workers"], sample["idle"]) == (2, 1)


def sample(t: float, bases: list[list[Any]], gas: list[list[Any]], idle: int = 0) -> dict[str, Any]:
    return {"t": t, "bases": bases, "gas": gas, "workers": 40, "idle": idle}


SAMPLES = [
    sample(0.0, [[100, 30, 30, 1.0, 12, 16]], []),
    sample(60.0, [[100, 30, 30, 1.0, 16, 16]], [[300, 100, 1.0, 3, 3]]),
    sample(120.0, [[100, 30, 30, 1.0, 18, 16], [200, 70, 70, 0.5, 0, 0]], [[300, 100, 1.0, 3, 3]]),
    sample(185.0, [[100, 30, 30, 1.0, 17, 16], [200, 70, 70, 1.0, 3, 16]], [[300, 100, 1.0, 3, 3]]),
    sample(
        240.0, [[100, 30, 30, 1.0, 16, 16], [200, 70, 70, 1.0, 12, 16]], [[300, 100, 1.0, 3, 3]]
    ),
    sample(
        275.0,
        [[100, 30, 30, 1.0, 16, 16], [200, 70, 70, 1.0, 16, 16]],
        [[300, 100, 1.0, 3, 3], [301, 200, 1.0, 1, 3]],
        idle=2,
    ),
]


def test_the_summary_says_when_each_base_finished_and_filled() -> None:
    out = bases_summary(SAMPLES)
    main, natural = out["bases"]
    assert (main["base"], main["done_s"], main["full_s"]) == (1, 0.0, 60.0)
    assert natural == {
        "base": 2,
        "at": [70, 70],
        "done_s": 185.0,
        "full_s": 275.0,
        "fill_s": 90.0,
        "most": "16/16",
        "minerals_left": None,  # these samples are from before the minerals column
        "minerals_most": None,
    }
    assert out["gas"] == [
        {"base": 1, "done_s": 60.0, "fill_s": 0.0, "most": 3},
        {"base": 2, "done_s": 275.0, "fill_s": None, "most": 1},
    ]
    assert out["timeline"] == [
        "1:00  #1 16/16 g3/3 | idle 0 of 40",
        "2:00  #1 18/16 g3/3 | #2 50% | idle 0 of 40",
        "3:05  #1 17/16 g3/3 | #2 3/16 | idle 0 of 40",
        "4:00  #1 16/16 g3/3 | #2 12/16 | idle 0 of 40",
    ]
    text = "\n".join(format_bases(out))
    assert "new bases: #2 done 3:05, full after 90 s (most 16/16)" in text
    assert "gas: 2 built, 1 had 3 within 10 s; #2 done 4:35 never full (most 1)" in text
    assert text.isascii()


def test_run_stats_keep_the_samples_and_the_text_summary_shows_them() -> None:
    stats = RunStats()
    for s in SAMPLES:
        stats.emit("bases", loop=int(s["t"] * 22.4), **s)
    summary = stats.summary()
    assert summary["bases"]["bases"][1]["fill_s"] == 90.0
    assert "bases over time" in format_summary(summary)
    assert "bases" not in RunStats().summary()  # no samples: no section


def test_the_pipeline_samples_every_bases_every_s() -> None:
    off = {"mode": "off"}
    game = Game(config({"macro": {"auto_supply": off, "auto_worker": off, "auto_repair": off}}))
    game.add(hall(100, (30.0, 30.0), 12))
    game.loop = 0
    for _ in range(int(12 * 22.4 / game.step_loops)):  # 12 s of game time
        game.tick()
    samples = [e for e in game.telemetry.events if e.get("kind") == "bases"]
    assert [round(e["t"]) for e in samples] == [0, 5, 10]
    assert samples[0]["bases"] == [[100, 30, 30, 1.0, 12, 16, None]]
    quiet = Game(config({"telemetry": {"bases_every_s": 0}}))
    quiet.tick()
    assert not [e for e in quiet.telemetry.events if e.get("kind") == "bases"]
