#include <gtest/gtest.h>

#include <limits>

#include "../src/drive_core.hpp"

using movera::CommandWatchdog;

constexpr double kNan = std::numeric_limits<double>::quiet_NaN();
constexpr double kInf = std::numeric_limits<double>::infinity();

TEST(CommandWatchdog, FreshCommandPassesThenTimesOut)
{
  CommandWatchdog w(0.5);
  EXPECT_DOUBLE_EQ(w.current(0.0).vx, 0.0);
  EXPECT_TRUE(w.set(0.4, 0.1, -0.2, 1.0));
  EXPECT_DOUBLE_EQ(w.current(1.5).vx, 0.4);
  EXPECT_DOUBLE_EQ(w.current(1.51).vx, 0.0);
}

TEST(CommandWatchdog, NonFiniteIsRejectedAndClearsPrevious)
{
  for (double bad : {kNan, kInf, -kInf}) {
    for (int axis = 0; axis < 3; ++axis) {
      CommandWatchdog w(0.5);
      ASSERT_TRUE(w.set(0.4, 0.1, 0.2, 1.0));
      double v[3] = {0.1, 0.1, 0.1};
      v[axis] = bad;
      EXPECT_FALSE(w.set(v[0], v[1], v[2], 1.1));
      const auto c = w.current(1.1);
      EXPECT_DOUBLE_EQ(c.vx, 0.0);
      EXPECT_DOUBLE_EQ(c.vy, 0.0);
      EXPECT_DOUBLE_EQ(c.wz, 0.0);
    }
  }
}

TEST(CommandWatchdog, BackwardsClockDropsOldCommandForGood)
{
  CommandWatchdog w(0.5);
  w.set(0.4, 0.0, 0.0, 10.0);
  EXPECT_DOUBLE_EQ(w.current(0.1).vx, 0.0);
  EXPECT_DOUBLE_EQ(w.current(10.0).vx, 0.0);   // saat eski degere donse de geri gelmez
  w.set(0.3, 0.0, 0.0, 0.2);
  EXPECT_DOUBLE_EQ(w.current(0.3).vx, 0.3);
}

TEST(CommandWatchdog, NonFiniteTimeStops)
{
  CommandWatchdog w(0.5);
  w.set(0.4, 0.0, 0.0, 1.0);
  EXPECT_DOUBLE_EQ(w.current(kNan).vx, 0.0);
  EXPECT_FALSE(w.set(0.4, 0.0, 0.0, kNan));
}
