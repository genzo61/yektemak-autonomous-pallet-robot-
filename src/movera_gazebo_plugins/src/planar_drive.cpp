// Movera duzlemsel surus eklentisi (Gazebo Harmonic / gz-sim 8 sistemi).
//
// Govdeye, hedef hiza goturen kuvvet ve tork uygular (PI hiz takibi, tekerlek
// temasi yerine; yukluyken kararlidir). Model hiz komutu kullanilmaz: DART'ta
// govdeyi tek parca surup lift eklemini donduruyordu. Classic surumdeki
// planar_drive ile ayni dis davranis:
//
//   * Komut bekcisi (cmd_timeout): son komuttan bu kadar sim-saniyesi gecince
//     hedef hiz sifirlanir. Gercek bir surucu da komut kesilince durur.
//   * Bekci tetiklenince bir kez uyari basar.
//   * Odometri = gercek konum (dunya cercevesi), odom -> base_footprint TF.
//
// ROS tarafi eklentinin icinde (rclcpp); ros_gz_bridge gerekmez.
//
// SDF:
//   <plugin name="movera::PlanarDrive" filename="movera_planar_drive">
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
#include <gz/sim/components/Inertial.hh>

#include <geometry_msgs/msg/transform_stamped.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/transform_broadcaster.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "drive_core.hpp"
#include "ros_util.hpp"

