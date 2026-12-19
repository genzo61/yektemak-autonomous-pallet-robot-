// Simulasyon saatini seyrelten cekirdek (ROS'tan bagimsiz).
//
// gz sim her fizik adiminda (2 ms -> 500 Hz) /clock yayinlar; use_sim_time
// kullanan her rclpy dugumu bunlarin hepsini isler ve geri kalir. Bu sinif,
// sim zamani son gecirilenden en az `period_ns` ilerleyen mesajlari gecirir.
// Saat geri giderse (dunya sifirlama) mesaj gecer ve sayac yeniden kurulur.
#pragma once

#include <cstdint>

namespace movera
{

class ClockThrottle
{
public:
  explicit ClockThrottle(double rate_hz)
  : period_ns_(rate_hz > 0.0 ? static_cast<int64_t>(1e9 / rate_hz) : 0) {}

  // t_ns: mesajin sim zamani (ns). true -> yayinla.
  bool accept(int64_t t_ns)
  {
    if (!has_last_ || period_ns_ <= 0 || t_ns < last_ns_ || t_ns - last_ns_ >= period_ns_) {
      has_last_ = true;
      last_ns_ = t_ns;
      return true;
    }
    return false;
  }

  int64_t period_ns() const {return period_ns_;}

private:
  int64_t period_ns_;
  int64_t last_ns_ = 0;
  bool has_last_ = false;
};

}  // namespace movera
