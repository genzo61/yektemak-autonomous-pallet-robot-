"""Harita cikarma surucusu: robotu sabit bir rota boyunca surer (elle surus yerine).

Operator robotu gozuyle surer; burada da 'goz' gercek konumdur (ground_truth/odom).
SLAM bu konumu GORMEZ: sadece LiDAR + EKF odometrisini kullanir. Rota bitince
slam_toolbox'a poz grafini kaydettirir ve haritayi map_saver ile diske yazar.

  ros2 run movera_mapping survey_driver --ros-args -p route_file:=... -p output_dir:=...

Parametreler:
  route_file   rota YAML (saha paketinin dunya ureticisi yazar; anahtar 'route')
  output_dir   bossa kaydetme yapilmaz
  map_name     dosya adi (varsayilan slam_map)
  speed        m/s
  start_delay  s; SLAM ve sensorler otursun diye bekleme
"""

import os
import subprocess

import rclpy
import yaml
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from std_msgs.msg import String

from movera_mapping.route import FollowerConfig, RateLimiter, RouteFollower


def yaw_of(q):
    import math
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class SurveyDriver(Node):

    def __init__(self):
        super().__init__("survey_driver")
        p = self.declare_parameter
        p("route_file", "")
        p("output_dir", "")
        p("map_name", "slam_map")
        p("speed", 0.6)
        p("start_delay", 8.0)
        p("acc", [0.5, 0.4, 0.6])
        p("slam_node", "slam_toolbox")
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        with open(g("route_file")) as f:
            route = yaml.safe_load(f)["route"]
        self.follower = RouteFollower(route, FollowerConfig(speed=float(g("speed"))))
        self.limiter = RateLimiter(tuple(g("acc")))
        self.out_dir, self.map_name = g("output_dir"), g("map_name")
        self.slam_node = g("slam_node")
        self.start_delay = float(g("start_delay"))

        self.pose = None
        self.t0 = None
        self.last = None
        self.finished = False
        self.pub = self.create_publisher(Twist, "cmd_vel", 10)
        self.status = self.create_publisher(String, "survey/status", 10)
        self.create_subscription(Odometry, "ground_truth/odom", self.on_truth, 20)
        self.create_timer(0.05, self.on_timer)
        self.last_report = -1.0

    def on_truth(self, m):
        p = m.pose.pose
        self.pose = (p.position.x, p.position.y, yaw_of(p.orientation))

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def on_timer(self):
        if self.pose is None or self.finished:
            return
        t = self.now()
        if self.t0 is None:
            self.t0 = t
            self.get_logger().info(f"rota: {len(self.follower.wp)} nokta, {self.start_delay:.0f} s sonra baslar")
        if t - self.t0 < self.start_delay:
            return
        dt = 0.05 if self.last is None else max(0.0, t - self.last)
        self.last = t
        cmd = self.follower.update(*self.pose)
        vx, vy, wz = self.limiter(cmd, dt)
        msg = Twist()
        msg.linear.x, msg.linear.y, msg.angular.z = vx, vy, wz
        self.pub.publish(msg)
        pr = self.follower.progress
        if pr - self.last_report >= 0.1:
            self.last_report = pr
            self.get_logger().info(f"ilerleme %{pr * 100:.0f}  t={t - self.t0:.0f} s")
            self.status.publish(String(data=f"progress {pr:.2f}"))
        if self.follower.done:
            self.pub.publish(Twist())
            self.finished = True
            self.get_logger().info(f"rota bitti ({t - self.t0:.0f} s)")
            # son taramalar islensin, sonra kaydet (ayri is parcaciginda degil: rota zaten bitti)
            self.create_timer(3.0, self.save_once)

    def save_once(self):
        if getattr(self, "_saved", False):
            return
        self._saved = True
        if self.out_dir:
            os.makedirs(self.out_dir, exist_ok=True)
            base = os.path.join(self.out_dir, self.map_name)
            self.call_cli(["ros2", "service", "call", f"/{self.slam_node}/serialize_map",
                           "slam_toolbox/srv/SerializePoseGraph", f"{{filename: '{base}'}}"])
            # 205 = bilinmiyor; free 0.196 ile yuklenince bos sayilmaz (ROS haritasi gelenegi)
            self.call_cli(["ros2", "run", "nav2_map_server", "map_saver_cli", "-f", base,
                           "--occ", "0.65", "--free", "0.196", "--ros-args", "-p", "use_sim_time:=true"])
        self.status.publish(String(data="done"))
        self.get_logger().info("SURVEY_DONE")

    def call_cli(self, cmd):
        self.get_logger().info("$ " + " ".join(cmd))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            tail = (r.stdout + r.stderr).strip().splitlines()[-2:]
            self.get_logger().info(f"  -> {r.returncode}: {' | '.join(tail)}")
        except subprocess.TimeoutExpired:
            self.get_logger().error("  -> zaman asimi")


def main():
    rclpy.init()
    node = SurveyDriver()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
