// Yektemak duzlemsel surus eklentisi (gazebo_ros_planar_move yerine).
//
// gazebo_ros_planar_move ile ayni sekilde her fizik adiminda govde hizini
// dogrudan ayarlar (tekerlek temasi yerine; yukluyken kararlidir). Farki:
//
//   * Komut bekcisi (cmd_timeout): son komuttan bu kadar sim-saniyesi gecince
//     hedef hiz sifirlanir. Gercek bir surucu da komut kesilince durur.
//     Neden gerekti: 3 robotlu liman demosunda Fast DDS altinda gzserver
//     icindeki cmd_vel aboneligi mesaj almayi birakti; planar_move son docking
//     komutunu (0.02 m/s ileri) sonsuza dek uyguladi, yuklu robot donemedi ve
//     kapidan sahanin disina surundu.
//   * Bekci tetiklenince bir kez uyari basar; komut geri gelince bilgi basar.
//   * Odometri = gercek konum (dunya cercevesi), planar_move ile ayni.
//
// SDF:
//   <plugin name="robot1planar_drive" filename="libyektemak_planar_drive.so">
//     <ros><remapping>cmd_vel:=/robot1/cmd_vel</remapping>
//          <remapping>odom:=/robot1/odom</remapping></ros>
//     <odometry_frame>robot1/odom</odometry_frame>
//     <robot_base_frame>robot1/base_footprint</robot_base_frame>
//     <publish_rate>50</publish_rate>
//     <cmd_timeout>0.5</cmd_timeout>
//   </plugin>

#include <gazebo/common/Events.hh>
#include <gazebo/physics/Model.hh>
#include <gazebo/physics/World.hh>
#include <gazebo/common/Plugin.hh>
#include <gazebo_ros/conversions/builtin_interfaces.hpp>
#include <gazebo_ros/conversions/geometry_msgs.hpp>
#include <gazebo_ros/node.hpp>

#include <geometry_msgs/msg/transform_stamped.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/transform_broadcaster.h>

#include <cmath>
#include <memory>
#include <mutex>
#include <string>

namespace yektemak
{

class PlanarDrive : public gazebo::ModelPlugin
{
public:
  void Load(gazebo::physics::ModelPtr model, sdf::ElementPtr sdf) override
  {
    model_ = model;
    node_ = gazebo_ros::Node::Get(sdf);
    odom_frame_ = sdf->Get<std::string>("odometry_frame", "odom").first;
    base_frame_ = sdf->Get<std::string>("robot_base_frame", "base_footprint").first;
    publish_tf_ = sdf->Get<bool>("publish_odom_tf", true).first;
    double rate = sdf->Get<double>("publish_rate", 50.0).first;
    publish_period_ = rate > 0.0 ? 1.0 / rate : 0.0;
    cmd_timeout_ = sdf->Get<double>("cmd_timeout", 0.5).first;
    cov_x_ = sdf->Get<double>("covariance_x", 0.0001).first;
    cov_y_ = sdf->Get<double>("covariance_y", 0.0001).first;
    cov_yaw_ = sdf->Get<double>("covariance_yaw", 0.001).first;

    cmd_sub_ = node_->create_subscription<geometry_msgs::msg::Twist>(
      // Derinlik 1: gzserver ROS is parcacigi yuk altinda geride kalirsa eski komutlar
      // sirayla uygulanmasin, her zaman en son komut gecerli olsun.
      "cmd_vel", rclcpp::QoS(1),
      [this](geometry_msgs::msg::Twist::SharedPtr msg) {
        std::lock_guard<std::mutex> lock(mutex_);
        cmd_ = *msg;
        last_cmd_ = model_->GetWorld()->SimTime();
        have_cmd_ = true;
      });
    odom_pub_ = node_->create_publisher<nav_msgs::msg::Odometry>("odom", rclcpp::QoS(1));
    if (publish_tf_) {
      tf_ = std::make_shared<tf2_ros::TransformBroadcaster>(node_);
    }
    update_conn_ = gazebo::event::Events::ConnectWorldUpdateBegin(
      std::bind(&PlanarDrive::OnUpdate, this, std::placeholders::_1));
    RCLCPP_INFO(node_->get_logger(), "Planar surus hazir (komut zaman asimi %.2f s)", cmd_timeout_);
  }

private:
  void OnUpdate(const gazebo::common::UpdateInfo & info)
  {
    geometry_msgs::msg::Twist cmd;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      bool fresh = have_cmd_ && (cmd_timeout_ <= 0.0 ||
        (info.simTime - last_cmd_).Double() <= cmd_timeout_);
      if (fresh) {
        cmd = cmd_;
      }
      if (fresh != fresh_prev_) {
        if (!fresh && moving(cmd_)) {
          RCLCPP_WARN(node_->get_logger(),
            "Komut zaman asimi (%.2f s): robot durduruluyor", cmd_timeout_);
        }
        fresh_prev_ = fresh;
      }
    }
    auto pose = model_->WorldPose();
    double yaw = pose.Rot().Yaw();
    double c = std::cos(yaw), s = std::sin(yaw);
    model_->SetLinearVel(ignition::math::Vector3d(
      cmd.linear.x * c - cmd.linear.y * s, cmd.linear.x * s + cmd.linear.y * c, 0.0));
    model_->SetAngularVel(ignition::math::Vector3d(0.0, 0.0, cmd.angular.z));

