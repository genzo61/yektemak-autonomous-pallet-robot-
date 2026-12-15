"""Kayitli SLAM haritasi uzerinde Nav2 gorevleri: rota dosyasindaki nav_goals noktalarini gezer.

Hedefler dunya cercevesinde verilir, haritanin 'map' cercevesine (harita cikarmanin basladigi
poz = home) cevrilir. Her hedef icin sure, sonuc ve gercek konuma gore varis hatasi yazilir.
"""

import math
import time

import rclpy
import yaml
from geometry_msgs.msg import PoseStamped
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from nav_msgs.msg import Odometry

from movera_mapping.route import map_origin, world_to_frame


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def main():
    rclpy.init()
    nav = BasicNavigator(node_name="nav_mission")
    nav.declare_parameter("route_file", "")
    nav.declare_parameter("result_file", "nav_result.yaml")
    nav.declare_parameter("localizer", "amcl")      # gnss modunda AMCL yok: robot_localization
    route = yaml.safe_load(open(nav.get_parameter("route_file").value))
    home = map_origin(route)
    truth = {}

    def on_gt(m):
        p = m.pose.pose
        truth["pose"] = (p.position.x, p.position.y, yaw_of(p.orientation))
    nav.create_subscription(Odometry, "ground_truth/odom", on_gt, 10)

    nav.waitUntilNav2Active(localizer=nav.get_parameter("localizer").value)
    results = []
    for k, g in enumerate(route["nav_goals"], 1):
        x, y, yaw = world_to_frame(g, home)
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = nav.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = x, y
        ps.pose.orientation.z, ps.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        t0 = time.time()
        s0 = nav.get_clock().now().nanoseconds * 1e-9
        nav.get_logger().info(f"hedef {k}: dunya ({g[0]:.1f}, {g[1]:.1f}, {math.degrees(g[2]):.0f} derece)")
        nav.goToPose(ps)
        while not nav.isTaskComplete():
            time.sleep(0.2)
        res = nav.getResult()
        dt = nav.get_clock().now().nanoseconds * 1e-9 - s0
        gx, gy, gyaw = truth.get("pose", (math.nan,) * 3)
        err = math.hypot(gx - g[0], gy - g[1])
        eyaw = math.degrees(abs(math.atan2(math.sin(gyaw - g[2]), math.cos(gyaw - g[2]))))
        ok = res == TaskResult.SUCCEEDED
        nav.get_logger().info(f"  -> {'BASARILI' if ok else res}  {dt:.0f} s, varis hatasi "
                              f"{err * 100:.1f} cm / {eyaw:.1f} derece (gercek konuma gore)")
        results.append({"goal": [float(v) for v in g], "succeeded": bool(ok), "sim_time_s": round(dt, 1),
                        "wall_time_s": round(time.time() - t0, 1),
                        "arrival_error_cm": round(err * 100, 1), "arrival_yaw_error_deg": round(eyaw, 2)})
    with open(nav.get_parameter("result_file").value, "w") as f:
        yaml.safe_dump({"goals": results}, f, sort_keys=False)
    nav.get_logger().info(f"NAV_MISSION_DONE {sum(r['succeeded'] for r in results)}/{len(results)}")
    nav.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
