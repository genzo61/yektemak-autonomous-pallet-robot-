import json
import math
import struct

import pytest

from yektemak_autopilot.gnss_degrader import GnssDegrader, meters_to_deg
from yektemak_autopilot.sitl_protocol import (MAGIC_16, SkidConfig, VehicleState, parse_servo_packet,
                                              servo_to_twist, state_json, twist_to_servo, yaw_enu_to_ned)


def test_parse_servo_packet_16():
    pwm = [1500] * 16
    pwm[0], pwm[2] = 1600, 1400
    data = struct.pack("<HHI16H", MAGIC_16, 400, 7, *pwm)
    rate, count, out = parse_servo_packet(data)
    assert (rate, count, out[0], out[2]) == (400, 7, 1600, 1400)
    assert parse_servo_packet(b"\x00" * 40) is None


def test_frames_enu_to_ned():
    # Kuzeye (ENU yaw = 90 derece) bakan robot -> NED yaw 0
    assert yaw_enu_to_ned(math.pi / 2) == pytest.approx(0.0)
    assert yaw_enu_to_ned(0.0) == pytest.approx(math.pi / 2)        # dogu
    s = VehicleState(t=1.5, x=3.0, y=10.0, yaw=math.pi / 2, vx_body=1.0, wz=0.2)
    d = json.loads(state_json(s))
    assert d["position"][:2] == pytest.approx([10.0, 3.0])          # N, E
    assert d["velocity"][:2] == pytest.approx([1.0, 0.0], abs=1e-6)  # kuzeye 1 m/s
    assert d["imu"]["accel_body"] == pytest.approx([0.0, 0.0, -9.81])
    assert d["imu"]["gyro"][2] == pytest.approx(-0.2)               # FLU +z -> FRD -z
    assert state_json(s).endswith(b"\n")


def test_skid_round_trip():
    cfg = SkidConfig(wheel_speed_max=2.0, track=0.78)
    pwm = [1500] * 16
    pwm[0], pwm[2] = twist_to_servo(1.0, 0.5, cfg)
    v, w = servo_to_twist(pwm, cfg)
    assert v == pytest.approx(1.0, abs=0.01)
    assert w == pytest.approx(0.5, abs=0.02)
    assert servo_to_twist([1500] * 16, cfg) == (0.0, 0.0)


def test_degrader_modes():
    d = GnssDegrader(40.965, seed=1)
    fix = d.update({"mode": "FIX", "sigma": 0.015, "sats": 22}, 0.0)
    assert fix["SIM_GPS1_ACC"] == pytest.approx(0.02) and fix["SIM_GPS1_ENABLE"] == 1
    assert fix["SIM_GPS1_GLTCH_X"] == 0.0
    assert d.update({"mode": "FIX", "sigma": 0.015, "sats": 22}, 0.5) == {}   # degisiklik yok
    flt = d.update({"mode": "FLOAT", "sigma": 0.3, "sats": 14}, 5.0)
    assert flt["SIM_GPS1_ACC"] == pytest.approx(0.3)
    assert d.update({"mode": "NONE"}, 6.0) == {"SIM_GPS1_ENABLE": 0}
    dlat, _ = meters_to_deg(1.0, 0.0, 40.965)
    assert dlat * 111320.0 == pytest.approx(1.0)
