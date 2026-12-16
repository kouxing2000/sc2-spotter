"""The feature tables of README.md and README.zh.md, made from the code (Steven, 2026-12-01:
"Readme 里面怎么没有一个我们支持的所有开关列表和功能列表？相当于这些才是最吸引人的。").

Every assist of copilot.assists.catalog, in the four blocks the READMEs show:

  micro    the micro behaviors (on / off), and the scout key's choices (scout_after, scout_key)
  macro    the auto-macro behaviors (off / remind / auto): the shared ones, then each race's own
  coach    the coach and its rules switched on their own (on / off)
  groups   auto grouping, production buildings grouping and the three group numbers

The names, chat words, defaults and races are the catalog's (the code and config/default.yaml
with the races' files); the one-line descriptions are docs/assists.yaml's, in English and
Chinese. In each README a block sits between `<!-- assists:<block>:start -->` and
`<!-- assists:<block>:end -->`; everything else in the README is written by hand.

  uv run copilot docs           rewrite the blocks in both READMEs
  uv run copilot docs --check   only say which README is out of date (exit 1)

tests/test_feature_tables.py fails when a README differs from what this makes, or an assist has
no description: a new switch missing from the README names itself.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from copilot.assists import (
    CHOICE,
    COACH_CHOICE_IDS,
    GENERAL,
    MACRO,
    MICRO,
    MODED_GENERAL_IDS,
    NUMBER,
    Assist,
    Catalog,
    catalog,
)
from copilot.config import RACE_NAMES, RANDOM, REPO_ROOT, load_config, safe_load
from copilot.control.switches import COACH_SWITCHES

DESCRIPTIONS = REPO_ROOT / "docs" / "assists.yaml"
READMES = {"en": REPO_ROOT / "README.md", "zh": REPO_ROOT / "README.zh.md"}
BLOCKS = ("micro", "macro", "coach", "groups")
LANGUAGES = ("en", "zh")
SHARED = "shared"  # the macro block's table of the assists every race has

# The tables' own words, by language
WORDS: dict[str, dict[str, str]] = {
    "en": {
        "name": "Name",
        "does": "What it does",
        "chat": "Chat",
        "default": "Default",
        SHARED: "All races",
        "terran": "Terran",
        "protoss": "Protoss",
        "zerg": "Zerg",
        "no_word": "before the game",  # no chat word: set in the start window or --assist only
        "only": " ({races} only.)",
        "races_sep": ", ",
        "values": " One of {values}.",
        "values_sep": ", ",
    },
    "zh": {
        "name": "名称",
        "does": "作用",
        "chat": "聊天命令",
        "default": "默认",
        SHARED: "三个种族都有",
        "terran": "人族",
        "protoss": "神族",
        "zerg": "虫族",
        "no_word": "只能开局前设",
        "only": "（只有{races}。）",
        "races_sep": "、",
        "values": "可选 {values}。",
        "values_sep": "、",
    },
}


def start_marker(block: str) -> str:
    return f"<!-- assists:{block}:start -->"


def end_marker(block: str) -> str:
    return f"<!-- assists:{block}:end -->"


def load_descriptions(path: Path = DESCRIPTIONS) -> dict[str, dict[str, str]]:
    """docs/assists.yaml: {assist id: {language: its one line}}."""
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return {str(k): {str(lang): str(text) for lang, text in v.items()} for k, v in data.items()}


def missing_descriptions(cat: Catalog, descriptions: Mapping[str, Mapping[str, str]]) -> list[str]:
    """`id (language)` for each assist without a line in a language; ids the catalog lacks."""
    out = [
        f"{a.id} ({lang})"
        for a in cat.assists
        for lang in LANGUAGES
        if not descriptions.get(a.id, {}).get(lang, "").strip()
    ]
    known = {a.id for a in cat.assists}
    out += [f"{i} (no such assist)" for i in descriptions if i not in known]
    return out


def block_of(assist: Assist) -> str:
    if assist.id in COACH_CHOICE_IDS:  # how much the Computer gets: beside reinforce
        return "coach"
    if assist.kind in (MICRO, CHOICE):  # the other CHOICEs: one-key scouting's
        return "micro"
    if assist.id in MODED_GENERAL_IDS:  # the Computer's reinforcements: with the coach
        return "coach"
    if assist.kind == MACRO:
        return "macro"
    if assist.kind == GENERAL and (assist.id == "coach" or assist.id in COACH_SWITCHES):
        return "coach"
    return "groups"  # auto_group, auto_group_buildings and the NUMBERs


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _name(assist: Assist) -> str:
    """The voice's name; a shared one the races name apart: each, "Auto pylons / ..."."""
    distinct: list[str] = []
    for race in assist.races:
        name = assist.names.get(race, "")
        if name and name not in distinct:
            distinct.append(name)
    return " / ".join(distinct) if len(distinct) > 1 else assist.name(RANDOM)


def _default(assist: Assist, language: str) -> str:
    """`auto`; races that start otherwise after it: `auto` (Zerg `remind`)."""
    words = WORDS[language]
    values = {race: assist.default(race) for race in assist.races}
    common = Counter(values.values()).most_common(1)[0][0] if values else assist.base
    others = [f"{words[r]} `{v}`" for r, v in values.items() if v != common]
    return f"`{common}`" + (f" ({', '.join(others)})" if others else "")


