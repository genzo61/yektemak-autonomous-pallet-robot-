#!/usr/bin/env python3
"""Bag'den map -> odom TF'ini cikarir: kayitli SLAM'in ciktisi, tekrar kosuda yeni SLAM yayinlar.

  python3 tools/bag_strip_map_tf.py <kayit_bag> <cikis_bag> [--gyro-bias RAD_S]

Saha launch dosyasinin record:=true ile aldigi bag icin (or. movera_site_indoor site.launch.py).
Cikis mcap formatindadir.

--gyro-bias: odom -> base_footprint'e sabit bir jiroskop sapmasi kadar yon kaymasi ekler (odometri
artislari kayan yone gore yeniden toplanir). Gazebo IMU sapmasini her koşuda rastgele sectigi icin
SLAM ayarlari tek kayitla kotu jiroskopta da denenebilsin diye.
"""
import argparse
import math

import rosbag2_py
from rclpy.serialization import deserialize_message, serialize_message
from tf2_msgs.msg import TFMessage


class GyroDrift:
    """odom -> base pozuna b*t yon kaymasi ekler; ilerleme artislari govde cercevesinde korunur."""

    def __init__(self, bias):
        self.bias = bias
        self.prev = None     # (t, x, y, yaw) gercek kayit
        self.out = None      # (x, y, yaw) kaydirilmis

    def apply(self, tf):
        t = tf.header.stamp.sec + tf.header.stamp.nanosec * 1e-9
        tr, q = tf.transform.translation, tf.transform.rotation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        if self.prev is None:
            self.prev, self.out = (t, tr.x, tr.y, yaw), (tr.x, tr.y, yaw)
            return
        pt, px, py, pyaw = self.prev
        if t < pt:          # ayni ya da eski damga: kaydirilmis son pozu kullan
            t = pt
        c, s = math.cos(pyaw), math.sin(pyaw)
        dx, dy = c * (tr.x - px) + s * (tr.y - py), -s * (tr.x - px) + c * (tr.y - py)
        dyaw = math.atan2(math.sin(yaw - pyaw), math.cos(yaw - pyaw))
        ox, oy, oyaw = self.out
        c, s = math.cos(oyaw), math.sin(oyaw)
        self.out = (ox + c * dx - s * dy, oy + s * dx + c * dy, oyaw + dyaw + self.bias * (t - pt))
        self.prev = (t, tr.x, tr.y, yaw)
        tr.x, tr.y = self.out[0], self.out[1]
        q.x = q.y = 0.0
        q.z, q.w = math.sin(self.out[2] / 2.0), math.cos(self.out[2] / 2.0)


def main(src, dst, frame="map", gyro_bias=0.0, odom="odom", base="base_footprint"):
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=src), rosbag2_py.ConverterOptions("cdr", "cdr"))
    writer = rosbag2_py.SequentialWriter()
    writer.open(rosbag2_py.StorageOptions(uri=dst, storage_id="mcap"), rosbag2_py.ConverterOptions("cdr", "cdr"))
    for topic in reader.get_all_topics_and_types():
        writer.create_topic(topic)
    removed = 0
    drift = GyroDrift(gyro_bias) if gyro_bias else None
    while reader.has_next():
        topic, data, stamp = reader.read_next()
        if topic == "/tf":
            msg = deserialize_message(data, TFMessage)
            keep = [t for t in msg.transforms if t.header.frame_id != frame]
            changed = len(keep) != len(msg.transforms)
            if changed:
                removed += 1
                if not keep:
                    continue
                msg.transforms = keep
            if drift:
                for t in keep:
                    if t.header.frame_id == odom and t.child_frame_id == base:
                        drift.apply(t)
                        changed = True
            if changed:
                data = serialize_message(msg)
        writer.write(topic, data, stamp)
    print(f"{removed} TF mesajindan '{frame}' cikarildi -> {dst}")
    if drift and drift.out:
        print(f"jiroskop sapmasi {gyro_bias} rad/s: son yon kaymasi {math.degrees(drift.out[2] - drift.prev[3]):.2f} derece")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--gyro-bias", type=float, default=0.0, help="rad/s, odom yonune eklenen sabit kayma")
    a = ap.parse_args()
    main(a.src, a.dst, gyro_bias=a.gyro_bias)
