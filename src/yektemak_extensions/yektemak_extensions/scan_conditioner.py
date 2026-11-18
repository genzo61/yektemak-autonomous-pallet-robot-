import json

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from .core import condition_ranges


class ScanConditioner(Node):
    def __init__(self):
        super().__init__("scan_conditioner")
        self.declare_parameter("input_topic", "scan")
        self.declare_parameter("output_topic", "scan_conditioned")
        self.mode, self.seq = "clear", 0
        self.pub = self.create_publisher(LaserScan, self.get_parameter("output_topic").value,
                                         qos_profile_sensor_data)
        self.create_subscription(LaserScan, self.get_parameter("input_topic").value, self.on_scan,
                                 qos_profile_sensor_data)
        self.create_subscription(String, "/environment/weather", self.on_weather, 10)

    def on_weather(self, msg):
        try:
            mode = json.loads(msg.data).get("mode", "clear")
        except (ValueError, TypeError):
            mode = msg.data
        if mode in ("clear", "rain", "fog"):
            self.mode = mode

    def on_scan(self, msg):
        out = LaserScan()
        out.header, out.angle_min, out.angle_max = msg.header, msg.angle_min, msg.angle_max
        out.angle_increment, out.time_increment, out.scan_time = msg.angle_increment, msg.time_increment, msg.scan_time
        out.range_min = msg.range_min
        out.range_max = min(msg.range_max, {"clear": msg.range_max, "rain": 18.0, "fog": 9.0}[self.mode])
        out.ranges = condition_ranges(msg.ranges, self.mode, self.seq)
        out.intensities = msg.intensities
        self.seq += 1
        self.pub.publish(out)


def main():
    rclpy.init()
    node = ScanConditioner()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
