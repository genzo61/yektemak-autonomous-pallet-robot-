// Yektemak duzlemsel surus eklentisi (Gazebo Harmonic / gz-sim 8 sistemi).
//
// Her fizik adiminda govde hizini dogrudan ayarlar (tekerlek temasi yerine;
// yukluyken kararlidir). Gazebo Classic surumundeki planar_drive ile ayni
// davranis:
//
//   * Komut bekcisi (cmd_timeout): son komuttan bu kadar sim-saniyesi gecince
//     hedef hiz sifirlanir. Gercek bir surucu da komut kesilince durur.
//   * Bekci tetiklenince bir kez uyari basar.
//   * Odometri = gercek konum (dunya cercevesi), odom -> base_footprint TF.
//
// ROS tarafi eklentinin icinde (rclcpp); ros_gz_bridge gerekmez.
//
// SDF:
//   <plugin name="yektemak::PlanarDrive" filename="yektemak_planar_drive">
//     <node_name>robot1_planar_drive</node_name>
//     <cmd_vel_topic>/robot1/cmd_vel</cmd_vel_topic>
//     <odom_topic>/robot1/odom</odom_topic>
//     <odometry_frame>robot1/odom</odometry_frame>
//     <robot_base_frame>robot1/base_footprint</robot_base_frame>
//     <publish_rate>50</publish_rate>
//     <cmd_timeout>0.5</cmd_timeout>
//   </plugin>

#include <gz/plugin/Register.hh>
#include <gz/sim/Link.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/System.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/AngularVelocityCmd.hh>
#include <gz/sim/components/LinearVelocityCmd.hh>

#include <geometry_msgs/msg/transform_stamped.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/transform_broadcaster.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

#include "ros_util.hpp"