def _row(
    assist: Assist, block: str, language: str, descriptions: Mapping[str, Mapping[str, str]]
) -> str:
    words = WORDS[language]
    does = descriptions.get(assist.id, {}).get(language, "").strip()
    if block != "macro" and not assist.shared:  # the macro block has a table per race
        races = words["races_sep"].join(words[r] for r in RACE_NAMES if r in assist.races)
        does += words["only"].format(races=races)
    if assist.kind in (NUMBER, CHOICE):
        values = words["values_sep"].join(f"`{v}`" for v in assist.takes().split("|"))
        does += words["values"].format(values=values)
    chat = f"`!{assist.word}`" if assist.word else words["no_word"]
    cells = (f"{_name(assist)} (`{assist.id}`)", does, chat, _default(assist, language))
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _table(
    assists: list[Assist], block: str, language: str, descriptions: Mapping[str, Mapping[str, str]]
) -> str:
    words = WORDS[language]
    head = (words["name"], words["does"], words["chat"], words["default"])
    lines = ["| " + " | ".join(head) + " |", "| --- | --- | --- | --- |"]
    lines += [_row(a, block, language, descriptions) for a in assists]
    return "\n".join(lines)


def render_block(
    block: str,
    cat: Catalog,
    language: str,
    descriptions: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """One block's markdown (no markers): one table; the macro block one per race group."""
    descriptions = load_descriptions() if descriptions is None else descriptions
    mine = [a for a in cat.assists if block_of(a) == block]
    if block != "macro":
        return _table(mine, block, language, descriptions)
    groups = [(SHARED, [a for a in mine if a.shared])]
    groups += [(race, [a for a in mine if not a.shared and race in a.races]) for race in RACE_NAMES]
    parts = [
        f"**{WORDS[language][label]}**\n\n{_table(assists, block, language, descriptions)}"
        for label, assists in groups
        if assists
    ]
    return "\n\n".join(parts)


def render(
    language: str, descriptions: Mapping[str, Mapping[str, str]] | None = None
) -> dict[str, str]:
    """Every block in `language`, from the shipped config: {block: markdown}."""
    descriptions = load_descriptions() if descriptions is None else descriptions
    cat = catalog(load_config(), language=language)
    return {block: render_block(block, cat, language, descriptions) for block in BLOCKS}


def blocks_in(text: str) -> dict[str, str]:
    """The blocks a README has now: {block: what is between its markers, stripped}."""
    out: dict[str, str] = {}
    for block in BLOCKS:
        pattern = re.escape(start_marker(block)) + r"(.*?)" + re.escape(end_marker(block))
        found = re.search(pattern, text, flags=re.DOTALL)
        if found is not None:
            out[block] = found.group(1).strip()
    return out


def replace_blocks(text: str, blocks: Mapping[str, str]) -> str:
    """`text` with each block between its markers replaced (a blank line on each side). A block
    whose markers are missing: ValueError, naming them."""
    for block, body in blocks.items():
        pattern = re.escape(start_marker(block)) + r".*?" + re.escape(end_marker(block))
        found = re.search(pattern, text, flags=re.DOTALL)
        if found is None:
            raise ValueError(f"no {start_marker(block)} ... {end_marker(block)}")
        new = f"{start_marker(block)}\n\n{body}\n\n{end_marker(block)}"
        text = text[: found.start()] + new + text[found.end() :]
    return text


def update(check: bool = False, readmes: Mapping[str, Path] = READMES) -> list[str]:
    """Rewrite the blocks of each README (check: only compare). The READMEs that were (or with
    check, are) out of date. Each file keeps its line endings; a README without a block's
    markers: ValueError before any file is written."""
    todo: list[tuple[Path, str, str]] = []  # path, its new text, its line ending
    for language, path in readmes.items():
        with path.open(encoding="utf-8", newline="") as f:
            raw = f.read()
        text = raw.replace("\r\n", "\n")
        try:
            new = replace_blocks(text, render(language))
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from None
        if new != text:
            todo.append((path, new, "\r\n" if "\r\n" in raw else "\n"))
    if not check:
        for path, new, newline in todo:
            with path.open("w", encoding="utf-8", newline=newline) as f:
                f.write(new)
    return [path.name for path, _, _ in todo]


def main(check: bool = False) -> int:
    """`copilot docs [--check]`."""
    problems = missing_descriptions(catalog(load_config()), load_descriptions())
    if problems:
        print(f"no description in {DESCRIPTIONS.name} for: {', '.join(problems)}")
        return 1
    try:
        stale = update(check=check)
    except ValueError as e:
        print(f"cannot update the feature tables: {e}")
        return 1
    names = ", ".join(p.name for p in READMES.values())
    if not stale:
        print(f"{names}: the feature tables are up to date")
        return 0
    if check:
        print(f"out of date: {', '.join(stale)}; run: uv run copilot docs")
        return 1
    print(f"rewrote the feature tables in {', '.join(stale)}")
    return 0
