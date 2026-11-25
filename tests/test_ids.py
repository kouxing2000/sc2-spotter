"""burnysc2's ids against the game's stableid.json (copilot/ids.py, deviation 168): the diff, the
scan of what the copilot uses, the preflight line; and, when the game's file is on this
machine, every id the copilot uses has the same name and id in it."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from copilot import ids, preflight
from copilot.coach.facts import MORPH_PREFIX
from copilot.ids import KindDiff, StableIds, diff_kind


def stable(names: dict[str, dict[str, int]]) -> StableIds:
    return StableIds(Path("stableid.json"), {}, {k: dict(names.get(k, {})) for k in ids.KINDS})


def test_moved_renamed_gone_and_new() -> None:
    ours = {"A": 1, "B": 2, "C": 3, "D": 4}
    game = {"A": 1, "B": 5, "C2": 3, "E": 6}  # B moved, C renamed, D gone, E new
    d = diff_kind(ours, game)
    assert d.moved == [("B", 2, 5)]
    assert d.renamed == [(3, "C", "C2")]
    assert d.gone == [("D", 4)]
    assert d.new == [("E", 6)]
    assert d.changed and not KindDiff().changed


def test_the_scan_finds_enum_names_in_code_and_data(tmp_path: Path) -> None:
    code = tmp_path / "a.py"
    code.write_text(
        'x = AbilityId.ATTACK_ATTACK\ny = UnitTypeId["MARINE"]\n'
        'z = {"QUEENSPAWNLARVATIMER", "HELLO"}\nw = AbilityId.NOT_A_MEMBER\n',
        encoding="utf-8",
    )
    data = tmp_path / "b.yaml"
    data.write_text("army: { STALKER: 1.0 }  # ASCII only\nsteps: [BLINKTECH]\n", encoding="utf-8")
    used = ids.scan([code], [data], ids.installed())
    assert used["Abilities"] == {"ATTACK_ATTACK"}
    assert {"MARINE", "STALKER"} <= used["Units"]
    assert used["Buffs"] == {"QUEENSPAWNLARVATIMER"}
    assert "BLINKTECH" in used["Upgrades"]
    assert not any("HELLO" in names or "ASCII" in names for names in used.values())


def test_problems_name_a_used_id_that_moved_or_lost_its_name() -> None:
    ours: dict[str, dict[str, int]] = {kind: {} for kind in ids.KINDS}
    ours["Abilities"] = {"X": 10, "Y": 11, "Z": 12}
    game = stable({"Abilities": {"X": 13, "Y2": 11, "Z": 12}})
    used = {"Abilities": {"X", "Y", "Z"}}
    assert ids.problems(game, used, ours) == [
        "AbilityId.X: 10 in burnysc2, 13 in the game",
        "AbilityId.Y: not in the game's list (11 is Y2 there)",
    ]


def as_installed(**changes: dict[str, int]) -> StableIds:
    names = ids.installed()
    for kind, moved in changes.items():
        names[kind] = {**names[kind], **moved}
    return stable(names)


def test_the_preflight_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "stableid.json"
    skipped = preflight.ids_check(path)
    assert skipped.ok and skipped.level == "skip" and "skipped" in skipped.detail
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ids, "used_names", lambda: {"Abilities": frozenset({"ATTACK_ATTACK"})})

    def check(file: StableIds) -> preflight.Check:
        monkeypatch.setattr(ids, "load", lambda _: file)
        return preflight.ids_check(path, 98745)

    same = check(as_installed())
    assert same.ok and same.level == "" and same.detail.endswith(": the same")
    moved = check(as_installed(Abilities={"SMART": 9999}, Buffs={"NULL": 9998}))
    assert moved.ok and moved.level == "warn"
    assert "(Base98745)" in moved.detail
    assert "1 abilities, 1 buffs moved; none the copilot uses" in moved.detail
    broken = check(as_installed(Abilities={"ATTACK_ATTACK": 9999}))
    assert not broken.ok and "AbilityId.ATTACK_ATTACK: 23 in burnysc2, 9999 in the game" in (
        broken.detail
    )
    report = preflight.Report(Path("."), "test", [skipped, moved, broken])
    text = preflight.format_report(report)
    assert "[skip] ids:" in text and "[warn] ids:" in text and "[FAIL] ids:" in text


# ---------------------------------------------------------------- the game's own file

LAYOUT = preflight.current_layout()
REAL = ids.stableid_path(Path.home(), LAYOUT.execute_info) if LAYOUT is not None else None
ABSENT = "no stableid.json (the game writes it on start)"
needs_file = pytest.mark.skipif(REAL is None or not REAL.is_file(), reason=ABSENT)


@pytest.fixture(scope="module")
def game(tmp_path_factory: pytest.TempPathFactory) -> StableIds:
    """The game's file, read from a copy: SC2 rewrites it every time it starts, so a read can
    catch it locked, gone for a moment or half-written. Then one more try after a short wait;
    a second failure is real (unless the file is gone: the skip of `needs_file`)."""
    assert REAL is not None
    copy = tmp_path_factory.mktemp("stableid") / ids.FILE_NAME
    try:
        shutil.copyfile(REAL, copy)
        return ids.load(copy)
    except (OSError, ValueError):  # ValueError: JSON or UTF-8 cut off mid-write
        time.sleep(0.5)
    if not REAL.is_file():
        pytest.skip(ABSENT)
    shutil.copyfile(REAL, copy)
    return ids.load(copy)


@needs_file
def test_every_id_the_copilot_uses_has_its_name_and_id_in_the_game(game: StableIds) -> None:
    used = ids.used_names()
    assert ids.problems(game, used) == []
    # the scan sees the kinds it should (names in code, config, builds, TRAIN_INFO)
    assert {"ATTACK_ATTACK", "COMMANDCENTERTRAIN_SCV", "LARVATRAIN_DRONE"} <= used["Abilities"]
    assert {"MARINE", "BANELING", "STALKER"} <= used["Units"]
    assert "QUEENSPAWNLARVATIMER" in used["Buffs"]
    assert "PSISTORMPERSISTENT" in used["Effects"]
    assert "BLINKTECH" in used["Upgrades"]


@needs_file
def test_the_baneling_morph_by_its_name_in_the_game(game: StableIds) -> None:
    """Deviation 167: the coach finds the morph by its game-data name (made_by), not by
    burnysc2's enum, whose MORPHTOBANELING_BANELING is 4124 in the game, not its 4121."""
    named = {
        a["name"]: a["id"] for a in game.raw["Abilities"] if a.get("index") == 0 and "name" in a
    }
    assert named[MORPH_PREFIX + "Baneling"] == 4124
    assert named["MorphZerglingToBaneling"] == 80  # listed, not carried out (Z26)
    assert game.names["Abilities"]["MORPHTOBANELING_BANELING"] == 4124
    assert "MORPHTOBANELING_BANELING" not in ids.used_names()["Abilities"]
