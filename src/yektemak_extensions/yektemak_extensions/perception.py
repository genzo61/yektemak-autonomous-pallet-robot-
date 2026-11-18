import json

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from .core import visible_tags


class PalletPerception(Node):
    def __init__(self):
        super().__init__("pallet_perception")
        self.pub = self.create_publisher(String, "/fleet/perception", 10)
        self.create_subscription(String, "/fleet/state", self.on_state, 10)

    def on_state(self, msg):
        try:
            state = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        detections = {r["name"]: visible_tags(r, state.get("stations", []))
                      for r in state.get("robots", []) if r.get("state") != "offline"}
        self.pub.publish(String(data=json.dumps({"detections": detections})))


def main():
    rclpy.init()
    node = PalletPerception()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
