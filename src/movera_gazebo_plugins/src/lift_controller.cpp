// Movera lift kontrolcusu (Gazebo Harmonic / gz-sim 8 sistemi)
//
// Classic'teki gazebo_ros2_control position_pid arayuzunun karsiligi: lift
// eklemini kuvvetle (PID) surer, yuklu palette gercekci davranir. Kazanclar
// profilden turetilir (movera_gazebo.xacro): kp = m w^2, kd = 2 z w m, ki = ki_ratio kp.
//
// Neden gz_ros2_control degil?  Jazzy gz_ros2_control position komutunu eklem hiz
// komutuna ceviriyor; bu kurulumda lift eklemi hic hareket etmedi (komut donanima
// ulasiyordu, olculdu). Ayni eklem gz-sim kuvvet kontrolcusuyle sorunsuz kalkiyor.
//
// Konu: <ns>/lift_controller/commands (std_msgs/Float64MultiArray, data[0] = hedef m)
//   - mission_manager ve elle komut (ros2 topic pub ...) degismeden calisir.
//
// SDF:
//   <plugin name="movera::LiftController" filename="movera_lift_controller">
//     <namespace>/robot1</namespace>
//     <joint_name>lift_platform_joint</joint_name>
//     <p_gain>..</p_gain><i_gain>..</i_gain><d_gain>..</d_gain><i_max>..</i_max>
//     <effort_max>5000</effort_max><min>0.0</min><max>0.18</max>
//     <max_velocity>0.02</max_velocity>   (istege bagli, m/s; 0 = sinirsiz)
//   </plugin>
//
// max_velocity > 0 ise PID'in hedefi komuta bu hizla yaklasir (gercek kriko / elektrikli
// silindir gibi). Verilmezse hedef aninda degisir (eski davranis).
//
//     <joint_state_rate>50</joint_state_rate>  (istege bagli, Hz; 0 = yayinlama)
//
// joint_state_rate > 0 ise eklem konumu/hizi <ns>/joint_states'e (sensor_msgs/JointState,
// simulasyon saati) bu hizda yayinlanir; robot_state_publisher tablanin TF'ini buradan uretir.
// gz-sim 8'in JointStatePublisher sistemi her fizik adiminda (500 Hz) yayinliyor ve hiz
// ayari yok: /joint_states ve /tf 500 Hz'e cikiyor, butun TF dinleyicileri (EKF, SLAM,
// AMCL, Nav2) bu yuku tasiyordu. Gercek kriko surucusu de durumunu birkac on Hz'de verir.

#include <gz/plugin/Register.hh>
#include <gz/sim/Joint.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/System.hh>
#include <gz/sim/components/JointForceCmd.hh>
#include <gz/sim/components/JointPosition.hh>
#include <gz/sim/components/JointVelocity.hh>

#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <memory>
#include <string>
#include <thread>

#include "ros_util.hpp"

