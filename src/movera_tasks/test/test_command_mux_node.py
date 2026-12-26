"""command_mux dugumunun kendisi (ROS konulariyla, Gazebo'suz): kilit, izin, NaN ve durum yayini."""

import json
import math
import os
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from geometry_msgs.msg import Twist  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy  # noqa: E402
from std_msgs.msg import Bool, Empty, String  # noqa: E402

from movera_tasks.command_mux_node import CommandMuxNode  # noqa: E402


@pytest.fixture
def rig():
    ctx_args = ["--ros-args", "-r", f"__ns:=/muxtest{os.getpid()}"]
    rclpy.init(args=ctx_args)
    mux = CommandMuxNode()
    peer = rclpy.create_node("mux_test_peer")
    ex = SingleThreadedExecutor()
    ex.add_node(mux)
    ex.add_node(peer)
    latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)

    class Rig:
        out, status = [], {}
        estop = peer.create_publisher(Bool, "estop", latched)
        manual = peer.create_publisher(Bool, "manual_mode", latched)
        restart = peer.create_publisher(Empty, "motion_restart", 10)
        teleop = peer.create_publisher(Twist, "cmd_vel_teleop", 10)

        def spin(self, seconds, vx=None):
            """seconds boyunca don; vx verildiyse 20 Hz surekli bas. Donus: cikistaki en buyuk |vx|."""
            self.out.clear()
            end, nxt = time.monotonic() + seconds, 0.0
            while time.monotonic() < end:
                if vx is not None and time.monotonic() >= nxt:
                    m = Twist()
                    m.linear.x = vx
                    self.teleop.publish(m)
                    nxt = time.monotonic() + 0.05
                ex.spin_once(timeout_sec=0.01)
            tail = self.out[len(self.out) // 2:]
            assert tail, "cmd_vel yayini yok"
            return max(abs(v) for v in tail)

    r = Rig()
    peer.create_subscription(Twist, "cmd_vel", lambda m: r.out.append(m.linear.x), 10)
    peer.create_subscription(String, "cmd_mux/status", lambda m: r.status.update(json.loads(m.data)), 10)
    r.manual.publish(Bool(data=True))
    r.spin(1.0)
    yield r
    ex.shutdown()
    peer.destroy_node()
    mux.destroy_node()
    rclpy.try_shutdown()


def test_estop_release_restart_cycle_with_continuous_publisher(rig):
    assert rig.spin(0.5, 0.3) == pytest.approx(0.3)
    rig.estop.publish(Bool(data=True))
    assert rig.spin(0.5, 0.3) == 0.0
    rig.restart.publish(Empty())                    # gecersiz izin: dugum calismaya devam etmeli
    assert rig.spin(0.5, 0.3) == 0.0
    rig.estop.publish(Bool(data=False))
    assert rig.spin(1.2, 0.3) == 0.0
    assert rig.status["restart_required"] is True and rig.status["estop"] is False
    rig.restart.publish(Empty())
    assert rig.spin(0.5) == 0.0                     # izin de eski komutu geri getirmez
    assert rig.spin(0.5, 0.3) == pytest.approx(0.3)


def test_non_finite_command_never_reaches_output(rig):
    assert rig.spin(0.5, 0.3) == pytest.approx(0.3)
    for bad in (math.nan, math.inf, -math.inf):
        assert rig.spin(0.5, bad) == 0.0
        assert all(math.isfinite(v) for v in rig.out)
    assert rig.spin(0.5, 0.3) == pytest.approx(0.3)
