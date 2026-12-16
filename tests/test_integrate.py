"""`copilot integrate` (scenarios/integrate.py; docs/agent-harness.md #2) on a throwaway git repo
in tmp_path: a clean merge, a conflict, --apply, a tree mismatch. The checks are tiny Python
commands, never ruff/pytest/the suite, so nothing here starts SC2."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scenarios.integrate import (
    CHECK_TIMEOUT_S,
    Check,
    apply_merges,
    default_checks,
    integrate,
    suite_check,
    table,
    tree_of,
)

OK = [Check("ruff", (sys.executable, "-c", "print('all fine')"))]
FAIL = [
    Check("pytest", (sys.executable, "-c", "import sys; print('1 failed: test_x'); sys.exit(1)"))
]


def g(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(repo: Path, branch: str, files: dict[str, str], from_: str = "next") -> None:
    g(repo, "checkout", "-q", "-b", branch, from_)
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", f"{branch}: {', '.join(files)}")
    g(repo, "checkout", "-q", "next")


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Built once (about 25 git calls, 3-4 s on Windows); each test gets a copy (`repo`)."""
    r = tmp_path_factory.mktemp("template") / "repo"
    r.mkdir()
    g(r, "init", "-q", "-b", "next")
    for key, value in (
        ("user.name", "test"),
        ("user.email", "test@example.invalid"),
        ("core.autocrlf", "false"),
    ):
        g(r, "config", key, value)
    (r / ".gitattributes").write_text("docs/progress.md merge=union\n", encoding="utf-8")
    (r / "docs").mkdir()
    (r / "docs" / "progress.md").write_text("# progress\n", encoding="utf-8")
    (r / "base.txt").write_text("base\n", encoding="utf-8")
    g(r, "add", "-A")
    g(r, "commit", "-q", "-m", "base")
    progress = "# progress\n"
    commit(r, "a", {"a.txt": "a\n", "docs/progress.md": progress + "## a\n"})
    commit(r, "b", {"b.txt": "b\n", "docs/progress.md": progress + "## b\n"})
    commit(r, "clash", {"base.txt": "clash\n"})
    commit(r, "edit", {"base.txt": "edit\n"})
    return r


@pytest.fixture
def repo(template: Path, tmp_path: Path) -> Path:
    """A fresh copy of the template repo: next, and branches a, b (both add to progress.md),
    clash and edit (both change base.txt)."""
    return Path(shutil.copytree(template, tmp_path / "repo"))


def run(repo: Path, tmp_path: Path, branches: list[str], **kw: object):  # type: ignore[no-untyped-def]
    kw.setdefault("checks", OK)
    return integrate(
        branches,
        "next",
        repo=repo,
        temp_root=tmp_path / "temp",
        logs_root=tmp_path / "logs",
        **kw,  # type: ignore[arg-type]
    )


def test_apply_makes_the_same_merges_here_and_the_tree_is_the_tested_one(
    repo: Path, tmp_path: Path
) -> None:
    head = g(repo, "rev-parse", "HEAD")
    report = run(repo, tmp_path, ["a", "b"], apply=True)
    assert report.ok and report.applied
    log = g(repo, "log", "--format=%s", f"{head}..HEAD", "--first-parent")
    assert log.splitlines() == ["Merge b into next", "Merge a into next"]
    assert tree_of(repo) == report.tree
    progress = (repo / "docs" / "progress.md").read_text(encoding="utf-8")
    assert "## a" in progress and "## b" in progress  # merge=union kept both sides
    assert g(repo, "rev-list", "--count", "--merges", f"{head}..HEAD") == "2"  # --no-ff


def test_keep_leaves_the_worktree_and_still_passes(repo: Path, tmp_path: Path) -> None:
    """--keep: cleanup is "left", and every check green is still a pass (`run` exits 0 on
    report.ok); the 2026-11-26 run returned 1 with all of them ok."""
    report = run(repo, tmp_path, ["a", "b"], keep=True)
    assert report.steps[-1].name == "cleanup" and report.steps[-1].result == "left"
    assert report.ok and Path(report.worktree).exists()
    g(repo, "worktree", "remove", "--force", report.worktree)
    # a failed check with --keep still fails: test_a_failing_check_is_not_applied


def test_a_conflict_stops_names_the_files_and_leaves_the_worktree(
    repo: Path, tmp_path: Path
) -> None:
    head = g(repo, "rev-parse", "HEAD")
    report = run(repo, tmp_path, ["clash", "edit"], apply=True)
    merge = report.steps[0]
    assert merge.result == "conflict" and "base.txt" in merge.detail and not report.ok
    assert [s.name for s in report.steps] == ["merge", "cleanup"]  # no checks, no apply
    assert Path(report.worktree).exists()  # left for a look
    assert g(repo, "rev-parse", "HEAD") == head
    g(repo, "worktree", "remove", "--force", report.worktree)


def test_a_failing_check_is_not_applied(repo: Path, tmp_path: Path) -> None:
    """With --keep too: the worktree left, and a failed check still fails."""
    head = g(repo, "rev-parse", "HEAD")
    report = run(repo, tmp_path, ["a"], checks=FAIL, apply=True, keep=True)
    assert not report.ok and not report.applied
    assert [(s.name, s.result) for s in report.steps[1:]] == [
        ("pytest", "FAIL"),
        ("apply", "skipped"),
        ("cleanup", "left"),
    ]
    assert "1 failed: test_x" in Path(report.steps[1].log).read_text(encoding="utf-8")
    assert g(repo, "rev-parse", "HEAD") == head
    g(repo, "worktree", "remove", "--force", report.worktree)


