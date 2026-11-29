// gz-sim eklentileri icin ortak ROS 2 yardimcilari.
#pragma once

#include <builtin_interfaces/msg/time.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sdf/Element.hh>

#include <atomic>
#include <cctype>
#include <chrono>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

namespace yektemak
{

// Ayni gz-sim surecinde birden cok eklenti (her robot icin) ayni rclcpp
// baglamini paylasir; ilk eklenti baslatir.
inline void ensureRclcpp()
{
  static std::mutex m;
  std::lock_guard<std::mutex> lock(m);
  if (!rclcpp::ok()) {
    rclcpp::init(0, nullptr, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
  }
}

// Eklenti dugumunu ayri bir is parcaciginda dondurur. spin() yerine spin_once
// dongusu: stop() spin baslamadan cagrilsa bile is parcacigi her zaman biter
// (executor->cancel() yarisi join'i kilitleyebiliyordu).
class NodeSpinner
{
public:
  ~NodeSpinner() {stop();}

  void start(const rclcpp::Node::SharedPtr & node)
  {
    executor_ = std::make_shared<rclcpp::executors::SingleThreadedExecutor>();
    executor_->add_node(node);
    running_ = true;
    thread_ = std::thread([this]() {
        while (running_ && rclcpp::ok()) {
          executor_->spin_once(std::chrono::milliseconds(100));
        }
      });
  }

  void stop()
  {
    running_ = false;
    if (thread_.joinable()) {
      thread_.join();
    }
    executor_.reset();
  }

private:
  rclcpp::executors::SingleThreadedExecutor::SharedPtr executor_;
  std::atomic<bool> running_{false};
  std::thread thread_;
};

template<typename T>
T sdfGet(const std::shared_ptr<const sdf::Element> & sdf, const std::string & key, const T & def)
{
  if (!sdf || !sdf->HasElement(key)) {
    return def;
  }
  return sdf->Get<T>(key, def).first;
}

// ROS dugum adi: harf, rakam ve alt cizgi.
inline std::string sanitizeNodeName(std::string s)
{
  for (auto & ch : s) {
    if (!std::isalnum(static_cast<unsigned char>(ch))) {ch = '_';}
  }
  if (s.empty() || std::isdigit(static_cast<unsigned char>(s[0]))) {s = "n_" + s;}
  return s;
}

inline double toSec(const std::chrono::steady_clock::duration & d)
{
  return std::chrono::duration<double>(d).count();
}

inline builtin_interfaces::msg::Time toStamp(const std::chrono::steady_clock::duration & d)
{
  const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(d).count();
  builtin_interfaces::msg::Time t;
  t.sec = static_cast<int32_t>(ns / 1000000000LL);
  t.nanosec = static_cast<uint32_t>(ns % 1000000000LL);
  return t;
}

}  // namespace yektemak
