"""burnysc2's ids against the game's stableid.json (copilot/ids.py): the diff, the scan of what
the copilot uses, the preflight line; and every id the copilot uses has the same name and id in
the game's list for 5.0.17, the repo's copy (data/stableid-98745.json: the game's own file
depends on the last game's data)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
    """A player's line says what it means for them and what to do; how a developer fixes it is
    in `dev` (copilot preflight --verbose)."""
    path = tmp_path / "stableid.json"
    skipped = preflight.ids_check(path)  # no file and no build, so no repo copy
    assert skipped.ok and skipped.level == "skip" and "not checked now" in skipped.detail
    assert "skipped" in skipped.dev and str(path) not in skipped.detail
    monkeypatch.setattr(ids, "used_names", lambda: {"Abilities": frozenset({"ATTACK_ATTACK"})})

    def check(file: StableIds) -> preflight.Check:
        monkeypatch.setattr(ids, "load", lambda _: file)
        return preflight.ids_check(path, 98745)

    same = check(as_installed())
    assert same.ok and same.level == "" and same.dev.endswith(": the same")
    assert same.detail == "the ids the spotter uses are the game's (Base98745)"
    # ids it does not use moved: nothing for a player to do, so an ok line
    moved = check(as_installed(Abilities={"SMART": 9999}, Buffs={"NULL": 9998}))
    assert moved.ok and moved.level == "" and moved.fix == ""
    assert moved.detail.endswith("(Base98745; 2 others differ, none of them used)")
    assert "stableid-98745.json" in moved.dev  # the repo's copy for the build
    assert "1 abilities, 1 buffs moved; none the spotter uses" in moved.dev
    broken = check(as_installed(Abilities={"ATTACK_ATTACK": 9999}))
    assert not broken.ok and "AbilityId.ATTACK_ATTACK: 23 in burnysc2, 9999 in the game" in (
        broken.detail
    )
    assert "git pull" in broken.fix and preflight.ISSUES_URL in broken.fix
    assert "copilot/ids.py" not in broken.detail + broken.fix  # the developer's part: dev
    assert "an overlay in copilot/ids.py" in broken.dev
    report = preflight.Report(Path("."), "test", [skipped, moved, broken])
    text = preflight.format_report(report)
    assert "[skip] ids:" in text and "[ok] ids:" in text and "[FAIL] ids:" in text
    assert "dev:" not in text and "overlay" in preflight.format_report(report, verbose=True)


# ---------------------------------------------------------------- the game's list (repo copy)

BUILD = 98745  # SC2 5.0.17
LOTV = {"Abilities": 4137, "Units": 2010, "Upgrades": 306, "Buffs": 308, "Effects": 13}


@pytest.fixture(scope="module")
def game() -> StableIds:
    """The game's list for 5.0.17, from a Legacy of the Void game. The game's own
    file is not used: SC2 rewrites it from the last game's data (S8 on the 2010 maps left
    Wings of Liberty's), and while the game starts it can be locked or half-written."""
    return ids.load(ids.reference_path(BUILD))


def test_the_repo_copy_is_the_lotv_list(game: StableIds) -> None:
    assert ids.counts(game.raw) == LOTV


def test_every_id_the_copilot_uses_has_its_name_and_id_in_the_game(game: StableIds) -> None:
    used = ids.used_names()
    assert ids.problems(game, used) == []
    # the scan sees the kinds it should (names in code, config, builds, TRAIN_INFO)
    assert {"ATTACK_ATTACK", "COMMANDCENTERTRAIN_SCV", "LARVATRAIN_DRONE"} <= used["Abilities"]
    assert {"MARINE", "BANELING", "STALKER"} <= used["Units"]
    assert "QUEENSPAWNLARVATIMER" in used["Buffs"]
    assert "PSISTORMPERSISTENT" in used["Effects"]
    assert "BLINKTECH" in used["Upgrades"]


