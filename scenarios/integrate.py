"""`copilot integrate BRANCH [BRANCH ...]`: the merge loop the coordinator ran by hand all week,
as one command (docs/agent-harness.md #2; Steven, 2026-11-25: "Do 1, 2, 4, 6").

  1. a temporary worktree outside the repo (%TEMP%\\sc2-integrate-<time>), detached at --base
     (default master: the try-all branch is gone, work merges straight into master, 2026-12-01)
  2. the branches merged there in the order given (--no-ff, "Merge <branch> into <base>"); on a
     conflict it stops, prints the files and leaves the worktree for a look
  3. ruff, mypy and pytest there, each one's full output in its own log (never filtered), then
     `copilot suite lean` (or --suite nightly, or only --only items; --suite none: no games;
     --changed: only the lean items the merged branches can affect, scenarios/changed.py).
     Each has a deadline (Check.timeout_s; code audit, 2026-11-26): past it the command and
     every process it started are killed and the step is TIMEOUT. pytest gets 180 s (one
     test: at most 3 minutes) and prints its 15 slowest tests; the suite has no deadline of
     its own, each of its items has one (scenarios/suite.py)
  4. a table (step, result, time, log) and the tested tree's hash
  5. with --apply, only when everything passed: in this checkout (refused unless it is on --base
     and clean) the same merges, then the tree must be the tested one; if it is not, or a merge
     conflicts, the commits this command made are undone (HEAD as recorded before; nothing else).
     Never onto master (PROTECTED): refused before anything runs. The trial in the detached
     worktree only reads master; the merge into it stays a person's
  6. the temporary worktree removed (Windows may hold files: then it says so and goes on);
     the logs stay in runs/integrate-<time>/

It never pushes and never changes master. It lives in scenarios/ (the test rig): rule 5's
static check keeps subprocess out of copilot/. The checks run with this Python (the project's
venv) in the worktree: `python -m` puts the worktree first on sys.path, before the editable
install of this checkout, so its code is the one tested; a branch that adds a dependency fails
there until `uv sync`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT
from scenarios.processes import run_until

# Never changed by integrate: a --base to test on (the detached worktree only reads it), never
# one to --apply to (2026-12-01: master became the default --base when try-all went away)
PROTECTED = frozenset({"master", "main"})
# The deadline of each check (Steven: one test at most 3 minutes). Cold in a new worktree (the
# runs of 2026-11-26): ruff 1 s, mypy 70-80 s, pytest 70-80 s.
CHECK_TIMEOUT_S = 180.0
SLOWEST_TESTS = 15  # pytest --durations: which tests to make smaller when it nears the limit


@dataclass(frozen=True)
class Check:
    name: str
    argv: tuple[str, ...]
    timeout_s: float | None = CHECK_TIMEOUT_S  # None: no deadline of its own


def default_checks(python: str = sys.executable) -> list[Check]:
    """CLAUDE.md's commands (rule 8), with this Python."""
    pytest = (python, "-m", "pytest", "-p", "no:cacheprovider", "-rfE")
    return [
        Check("ruff", (python, "-m", "ruff", "check", ".")),
        Check("mypy", (python, "-m", "mypy", "copilot", "spikes", "scenarios")),
        Check("pytest", (*pytest, f"--durations={SLOWEST_TESTS}")),
    ]


def suite_check(
    suite: str, only: str | None, python: str = sys.executable, changed: str | None = None
) -> Check:
    """No deadline of its own: each item has one (scenarios/suite.py item_timeout_s).
    `changed`: the base commit, for `--changed` (only the lean items the merges can affect;
    scenarios/changed.py)."""
    argv = [python, "-m", "copilot.main", "suite", suite]
    if only:
        argv += ["--only", only]
    if changed:
        argv += ["--changed", changed]
    name = f"suite {suite}" + (f" --only {only}" if only else "")
    name += f" --changed {changed[:7]}" if changed else ""
    return Check(name, tuple(argv), timeout_s=None)


@dataclass
class Step:
    name: str
    result: str  # ok | FAIL | TIMEOUT | conflict | refused | skipped | mismatch | left
    seconds: float
    log: str = ""
    detail: str = ""