def test_a_check_past_its_deadline_is_a_timeout_and_not_applied(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check's deadline reaches run_until, and its None (killed past it) is a TIMEOUT that
    is not applied. The kill itself, a real process and what it started:
    tests/test_processes.py."""
    import scenarios.integrate as integrate_module

    deadlines: list[float | None] = []

    def past_its_deadline(argv: object, *, timeout_s: float | None, out: Any, **_: object) -> None:
        deadlines.append(timeout_s)
        out.write("running\n")
        return None

    monkeypatch.setattr(integrate_module, "run_until", past_its_deadline)
    sleeps = (sys.executable, "-c", "import time; time.sleep(60)")
    head = g(repo, "rev-parse", "HEAD")
    report = run(repo, tmp_path, ["a"], checks=[Check("pytest", sleeps, timeout_s=1.0)], apply=True)
    step = report.steps[1]
    assert (step.name, step.result) == ("pytest", "TIMEOUT") and deadlines == [1.0]
    assert not report.ok and report.steps[2].result == "skipped"  # not applied
    log = Path(step.log).read_text(encoding="utf-8")
    assert "running" in log and "TIMEOUT: past 1.0 s" in log
    assert g(repo, "rev-parse", "HEAD") == head


def test_each_check_has_a_deadline_and_pytest_names_its_slowest() -> None:
    checks = {c.name: c for c in default_checks("py")}
    assert all(c.timeout_s == CHECK_TIMEOUT_S == 180.0 for c in checks.values())
    assert "--durations=15" in checks["pytest"].argv
    assert suite_check("lean", None, "py").timeout_s is None  # each item has its own (suite.py)


def test_apply_is_refused_off_the_base_or_with_changes(repo: Path, tmp_path: Path) -> None:
    log = tmp_path / "apply.log"
    g(repo, "checkout", "-q", "a")
    step = apply_merges(repo, "next", ["b"], "0" * 40, log)
    assert step.result == "refused" and "'a'" in step.detail
    g(repo, "checkout", "-q", "next")
    (repo / "base.txt").write_text("changed\n", encoding="utf-8")
    step = apply_merges(repo, "next", ["b"], "0" * 40, log)
    assert step.result == "refused" and "changes" in step.detail


def test_a_tree_that_is_not_the_tested_one_is_undone(repo: Path, tmp_path: Path) -> None:
    """A branch moved between the test and the apply: only this command's commits go."""
    head = g(repo, "rev-parse", "HEAD")
    step = apply_merges(repo, "next", ["a", "b"], "0" * 40, tmp_path / "apply.log")
    assert step.result == "mismatch" and "undone" in step.detail
    assert g(repo, "rev-parse", "HEAD") == head and not g(repo, "status", "--porcelain")


def test_a_conflict_while_applying_is_undone(repo: Path, tmp_path: Path) -> None:
    head = g(repo, "rev-parse", "HEAD")
    step = apply_merges(repo, "next", ["clash", "edit"], "0" * 40, tmp_path / "apply.log")
    assert step.result == "conflict" and "base.txt" in step.detail
    assert g(repo, "rev-parse", "HEAD") == head and not g(repo, "status", "--porcelain")


def test_master_is_tested_on_never_applied_to_and_no_unknown_branches(
    repo: Path, tmp_path: Path
) -> None:
    """master is the default --base (try-all is gone, 2026-12-01): the trial only reads it, in
    the detached worktree (a clean merge checked there, then the worktree removed); --apply
    onto it is refused before anything runs."""
    g(repo, "branch", "master")
    master = g(repo, "rev-parse", "master")
    head = g(repo, "rev-parse", "HEAD")
    temp, logs = tmp_path / "temp", tmp_path / "logs"
    report = integrate(
        ["a"], "master", apply=True, repo=repo, checks=OK, temp_root=temp, logs_root=logs
    )
    assert report.steps[0].result == "refused" and "--apply onto master" in report.steps[0].detail
    assert not report.worktree and not report.applied
    # a clean merge: checked in a temporary worktree, then removed
    report = integrate(["a", "b"], "master", repo=repo, checks=OK, temp_root=temp, logs_root=logs)
    assert report.ok and len(report.tree) == 40 and not report.applied
    assert [s.name for s in report.steps] == ["merge", "ruff", "cleanup"]
    assert not Path(report.worktree).exists()  # removed at the end
    assert g(repo, "rev-parse", "master") == master  # merged in the worktree, not on master
    assert g(repo, "rev-parse", "HEAD") == head  # this checkout untouched without --apply
    ruff_log = Path(report.steps[1].log).read_text(encoding="utf-8")
    assert "all fine" in ruff_log and "exit 0" in ruff_log  # the whole output, kept
    assert "tested tree: " + report.tree in table(report)
    report = run(repo, tmp_path, ["a", "no-such-branch"])
    assert report.steps[0].result == "refused" and "no-such-branch" in report.steps[0].detail


def test_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    import scenarios.integrate as integrate_module
    from copilot.main import main

    seen: list[tuple[object, ...]] = []
    monkeypatch.setattr(integrate_module, "run", lambda *a: seen.append(a) or 0)
    assert main(["integrate", "x", "y", "--suite", "none", "--apply"]) == 0
    assert seen == [(["x", "y"], "master", "none", None, True, False, False)]  # default --base
    assert main(["integrate", "z", "--base", "next", "--only", "macro,kite_amove", "--keep"]) == 0
    assert seen[-1] == (["z"], "next", "lean", "macro,kite_amove", False, True, False)
    assert main(["integrate", "z", "--changed"]) == 0
    assert seen[-1] == (["z"], "master", "lean", None, False, False, True)