namespace yektemak
{

class PlanarDrive
  : public gz::sim::System,
  public gz::sim::ISystemConfigure,
  public gz::sim::ISystemPreUpdate,
  public gz::sim::ISystemPostUpdate
{
public:
  ~PlanarDrive() override
  {
    if (executor_) {
      executor_->cancel();
    }
    if (spin_thread_.joinable()) {
      spin_thread_.join();
    }
  }

  void Configure(
    const gz::sim::Entity & entity, const std::shared_ptr<const sdf::Element> & sdf,
    gz::sim::EntityComponentManager & ecm, gz::sim::EventManager &) override
  {
    model_ = gz::sim::Model(entity);
    if (!model_.Valid(ecm)) {
      gzerr << "PlanarDrive bir modele eklenmeli" << std::endl;
      return;
    }
    const std::string name = model_.Name(ecm);
    auto node_name = sdfGet<std::string>(sdf, "node_name", name + "_planar_drive");
    auto cmd_topic = sdfGet<std::string>(sdf, "cmd_vel_topic", "cmd_vel");
    auto odom_topic = sdfGet<std::string>(sdf, "odom_topic", "odom");
    odom_frame_ = sdfGet<std::string>(sdf, "odometry_frame", "odom");
    base_frame_ = sdfGet<std::string>(sdf, "robot_base_frame", "base_footprint");
    publish_tf_ = sdfGet<bool>(sdf, "publish_odom_tf", true);
    double rate = sdfGet<double>(sdf, "publish_rate", 50.0);
    publish_period_ = rate > 0.0 ? 1.0 / rate : 0.0;
    cmd_timeout_ = sdfGet<double>(sdf, "cmd_timeout", 0.5);
    cov_x_ = sdfGet<double>(sdf, "covariance_x", 0.0001);
    cov_y_ = sdfGet<double>(sdf, "covariance_y", 0.0001);
    cov_yaw_ = sdfGet<double>(sdf, "covariance_yaw", 0.001);

    canonical_ = gz::sim::Link(model_.CanonicalLink(ecm));
    canonical_.EnableVelocityChecks(ecm, true);

    ensureRclcpp();
    node_ = std::make_shared<rclcpp::Node>(sanitizeNodeName(node_name));
    cmd_sub_ = node_->create_subscription<geometry_msgs::msg::Twist>(
      // Derinlik 1: her zaman en son komut gecerli olsun.
      cmd_topic, rclcpp::QoS(1),
      [this](geometry_msgs::msg::Twist::SharedPtr msg) {
        std::lock_guard<std::mutex> lock(mutex_);
        cmd_ = *msg;
        last_cmd_ = sim_time_.load();
        have_cmd_ = true;
      });
    odom_pub_ = node_->create_publisher<nav_msgs::msg::Odometry>(odom_topic, rclcpp::QoS(1));
    if (publish_tf_) {
      tf_ = std::make_shared<tf2_ros::TransformBroadcaster>(node_);
    }
    executor_ = std::make_shared<rclcpp::executors::SingleThreadedExecutor>();
    executor_->add_node(node_);
    spin_thread_ = std::thread([this]() {executor_->spin();});
    RCLCPP_INFO(node_->get_logger(), "Planar surus hazir (komut zaman asimi %.2f s)", cmd_timeout_);
  }

  void PreUpdate(const gz::sim::UpdateInfo & info, gz::sim::EntityComponentManager & ecm) override
  {
    if (!node_) {
      return;
    }
    const double now = toSec(info.simTime);
    sim_time_.store(now);
    if (info.paused) {
      return;
    }
    geometry_msgs::msg::Twist cmd;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      bool fresh = have_cmd_ && (cmd_timeout_ <= 0.0 || (now - last_cmd_) <= cmd_timeout_);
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
    // Model hiz komutlari model cercevesindedir (VelocityControl sistemi ile ayni).
    // z = 0: govde zemine paralel kalir, yerçekimi yerine planar hareket.
    const gz::math::Vector3d lin(cmd.linear.x, cmd.linear.y, 0.0);
    const gz::math::Vector3d ang(0.0, 0.0, cmd.angular.z);
    auto * lc = ecm.Component<gz::sim::components::LinearVelocityCmd>(model_.Entity());
    if (lc) {
      *lc = gz::sim::components::LinearVelocityCmd(lin);
    } else {
      ecm.CreateComponent(model_.Entity(), gz::sim::components::LinearVelocityCmd(lin));
    }
    auto * ac = ecm.Component<gz::sim::components::AngularVelocityCmd>(model_.Entity());
    if (ac) {
      *ac = gz::sim::components::AngularVelocityCmd(ang);
    } else {
      ecm.CreateComponent(model_.Entity(), gz::sim::components::AngularVelocityCmd(ang));
    }
  }

  void PostUpdate(const gz::sim::UpdateInfo & info, const gz::sim::EntityComponentManager & ecm)
  override
  {
    if (!node_ || info.paused) {
      return;
    }
    const double now = toSec(info.simTime);
    if (now - last_pub_ < publish_period_) {
      return;
    }
    last_pub_ = now;

    const gz::math::Pose3d pose = gz::sim::worldPose(model_.Entity(), ecm);
    const double yaw = pose.Rot().Yaw();
    const double c = std::cos(yaw), s = std::sin(yaw);
    gz::math::Vector3d lin, ang;
    if (auto v = canonical_.WorldLinearVelocity(ecm)) {lin = *v;}
    if (auto w = canonical_.WorldAngularVelocity(ecm)) {ang = *w;}

    nav_msgs::msg::Odometry odom;
    odom.header.stamp = toStamp(info.simTime);
    odom.header.frame_id = odom_frame_;
    odom.child_frame_id = base_frame_;
    odom.pose.pose.position.x = pose.Pos().X();
    odom.pose.pose.position.y = pose.Pos().Y();
    odom.pose.pose.position.z = pose.Pos().Z();
    odom.pose.pose.orientation.w = pose.Rot().W();
    odom.pose.pose.orientation.x = pose.Rot().X();
    odom.pose.pose.orientation.y = pose.Rot().Y();
    odom.pose.pose.orientation.z = pose.Rot().Z();
    odom.twist.twist.linear.x = c * lin.X() + s * lin.Y();
    odom.twist.twist.linear.y = -s * lin.X() + c * lin.Y();
    odom.twist.twist.angular.z = ang.Z();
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

private:
  static bool moving(const geometry_msgs::msg::Twist & t)
  {
    return std::abs(t.linear.x) > 1e-3 || std::abs(t.linear.y) > 1e-3 ||
           std::abs(t.angular.z) > 1e-3;
  }

  gz::sim::Model model_{gz::sim::kNullEntity};
  gz::sim::Link canonical_{gz::sim::kNullEntity};
  rclcpp::Node::SharedPtr node_;
  rclcpp::executors::SingleThreadedExecutor::SharedPtr executor_;
  std::thread spin_thread_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr cmd_sub_;
  rclcpp::Publisher<nav_msgs::msg::Odometry>::SharedPtr odom_pub_;
  std::shared_ptr<tf2_ros::TransformBroadcaster> tf_;
  std::mutex mutex_;
  geometry_msgs::msg::Twist cmd_;
  std::atomic<double> sim_time_{0.0};
  double last_cmd_{0.0}, last_pub_{-1e9};
  bool have_cmd_{false}, fresh_prev_{false}, publish_tf_{true};
  std::string odom_frame_, base_frame_;
  double publish_period_{0.02}, cmd_timeout_{0.5}, cov_x_{0}, cov_y_{0}, cov_yaw_{0};
};

}  // namespace yektemak

GZ_ADD_PLUGIN(
  yektemak::PlanarDrive, gz::sim::System,
  yektemak::PlanarDrive::ISystemConfigure,
  yektemak::PlanarDrive::ISystemPreUpdate,
  yektemak::PlanarDrive::ISystemPostUpdate)
GZ_ADD_PLUGIN_ALIAS(yektemak::PlanarDrive, "yektemak::PlanarDrive")
