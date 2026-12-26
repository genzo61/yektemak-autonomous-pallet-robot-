"""Gercek konum ile kestirimleri yan yana CSV'ye yazar (degerlendirme icin).

  gt_*     ground_truth/odom            simulasyonun gercek konumu (dunya cercevesi)
  wheel_*  wheel/odom                   kayan mecanum tekerlek odometrisi
  ekf_*    odometry/filtered            teker + IMU EKF (odom cercevesi)
  map_*    TF map -> base_footprint     SLAM (harita cikarma) ya da AMCL (navigasyon)
  loaded   load_state                   yuk robotta mi (1 / 0, bilinmiyorsa nan)

Her kestirim kendi cercevesinde; tools/plot_slam.py ve map_report baslangic pozuna
hizalayip karsilastirir. map_* sutunu dunya cercevesine haritanin cizildigi baslangic pozu
ile (SLAM) ya da dogrudan (AMCL, harita dunyaya bagliysa) tasinir.
"""

import math

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool
from tf2_ros import Buffer, TransformListener


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def pose_of(m):
    p = m.pose.pose
    return (p.position.x, p.position.y, yaw_of(p.orientation))


class TrajectoryLogger(Node):

    COLS = ["t", "gt_x", "gt_y", "gt_yaw", "wheel_x", "wheel_y", "wheel_yaw",
            "ekf_x", "ekf_y", "ekf_yaw", "map_x", "map_y", "map_yaw", "vx", "vy", "wz", "loaded"]

    def __init__(self):
        super().__init__("trajectory_logger")
        p = self.declare_parameter
        p("csv", "trajectory.csv")
        p("rate", 5.0)
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.map_frame, self.base_frame = g("map_frame"), g("base_frame")
        self.f = open(g("csv"), "w")
        self.f.write(",".join(self.COLS) + "\n")
        self.gt = self.wheel = self.ekf = None
        self.twist = (0.0, 0.0, 0.0)
        self.tf = Buffer()
        self.tfl = TransformListener(self.tf, self)
        self.create_subscription(Odometry, "ground_truth/odom", self.on_gt, 20)
        self.create_subscription(Odometry, "wheel/odom", lambda m: setattr(self, "wheel", pose_of(m)), 20)
        self.create_subscription(Odometry, "odometry/filtered", lambda m: setattr(self, "ekf", pose_of(m)), 20)
        self.loaded = math.nan      # load_state hic gelmediyse bilinmiyor
        self.create_subscription(Bool, "load_state", lambda m: setattr(self, "loaded", float(m.data)),
                                 QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                                            durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_timer(1.0 / float(g("rate")), self.on_timer)
        self.n = 0

    def on_gt(self, m):
        self.gt = pose_of(m)
        t = m.twist.twist
        self.twist = (t.linear.x, t.linear.y, t.angular.z)

    def on_timer(self):
        if self.gt is None:
            return
        mp = (math.nan,) * 3
        try:
            tr = self.tf.lookup_transform(self.map_frame, self.base_frame, rclpy.time.Time())
            tt = tr.transform
            mp = (tt.translation.x, tt.translation.y, yaw_of(tt.rotation))
        except Exception:  # noqa: BLE001
            pass
        nan3 = (math.nan,) * 3
        row = ([self.get_clock().now().nanoseconds * 1e-9, *self.gt, *(self.wheel or nan3),
                *(self.ekf or nan3), *mp, *self.twist, self.loaded])
        self.f.write(",".join(f"{v:.4f}" for v in row) + "\n")
        self.n += 1
        if self.n % 25 == 0:
            self.f.flush()

    def destroy_node(self):
        self.f.close()
        super().destroy_node()


def main():
    rclpy.init()
    node = TrajectoryLogger()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
