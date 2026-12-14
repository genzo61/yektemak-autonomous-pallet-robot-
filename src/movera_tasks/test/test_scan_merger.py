import math

import numpy as np
import pytest

pytest.importorskip("rclpy")
from movera_tasks.scan_merger import to_bins  # noqa: E402


def test_point_lands_in_nearest_bin_without_angular_bias():
    inc = math.radians(0.5)
    n = int(round(2 * math.pi / inc))
    rng = np.random.default_rng(0)
    ang = rng.uniform(-math.pi, math.pi, 2000)
    r = 10.0
    errs = []
    for a in ang:
        out = to_bins(np.array([r * math.cos(a)]), np.array([r * math.sin(a)]), inc, n)
        k = int(np.argmin(out))
        rep = -math.pi + k * inc
        errs.append(math.atan2(math.sin(rep - a), math.cos(rep - a)))
    errs = np.array(errs)
    assert np.max(np.abs(errs)) <= inc / 2 + 1e-6
    assert abs(errs.mean()) < inc / 20            # sistematik donukluk yok


def test_bins_keep_closest_point_and_wrap_at_pi():
    inc = math.radians(1.0)
    n = 360
    out = to_bins(np.array([-5.0, -3.0, 2.0]), np.array([1e-4, -1e-4, 0.0]), inc, n)
    assert out[0] == pytest.approx(3.0, abs=1e-3)          # +pi ve -pi ayni kutu, en yakin
    assert out[180] == pytest.approx(2.0)
    assert np.isinf(out[90])
