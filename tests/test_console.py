"""QuickEdit off in the copilot's console window while a command runs (copilot/console.py;
deviation 367: 2026-12-18, a click in `copilot play`'s window held its first print, before SC2
started). Windows' kernel32 is a fake here: no test touches the real console it runs in."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from copilot import console
from copilot import main as cli
from copilot.console import ENABLE_EXTENDED_FLAGS, ENABLE_QUICK_EDIT_MODE, STD_INPUT_HANDLE
from copilot.telemetry.runlog import RUN_LOG

CMD_MODE = 0x1F7  # a cmd.exe window's input mode: QuickEdit, insert, extended flags and the rest
HANDLE = 7


class FakeKernel32:
    """The three kernel32 functions on one console of `mode` (None: stdin is not a console,
    GetConsoleMode fails); `refuse`: these return 0; `raises`: these raise OSError."""

    def __init__(
        self,
        mode: int | None = CMD_MODE,
        handle: int = HANDLE,
        refuse: tuple[str, ...] = (),
        raises: tuple[str, ...] = (),
    ) -> None:
        self.mode = mode
        self.handle = handle
        self.refuse = refuse
        self.raises = raises
        self.calls: list[tuple[Any, ...]] = []

    def _call(self, *call: Any) -> bool:
        self.calls.append(call)
        if call[0] in self.raises:
            raise OSError(f"{call[0]} failed")
        return call[0] not in self.refuse

    def GetStdHandle(self, which: int) -> int:  # Windows' names
        return self.handle if self._call("GetStdHandle", which) else 0

    def GetConsoleMode(self, handle: int, out: Any) -> int:
        if not self._call("GetConsoleMode", handle) or self.mode is None:
            return 0
        out.contents.value = self.mode
        return 1

    def SetConsoleMode(self, handle: int, mode: int) -> int:
        if not self._call("SetConsoleMode", handle, mode):
            return 0
        self.mode = mode
        return 1

    def sets(self) -> list[int]:
        return [call[2] for call in self.calls if call[0] == "SetConsoleMode"]


def test_quickedit_is_turned_off_for_the_block_and_put_back_after() -> None:
    fake = FakeKernel32()
    with console.quick_edit_off(fake, "win32") as quick_edit:
        assert quick_edit.changed
        assert fake.mode is not None
        assert not fake.mode & ENABLE_QUICK_EDIT_MODE
        assert fake.mode & ENABLE_EXTENDED_FLAGS  # without it Windows ignores the QuickEdit bit
        assert fake.mode == CMD_MODE & ~ENABLE_QUICK_EDIT_MODE  # nothing else changed
    assert fake.mode == CMD_MODE
    assert fake.calls[0] == ("GetStdHandle", STD_INPUT_HANDLE)
    assert fake.calls[1] == ("GetConsoleMode", HANDLE)
    assert fake.sets() == [0x1B7, CMD_MODE]


def test_a_mode_without_extended_flags_gets_them_both_ways() -> None:
    """Without ENABLE_EXTENDED_FLAGS the restore would leave QuickEdit off: it is added there
    too, with the original QuickEdit bit."""
    fake = FakeKernel32(mode=0x67)
    with console.quick_edit_off(fake, "win32"):
        assert fake.mode == 0x27 | ENABLE_EXTENDED_FLAGS
    assert fake.sets() == [0xA7, 0x67 | ENABLE_EXTENDED_FLAGS]
    assert fake.mode is not None and fake.mode & ENABLE_QUICK_EDIT_MODE


def test_put_back_after_ctrl_c_and_only_once() -> None:
    fake = FakeKernel32()
    with pytest.raises(KeyboardInterrupt), console.quick_edit_off(fake, "win32") as quick_edit:
        raise KeyboardInterrupt
    assert fake.mode == CMD_MODE and not quick_edit.changed
    quick_edit.restore()
    assert fake.sets() == [0x1B7, CMD_MODE]


def test_quickedit_already_off_is_left_alone_and_not_put_back() -> None:
    """The window's own setting, or another copilot command in the same window turned it off:
    the one that turned it off puts it back."""
    fake = FakeKernel32(mode=0x1B7)
    with console.quick_edit_off(fake, "win32") as quick_edit:
        assert not quick_edit.changed
    assert fake.sets() == [] and fake.mode == 0x1B7


@pytest.mark.parametrize(
    "fake",
    [
        FakeKernel32(mode=None),  # stdin redirected: a pipe, a file, NUL (the start window's games)
        FakeKernel32(handle=0),  # no stdin at all (pythonw)
    ],
    ids=["redirected", "no-stdin"],
)
def test_no_console_no_change(fake: FakeKernel32) -> None:
    with console.quick_edit_off(fake, "win32") as quick_edit:
        assert not quick_edit.changed
    assert fake.sets() == []


def test_other_platforms_do_not_look(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_kernel32() -> Any:
        raise AssertionError("kernel32 loaded off Windows")

    monkeypatch.setattr(console, "_kernel32", no_kernel32)
    fake = FakeKernel32()
    for platform in ("linux", "darwin"):
        with console.quick_edit_off(None, platform) as quick_edit:
            assert not quick_edit.changed
        with console.quick_edit_off(fake, platform):
            pass
    assert fake.calls == []


@pytest.mark.parametrize("failing", ["GetStdHandle", "GetConsoleMode", "SetConsoleMode"])
def test_a_failing_call_changes_nothing_and_never_raises(failing: str) -> None:
    for fake in (FakeKernel32(raises=(failing,)), FakeKernel32(refuse=(failing,))):
        with console.quick_edit_off(fake, "win32") as quick_edit:
            assert not quick_edit.changed
        assert fake.mode == CMD_MODE
        assert len(fake.sets()) <= 1  # the failed SetConsoleMode, never a restore after it


def test_a_failing_restore_or_kernel32_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeKernel32()
    with console.quick_edit_off(fake, "win32"):
        fake.raises = ("SetConsoleMode",)  # the console went away during the command
    assert fake.sets() == [0x1B7, CMD_MODE]

    def gone() -> Any:
        raise OSError("no kernel32")

    monkeypatch.setattr(console, "_kernel32", gone)
    with console.quick_edit_off(None, "win32") as quick_edit:
        assert not quick_edit.changed


# ------------------------------------------------------------------ copilot/main.py main()


@pytest.fixture
def as_a_command(monkeypatch: pytest.MonkeyPatch) -> FakeKernel32:
    """main() as `copilot ...` runs it (argv None) on a Windows console, the fake's: no tee of
    the output (RUN_LOG.install) in the test process."""
    fake = FakeKernel32()
    monkeypatch.setattr(console, "_kernel32", lambda: fake)
    monkeypatch.setattr(console, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(RUN_LOG, "install", lambda crash_dir=None: None)
    monkeypatch.setattr(RUN_LOG, "command", RUN_LOG.command)
    return fake


def test_main_turns_it_off_first_and_puts_it_back_when_the_command_ends(
    as_a_command: FakeKernel32, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, seen = as_a_command, []

    def command(args: argparse.Namespace) -> int:
        seen.append(fake.mode)
        return 0

    monkeypatch.setattr(cli, "_cmd_spike", command)
    monkeypatch.setattr(sys, "argv", ["copilot", "spike"])
    assert cli.main() == 0
    assert seen == [CMD_MODE & ~ENABLE_QUICK_EDIT_MODE]  # off while the command ran
    assert fake.mode == CMD_MODE and fake.sets() == [0x1B7, CMD_MODE]


def test_main_puts_it_back_after_an_error(
    as_a_command: FakeKernel32, monkeypatch: pytest.MonkeyPatch
) -> None:
    def command(args: argparse.Namespace) -> int:
        raise RuntimeError("the command broke")

    monkeypatch.setattr(cli, "_cmd_spike", command)
    monkeypatch.setattr(sys, "argv", ["copilot", "spike"])
    with pytest.raises(RuntimeError):
        cli.main()
    assert as_a_command.mode == CMD_MODE


def test_main_with_quick_edit_off_false_puts_it_back_once_the_config_is_read(
    as_a_command: FakeKernel32, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake, seen = as_a_command, []
    keep = tmp_path / "keep.yaml"
    keep.write_text("game:\n  quick_edit_off: false\n", encoding="utf-8")

    def command(args: argparse.Namespace) -> int:
        seen.append(fake.mode)
        return 0

    monkeypatch.setattr(cli, "_cmd_builds", command)
    monkeypatch.setattr(sys, "argv", ["copilot", "builds", "--config", str(keep)])
    assert cli.main() == 0
    assert seen == [CMD_MODE]  # back before the command ran
    assert fake.sets() == [0x1B7, CMD_MODE]  # and not put back twice


def test_tests_calling_main_leave_the_console_alone(
    as_a_command: FakeKernel32, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_cmd_spike", lambda args: 0)
    assert cli.main(["spike"]) == 0
    assert as_a_command.calls == []


def test_the_setting_is_the_config_s_and_true_when_it_does_not_load(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("game:\n  quick_edit_off: maybe\n", encoding="utf-8")
    keep = tmp_path / "keep.yaml"
    keep.write_text("game:\n  quick_edit_off: false\n", encoding="utf-8")
    assert cli.quick_edit_wanted_off(argparse.Namespace()) is True  # no --config: default.yaml
    assert cli.quick_edit_wanted_off(argparse.Namespace(config=broken)) is True
    assert cli.quick_edit_wanted_off(argparse.Namespace(config=keep)) is False
