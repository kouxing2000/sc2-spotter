"""S3's schedule: a ready window, then a pause before every step; pauses never count as a step."""

from __future__ import annotations

import pytest

from spikes import s3_actions as s3


def test_every_step_is_preceded_by_a_pause() -> None:
    labels = [w[0] for w in s3.WINDOWS]
    assert labels[0] == s3.READY
    assert labels[1::2] == [s3.PAUSE] * len(s3.STEPS)
    assert labels[2::2] == [label for label, _ in s3.STEPS]


def test_lengths_and_duration() -> None:
    assert all(w[1] == s3.STEP_S for w in s3.WINDOWS if w[0] not in (s3.READY, s3.PAUSE))
    assert all(w[1] == s3.PAUSE_S for w in s3.WINDOWS if w[0] == s3.PAUSE)
    total = s3.READY_S + len(s3.STEPS) * (s3.PAUSE_S + s3.STEP_S)
    assert int(total) + 2 == s3.DURATION_S


def test_pauses_are_not_command_windows() -> None:
    assert s3.PAUSE not in s3.COMMAND_WINDOWS
    assert [label for label, _ in s3.STEPS if label.startswith("h_")] == s3.COMMAND_WINDOWS


@pytest.mark.parametrize(
    ("t", "label"),
    [
        (0.0, s3.READY),
        (s3.READY_S - 0.01, s3.READY),
        (s3.READY_S, s3.PAUSE),
        (s3.READY_S + s3.PAUSE_S, "quiet"),
        (s3.READY_S + s3.PAUSE_S + s3.STEP_S - 0.01, "quiet"),
        (s3.READY_S + s3.PAUSE_S + s3.STEP_S, s3.PAUSE),
        (s3.READY_S + 2 * s3.PAUSE_S + s3.STEP_S, "h_move_one"),
        (10_000.0, "h_queue"),
    ],
)
def test_window_at(t: float, label: str) -> None:
    assert s3.window_at(t)[1] == label


def test_step_numbers_and_banner() -> None:
    quiet = [w[0] for w in s3.WINDOWS].index("quiet")
    assert s3.step_number(quiet) == 1
    assert s3.step_number(quiet - 1) == 1  # the pause leading into step 1
    assert s3.step_number(len(s3.WINDOWS) - 1) == len(s3.STEPS)

    pause_lines = s3.banner_lines(quiet + 1, 3.2)
    assert pause_lines[0].startswith("S3 PAUSE - step 2/10 starts in 3s")
    assert pause_lines[1] == "NEXT: " + s3.STEPS[1][1]
    assert s3.banner_lines(quiet, 11.6) == ["S3 STEP 1/10 - 12s left", "DO: " + s3.STEPS[0][1]]
    assert s3.banner_lines(0, 15)[0] == "S3 GET READY - 15s"