@dataclass
class Report:
    base: str
    branches: list[str]
    worktree: str = ""
    logs: str = ""
    tree: str = ""  # the tested tree's hash
    applied: bool = False
    steps: list[Step] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Every step passed. A worktree left behind (cleanup "left": --keep, or one Windows
        would not let go of) is no failed check: `integrate --keep` returned 1 with every
        check green (runs/integrate-20261126-002001). A conflict fails by its own step."""
        return all(s.result in ("ok", "skipped", "left") for s in self.steps)


class GitError(RuntimeError):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
        errors="replace", stdin=subprocess.DEVNULL, check=False,
    )  # fmt: skip
    if check and done.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {done.stderr.strip() or done.stdout.strip()}")
    return done


def tree_of(cwd: Path, rev: str = "HEAD") -> str:
    return git(cwd, "rev-parse", f"{rev}^{{tree}}").stdout.strip()


def conflicted(cwd: Path) -> list[str]:
    return git(cwd, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split()


def merge_all(cwd: Path, base: str, branches: Sequence[str], log: Path) -> tuple[bool, list[str]]:
    """The merges in order; (all merged, the conflicted files of the one that stopped)."""
    with log.open("a", encoding="utf-8") as out:
        for branch in branches:
            done = git(
                cwd, "merge", "--no-ff", "--no-edit", "-m", f"Merge {branch} into {base}",
                branch, check=False,
            )  # fmt: skip
            out.write(f"$ git merge --no-ff {branch}\n{done.stdout}{done.stderr}\n")
            if done.returncode != 0:
                files = conflicted(cwd)
                out.write(f"conflict in {files}\n")
                return False, files
    return True, []


def run_logged(check: Check, cwd: Path, log: Path) -> tuple[int | None, float]:
    """The command's whole output, stdout and stderr, in the log: never filtered. Its exit
    code; None when it ran past check.timeout_s and was killed (with what it started)."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("VIRTUAL_ENV", None)
    start = time.monotonic()
    with log.open("w", encoding="utf-8") as out:
        out.write(f"$ {' '.join(check.argv)}\n(in {cwd})\n\n")
        out.flush()
        code = run_until(check.argv, timeout_s=check.timeout_s, cwd=cwd, env=env, out=out)
        if code is None:
            out.write(f"\nTIMEOUT: past {check.timeout_s} s, killed\n")
        else:
            out.write(f"\nexit {code}\n")
    return code, round(time.monotonic() - start, 1)


def result_of(code: int | None) -> str:
    return "TIMEOUT" if code is None else "ok" if code == 0 else "FAIL"


def apply_merges(repo: Path, base: str, branches: Sequence[str], tested: str, log: Path) -> Step:
    """The same merges in this checkout; undone (to the HEAD recorded first) on a conflict or
    when the tree is not the tested one."""
    start = time.monotonic()

    def step(result: str, detail: str) -> Step:
        return Step("apply", result, round(time.monotonic() - start, 1), str(log), detail)

    current = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if current != base:
        return step("refused", f"this checkout is on {current!r}, not {base!r}")
    if git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return step("refused", "this checkout has changes (commit or stash them first)")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    merged, files = merge_all(repo, base, branches, log)
    if not merged:
        git(repo, "merge", "--abort", check=False)
        git(repo, "reset", "--hard", head)
        return step("conflict", f"conflict in {files}; undone to {head[:10]}")
    tree = tree_of(repo)
    if tree != tested:
        git(repo, "reset", "--hard", head)
        return step("mismatch", f"tree {tree[:10]} is not the tested {tested[:10]}; undone")
    return step("ok", f"{len(branches)} merges, HEAD {git(repo, 'rev-parse', 'HEAD').stdout[:10]}")


def remove_worktree(repo: Path, path: Path) -> str:
    """'' when gone; what stopped it otherwise (Windows may still hold a file)."""
    done = git(repo, "worktree", "remove", "--force", str(path), check=False)
    if done.returncode != 0 or path.exists():
        shutil.rmtree(path, ignore_errors=True)
        git(repo, "worktree", "prune", check=False)
        if path.exists():
            return (done.stderr or done.stdout).strip() or "files still held"
    return ""


