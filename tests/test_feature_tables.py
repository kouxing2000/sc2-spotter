"""The README's feature tables (copilot/feature_tables.py; Steven, 2026-12-01: "Readme 里面怎么
没有一个我们支持的所有开关列表和功能列表？"): both READMEs carry what the generator makes from
copilot.assists.catalog and docs/assists.yaml, so a new switch missing from the README, or one
without a description, fails here and names itself. Regenerate with `uv run copilot docs`."""  # noqa: RUF002

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from copilot import feature_tables as ft
from copilot.assists import Catalog, catalog
from copilot.config import load_config

FIX = "run `uv run copilot docs` (CONTRIBUTING.md, The README's feature tables)"


@pytest.fixture(scope="module")
def cat() -> Catalog:
    """The names in English (the shipped config's language is Chinese)."""
    return catalog(load_config(), language="en")


def test_every_assist_has_a_description_in_both_languages(cat: Catalog) -> None:
    missing = ft.missing_descriptions(cat, ft.load_descriptions())
    assert not missing, f"docs/assists.yaml has no line for: {', '.join(missing)}"


@pytest.mark.parametrize("language", ft.LANGUAGES)
def test_the_readme_tables_are_what_the_generator_makes(language: str) -> None:
    path = ft.READMES[language]
    have = ft.blocks_in(path.read_text(encoding="utf-8"))
    missing = [b for b in ft.BLOCKS if b not in have]
    assert not missing, f"{path.name}: no markers for the {missing} table(s)"
    want = ft.render(language)
    absent = [
        a.id
        for a in catalog(load_config(), language=language).assists
        if f"(`{a.id}`)" not in "\n".join(have.values())
    ]
    assert not absent, f"{path.name} has no row for {', '.join(absent)}: {FIX}"
    stale = [b for b in ft.BLOCKS if have[b] != want[b]]
    assert not stale, f"{path.name}: the {', '.join(stale)} table(s) are out of date: {FIX}"


def test_every_assist_is_in_exactly_one_block(cat: Catalog) -> None:
    rendered = {b: ft.render_block(b, cat, "en", ft.load_descriptions()) for b in ft.BLOCKS}
    for a in cat.assists:
        found = [b for b, text in rendered.items() if text.count(f"(`{a.id}`)") >= 1]
        assert found == [ft.block_of(a)], (a.id, found)
    macro = rendered["macro"]  # the shared table, then each race's own, in that order
    labels = (ft.SHARED, "terran", "protoss", "zerg")
    heads = [macro.index(f"**{ft.WORDS['en'][k]}**") for k in labels]
    assert heads == sorted(heads)
    assert macro.index("`auto_gas`") < heads[1] < macro.index("`auto_repair`") < heads[2]
    assert heads[3] < macro.index("`auto_inject`")


def test_a_row_has_the_name_the_chat_word_and_the_default(cat: Catalog) -> None:
    descriptions = {"auto_gas": {"en": "Gas.", "zh": "气。"}, "production_more": {"en": "More."}}
    macro = ft.render_block("macro", cat, "en", descriptions)
    assert "| Auto gas (`auto_gas`) | Gas. | `!gas` | `auto` |" in macro
    assert "Auto supply depots / Auto pylons / Auto overlords (`auto_supply`)" in macro
    coach = ft.render_block("coach", cat, "en", descriptions)
    assert "More. (Terran, Protoss only.)" in coach  # not every race's
    groups = ft.render_block("groups", catalog(load_config(), language="zh"), "zh", descriptions)
    no_word = "| 造兵建筑编队 (`auto_group_buildings`) |  | 只能开局前设 | `off` |"
    assert no_word in groups  # auto_group_buildings: no chat word
    assert "可选 `0-8`、`none`。" in groups  # exclude_group's values


def test_a_default_some_race_starts_otherwise_names_that_race(cat: Catalog) -> None:
    gas = cat.by_id()["auto_gas"]
    odd = dataclasses.replace(gas, defaults={**gas.defaults, "zerg": "remind"})
    assert ft._default(odd, "en") == "`auto` (Zerg `remind`)"
    assert ft._default(gas, "zh") == "`auto`"


def test_update_rewrites_only_between_the_markers_and_keeps_line_endings(tmp_path: Path) -> None:
    rest = "# Title\r\n\r\nHand-written.\r\n\r\n"
    blocks = "".join(
        f"{ft.start_marker(b)}\r\nold\r\n{ft.end_marker(b)}\r\n\r\n" for b in ft.BLOCKS
    )
    path = tmp_path / "README.md"
    path.write_bytes((rest + blocks + "The end.\r\n").encode("utf-8"))
    readmes = {"en": path}
    assert ft.update(check=True, readmes=readmes) == ["README.md"]
    assert b"old" in path.read_bytes()  # --check writes nothing
    assert ft.update(readmes=readmes) == ["README.md"]
    raw = path.read_bytes().decode("utf-8")
    assert raw.startswith(rest) and raw.endswith("The end.\r\n") and "old" not in raw
    assert "\n" not in raw.replace("\r\n", "")  # CRLF kept
    assert ft.blocks_in(raw.replace("\r\n", "\n")) == ft.render("en")
    assert ft.update(readmes=readmes) == []  # up to date now


def test_a_readme_without_a_block_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    good = tmp_path / "good.md"
    good.write_text(
        "".join(f"{ft.start_marker(b)}\nold\n{ft.end_marker(b)}\n" for b in ft.BLOCKS),
        encoding="utf-8",
    )
    bad = tmp_path / "bad.md"
    bad.write_text(f"{ft.start_marker('micro')}\n{ft.end_marker('micro')}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.md: no <!-- assists:macro:start -->"):
        ft.update(readmes={"en": good, "zh": bad})
    assert "old" in good.read_text(encoding="utf-8")


def test_the_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from copilot.main import main

    seen: list[bool] = []
    monkeypatch.setattr(ft, "update", lambda check=False: seen.append(check) or [])
    assert main(["docs", "--check"]) == 0 and seen == [True]
    assert "up to date" in capsys.readouterr().out
    monkeypatch.setattr(ft, "update", lambda check=False: ["README.md"])
    assert main(["docs", "--check"]) == 1
    assert "uv run copilot docs" in capsys.readouterr().out
    assert main(["docs"]) == 0
