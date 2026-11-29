"""Gazebo Harmonic varlik servisleri (gazebo_msgs yerine ros_gz_interfaces).

yektemak_gazebo/launch/gz_common.py dunya servislerini sabit ROS adlarina koprular:
  /gz/set_pose  (ros_gz_interfaces/srv/SetEntityPose)  <- /world/<w>/set_pose
  /gz/create    (ros_gz_interfaces/srv/SpawnEntity)    <- /world/<w>/create
  /gz/remove    (ros_gz_interfaces/srv/DeleteEntity)   <- /world/<w>/remove
  /gz/pose_info (tf2_msgs/msg/TFMessage, lazy)         <- /world/<w>/pose/info
Boylece uygulamalar dunya adini bilmek zorunda kalmaz.
Gazebo yoksa (hafif filo) servisler hazir olmaz; cagri yapan taraf ready() ile bakar.
"""

import math

from ros_gz_interfaces.msg import Entity
from ros_gz_interfaces.srv import DeleteEntity, SetEntityPose, SpawnEntity

SET_POSE, CREATE, REMOVE, POSE_INFO = "/gz/set_pose", "/gz/create", "/gz/remove", "/gz/pose_info"


class GzEntities:
    def __init__(self, node, spawn=False):
        self.node = node
        self.set_pose_cli = node.create_client(SetEntityPose, SET_POSE)
        self.create_cli = node.create_client(SpawnEntity, CREATE) if spawn else None
        self.remove_cli = node.create_client(DeleteEntity, REMOVE) if spawn else None

    def ready(self):
        return self.set_pose_cli.service_is_ready()

    def spawn_ready(self):
        return self.create_cli is not None and self.create_cli.service_is_ready()

    def set_pose(self, name, x, y, z, yaw=None, qz=None, qw=None):
        req = SetEntityPose.Request()
        req.entity.name, req.entity.type = name, Entity.MODEL
        p = req.pose
        p.position.x, p.position.y, p.position.z = float(x), float(y), float(z)
        if yaw is not None:
            qz, qw = math.sin(yaw / 2.0), math.cos(yaw / 2.0)
        p.orientation.z, p.orientation.w = float(qz or 0.0), float(1.0 if qw is None else qw)
        return self.set_pose_cli.call_async(req)

    def spawn(self, name, sdf, x=0.0, y=0.0, z=0.0):
        req = SpawnEntity.Request()
        f = req.entity_factory
        f.name, f.sdf, f.allow_renaming = name, sdf, False
        f.pose.position.x, f.pose.position.y, f.pose.position.z = float(x), float(y), float(z)
        f.pose.orientation.w = 1.0
        return self.create_cli.call_async(req)

    def remove(self, name):
        req = DeleteEntity.Request()
        req.entity.name, req.entity.type = name, Entity.MODEL
        return self.remove_cli.call_async(req)
