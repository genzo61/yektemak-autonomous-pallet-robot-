"""Kayan tekerlek odometrisi (sadece simulasyon, localization:=hybrid).

Surus eklentisi bu modda gercek konumu ground_truth/odom'a yazar ve odom TF'ini
YAYINLAMAZ. Bu dugum gercek govde hizlarini movera_localization.odom_drift ile bozar:

  ground_truth/odom (gercek)  ->  odom (kayan) + TF odom -> base_footprint

Boylece konumlama (AMCL / RTK / EKF) gercek bir robottaki gibi kaymayi duzeltmek zorunda kalir.
"""

import math

import rclpy
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from tf2_ros import TransformBroadcaster

from movera_localization.odom_drift import DriftConfig, OdomDrift


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class WheelOdomSim(Node):

    def __init__(self):
        super().__init__("wheel_odom_sim")
        p = self.declare_parameter
        p("odom_frame", "odom")
        p("base_frame", "base_footprint")
        p("seed", 0)
        cfg = DriftConfig()
        for k, v in vars(cfg).items():
            p(k, float(v))
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        for k in vars(cfg):
            setattr(cfg, k, float(g(k)))
        self.odom_frame, self.base_frame = g("odom_frame"), g("base_frame")
        self.model = OdomDrift(cfg, seed=g("seed") or None)
        self.started = False
        self.pub = self.create_publisher(Odometry, "odom", 20)
        self.tf = TransformBroadcaster(self)
        self.create_subscription(Odometry, "ground_truth/odom", self.on_truth, 50)

    def on_truth(self, msg):
        t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        if not self.started:
            p = msg.pose.pose
            # odom cercevesi acilistaki gercek pozda baslar (eklentinin eski davranisi ile ayni)
            self.model.reset(p.position.x, p.position.y, yaw_of(p.orientation), t)
            self.started = True
        tw = msg.twist.twist
        x, y, yaw, v, w = self.model.step(t, tw.linear.x, tw.angular.z)
        qz, qw = math.sin(yaw / 2.0), math.cos(yaw / 2.0)
        o = Odometry()
        o.header.stamp = msg.header.stamp
        o.header.frame_id = self.odom_frame
        o.child_frame_id = self.base_frame
        o.pose.pose.position.x, o.pose.pose.position.y = x, y
        o.pose.pose.orientation.z, o.pose.pose.orientation.w = qz, qw
        o.twist.twist.linear.x = v
        o.twist.twist.angular.z = w
        pc = [0.0] * 36
        pc[0] = pc[7] = 0.05
        pc[14] = pc[21] = pc[28] = 1e6
        pc[35] = 0.1
        o.pose.covariance = pc
        tc = [0.0] * 36
        tc[0] = 0.02 ** 2
        tc[7] = 0.01 ** 2
        tc[14] = tc[21] = tc[28] = 1e6
        tc[35] = 0.03 ** 2
        o.twist.covariance = tc
        self.pub.publish(o)
        ts = TransformStamped()
        ts.header = o.header
        ts.child_frame_id = self.base_frame
        ts.transform.translation.x, ts.transform.translation.y = x, y
        ts.transform.rotation.z, ts.transform.rotation.w = qz, qw
        self.tf.sendTransform(ts)


def main():
    rclpy.init()
    node = WheelOdomSim()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
