#!/usr/bin/env python3
"""Bag'den map -> odom TF'ini cikarir: kayitli SLAM'in ciktisi, tekrar kosuda yeni SLAM yayinlar.

  python3 tools/bag_strip_map_tf.py <kayit_bag> <cikis_bag>

Saha launch dosyasinin record:=true ile aldigi bag icin (or. movera_site_indoor site.launch.py).
Cikis mcap formatindadir.
"""
import sys

import rosbag2_py
from rclpy.serialization import deserialize_message, serialize_message
from tf2_msgs.msg import TFMessage


def main(src, dst, frame="map"):
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=src), rosbag2_py.ConverterOptions("cdr", "cdr"))
    writer = rosbag2_py.SequentialWriter()
    writer.open(rosbag2_py.StorageOptions(uri=dst, storage_id="mcap"), rosbag2_py.ConverterOptions("cdr", "cdr"))
    for topic in reader.get_all_topics_and_types():
        writer.create_topic(topic)
    removed = 0
    while reader.has_next():
        topic, data, stamp = reader.read_next()
        if topic == "/tf":
            msg = deserialize_message(data, TFMessage)
            keep = [t for t in msg.transforms if t.header.frame_id != frame]
            if len(keep) != len(msg.transforms):
                removed += 1
                if not keep:
                    continue
                msg.transforms = keep
                data = serialize_message(msg)
        writer.write(topic, data, stamp)
    print(f"{removed} TF mesajindan '{frame}' cikarildi -> {dst}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
