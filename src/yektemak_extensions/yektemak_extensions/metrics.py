import json
import os

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from .core import MetricsAccumulator


class FleetMetrics(Node):
    def __init__(self):
        super().__init__("fleet_metrics")
        self.declare_parameter("output_file", "/tmp/yektemak_metrics.json")
        self.acc = MetricsAccumulator()
        self.pub = self.create_publisher(String, "/fleet/metrics", 10)
        self.create_subscription(String, "/fleet/state", self.on_state, 10)
        self.create_timer(2.0, self.publish)

    def on_state(self, msg):
        try:
            self.acc.update(json.loads(msg.data))
        except (ValueError, TypeError, KeyError):
            return

    def publish(self):
        snap = self.acc.snapshot()
        payload = json.dumps(snap)
        self.pub.publish(String(data=payload))
        path = self.get_parameter("output_file").value
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as stream:
                stream.write(payload + "\n")
            os.replace(tmp, path)
        except OSError as exc:
            self.get_logger().warn(f"Metrik dosyasi yazilamadi: {exc}")


def main():
    rclpy.init()
    node = FleetMetrics()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