namespace movera
{

class LiftController
  : public gz::sim::System,
  public gz::sim::ISystemConfigure,
  public gz::sim::ISystemPreUpdate
{
public:
  ~LiftController() override
  {
    spinner_.stop();
  }

  void Configure(
    const gz::sim::Entity & entity, const std::shared_ptr<const sdf::Element> & sdf,
    gz::sim::EntityComponentManager & ecm, gz::sim::EventManager &) override
  {
    gz::sim::Model model(entity);
    joint_name_ = sdfGet<std::string>(sdf, "joint_name", "lift_platform_joint");
    const auto & joint_name = joint_name_;
    joint_ = model.JointByName(ecm, joint_name);
    if (joint_ == gz::sim::kNullEntity) {
      gzerr << "LiftController: eklem bulunamadi: " << joint_name << std::endl;
      return;
    }
    lo_ = sdfGet<double>(sdf, "min", 0.0);
    hi_ = sdfGet<double>(sdf, "max", 1.0);
    const double emax = sdfGet<double>(sdf, "effort_max", 5000.0);
    const double imax = sdfGet<double>(sdf, "i_max", 100.0);
    kp_ = sdfGet<double>(sdf, "p_gain", 1000.0);
    ki_ = sdfGet<double>(sdf, "i_gain", 0.0);
    kd_ = sdfGet<double>(sdf, "d_gain", 100.0);
    vmax_ = sdfGet<double>(sdf, "max_velocity", 0.0);
    const double js_rate = sdfGet<double>(sdf, "joint_state_rate", 0.0);
    js_period_ = js_rate > 0.0 ? 1.0 / js_rate : 0.0;
    emax_ = emax;
    // Anti-windup: integral toplami, integral terimi i_max'i asmayacak sekilde kirpilir
    // (gz::math::PID sadece terimi kirpiyor; toplam birikip inisi saniyelerce kilitliyordu).
    iacc_max_ = ki_ > 0.0 ? imax / ki_ : 0.0;
    // Fizik sistemi eklem konumunu/hizini bu bilesenlere yazar
    if (!ecm.Component<gz::sim::components::JointPosition>(joint_)) {
      ecm.CreateComponent(joint_, gz::sim::components::JointPosition());
    }
    if (!ecm.Component<gz::sim::components::JointVelocity>(joint_)) {
      ecm.CreateComponent(joint_, gz::sim::components::JointVelocity());
    }

    auto ns = sdfGet<std::string>(sdf, "namespace", "");
    while (!ns.empty() && ns.back() == '/') {ns.pop_back();}
    ensureRclcpp();
    node_ = std::make_shared<rclcpp::Node>("lift_controller", ns.empty() ? "/" : ns);
    sub_ = node_->create_subscription<std_msgs::msg::Float64MultiArray>(
      "lift_controller/commands", rclcpp::QoS(10),
      [this](std_msgs::msg::Float64MultiArray::SharedPtr msg) {
        if (!msg->data.empty() && std::isfinite(msg->data[0])) {   // NaN clamp'ten gecer
          target_.store(std::clamp(msg->data[0], lo_, hi_));
        }
      });
    if (js_period_ > 0.0) {
      js_pub_ = node_->create_publisher<sensor_msgs::msg::JointState>("joint_states", rclcpp::QoS(10));
    }
    spinner_.start(node_);
    RCLCPP_INFO(node_->get_logger(), "Lift PID hazir (kp %.0f, ki %.0f, kd %.0f, sinir %.0f N)",
      kp_, ki_, kd_, emax);
  }

  void PreUpdate(const gz::sim::UpdateInfo & info, gz::sim::EntityComponentManager & ecm) override
  {
    if (joint_ == gz::sim::kNullEntity || info.paused) {
      return;
    }
    auto * pos = ecm.Component<gz::sim::components::JointPosition>(joint_);
    if (!pos || pos->Data().empty()) {
      return;
    }
    auto * vel = ecm.Component<gz::sim::components::JointVelocity>(joint_);
    const double v = (vel && !vel->Data().empty()) ? vel->Data()[0] : 0.0;
    const double dt = std::chrono::duration<double>(info.dt).count();
    const double goal = target_.load();
    if (vmax_ > 0.0) {
      if (!ramp_init_) {
        setpoint_ = pos->Data()[0];
        ramp_init_ = true;
      }
      setpoint_ += std::clamp(goal - setpoint_, -vmax_ * dt, vmax_ * dt);
    } else {
      setpoint_ = goal;
    }
    publishJointState(info, pos->Data()[0], v);
    const double e = setpoint_ - pos->Data()[0];
    iacc_ = std::clamp(iacc_ + e * dt, -iacc_max_, iacc_max_);
    // Turev olculen hizdan (hedef degisiminde darbe yok)
    const double force = std::clamp(kp_ * e + ki_ * iacc_ - kd_ * v, -emax_, emax_);
    auto * f = ecm.Component<gz::sim::components::JointForceCmd>(joint_);
    if (f) {
      *f = gz::sim::components::JointForceCmd({force});
    } else {
      ecm.CreateComponent(joint_, gz::sim::components::JointForceCmd({force}));
    }
  }

private:
  void publishJointState(const gz::sim::UpdateInfo & info, double position, double velocity)
  {
    if (!js_pub_) {
      return;
    }
    const double t = std::chrono::duration<double>(info.simTime).count();
    if (t >= js_last_ && t - js_last_ < js_period_ - 1e-9) {   // t < js_last_: dunya sifirlandi
      return;
    }
    js_last_ = t;
    sensor_msgs::msg::JointState msg;
    const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(info.simTime).count();
    msg.header.stamp.sec = static_cast<int32_t>(ns / 1000000000LL);
    msg.header.stamp.nanosec = static_cast<uint32_t>(ns % 1000000000LL);
    msg.name = {joint_name_};
    msg.position = {position};
    msg.velocity = {velocity};
    js_pub_->publish(msg);
  }

  std::string joint_name_;
  double js_period_{0.0}, js_last_{-1e9};
  rclcpp::Publisher<sensor_msgs::msg::JointState>::SharedPtr js_pub_;
  gz::sim::Entity joint_{gz::sim::kNullEntity};
  double kp_{0}, ki_{0}, kd_{0}, emax_{0}, iacc_{0}, iacc_max_{0};
  double vmax_{0.0}, setpoint_{0.0};
  bool ramp_init_{false};
  std::atomic<double> target_{0.0};
  double lo_{0.0}, hi_{1.0};
  rclcpp::Node::SharedPtr node_;
  NodeSpinner spinner_;
  rclcpp::Subscription<std_msgs::msg::Float64MultiArray>::SharedPtr sub_;
};

}  // namespace movera

GZ_ADD_PLUGIN(
  movera::LiftController, gz::sim::System,
  movera::LiftController::ISystemConfigure,
  movera::LiftController::ISystemPreUpdate)
GZ_ADD_PLUGIN_ALIAS(movera::LiftController, "movera::LiftController")