    if ((info.simTime - last_pub_).Double() < publish_period_) {
      return;
    }
    last_pub_ = info.simTime;
    PublishOdom(info.simTime, pose, c, s);
  }

  static bool moving(const geometry_msgs::msg::Twist & t)
  {
    return std::abs(t.linear.x) > 1e-3 || std::abs(t.linear.y) > 1e-3 || std::abs(t.angular.z) > 1e-3;
  }

  void PublishOdom(const gazebo::common::Time & now, const ignition::math::Pose3d & pose,
    double c, double s)
  {
    nav_msgs::msg::Odometry odom;
    odom.header.stamp = gazebo_ros::Convert<builtin_interfaces::msg::Time>(now);
    odom.header.frame_id = odom_frame_;
    odom.child_frame_id = base_frame_;
    odom.pose.pose = gazebo_ros::Convert<geometry_msgs::msg::Pose>(pose);
    auto lin = model_->WorldLinearVel();
    odom.twist.twist.linear.x = c * lin.X() + s * lin.Y();
    odom.twist.twist.linear.y = -s * lin.X() + c * lin.Y();
    odom.twist.twist.angular.z = model_->WorldAngularVel().Z();
    odom.pose.covariance[0] = cov_x_;
    odom.pose.covariance[7] = cov_y_;
    odom.pose.covariance[14] = 1e6;
    odom.pose.covariance[21] = 1e6;
    odom.pose.covariance[28] = 1e6;
    odom.pose.covariance[35] = cov_yaw_;
    odom.twist.covariance = odom.pose.covariance;
    odom_pub_->publish(odom);
    if (tf_) {
      geometry_msgs::msg::TransformStamped t;
      t.header = odom.header;
      t.child_frame_id = base_frame_;
      t.transform.translation.x = pose.Pos().X();
      t.transform.translation.y = pose.Pos().Y();
      t.transform.translation.z = pose.Pos().Z();
      t.transform.rotation = odom.pose.pose.orientation;
      tf_->sendTransform(t);
    }
  }

  gazebo::physics::ModelPtr model_;
  gazebo_ros::Node::SharedPtr node_;
  gazebo::event::ConnectionPtr update_conn_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr cmd_sub_;
  rclcpp::Publisher<nav_msgs::msg::Odometry>::SharedPtr odom_pub_;
  std::shared_ptr<tf2_ros::TransformBroadcaster> tf_;
  std::mutex mutex_;
  geometry_msgs::msg::Twist cmd_;
  gazebo::common::Time last_cmd_, last_pub_;
  bool have_cmd_{false}, fresh_prev_{false}, publish_tf_{true};
  std::string odom_frame_, base_frame_;
  double publish_period_{0.02}, cmd_timeout_{0.5}, cov_x_, cov_y_, cov_yaw_;
};

GZ_REGISTER_MODEL_PLUGIN(PlanarDrive)

}  // namespace yektemak
