"""install.ps1, the one-line install: read as text, and parsed by Windows PowerShell's own parser
(nothing of it runs; it would download and install). What a typo would break without anyone
noticing until a player runs it: the file must stay ASCII (PowerShell 5.1 reads a script file
without a byte order mark in the system's code page, and `irm | iex` cannot take one), every
Chinese line a well-formed \\uXXXX escape with the English line's placeholders, the addresses the
same as the Python code's, and no file of the repository in the paths it keeps as the user's (it
would never install that file)."""

from __future__ import annotations

import fnmatch
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from copilot import melee_pack, preflight

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "install.ps1"
# T 'English' 'Chinese' (the English may be in double quotes: it has an apostrophe)
T_CALL = re.compile(r"""\bT\s+(?:'((?:[^']|'')*)'|"([^"]*)")\s+'((?:[^']|'')*)'""")
ESCAPES = re.compile(r"\\u([0-9a-fA-F]{4})|\\\\")
PLACEHOLDER = re.compile(r"\{\d+(?::[^}]*)?\}")


def text() -> str:
    return SCRIPT.read_text(encoding="ascii")


def unescape(chinese: str) -> str:
    """What PowerShell's [regex]::Unescape makes of a Chinese line (only \\uXXXX and \\\\ are
    allowed in one: anything else after a backslash fails here)."""
    out, at = [], 0
    for m in ESCAPES.finditer(chinese):
        if "\\" in chinese[at : m.start()]:
            pytest.fail(f"a backslash that is not \\uXXXX or \\\\ in {chinese!r}")
        out.append(chinese[at : m.start()])
        out.append(chr(int(m.group(1), 16)) if m.group(1) else "\\")
        at = m.end()
    if "\\" in chinese[at:]:
        pytest.fail(f"a backslash that is not \\uXXXX or \\\\ in {chinese!r}")
    out.append(chinese[at:])
    return "".join(out)


def test_the_script_is_ascii() -> None:
    data = SCRIPT.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf"), "irm | iex cannot run a script with a BOM"
    bad = [i for i, b in enumerate(data) if b > 127]
    assert not bad, f"non-ASCII byte at {bad[:5]}: write Chinese as \\uXXXX"


def test_every_line_in_both_languages() -> None:
    calls = T_CALL.findall(text())
    assert len(calls) > 40
    for single, double, chinese in calls:
        english = (single or double).replace("''", "'")
        words = unescape(chinese.replace("''", "'"))
        assert any("\u4e00" <= c <= "\u9fff" for c in words) or english.startswith("{0}/"), (
            f"no Chinese in the line for {english!r}"
        )
        assert sorted(PLACEHOLDER.findall(english)) == sorted(PLACEHOLDER.findall(words)), english


def assigned(name: str) -> str:
    match = re.search(rf"^\s*\${name} = '([^']*)'", text(), re.MULTILINE)
    assert match, f"no ${name} in install.ps1"
    return match.group(1)


def test_its_addresses_are_the_python_codes() -> None:
    assert assigned("MapPackUrl") == preflight.MAP_PACK_URL
    assert assigned("LicenseUrl") == melee_pack.LICENSE_URL
    assert assigned("Repo") == "kouxing2000/sc2-spotter"
    assert "raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1" in text()


def protected() -> list[str]:
    block = re.search(r"\$Protected = @\((.*?)\n    \)", text(), re.DOTALL)
    assert block
    patterns = re.findall(r"'([^']*)'|\$(\w+)", block.group(1))
    return [p if p else assigned(var) for p, var in patterns]


def test_what_is_kept_as_the_users_is_no_file_of_the_repository() -> None:
    """PowerShell's -like: * matches any characters, / too; case does not matter."""
    keep = protected()
    for mine in ("runs/*", ".venv/*", "images/*.png", "images/maps/*", "config/user.yaml"):
        assert mine in keep
    listed = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    shipped = [f for f in listed if any(fnmatch.fnmatchcase(f.lower(), k.lower()) for k in keep)]
    assert shipped == []


def test_the_parameters_are_documented() -> None:
    params = re.search(r"^param\((.*?)^\)", text(), re.MULTILINE | re.DOTALL)
    assert params
    names = re.findall(r"\$(\w+)", params.group(1))
    assert names == [
        "Dir", "Ref", "ZipPath", "China", "AcceptMapLicense", "NoShortcut", "NoLaunch", "Lang"
    ]  # fmt: skip
    header = text().split("param(", 1)[0]
    for name in names:
        assert re.search(rf"^#   -{name}\b", header, re.MULTILINE), f"-{name} not in the header"


@pytest.mark.slow
@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("powershell.exe") is None,
    reason="Windows PowerShell's parser",
)
def test_windows_powershell_parses_it() -> None:
    """ParseFile only parses: nothing in the script runs."""
    command = (
        "$t = $null; $e = $null; "
        f"[void][System.Management.Automation.Language.Parser]::ParseFile('{SCRIPT}', [ref]$t, "
        "[ref]$e); foreach ($x in $e) { 'line ' + $x.Extent.StartLineNumber + ': ' + $x.Message }"
    )
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ""
