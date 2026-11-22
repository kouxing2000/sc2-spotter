"""Per-OS pieces outside preflight: the exe architecture in meta.json, and S6 off macOS."""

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


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_s6_stops_at_its_preflight_off_macos(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert s6_input_voice.check_input_and_voice() == s6_input_voice.NOT_PORTED
    with pytest.raises(RuntimeError):
        s6_input_voice.side_button_listener(s6_input_voice.queue.SimpleQueue())
