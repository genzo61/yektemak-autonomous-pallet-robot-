// Surus komutu bekcisi (ROS / Gazebo'dan bagimsiz cekirdek, birim testli).
//
// Hareket zincirinin SON halkasi: buraya kadar gelen her komut tekerlege gider. Bu yuzden
// command_mux'tan bagimsiz olarak yeniden denetler:
//   - NaN / sonsuz hiz: komut reddedilir ve onceki komut da silinir (sifir hiz).
//   - Zaman asimi: `timeout` saniyeden eski komut uygulanmaz.
//   - Saat geri giderse (dunya sifirlama) eski komut silinir; negatif yas taze sayilmaz.
#pragma once

#include <cmath>

namespace movera
{

struct DriveCommand
{
  double vx{0.0}, vy{0.0}, wz{0.0};
};

class CommandWatchdog
{
public:
  explicit CommandWatchdog(double timeout = 0.5)
  : timeout_(timeout) {}

  // false: komut gecersiz, reddedildi (robot durur).
  bool set(double vx, double vy, double wz, double now)
  {
    if (!std::isfinite(vx) || !std::isfinite(vy) || !std::isfinite(wz) || !std::isfinite(now)) {
      clear();
      return false;
    }
    cmd_ = {vx, vy, wz};
    stamp_ = now;
    have_ = true;
    return true;
  }

  void clear()
  {
    cmd_ = {};
    have_ = false;
  }

  bool fresh(double now) const
  {
    if (!have_ || !std::isfinite(now) || now < stamp_) {
      return false;
    }
    return timeout_ <= 0.0 || now - stamp_ <= timeout_;
  }

  // Uygulanacak hiz: taze komut ya da sifir.
  DriveCommand current(double now)
  {
    if (have_ && now < stamp_) {
      clear();       // saat geri gitti
    }
    return fresh(now) ? cmd_ : DriveCommand{};
  }

  const DriveCommand & last() const {return cmd_;}

private:
  double timeout_;
  double stamp_{0.0};
  bool have_{false};
  DriveCommand cmd_;
};

}  // namespace movera
