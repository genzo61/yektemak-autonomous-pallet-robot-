// Yektemak palet baglayici (Gazebo Harmonic / gz-sim 8 sistemi)
//
// Neden gerekli?
//   Robotu planar_drive suruyor (govde hizi disaridan zorlanir). Bu durumda
//   surtunme ustteki paleti tasiyamiyor; palet robotun ustunden kayiyor.
//   Gercek robotta palet lift tablasina yuk agirligi ve surtunmeyle kilitlenir;
//   simulasyonda bunu sabit (detachable) bir eklemle taklit ederiz.
//
// SDF:
//   <plugin name="yektemak::PalletAttacher" filename="yektemak_pallet_attacher">
//     <namespace>/robot1</namespace>
//     <parent_link>lift_platform_link</parent_link>
//     <target_prefix>pallet</target_prefix>
//   </plugin>
//
// Servis:  <ns>/pallet_attacher/attach  (std_srvs/SetBool)
//   data=true  -> lift tablasinin tam ustundeki paleti bagla
//   data=false -> bagli paleti birak
// Konu:    <ns>/pallet_attacher/attached (std_msgs/String, bagli paletin adi ya da "")

#include <gz/plugin/Register.hh>
#include <gz/sim/Link.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/System.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/DetachableJoint.hh>
#include <gz/sim/components/Model.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/ParentEntity.hh>

#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include <std_srvs/srv/set_bool.hpp>

#include <chrono>
#include <cmath>
#include <future>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

#include "ros_util.hpp"

namespace yektemak
{

class PalletAttacher
  : public gz::sim::System,
  public gz::sim::ISystemConfigure,
  public gz::sim::ISystemPreUpdate
{
public:
  ~PalletAttacher() override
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
      gzerr << "PalletAttacher bir modele eklenmeli" << std::endl;
      return;
    }
    auto ns = sdfGet<std::string>(sdf, "namespace", "");
    parent_link_name_ = sdfGet<std::string>(sdf, "parent_link", "lift_platform_link");
    target_prefix_ = sdfGet<std::string>(sdf, "target_prefix", "pallet");
    max_xy_ = sdfGet<double>(sdf, "max_xy_distance", 0.25);
    max_yaw_ = sdfGet<double>(sdf, "max_yaw_error", 0.35);

    parent_link_ = model_.LinkByName(ecm, parent_link_name_);
    ensureRclcpp();
    std::string ns_clean = ns;
    while (!ns_clean.empty() && ns_clean.back() == '/') {ns_clean.pop_back();}
    node_ = std::make_shared<rclcpp::Node>(
      "pallet_attacher", ns_clean.empty() || ns_clean == "/" ? "/" : ns_clean);
    if (parent_link_ == gz::sim::kNullEntity) {
      RCLCPP_ERROR(node_->get_logger(), "Link bulunamadi: %s", parent_link_name_.c_str());
      return;
    }

    auto qos = rclcpp::QoS(1).transient_local();
    status_pub_ = node_->create_publisher<std_msgs::msg::String>("pallet_attacher/attached", qos);
    PublishStatus();
    service_ = node_->create_service<std_srvs::srv::SetBool>(
      "pallet_attacher/attach",
      std::bind(&PalletAttacher::OnRequest, this, std::placeholders::_1, std::placeholders::_2));

    executor_ = std::make_shared<rclcpp::executors::SingleThreadedExecutor>();
    executor_->add_node(node_);
    spin_thread_ = std::thread([this]() {executor_->spin();});
    RCLCPP_INFO(node_->get_logger(), "Palet baglayici hazir (link: %s)", parent_link_name_.c_str());
  }

  // Servis cagrisi fizik dongusu disinda gelir; asil isi PreUpdate icinde yapariz
  // (ECM'ye sadece simulasyon is parcacigindan dokunulur).
  void PreUpdate(const gz::sim::UpdateInfo &, gz::sim::EntityComponentManager & ecm) override
  {
    std::unique_ptr<Pending> p;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (!pending_) {
        return;
      }
      p = std::move(pending_);
    }
    p->result.set_value(p->attach ? Attach(ecm) : Detach(ecm));
  }