def integrate(
    branches: Sequence[str],
    base: str = "master",
    *,
    suite: str = "lean",
    only: str | None = None,
    apply: bool = False,
    keep: bool = False,
    changed: bool = False,
    repo: Path = REPO_ROOT,
    checks: Sequence[Check] | None = None,
    temp_root: Path | None = None,
    logs_root: Path | None = None,
) -> Report:
    """See the module docstring. `checks` (tests): instead of ruff, mypy, pytest and the suite."""
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    report = Report(base, list(branches))
    logs = (logs_root or repo / "runs") / f"integrate-{stamp}"
    logs.mkdir(parents=True, exist_ok=True)
    report.logs = str(logs)
    merge_log = logs / "merge.log"
    if apply and base in PROTECTED:
        detail = f"--apply onto {base}: integrate never changes it; merge by hand once it passes"
        report.steps.append(Step("setup", "refused", 0.0, "", detail))
        return report
    for rev in (base, *branches):
        if git(
            repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False
        ).returncode:
            report.steps.append(Step("setup", "refused", 0.0, "", f"no branch or commit {rev!r}"))
            return report
    base_commit = git(repo, "rev-parse", f"{base}^{{commit}}").stdout.strip()
    path = (temp_root or Path(tempfile.gettempdir())) / f"sc2-integrate-{stamp}"
    start = time.monotonic()
    git(repo, "worktree", "add", "--detach", str(path), base)
    report.worktree = str(path)
    merged, files = merge_all(path, base, branches, merge_log)
    report.steps.append(
        Step(
            "merge",
            "ok" if merged else "conflict",
            round(time.monotonic() - start, 1),
            str(merge_log),
            f"{len(branches)} branches" if merged else f"conflict in {files}",
        )
    )
    if not merged:
        report.steps.append(Step("cleanup", "left", 0.0, "", f"worktree kept: {path}"))
        return report
    report.tree = tree_of(path)
    todo = list(checks) if checks is not None else default_checks()
    if checks is None and suite != "none":
        todo.append(suite_check(suite, only, changed=base_commit if changed else None))
    for check in todo:
        log = logs / f"{check.name.split()[0]}.log"
        code, seconds = run_logged(check, path, log)
        report.steps.append(Step(check.name, result_of(code), seconds, str(log)))
        if check.name.startswith("suite"):
            for folder in (path / "runs").glob("suite-*"):  # the suite's table and item logs
                shutil.copytree(folder, logs / folder.name, dirs_exist_ok=True)
    if checks is None and suite == "none":
        report.steps.append(Step("suite", "skipped", 0.0, "", "--suite none"))
    if apply:
        if report.ok:
            report.steps.append(apply_merges(repo, base, branches, report.tree, merge_log))
            report.applied = report.steps[-1].result == "ok"
        else:
            report.steps.append(Step("apply", "skipped", 0.0, "", "a check failed: not applied"))
    if keep:
        report.steps.append(Step("cleanup", "left", 0.0, "", f"worktree kept (--keep): {path}"))
    else:
        held = remove_worktree(repo, path)
        if held:
            report.steps.append(Step("cleanup", "left", 0.0, "", f"not removed ({held}): {path}"))
        else:
            report.steps.append(Step("cleanup", "ok", 0.0, "", "worktree removed"))
    return report


def table(report: Report) -> str:
    rows = [f"{'step':28} {'result':9} {'time s':>7}  log / detail"]
    for s in report.steps:
        where = "  ".join(x for x in (s.log, s.detail) if x)
        rows.append(f"{s.name:28} {s.result:9} {s.seconds:>7.1f}  {where}")
    rows.append(f"tested tree: {report.tree or '-'}")
    rows.append(
        "applied to this checkout" if report.applied else "not applied (no --apply, or it failed)"
    )
    return "\n".join(rows)


def run(
    branches: Sequence[str],
    base: str = "master",
    suite: str = "lean",
    only: str | None = None,
    apply: bool = False,
    keep: bool = False,
    changed: bool = False,
) -> int:
    """The CLI's: print the table, write summary.txt/json next to the logs; exit 0 if all ok."""
    if changed and (only or suite != "lean"):
        print("[integrate] --changed picks from the lean suite, not with --only", flush=True)
        return 2
    report = integrate(
        branches, base, suite=suite, only=only, apply=apply, keep=keep, changed=changed
    )
    text = table(report)
    print(text, flush=True)
    logs = Path(report.logs)
    (logs / "summary.txt").write_text(text + "\n", encoding="utf-8")
    data: dict[str, Any] = {**asdict(report), "ok": report.ok}
    (logs / "summary.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[integrate] logs in {logs}", flush=True)
    return 0 if report.ok and (report.applied or not apply) else 1
