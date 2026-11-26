"""The copilot's value report (scenarios/value.py) and `--assist all=off`, without SC2."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fakes import config

from scenarios import value


def game(folder: Path, name: str, result: str, army: float, killed: float) -> dict[str, str]:
    run = folder / f"simtest-{name}"
    run.mkdir(parents=True)
    end = {"army_value": army, "army_supply": army / 50, "bases": 2.0, "killed_value": killed}
    sim = {"end": end, "army_supply_peak": army / 40, "attacks": 1, "retreats": 0, "marks": []}
    (run / "simtest.json").write_text(json.dumps(sim), encoding="utf-8")
    (run / "summary.json").write_text(json.dumps({"result": result}), encoding="utf-8")
    log = folder / f"{name}.log"
    log.write_text(f"noise\n[copilot] run folder: {run}\n", encoding="utf-8")
    return {"name": name, "log": str(log)}


def test_the_report_puts_on_next_to_off(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    items = [
        game(tmp_path, "v-t-1v1-on-s1", "Victory", 3000, 5000),
        game(tmp_path, "v-t-1v1-on-s2", "Tie", 2000, 3000),
        game(tmp_path, "v-t-1v1-off-s1", "Defeat", 500, 800),
        game(tmp_path, "v-t-1v1-off-s2", "Tie", 1500, 2000),
        game(tmp_path, "v-z-2v2-on-s1", "Victory", 2500, 4000),
        {"name": "not-a-value-game", "log": str(tmp_path / "nothing.log")},
    ]
    (tmp_path / "summary.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    assert value.main([str(tmp_path)]) == 0
    table = json.loads((tmp_path / "value.json").read_text(encoding="utf-8"))["compare"]
    on, off = table["terran 1v1"]["on"], table["terran 1v1"]["off"]
    assert (on["wins"], on["ties"], on["losses"]) == (1, 1, 0)
    assert (off["wins"], off["ties"], off["losses"]) == (0, 1, 1)
    assert on["army_value"] == 2500.0 and off["killed_value"] == 1400.0
    assert table["zerg 2v2"]["off"]["games"] == 0
    out = capsys.readouterr().out
    assert "terran 1v1     on      1-1-0" in out and "v-t-1v1-off-s1" in out
    assert (tmp_path / "value.txt").is_file()


def test_assist_all_off_turns_every_assist_off() -> None:
    from copilot.assists import catalog, parse

    assists = catalog(config())
    values = assists.resolve(parse(["all=off"]))
    assert values and set(values.values()) == {"off"}
    assert {a.id for a in assists.assists} == set(values)
    back = assists.resolve(parse(["all=off,coach=on"]))  # a later one still changes one
    assert back["coach"] == "on" and back["auto_supply"] == "off"
    with pytest.raises(ValueError, match="all takes only off"):
        assists.resolve(parse(["all=auto"]))
