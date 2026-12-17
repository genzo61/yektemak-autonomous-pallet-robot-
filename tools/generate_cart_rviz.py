#!/usr/bin/env python3
"""MOVERA Cart RViz izleme gorunumunu uretir: src/movera_navigation/rviz/movera_cart.rviz.

Gorunum uc sahada ortak (kapali / acik / karma, mapping / navigation / tasks): harita, birlesik ve
ham LiDAR, costmap'ler, plan, ayak izi, guvenlik alanlari, AMCL parcaciklari, hakemin fuzyon pozu, RTK, gorev durum
yazisi (movera_tasks status_marker) ve sehpa algilama isaretleri. Gelmeyen konu bos kalir.
Calistirma: python3 tools/generate_cart_rviz.py
"""
import os

import yaml

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "movera_navigation", "rviz", "movera_cart.rviz")


def topic(v, rel="Reliable", dur="Volatile", depth=5):
    return {"Depth": depth, "Durability Policy": dur, "History Policy": "Keep Last", "Reliability Policy": rel, "Value": v}
def scan(name, t, color, size, en):
    return {"Class": "rviz_default_plugins/LaserScan", "Name": name, "Enabled": en, "Value": en, "Topic": topic(t, "Best Effort"),
            "Style": "Flat Squares", "Size (m)": size, "Color Transformer": "FlatColor", "Color": color, "Alpha": 1,
            "Decay Time": 0, "Use Fixed Frame": True, "Position Transformer": "XYZ", "Selectable": True, "Axis": "Z"}
def gmap(name, t, scheme, alpha, en=True, upd=None):
    d = {"Class": "rviz_default_plugins/Map", "Name": name, "Enabled": en, "Value": en, "Alpha": alpha, "Color Scheme": scheme,
         "Draw Behind": scheme == "map", "Topic": topic(t, "Reliable", "Transient Local", 1), "Use Timestamp": False}
    if upd: d["Update Topic"] = topic(upd, "Reliable", "Volatile")
    return d
def path(name, t, color, w=0.05):
    return {"Class": "rviz_default_plugins/Path", "Name": name, "Enabled": True, "Value": True, "Topic": topic(t), "Color": color,
            "Alpha": 1, "Line Style": "Billboards", "Line Width": w, "Buffer Length": 1, "Pose Style": "None"}
def poly(name, t, color):
    return {"Class": "rviz_default_plugins/Polygon", "Name": name, "Enabled": True, "Value": True, "Topic": topic(t), "Color": color, "Alpha": 1}
def pose_cov(name, t, color, en=True):
    return {"Class": "rviz_default_plugins/PoseWithCovariance", "Name": name, "Enabled": en, "Value": en, "Topic": topic(t),
            "Shape": "Arrow", "Color": color, "Alpha": 1, "Shaft Length": 0.8, "Shaft Radius": 0.06, "Head Length": 0.3, "Head Radius": 0.15,
            "Covariance": {"Value": True, "Position": {"Value": True, "Color": color, "Alpha": 0.3, "Scale": 1},
                           "Orientation": {"Value": False}}}
def odom(name, t, color, en):
    return {"Class": "rviz_default_plugins/Odometry", "Name": name, "Enabled": en, "Value": en, "Topic": topic(t), "Keep": 1,
            "Shape": {"Value": "Arrow", "Color": color, "Alpha": 1, "Shaft Length": 0.8, "Shaft Radius": 0.06, "Head Length": 0.3, "Head Radius": 0.15},
            "Covariance": {"Value": False}, "Position Tolerance": 0.1, "Angle Tolerance": 0.1}
def group(name, items, en=True):
    return {"Class": "rviz_common/Group", "Name": name, "Enabled": en, "Value": en, "Displays": items}