def test_the_baneling_morph_by_its_name_in_the_game(game: StableIds) -> None:
    """The coach finds the morph by its game-data name (made_by), not by
    burnysc2's enum, whose MORPHTOBANELING_BANELING is 4124 in the game, not its 4121."""
    named = {
        a["name"]: a["id"] for a in game.raw["Abilities"] if a.get("index") == 0 and "name" in a
    }
    assert named[MORPH_PREFIX + "Baneling"] == 4124
    assert named["MorphZerglingToBaneling"] == 80  # listed, not carried out
    assert game.names["Abilities"]["MORPHTOBANELING_BANELING"] == 4124
    assert "MORPHTOBANELING_BANELING" not in ids.used_names()["Abilities"]


# ---------------------------------------------------------------- a live file of another data set


def live_file(tmp_path: Path, drop: int = 0, unparsable: bool = False) -> Path:
    """The LotV list with `drop` abilities fewer, and (`unparsable`) one ability burnysc2's
    parser cannot name: no button name, a remap id, no friendly name (Wings of Liberty's
    data has 2628 like it; KeyError 'friendlyname')."""
    raw: dict[str, Any] = ids.read_raw(ids.reference_path(BUILD))
    raw["Abilities"] = raw["Abilities"][: len(raw["Abilities"]) - drop]
    if unparsable:
        wol = {"id": 9999, "name": "Wol", "index": 1, "buttonname": "", "remapid": 3}
        raw["Abilities"].append(wol)
    path = tmp_path / ids.FILE_NAME
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def test_a_live_file_the_parser_fails_on_is_called_another_data_set(tmp_path: Path) -> None:
    """Checked against the repo's copy all the same: nothing wrong for a player (an ok line);
    the developer's details say what the game's file is."""
    check = preflight.ids_check(live_file(tmp_path, drop=250, unparsable=True), BUILD)
    assert check.ok and check.level == "" and "another data set" not in check.detail
    assert "vs the repo's stableid-98745.json" in check.dev  # checked all the same
    assert "is another data set (3888 abilities, 2010 units" in check.dev
    assert "burnysc2's parser fails on it (KeyError 'friendlyname')" in check.dev
    assert "a normal game rewrites it" in check.dev


def test_a_live_file_with_fewer_abilities_is_called_another_data_set(tmp_path: Path) -> None:
    check = preflight.ids_check(live_file(tmp_path, drop=250), BUILD)
    assert check.ok and check.level == ""
    assert "the LotV list has 4137 abilities, 2010 units, 306 upgrades" in check.dev


def test_the_live_file_of_the_lotv_list_adds_nothing(tmp_path: Path) -> None:
    same = preflight.ids_check(live_file(tmp_path), BUILD)
    missing = preflight.ids_check(tmp_path / "none" / ids.FILE_NAME, BUILD)
    assert same.detail == missing.detail and same.dev == missing.dev
    assert "another data set" not in same.dev


def test_without_a_repo_copy_the_live_file_is_used_or_skipped(tmp_path: Path) -> None:
    """A game patch the repo has no list for: the player is told the version is newer and what
    to do if a game goes wrong (update, or an issue with the log); saving the game's list for
    the repo is the developer's part."""
    new_build = 99999  # an SC2 patch: no repo copy yet
    good = preflight.ids_check(live_file(tmp_path), new_build)
    assert good.ok and good.level == "warn"
    assert "(Base99999) is newer than this copy of the spotter knows" in good.detail
    assert "git pull" in good.fix and "copilot.log" in good.fix
    assert "vs the game's stableid.json (Base99999)" in good.dev
    assert "no repo copy for Base99999" in good.dev and "stableid-99999.json" in good.dev
    assert "stableid" not in good.detail + good.fix
    bad = preflight.ids_check(live_file(tmp_path, unparsable=True), new_build)
    assert bad.ok and bad.level == "skip" and "another data set" in bad.dev
    assert "not checked now" in bad.detail and "git pull" in bad.fix
    assert "KeyError(" not in bad.dev  # said in words, not as a repr
