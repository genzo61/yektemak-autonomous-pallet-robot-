// /clock_raw (gz, her fizik adimi) -> /clock (rate_hz). Kendisi duvar saatinde
// calisir (use_sim_time kapali), aksi halde kendi girdisini dinlerdi.
//
//   ros2 run movera_gazebo_plugins clock_throttle --ros-args -p rate_hz:=100.0
#include <memory>

#include <rclcpp/rclcpp.hpp>
#include <rosgraph_msgs/msg/clock.hpp>

#include "clock_throttle_core.hpp"

class ClockThrottleNode : public rclcpp::Node
{
public:
  ClockThrottleNode()
  : Node("clock_throttle"),
    throttle_(declare_parameter("rate_hz", 100.0))
  {
    // rclpy/rclcpp saat abonesi best-effort, derinlik 1; reliable yayinci ikisine de uyar.
    pub_ = create_publisher<rosgraph_msgs::msg::Clock>("clock", rclcpp::QoS(1).reliable());
    sub_ = create_subscription<rosgraph_msgs::msg::Clock>(
      "clock_raw", rclcpp::QoS(10).best_effort(),
      [this](rosgraph_msgs::msg::Clock::ConstSharedPtr msg) {
        const int64_t t = static_cast<int64_t>(msg->clock.sec) * 1000000000LL + msg->clock.nanosec;
        if (throttle_.accept(t)) {
          pub_->publish(*msg);
        }
      });
    RCLCPP_INFO(get_logger(), "clock_raw -> clock, periyot %.1f ms",
                throttle_.period_ns() / 1e6);
  }

private:
  movera::ClockThrottle throttle_;
  rclcpp::Publisher<rosgraph_msgs::msg::Clock>::SharedPtr pub_;
  rclcpp::Subscription<rosgraph_msgs::msg::Clock>::SharedPtr sub_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<ClockThrottleNode>());
  rclcpp::shutdown();
  return 0;
}
