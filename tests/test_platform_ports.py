"""Per-OS pieces outside preflight: the exe architecture in meta.json, and S6 on other OSes."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from spikes import _harness, s6_input_voice


def write_pe(path: Path, machine: int) -> Path:
    header = bytearray(0x40)
    header[0:2] = b"MZ"
    header[0x3C:0x40] = (0x40).to_bytes(4, "little")
    path.write_bytes(bytes(header) + b"PE\0\0" + machine.to_bytes(2, "little") + bytes(18))
    return path


@pytest.mark.parametrize(
    ("machine", "expected"), [(0x8664, "x86_64"), (0xAA64, "arm64"), (0x1234, "machine 0x1234")]
)
def test_pe_machine(tmp_path: Path, machine: int, expected: str) -> None:
    assert _harness._pe_machine(write_pe(tmp_path / "SC2_x64.exe", machine)) == expected


def test_pe_machine_rejects_other_files(tmp_path: Path) -> None:
    path = tmp_path / "SC2"
    path.write_bytes(bytes(0x80))
    assert _harness._pe_machine(path) == "not a PE file"


def test_binary_archs_reads_the_pe_header_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert _harness._binary_archs(write_pe(tmp_path / "SC2_x64.exe", 0x8664)) == "x86_64"


@pytest.mark.parametrize("platform", ["linux", "freebsd14"])
def test_s6_stops_at_its_preflight_off_macos_and_windows(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert s6_input_voice.check_input_and_voice() == s6_input_voice.NOT_PORTED
    with pytest.raises(RuntimeError):
        s6_input_voice.side_button_listener(s6_input_voice.queue.SimpleQueue())


def test_s6_windows_preflight_does_not_say_not_ported(monkeypatch: pytest.MonkeyPatch) -> None:
    # Full Windows preflight cases, with pynput and PowerShell stubbed: tests/test_s6_windows.py.
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(s6_input_voice, "_check_windows", lambda: None)
    assert s6_input_voice.check_input_and_voice() is None
