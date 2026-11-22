"""micro/geometry.py: safe points with the +-30/60/90 degree fan, repulsion, angles."""

from __future__ import annotations

import math

import pytest
from fakes import Blocked

from copilot.micro.geometry import (
    angle_between,
    away_from,
    normalize,
    path_clear,
    repulsion,
    rotate,
    safe_point,
)
from copilot.snapshot import OpenTerrain, distance


def test_safe_point_goes_straight_when_clear() -> None:
    p = safe_point((10.0, 10.0), (1.0, 0.0), 3.0, OpenTerrain())
    assert p == pytest.approx((13.0, 10.0))


def test_safe_point_fans_out_when_blocked() -> None:
    wall = Blocked(lambda p: p[0] > 11.0 and abs(p[1] - 10.0) < 2.0)  # a wall straight ahead
    p = safe_point((10.0, 10.0), (1.0, 0.0), 3.0, wall)
    assert p is not None
    assert distance((10.0, 10.0), p) == pytest.approx(3.0)
    assert angle_between((1.0, 0.0), (p[0] - 10.0, p[1] - 10.0)) == pytest.approx(60.0)


def test_safe_point_gives_up_when_every_direction_is_blocked() -> None:
    boxed = Blocked(lambda p: distance(p, (10.0, 10.0)) > 0.5)
    assert safe_point((10.0, 10.0), (1.0, 0.0), 3.0, boxed) is None
    assert safe_point((10.0, 10.0), (0.0, 0.0), 3.0, OpenTerrain()) is None


def test_path_clear_checks_points_on_the_way() -> None:
    gap = Blocked(lambda p: 11.5 < p[0] < 12.5)
    assert not path_clear((10.0, 10.0), (13.0, 10.0), gap)
    assert path_clear((10.0, 10.0), (11.0, 10.0), gap)


def test_repulsion_pushes_away_and_fades_with_distance() -> None:
    push = repulsion((0.0, 0.0), [(1.0, 0.0), (5.0, 0.0)], radius=2.0)
    assert push == pytest.approx((-0.5, 0.0))
    assert repulsion((0.0, 0.0), [(0.0, 0.0)], radius=2.0) == (0.0, 0.0)
    assert repulsion((0.0, 0.0), [(1.0, 0.0)], radius=0.0) == (0.0, 0.0)


def test_vectors() -> None:
    assert normalize((0.0, 0.0)) is None
    assert normalize((3.0, 4.0)) == pytest.approx((0.6, 0.8))
    assert rotate((1.0, 0.0), 90.0) == pytest.approx((0.0, 1.0))
    assert away_from((5.0, 5.0), (4.0, 5.0)) == pytest.approx((1.0, 0.0))
    assert away_from((5.0, 5.0), (5.0, 5.0), facing=math.pi / 2) == pytest.approx((0.0, 1.0))
    assert angle_between((1.0, 0.0), (0.0, 0.0)) == 180.0