namespace movera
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
    spinner_.stop();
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
    watchdog_ = CommandWatchdog(cmd_timeout_);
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
        if (!watchdog_.set(msg->linear.x, msg->linear.y, msg->angular.z, sim_time_.load())) {
          RCLCPP_ERROR_THROTTLE(node_->get_logger(), throttle_clock_, 2000,
            "Gecersiz hiz komutu (NaN / sonsuz): robot durduruluyor");
        }
      });
    odom_pub_ = node_->create_publisher<nav_msgs::msg::Odometry>(odom_topic, rclcpp::QoS(1));
    if (publish_tf_) {
      tf_ = std::make_shared<tf2_ros::TransformBroadcaster>(node_);
    }
    spinner_.start(node_);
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
    if (now < last_step_) {
      // Dunya sifirlandi: integral ve yayin zamani eski saatten kalmasin
      ix_ = iy_ = iw_ = 0.0;
      last_pub_ = -1e9;
    }
    last_step_ = now;
    DriveCommand cmd;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      cmd = watchdog_.current(now);
      const bool fresh = watchdog_.fresh(now);
      if (fresh != fresh_prev_) {
        if (!fresh && moving(watchdog_.last())) {
          RCLCPP_WARN(node_->get_logger(),
            "Komut zaman asimi (%.2f s): robot durduruluyor", cmd_timeout_);
        }
        fresh_prev_ = fresh;
      }
    }
    if (!mass_ready_) {
      ComputeMassProperties(ecm);
    }
    // Kuvvet tabanli hiz takibi (PI). Model hiz komutu (LinearVelocityCmd) DART'ta
    // tum govdeyi tek parca surup lift eklemini donduruyordu; kuvvetle surunce
    // eklemler serbest kalir. Hedef hiz govde cercevesinde (vy = 0 yanal kaymayi da onler).
    const gz::math::Pose3d pose = gz::sim::worldPose(model_.Entity(), ecm);
    const double yaw = pose.Rot().Yaw();
    const double c = std::cos(yaw), s = std::sin(yaw);
    gz::math::Vector3d v, w;
    if (auto lv = canonical_.WorldLinearVelocity(ecm)) {v = *lv;}
    if (auto av = canonical_.WorldAngularVelocity(ecm)) {w = *av;}
    const double vx = c * v.X() + s * v.Y();      // govde cercevesi
    const double vy = -s * v.X() + c * v.Y();
    const double dt = std::chrono::duration<double>(info.dt).count();
    const double ex = cmd.vx - vx, ey = cmd.vy - vy, ew = cmd.wz - w.Z();
    // Anti-windup: integral terimi tek basina kuvvet sinirini asamaz (lim = sinir / ki).
    // Yoksa engele dayaninca integral sisip kuvveti onlarca saniye tavanda tutuyor; o surtunme
    // donmeyi ve geri gitmeyi de kilitliyordu.
    auto integ = [&](double & acc, double e, double lim) {
        acc = std::clamp(acc + e * dt, -lim, lim);
      };
    const double kp = mass_ / kTau, ki = kp / kTi;
    const double kpw = izz_ / kTau, kiw = kpw / kTi;
    const double amax = 3.0 * mass_, wmax = 6.0 * izz_;   // ivme siniri (engel itmede patlamasin)
    integ(ix_, ex, amax / ki); integ(iy_, ey, amax / ki); integ(iw_, ew, wmax / kiw);
    const double fx = std::clamp(kp * ex + ki * ix_, -amax, amax);
    const double fy = std::clamp(kp * ey + ki * iy_, -amax, amax);
    const double tz = std::clamp(kpw * ew + kiw * iw_, -wmax, wmax);
    const gz::math::Vector3d force(c * fx - s * fy, s * fx + c * fy, 0.0);
    canonical_.AddWorldWrench(ecm, force, gz::math::Vector3d(0, 0, tz), com_offset_);
  }

  // Modelin toplam kutlesi, agirlik merkezi (kanonik link cercevesinde) ve
  // agirlik merkezinden gecen dikey eksene gore eylemsizligi.
  void ComputeMassProperties(const gz::sim::EntityComponentManager & ecm)
  {
    struct Part {double m; gz::math::Vector3d c; double izz;};
    std::vector<Part> parts;
    const gz::math::Pose3d canon = gz::sim::worldPose(canonical_.Entity(), ecm);
    double m = 0.0;
    gz::math::Vector3d com;
    for (auto link_e : model_.Links(ecm)) {
      auto * in = ecm.Component<gz::sim::components::Inertial>(link_e);
      if (!in) {continue;}
      const auto & mm = in->Data().MassMatrix();
      // link agirlik merkezi, kanonik link cercevesinde
      const gz::math::Pose3d lp = canon.Inverse() * gz::sim::worldPose(link_e, ecm) * in->Data().Pose();
      parts.push_back({mm.Mass(), lp.Pos(), mm.DiagonalMoments().Z()});
      m += mm.Mass();
      com += mm.Mass() * lp.Pos();
    }
    if (m <= 0.0) {return;}
    com /= m;
    double izz = 0.0;
    for (const auto & p : parts) {
      const double dx = p.c.X() - com.X(), dy = p.c.Y() - com.Y();
      izz += p.izz + p.m * (dx * dx + dy * dy);
    }
    mass_ = m; izz_ = std::max(izz, 1e-3); com_offset_ = com; mass_ready_ = true;
    RCLCPP_INFO(node_->get_logger(), "Govde kutlesi %.1f kg, Izz %.2f kg m2, agirlik merkezi z %.3f m",
      mass_, izz_, com_offset_.Z());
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
  static bool moving(const DriveCommand & c)
  {
    return std::abs(c.vx) > 1e-3 || std::abs(c.vy) > 1e-3 || std::abs(c.wz) > 1e-3;
  }

  gz::sim::Model model_{gz::sim::kNullEntity};
  gz::sim::Link canonical_{gz::sim::kNullEntity};
  rclcpp::Node::SharedPtr node_;
  NodeSpinner spinner_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr cmd_sub_;
  rclcpp::Publisher<nav_msgs::msg::Odometry>::SharedPtr odom_pub_;
  std::shared_ptr<tf2_ros::TransformBroadcaster> tf_;
  std::mutex mutex_;
  CommandWatchdog watchdog_;
  rclcpp::Clock throttle_clock_{RCL_STEADY_TIME};
  std::atomic<double> sim_time_{0.0};
  double last_step_{-1e9}, last_pub_{-1e9};
  bool fresh_prev_{false}, publish_tf_{true};
  std::string odom_frame_, base_frame_;
  double publish_period_{0.02}, cmd_timeout_{0.5}, cov_x_{0}, cov_y_{0}, cov_yaw_{0};
  // Kuvvet kontrolu: zaman sabiti (s) ve integral suresi (s)
  static constexpr double kTau = 0.05, kTi = 0.5;
  bool mass_ready_{false};
  double mass_{100.0}, izz_{10.0}, ix_{0}, iy_{0}, iw_{0};
  gz::math::Vector3d com_offset_;
};

}  // namespace movera

GZ_ADD_PLUGIN(
  movera::PlanarDrive, gz::sim::System,
  movera::PlanarDrive::ISystemConfigure,
  movera::PlanarDrive::ISystemPreUpdate,
  movera::PlanarDrive::ISystemPostUpdate)
GZ_ADD_PLUGIN_ALIAS(movera::PlanarDrive, "movera::PlanarDrive")
