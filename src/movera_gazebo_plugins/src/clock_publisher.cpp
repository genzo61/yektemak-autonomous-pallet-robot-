// Gazebo sim saatini ROS /clock'a seyreltilmis olarak yayinlar.
//
// Gazebo her fizik adiminda (1 ms) /clock yayinlar. ros_gz_bridge bunu oldugu gibi aktarinca
// use_sim_time'li her dugum saniyede ~1000 mesaj isler; bos bir rclpy dugumu bile bu yuzden
// ~%30 CPU harciyor (3 robotta ~30 Python dugumu). Bu dugum gz-transport'tan saati alir ve
// sim zamaninda en az `period` saniye ilerlediginde yayinlar (varsayilan 0.01 s = 100 Hz).
// Zamanlayicilar sim zamanina gore tetiklendigi icin seyreltme RTF'den bagimsizdir.
#include <atomic>
#include <cstdint>
#include <memory>

#include <gz/msgs/clock.pb.h>
#include <gz/transport/Node.hh>
#include <rclcpp/rclcpp.hpp>
#include <rosgraph_msgs/msg/clock.hpp>

class ClockPublisher : public rclcpp::Node
{
public:
  ClockPublisher()
  : rclcpp::Node("gz_clock_publisher",
      rclcpp::NodeOptions().parameter_overrides({rclcpp::Parameter("use_sim_time", false)}))
  {
    const double period = declare_parameter("period", 0.01);
    gz_topic_ = declare_parameter("gz_topic", std::string("/clock"));
    period_ns_ = static_cast<int64_t>(period * 1e9);
    pub_ = create_publisher<rosgraph_msgs::msg::Clock>("/clock", rclcpp::QoS(10));
    if (!gz_node_.Subscribe(gz_topic_, &ClockPublisher::OnClock, this)) {
      throw std::runtime_error("gz konusuna abone olunamadi: " + gz_topic_);
    }
    RCLCPP_INFO(get_logger(), "gz %s -> ROS /clock, periyot %.3f s", gz_topic_.c_str(), period);
  }

private:
  void OnClock(const gz::msgs::Clock & msg)
  {
    const auto & s = msg.sim();
    const int64_t t = static_cast<int64_t>(s.sec()) * 1000000000LL + s.nsec();
    const int64_t last = last_ns_.load();
    // Ilk mesaj, periyot doldu ya da sim sifirlandi (zaman geri gitti)
    if (last >= 0 && t >= last && t - last < period_ns_) {
      return;
    }
    last_ns_.store(t);
    rosgraph_msgs::msg::Clock out;
    out.clock.sec = static_cast<int32_t>(s.sec());
    out.clock.nanosec = static_cast<uint32_t>(s.nsec());
    pub_->publish(out);
  }

  gz::transport::Node gz_node_;
  std::string gz_topic_;
  int64_t period_ns_{10000000};
  std::atomic<int64_t> last_ns_{-1};
  rclcpp::Publisher<rosgraph_msgs::msg::Clock>::SharedPtr pub_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<ClockPublisher>());
  rclcpp::shutdown();
  return 0;
}