displays = [
    {"Class": "rviz_default_plugins/Grid", "Name": "Grid", "Enabled": True, "Value": True, "Cell Size": 1, "Plane Cell Count": 60,
     "Color": "160; 160; 164", "Alpha": 0.25, "Plane": "XY", "Reference Frame": "<Fixed Frame>"},
    gmap("Harita", "/map", "map", 0.8),
    {"Class": "rviz_default_plugins/RobotModel", "Name": "Araba", "Enabled": True, "Value": True, "Alpha": 1,
     "Description Source": "Topic", "Description Topic": topic("/robot_description", "Reliable", "Transient Local"),
     "Visual Enabled": True, "Collision Enabled": False, "TF Prefix": ""},
    {"Class": "rviz_default_plugins/TF", "Name": "TF", "Enabled": False, "Value": False, "Show Names": True, "Show Axes": True, "Marker Scale": 0.5},
    group("LiDAR", [scan("Birlesik tarama (/scan)", "/scan", "255; 40; 40", 0.06, True),
                    scan("On-sol LiDAR (ham)", "/scan_fl_raw", "255; 170; 0", 0.04, False),
                    scan("Arka-sag LiDAR (ham)", "/scan_rr_raw", "0; 200; 255", 0.04, False)]),
    group("Nav2", [gmap("Global costmap", "/global_costmap/costmap", "costmap", 0.3, True, "/global_costmap/costmap_updates"),
                   gmap("Yerel costmap", "/local_costmap/costmap", "costmap", 0.5, True, "/local_costmap/costmap_updates"),
                   path("Global plan", "/plan", "25; 255; 0"),
                   poly("Ayak izi (yerel)", "/local_costmap/published_footprint", "255; 255; 0")]),
    group("Guvenlik (collision_monitor)", [poly("Dur alani", "/polygon_stop", "255; 0; 0"),
                                           poly("Yavasla alani", "/polygon_slowdown", "255; 170; 0")]),
    group("Konumlama", [
        {"Class": "nav2_rviz_plugins/ParticleCloud", "Name": "AMCL parcaciklari", "Enabled": True, "Value": True,
         "Topic": topic("/particle_cloud", "Best Effort"), "Color": "0; 180; 0", "Alpha": 1, "Shape": "Arrow (Flat)", "Min Arrow Length": 0.1, "Max Arrow Length": 0.3},
        pose_cov("Fuzyon pozu (hakem)", "/localization/pose", "255; 0; 255"),
        pose_cov("LiDAR pozu (AMCL)", "/localization/lidar_pose", "0; 255; 0", False),
        odom("RTK (GNSS)", "/localization/gnss_odom", "0; 170; 255", True),
        odom("EKF (odom)", "/odometry/filtered", "255; 85; 0", False)]),
    group("Gorev", [
        {"Class": "rviz_default_plugins/Marker", "Name": "Durum yazisi", "Enabled": True, "Value": True,
         "Topic": topic("/status_marker"), "Namespaces": {}},
        {"Class": "rviz_default_plugins/MarkerArray", "Name": "Sehpa algilama", "Enabled": True, "Value": True,
         "Topic": topic("/stand_detector/markers"), "Namespaces": {}},
        {"Class": "rviz_default_plugins/MarkerArray", "Name": "SLAM poz grafigi", "Enabled": False, "Value": False,
         "Topic": topic("/slam_toolbox/graph_visualization"), "Namespaces": {}}]),
]
cfg = {
 "Panels": [{"Class": "rviz_common/Displays", "Name": "Displays", "Help Height": 0, "Tree Height": 600},
            {"Class": "rviz_common/Views", "Name": "Views"},
            {"Class": "nav2_rviz_plugins/Navigation 2", "Name": "Navigation 2"}],
 "Visualization Manager": {
  "Class": "", "Name": "root", "Enabled": True, "Value": True, "Displays": displays,
  "Global Options": {"Background Color": "48; 48; 48", "Fixed Frame": "map", "Frame Rate": 30},
  "Tools": [{"Class": "rviz_default_plugins/MoveCamera"}, {"Class": "rviz_default_plugins/Select"},
            {"Class": "rviz_default_plugins/FocusCamera"}, {"Class": "rviz_default_plugins/Measure", "Line color": "128; 128; 0"},
            {"Class": "rviz_default_plugins/SetInitialPose", "Covariance x": 0.25, "Covariance y": 0.25, "Covariance yaw": 0.0685,
             "Topic": topic("/initialpose")},
            {"Class": "rviz_default_plugins/PublishPoint", "Single click": True, "Topic": topic("/clicked_point")},
            {"Class": "nav2_rviz_plugins/GoalTool"}],
  "Transformation": {"Current": {"Class": "rviz_default_plugins/TF"}},
  "Views": {"Current": {"Class": "rviz_default_plugins/TopDownOrtho", "Name": "Current View", "Angle": 0, "Scale": 40,
                        "X": 0.0, "Y": 0.0, "Target Frame": "base_footprint",
                        "Near Clip Distance": 0.01, "Invert Z Axis": False, "Value": "TopDownOrtho (rviz_default_plugins)"},
            "Saved": None}},
 "Window Geometry": {"Width": 1500, "Height": 950, "Hide Left Dock": False, "Hide Right Dock": True,
                     "Displays": {"collapsed": False}, "Navigation 2": {"collapsed": False}, "Views": {"collapsed": True}},
}
hdr = "# MOVERA Cart izleme gorunumu (map cercevesi, ustten). Kamera arabayi izler (Target Frame base_footprint). Uretilir: tools/generate_cart_rviz.py\n"
open(OUT, "w").write(hdr + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=200))