private:
  struct Pending
  {
    bool attach;
    std::promise<std::pair<bool, std::string>> result;
  };

  void OnRequest(
    const std::shared_ptr<std_srvs::srv::SetBool::Request> req,
    std::shared_ptr<std_srvs::srv::SetBool::Response> res)
  {
    std::future<std::pair<bool, std::string>> fut;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      pending_ = std::make_unique<Pending>();
      pending_->attach = req->data;
      fut = pending_->result.get_future();
    }
    if (fut.wait_for(std::chrono::seconds(3)) != std::future_status::ready) {
      std::lock_guard<std::mutex> lock(mutex_);
      pending_.reset();
      res->success = false;
      res->message = "Zaman asimi (simulasyon calismiyor olabilir)";
      return;
    }
    auto r = fut.get();
    res->success = r.first;
    res->message = r.second;
  }

  std::pair<bool, std::string> Attach(gz::sim::EntityComponentManager & ecm)
  {
    if (joint_ != gz::sim::kNullEntity) {
      return {true, "Zaten bagli: " + attached_name_};
    }
    const gz::math::Pose3d parent_pose = gz::sim::worldPose(parent_link_, ecm);
    gz::sim::Entity best = gz::sim::kNullEntity;
    std::string best_name;
    double best_dist = max_xy_;

    ecm.Each<gz::sim::components::Model, gz::sim::components::Name>(
      [&](const gz::sim::Entity & e, const gz::sim::components::Model *,
      const gz::sim::components::Name * name) -> bool
      {
        if (e == model_.Entity() || name->Data().rfind(target_prefix_, 0) != 0) {
          return true;
        }
        gz::sim::Model m(e);
        const gz::sim::Entity link = m.CanonicalLink(ecm);
        if (link == gz::sim::kNullEntity) {
          return true;
        }
        // Palet pozu lift tablasinin cercevesinde
        const gz::math::Pose3d rel = parent_pose.Inverse() * gz::sim::worldPose(link, ecm);
        const double dxy = std::hypot(rel.Pos().X(), rel.Pos().Y());
        const double yaw = std::remainder(rel.Rot().Yaw(), M_PI);  // palet iki yonlu simetrik
        if (dxy < best_dist && std::fabs(yaw) < max_yaw_) {
          best_dist = dxy;
          best = link;
          best_name = name->Data();
        }
        return true;
      });
    if (best == gz::sim::kNullEntity) {
      return {false, "Lift ustunde baglanacak palet bulunamadi"};
    }
    // DetachableJoint sistemi ile ayni yontem: sabit eklem mevcut goreli konumu kilitler.
    joint_ = ecm.CreateEntity();
    ecm.CreateComponent(joint_, gz::sim::components::DetachableJoint(
        {parent_link_, best, "fixed"}));
    attached_name_ = best_name;
    PublishStatus();
    RCLCPP_INFO(node_->get_logger(), "Palet baglandi: %s (sapma %.3f m)",
      best_name.c_str(), best_dist);
    return {true, "Baglandi: " + best_name};
  }

  std::pair<bool, std::string> Detach(gz::sim::EntityComponentManager & ecm)
  {
    if (joint_ == gz::sim::kNullEntity) {
      return {true, "Bagli palet yok"};
    }
    ecm.RequestRemoveEntity(joint_);
    joint_ = gz::sim::kNullEntity;
    std::string name = attached_name_;
    attached_name_.clear();
    PublishStatus();
    RCLCPP_INFO(node_->get_logger(), "Palet birakildi: %s", name.c_str());
    return {true, "Birakildi: " + name};
  }

  void PublishStatus()
  {
    std_msgs::msg::String msg;
    msg.data = attached_name_;
    status_pub_->publish(msg);
  }

  gz::sim::Model model_{gz::sim::kNullEntity};
  gz::sim::Entity parent_link_{gz::sim::kNullEntity};
  gz::sim::Entity joint_{gz::sim::kNullEntity};
  rclcpp::Node::SharedPtr node_;
  rclcpp::executors::SingleThreadedExecutor::SharedPtr executor_;
  std::thread spin_thread_;
  rclcpp::Service<std_srvs::srv::SetBool>::SharedPtr service_;
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr status_pub_;

  std::mutex mutex_;
  std::unique_ptr<Pending> pending_;
  std::string parent_link_name_, target_prefix_, attached_name_;
  double max_xy_{0.25}, max_yaw_{0.35};
};

}  // namespace yektemak

GZ_ADD_PLUGIN(
  yektemak::PalletAttacher, gz::sim::System,
  yektemak::PalletAttacher::ISystemConfigure,
  yektemak::PalletAttacher::ISystemPreUpdate)
GZ_ADD_PLUGIN_ALIAS(yektemak::PalletAttacher, "yektemak::PalletAttacher")
