"""RViz izleme yazisi dugumu: durum konularini robotun ustunde bir metin isaretine cevirir.

Girdiler (hepsi istege bagli, gelmeyen satir yazilmaz):
  localization/status  std_msgs/String JSON  hakem (konum kaynagi, bolge, sapma, hiz siniri)
  gnss/quality         std_msgs/String JSON  RTK modu
  mission/status       std_msgs/String       gorev yoneticisi
  survey/status        std_msgs/String       haritalama rotasi
  load_state           std_msgs/Bool         yuklu mu (kalici)
  odometry/filtered    nav_msgs/Odometry     hiz
Cikti:
  status_marker        visualization_msgs/Marker (TEXT_VIEW_FACING, robot cercevesinde)

Bicimleme movera_tasks.status_text icinde (birim testli).
"""

import math

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String
from visualization_msgs.msg import Marker

from movera_tasks.status_text import format_status, survey_text


class StatusMarker(Node):
    def __init__(self):
        super().__init__("status_marker")
        self.frame = self.declare_parameter("frame", "base_footprint").value
        # ustten bakista yazi arabanin ustune binmesin: govdenin soluna (robot cercevesinde +y)
        self.offset_y = self.declare_parameter("offset_y", 2.0).value
        self.height = self.declare_parameter("height", 2.2).value
        self.loc = self.gnss = self.mission = self.loaded = self.speed = None
        self.create_subscription(String, "localization/status", lambda m: setattr(self, "loc", m.data), 10)
        self.create_subscription(String, "gnss/quality", lambda m: setattr(self, "gnss", m.data), 10)
        self.create_subscription(String, "mission/status", lambda m: setattr(self, "mission", m.data), 10)
        self.create_subscription(String, "survey/status", lambda m: setattr(self, "mission", survey_text(m.data)), 10)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Bool, "load_state", lambda m: setattr(self, "loaded", m.data), latched)
        self.create_subscription(Odometry, "odometry/filtered", self.on_odom, 10)
        self.pub = self.create_publisher(Marker, "status_marker", 10)
        self.create_timer(0.5, self.on_tick)

    def on_odom(self, msg):
        v = msg.twist.twist.linear
        self.speed = math.hypot(v.x, v.y)

    def on_tick(self):
        lines = format_status(self.loc, self.gnss, self.mission, self.loaded, self.speed)
        m = Marker()
        m.header.frame_id = self.frame
        m.header.stamp = self.get_clock().now().to_msg()
        m.ns = "status"
        m.type = Marker.TEXT_VIEW_FACING
        m.action = Marker.ADD if lines else Marker.DELETE
        m.pose.position.y = float(self.offset_y)
        m.pose.position.z = float(self.height)
        m.pose.orientation.w = 1.0
        m.scale.z = 0.45
        # koyu lacivert: acik gri harita ve costmap renkleri uzerinde okunur
        m.color.r, m.color.g, m.color.b, m.color.a = 0.05, 0.05, 0.35, 1.0
        m.text = "\n".join(lines)
        self.pub.publish(m)


def main():
    rclpy.init()
    node = StatusMarker()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
