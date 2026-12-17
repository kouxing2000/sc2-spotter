"""`copilot suite lean --changed` (scenarios/changed.py, config/changed.yaml; Steven,
2026-12-14: "做吧"): every file and config key is mapped, so a new one cannot slip through, and
the pick follows the rules: docs only runs nothing, one feature its items and the smoke set, the
core or an unmapped file the full lean."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from copilot.config import REPO_ROOT, safe_load
from copilot.main import main
from scenarios import changed as ch
from scenarios.suite import Item, Suite, load_suites
from tests.test_suite_covers import FEATURES, TAGS, code_ids


@pytest.fixture(scope="module")
def ctx() -> ch.Context:
    return ch.context(load_suites(), ch.load_rules())


def pick(ctx: ch.Context, *changes: ch.Change) -> ch.Selection:
    return ch.select(list(changes), ctx)


def change(path: str, old: str | None, new: str | None) -> ch.Change:
    return ch.Change(path, old, new, (old is not None, new is not None))


def tracked() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("no git")
    done = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=False
    )
    if done.returncode != 0:
        pytest.skip("not a git checkout")
    return [p for p in done.stdout.decode("utf-8").split("\0") if p]


def key_paths(data: Any, prefix: str = "") -> list[str]:
    if not isinstance(data, dict):
        return [prefix] if prefix else []
    out = [prefix] if prefix else []
    for key, value in data.items():
        out += key_paths(value, f"{prefix}.{key}" if prefix else str(key))
    return out


# --------------------------------------------------------------------- nothing slips through


def test_every_tracked_file_is_matched_by_a_rule(ctx: ch.Context) -> None:
    files = tracked()
    assert any(f.startswith("copilot/") for f in files) and "config/default.yaml" in files
    missing = [f for f in files if ch.first_match(ctx.rules.paths, f, ctx.known) is None]
    assert not missing, (
        f"no rule in config/changed.yaml `paths` for {missing}: add one (docs, unit, core, an "
        "id...) so `copilot suite lean --changed` knows what a change to it can affect"
    )


def test_a_helper_mapped_by_import_is_a_module(ctx: ch.Context) -> None:
    wrong = []
    for f in tracked():
        hit = ch.first_match(ctx.rules.paths, f, ctx.known)
        if hit and "by-import" in hit[1] and ch.module_of(f) is None:
            wrong.append(f)
        if hit and {"by-model", "by-symbol"} & set(hit[1]) and not f.endswith(".py"):
            wrong.append(f)
        if hit and any(t.startswith("by-section") for t in hit[1]) and not f.endswith(".yaml"):
            wrong.append(f)
    assert not wrong


def test_every_config_key_is_matched_by_a_section_rule(ctx: ch.Context) -> None:
    keys = key_paths(safe_load((REPO_ROOT / "config" / "default.yaml").read_text("utf-8")))
    for race in ("terran", "protoss", "zerg"):
        data = safe_load((REPO_ROOT / "config" / "races" / f"{race}.yaml").read_text("utf-8"))
        keys += [f"races.{k}" for k in key_paths(data)]
    keys += [p for _, paths in ch.model_paths() for p in paths if p]  # the models' sections too
    assert "macro.auto_repair.repairers_max" in keys and "races.auto_yamato" in keys
    missing = sorted({k for k in keys if ch.first_match(ctx.rules.sections, k, ctx.known) is None})
    assert not missing, f"no `sections` rule in config/changed.yaml for {missing}"


def test_every_target_named_is_real(ctx: ch.Context) -> None:
    real = ch.Known(frozenset(code_ids() | set(FEATURES) | set(TAGS)), ctx.known.scenarios)
    rules = [*ctx.rules.paths, *ctx.rules.sections]
    rules += [r for rs in ctx.rules.symbols.values() for r in rs]
    wrong = [
        f"{r.pattern}: {t}" for r in rules for t in r.targets if "{" not in t and not real.valid(t)
    ]
    assert not wrong, f"config/changed.yaml names what is no id, feature, tag or keyword: {wrong}"
    assert set(ctx.rules.symbols) <= {
        f for f in tracked() if (h := ch.first_match(ctx.rules.paths, f)) and "by-symbol" in h[1]
    }


def test_the_smoke_set_is_small_and_starts_games(ctx: ch.Context) -> None:
    smoke = ctx.rules.smoke
    assert 2 <= len(smoke) <= 4
    items = {i.name: i for i in ctx.pool}
    assert all(items[n].args[0] in ("scenario", "simtest", "autotest") for n in smoke)
    assert {items[n].args[0] for n in smoke} >= {"simtest", "autotest"}


# --------------------------------------------------------------------- the selection rules


def test_docs_only_run_nothing(ctx: ch.Context) -> None:
    picked = pick(ctx, change("docs/progress.md", "", ""), change("README.md", "", ""))
    assert not picked.full and not picked.why
    streams, lines = ch.plan(picked, load_suites(), ch.Walls())
    assert streams == [] and "nothing to run" in lines[-1]


def test_unit_tests_only_run_nothing(ctx: ch.Context) -> None:
    picked = pick(ctx, change("tests/test_macro.py", "x = 1\n", "x = 2\n"))
    assert not picked.full and not picked.why


def test_one_feature_runs_its_lean_items_and_the_smoke_set(ctx: ch.Context) -> None:
    picked = pick(ctx, change("copilot/macro/auto_repair.py", "x = 1\n", "x = 2\n"))
    assert not picked.full
    covering = {i.name for i in ctx.pool if i.name in ctx.lean and "auto_repair" in i.covers}
    assert {"terran_repair", "cocontrol", "macro"} <= covering
    assert set(picked.why) == covering | {"terran_repair"} | set(ctx.rules.smoke)
    assert picked.why["logcheck"] == ["smoke"]
    assert picked.why["terran_repair"] == ["auto_repair (copilot/macro/auto_repair.py)"]


def test_the_core_runs_the_full_lean(ctx: ch.Context) -> None:
    picked = pick(
        ctx,
        change("copilot/macro/auto_repair.py", "x = 1\n", "x = 2\n"),
        change("copilot/bot.py", "a = 1\n", "a = 2\n"),
    )
    assert picked.full == ["copilot/bot.py"]
    streams, lines = ch.plan(picked, load_suites(), ch.Walls())
    lean = load_suites()["lean"].streams
    assert len(streams) == len(lean) and "the full lean" in lines[0]
    assert sorted(i.name for s in streams for i in s) == sorted(i.name for s in lean for i in s)


def test_a_file_no_rule_maps_runs_the_full_lean_and_is_named(ctx: ch.Context) -> None:
    picked = pick(ctx, change("tools/new_script.py", None, "x = 1\n"), change("docs/a.md", "", ""))
    assert picked.full == ["tools/new_script.py (no rule)"]
    assert "fail safe" in ch.summary(picked.mapped[0])


def test_comments_and_docstrings_only_run_nothing(ctx: ch.Context) -> None:
    old = "def f():\n    return 1  # one\n"
    new = '"""A module."""\n\n\ndef f():\n    """It."""\n    # two\n    return 1\n'
    picked = pick(ctx, change("copilot/bot.py", old, new))
    assert not picked.full and not picked.why
    assert picked.mapped[0].note.startswith("comments or docstrings only")
    yaml_old, yaml_new = "lease:\n  max_concurrent: 4\n", "lease:\n  # why\n  max_concurrent: 4\n"
    assert not pick(ctx, change("config/default.yaml", yaml_old, yaml_new)).full


def test_default_yaml_maps_by_section(ctx: ch.Context) -> None:
    old = "behaviors:\n  kite:\n    enabled: true\n    margin: 1.0\nlease:\n  cooldown_s: 1\n"
    kite = pick(ctx, change("config/default.yaml", old, old.replace("1.0", "1.5")))
    assert not kite.full and "kite_amove" in kite.why and "air_micro" in kite.why
    assert "macro" not in kite.why
    lease = pick(
        ctx, change("config/default.yaml", old, old.replace("cooldown_s: 1", "cooldown_s: 2"))
    )
    assert lease.full == ["config/default.yaml (lease.cooldown_s)"]
    unknown = pick(ctx, change("config/default.yaml", old, old + "brand_new: {a: 1}\n"))
    assert unknown.full == ["config/default.yaml (brand_new (no section rule))"]


def test_a_race_yaml_maps_by_section_as_races(ctx: ch.Context) -> None:
    old = "auto_yamato:\n  mode: auto\nlease: { macro_max_concurrent: 6 }\n"
    yamato = pick(ctx, change("config/races/terran.yaml", old, old.replace("auto\n", "remind\n")))
    assert not yamato.full and "terran_yamato" in yamato.why
    lease = pick(ctx, change("config/races/terran.yaml", old, old.replace("6", "4")))
    assert lease.full == ["config/races/terran.yaml (races.lease.macro_max_concurrent)"]


def test_config_py_maps_a_models_field_by_its_section(ctx: ch.Context) -> None:
    old = "class AutoRepairConfig(MacroBehaviorConfig):\n    repairers_max: int = 1\n"
    field = pick(ctx, change("copilot/config.py", old, old.replace("1", "4")))
    assert not field.full and "terran_repair" in field.why
    loader = "def load_config():\n    return 1\n"
    other = pick(ctx, change("copilot/config.py", loader, loader.replace("1", "2")))
    assert other.full == ["copilot/config.py (load_config)"]
    assert ch.model_keys("copilot.config", "AutoRepairConfig.repairers_max") == {
        "macro.auto_repair.repairers_max"
    }
    # a base class: every model built on it
    assert len(ch.model_keys("copilot.config", "MacroBehaviorConfig") or ()) > 5
    # a field of Config itself: its top-level key, no leading dot
    assert ch.model_keys("copilot.config", "Config.game") == {"game"}


def test_scenarios_init_maps_by_entry(ctx: ch.Context) -> None:
    old = 'SCENARIOS = {"storm": ("scenarios.storm", "a"), "macro": ("scenarios.macro", "m")}\n'
    picked = pick(ctx, change("scenarios/__init__.py", old, old.replace('"a"', '"b"')))
    assert not picked.full and "storm" in picked.why and "macro" not in picked.why
    listed = pick(ctx, change("scenarios/__init__.py", "YOU = 1\n", "YOU = 2\n"))
    assert not listed.full and not listed.why


def test_a_scenario_rig_runs_the_items_whose_scenarios_import_it(ctx: ch.Context) -> None:
    picked = pick(ctx, change("scenarios/terran_rig.py", "x = 1\n", "x = 2\n"))
    assert not picked.full
    assert {"terran_mule", "terran_yamato", "terran_repair", "terran_deploy"} <= set(picked.why)
    assert "storm" not in picked.why
    alone = pick(ctx, change("scenarios/terran_repair.py", "x = 1\n", "x = 2\n"))
    assert set(alone.why) == {"terran_repair", *ctx.rules.smoke}  # in no group


def test_a_core_importer_makes_a_helper_core(ctx: ch.Context) -> None:
    targets = ch.by_import("copilot/micro/air.py", ctx, set())
    assert {t for t, _ in targets} == {
        "air_focus",
        "armed_first",
        "auto_join",
        "kite",
        "low_hp_retreat",
        "effect_dodge",
        "march",  # its void rays and carriers: armed by weapon_ranges (deviation 356)
    }
    graph_paths, importers = ch.import_graph()
    assert "copilot.bot" in importers["copilot.macro.placement"]  # why placement is mapped
    assert graph_paths["copilot.micro.air"] == "copilot/micro/air.py"


def test_suites_yaml_runs_the_items_added_or_changed(ctx: ch.Context) -> None:
    text = (REPO_ROOT / "config" / "suites.yaml").read_text(encoding="utf-8")
    new = text.replace("- coach: scenario coach\n", "- coach: scenario coach --trials 2\n", 1)
    assert new != text
    picked = pick(ctx, change("config/suites.yaml", text, new))
    assert set(picked.why) == {"coach", *ctx.rules.smoke}
    nightly_only = text.replace("- gas: scenario gas\n", "- gas: scenario gas --trials 2\n", 1)
    assert not pick(ctx, change("config/suites.yaml", text, nightly_only)).why


def test_a_sub_feature_no_lean_item_names_runs_its_ids_items(ctx: ch.Context) -> None:
    hits = {i.name for i in ch.items_for("air_focus.kite_too", ctx)}
    assert hits == {i.name for i in ch.items_for("air_focus", ctx)} and "air_focus" in hits
    assert [i.name for i in ch.items_for("coach.build_skip", ctx)] == ["spend"]  # named
    assert ch.items_for("army_group", ctx) == []


# --------------------------------------------------------------------- the run's shape


def test_a_group_plays_whole_when_one_part_is_picked(ctx: ch.Context) -> None:
    # t-arena with join and kite_amove alone failed kite_amove (a trial timed out), the whole
    # group passed: a part's game depends on the parts before it (scenarios/changed.py)
    picked = pick(ctx, change("scenarios/kite_amove.py", "x = 1\n", "x = 2\n"))
    assert {"lowhp", "join", "kite_amove", "fire_back", "storm", "air_dodge"} <= set(picked.why)
    assert picked.why["storm"] == ["in t-arena's game (a group plays whole)"]
    runs = ch.commands(load_suites()[ch.POOL], set(picked.why))
    t_arena = ["lowhp", "join", "kite_amove", "fire_back", "storm", "air_dodge"]
    assert t_arena in [[i.name for i in r] for r in runs]


def test_the_commands_spread_longest_first() -> None:
    def item(name: str, group: str = "") -> Item:
        return Item(name, ("scenario", name), (), group)

    walls = ch.Walls(items={"a": 100, "b": 60, "c": 50, "p": 5, "q": 5}, groups={"g": 30})
    runs = [[item("c")], [item("a")], [item("p", "g"), item("q", "g")], [item("b")]]
    lanes = ch.spread(runs, walls)
    assert [i.name for i in lanes[0]] == ["a", "p", "q"]  # a 100, then g 40
    assert [i.name for i in lanes[1]] == ["b", "c"]  # 10 later: b 60, c 50
    assert ch.wall_s(lanes, walls) == 140.0  # 100 + 40; the other 10 + 60 + 50


def test_a_suite_runs_evened_and_one_stream_as_written() -> None:
    def item(name: str) -> Item:
        return Item(name, ("scenario", name))

    walls = ch.Walls(items={"a": 10, "b": 20, "c": 100, "d": 30})
    two = Suite("t", "", [[item("a"), item("b"), item("c")], [item("d")]])
    assert [[i.name for i in s] for s in ch.evened(two, walls)] == [["c"], ["d", "b", "a"]]
    assert [[i.name for i in s] for s in ch.evened(two, walls, {"a", "d"})] == [["d"], ["a"]]
    one = Suite("t", "", [[item("a"), item("c")]])
    assert [[i.name for i in s] for s in ch.evened(one, walls)] == [["a", "c"]]


def test_the_wall_times_come_from_the_newest_passing_runs(tmp_path: Path) -> None:
    def write(name: str, rows: list[dict[str, Any]]) -> None:
        (tmp_path / name).mkdir()
        (tmp_path / name / "summary.json").write_text(json.dumps({"items": rows}), "utf-8")

    write("suite-lean-20261201-100000", [{"name": "a", "verdict": "PASS", "wall_s": 9.0}])
    write(
        "suite-lean-20261202-100000",
        [
            {"name": "a", "verdict": "FAIL", "wall_s": 1.0},
            {"name": "g", "verdict": "PASS", "wall_s": 40.0, "parts": 2},
            {"name": "p", "verdict": "PASS", "wall_s": 4.0, "group": "g"},
            {"name": "q", "verdict": "PASS", "wall_s": 6.0, "group": "g"},
        ],
    )
    walls = ch.load_walls([tmp_path])
    assert walls.items == {"a": 9.0, "p": 4.0, "q": 6.0} and walls.groups == {"g": 30.0}


def test_refs_and_ranges() -> None:
    assert ch.parse_ref("") == ("tree", "master", "")
    assert ch.parse_ref("origin/master") == ("tree", "origin/master", "")
    assert ch.parse_ref("a03e504^!") == ("one", "a03e504", "")
    assert ch.parse_ref("A..B") == ("range", "A", "B")
    assert ch.parse_ref("A..") == ("range", "A", "HEAD")
    assert ch.parse_ref("A...B") == ("merge", "A", "B")
    calls: list[tuple[str, ...]] = []

    def run(*args: str) -> str:
        calls.append(args)
        if args[0] == "merge-base":
            return "base0000\n"
        return {"HEAD^{commit}": "head0000\n"}.get(args[-1], args[-1].split("^")[0] + "0\n")

    tree = ch.resolve("", run)
    assert tree.base == "base0000" and tree.head is None and "working tree" in tree.label
    one = ch.resolve("c1^!", run)
    assert (one.base, one.head) == ("c100", "c10")  # the fake: a parent is its name + 0
    assert any(a[-1] == "c10^^{commit}" for a in calls)


def test_the_command_line_refuses_what_does_not_fit(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["suite", "lean", "--changed", "--only", "coach"]) == 2
    assert main(["suite", "nightly", "--changed"]) == 2
    assert main(["suite", "lean", "--dry-run"]) == 2
    assert "--changed" in capsys.readouterr().err


def test_integrate_passes_its_base_to_changed() -> None:
    from scenarios.integrate import suite_check

    check = suite_check("lean", None, "py", changed="0123456789abcdef")
    assert check.argv[-2:] == ("--changed", "0123456789abcdef")
    assert check.name == "suite lean --changed 0123456"
    assert "--changed" not in suite_check("lean", None, "py").argv
