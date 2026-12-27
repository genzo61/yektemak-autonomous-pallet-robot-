"""Saha bolgeleri dugumu: yasak bolge maskesi (Nav2 KeepoutFilter) + bolgeye gore hiz siniri.
Cekirdek movera_mapping.zones (birim testli).

  map                      OccupancyGrid (latched) maske geometrisi icin
  blocked_zones/add        PointStamped (map): gecici engel (stuck_monitor), point.z > 0 ise yaricap;
                                 blocked_ttl sonra kalkar
  load_state               Bool (latched): yuklu mu; yasak bolge payi buyur
  <speed_in_topic>         SpeedLimit: gorev katmaninin istegi (yuklu %50 vb.)
  ->
  keepout_filter_info      nav2_msgs/CostmapFilterInfo (latched)
  keepout_filter_mask      OccupancyGrid (latched): 100 yasak, 0 serbest
  <speed_out_topic>        SpeedLimit: min(gorev, bolge). Hibritte hakemin girisine, digerlerinde
                           controller_server'a gider (bkz. cart_navigation.launch.py)
  zones/status             String JSON: bulunulan hiz bolgesi, gecici engel sayisi (1 Hz)

Hiz bolgesi robot merkezinin (map -> base TF) bulundugu yere gore secilir.
"""

import json

import numpy as np
import rclpy
import yaml
from geometry_msgs.msg import PointStamped
from nav2_msgs.msg import CostmapFilterInfo, SpeedLimit
from nav_msgs.msg import OccupancyGrid
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from std_msgs.msg import Bool, String
from tf2_ros import Buffer, TransformException, TransformListener

from movera_mapping.zones import Grid, ZoneMap, combine_percent


class ZoneServer(Node):

    def __init__(self):
        super().__init__("zone_server")
        p = self.declare_parameter
        p("zones_file", "")
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        p("speed_in_topic", "speed_limit")
        p("speed_out_topic", "speed_limit_effective")
        p("blocked_ttl", 120.0)        # s: engel kaldirilinca yol bu kadar sonra yeniden acilir
        p("blocked_radius", 0.6)
        # m: robot merkezinin bolgeye en az uzakligi; bkz. zones.keepout_mask. Donerken de tasmamak icin
        # footprint'in dis yaricapi verilir (robot_profile.swept_radius). Yuk govdeden genis: yukluyken
        # (load_state) buyuk pay gecerli. Yuklu payi 0 ise bos pay kullanilir.
        p("keepout_margin", 0.85)
        p("keepout_margin_loaded", 0.0)
        p("mask_topic", "/keepout_filter_mask")   # maliyet haritalari kendi ad alaninda: mutlak ad
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        d = {}
        if g("zones_file"):
            with open(g("zones_file")) as f:
                d = yaml.safe_load(f) or {}
        self.zones = ZoneMap.from_dict(d)
        self.map_frame, self.base_frame = g("map_frame"), g("base_frame")
        self.mask_topic = g("mask_topic")
        self.loaded = False
        self.grid = None
        self.header_map = None
        self.mission = 0.0
        self.zone_pct, self.zone_name = 100.0, None
        self.last_out = None

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        reliable = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        self.create_subscription(OccupancyGrid, "map", self._on_map, latched)
        self.create_subscription(Bool, "load_state", self._on_load, latched)
        self.create_subscription(PointStamped, "blocked_zones/add", self._on_blocked, 10)
        self.create_subscription(SpeedLimit, g("speed_in_topic"), self._on_mission, reliable)
        self.info_pub = self.create_publisher(CostmapFilterInfo, "keepout_filter_info", latched)
        self.mask_pub = self.create_publisher(OccupancyGrid, self.mask_topic, latched)
        self.speed_pub = self.create_publisher(SpeedLimit, g("speed_out_topic"), reliable)
        self.status_pub = self.create_publisher(String, "zones/status", 10)
        self.create_timer(0.5, self._on_tick)
        self.create_timer(1.0, self._on_status)
        self.get_logger().info(f"Bolgeler: {len(self.zones.keepout)} yasak, {len(self.zones.speed)} hiz")

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_map(self, msg):
        i = msg.info
        self.grid = Grid(i.width, i.height, i.resolution, (i.origin.position.x, i.origin.position.y))
        self.header_map = msg
        info = CostmapFilterInfo()
        info.header.frame_id = self.map_frame
        info.header.stamp = self.get_clock().now().to_msg()
        info.type = 0                    # KEEPOUT
        info.filter_mask_topic = self.mask_topic
        info.base = 0.0
        info.multiplier = 1.0
        self.info_pub.publish(info)
        self.publish_mask()

    def margin(self):
        g = lambda n: float(self.get_parameter(n).value)  # noqa: E731
        return max(g("keepout_margin"), g("keepout_margin_loaded")) if self.loaded else g("keepout_margin")

    def _on_load(self, msg):
        if msg.data != self.loaded:
            self.loaded = msg.data
            self.publish_mask()

    def publish_mask(self):
        if self.grid is None:
            return
        src = self.header_map
        m = OccupancyGrid()
        m.header.frame_id = self.map_frame
        m.header.stamp = self.get_clock().now().to_msg()
        m.info = src.info
        m.data = self.zones.keepout_mask(self.grid, self.margin()).ravel().astype(np.int8).tolist()
        self.mask_pub.publish(m)

    def _on_blocked(self, msg):
        r = msg.point.z if msg.point.z > 0.0 else float(self.get_parameter("blocked_radius").value)
        ttl = float(self.get_parameter("blocked_ttl").value)
        p = msg.point
        new = self.zones.add_blocked(self.now(), p.x, p.y, r, ttl)
        self.get_logger().warn(f"Gecici engel {'eklendi' if new else 'guncellendi'}: ({p.x:.2f}, {p.y:.2f}) "
                               f"r {r:.2f} m, {ttl:.0f} s")
        self.publish_mask()

    def _on_mission(self, msg):
        self.mission = msg.speed_limit if msg.percentage else 0.0
        self.publish_speed(force=True)

    def publish_speed(self, force=False):
        val = combine_percent(self.mission, self.zone_pct)
        if force or val != self.last_out:
            self.last_out = val
            m = SpeedLimit()
            m.percentage = True
            m.speed_limit = float(val)
            self.speed_pub.publish(m)

    def _on_tick(self):
        if self.zones.expire(self.now()):
            self.get_logger().info("Gecici engel suresi doldu, kaldirildi")
            self.publish_mask()
        try:
            t = self.tf.lookup_transform(self.map_frame, self.base_frame, Time()).transform.translation
        except TransformException:
            return
        pct, name = self.zones.speed_at(t.x, t.y)
        if name != self.zone_name:
            self.get_logger().info(f"Hiz bolgesi: {self.zone_name or '-'} -> {name or '-'} (%{pct:.0f})")
            self.zone_name, self.zone_pct = name, pct
        self.publish_speed()

    def _on_status(self):
        self.status_pub.publish(String(data=json.dumps({
            "speed_zone": self.zone_name, "zone_percent": self.zone_pct, "speed_limit": self.last_out,
            "loaded": self.loaded, "keepout_margin": round(self.margin(), 3),
            "blocked": [[round(b.x, 2), round(b.y, 2), round(b.radius, 2), round(b.expires - self.now(), 0)]
                        for b in self.zones.blocked]})))


def main():
    rclpy.init()
    node = ZoneServer()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
