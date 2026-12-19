#include <gtest/gtest.h>

#include "../src/clock_throttle_core.hpp"

using movera::ClockThrottle;

constexpr int64_t MS = 1000000;

TEST(ClockThrottle, FirstMessagePasses)
{
  ClockThrottle c(100.0);
  EXPECT_TRUE(c.accept(123 * MS));
}

TEST(ClockThrottle, FiveHundredHzBecomesHundred)
{
  ClockThrottle c(100.0);
  int passed = 0;
  for (int i = 0; i < 500; ++i) {  // 1 s, 2 ms adim
    passed += c.accept(i * 2 * MS) ? 1 : 0;
  }
  EXPECT_EQ(passed, 100);
}

TEST(ClockThrottle, PassedStampsAreEvenlySpaced)
{
  ClockThrottle c(100.0);
  int64_t last = -1;
  for (int i = 0; i < 1000; ++i) {
    const int64_t t = i * 2 * MS;
    if (c.accept(t)) {
      if (last >= 0) {
        EXPECT_EQ(t - last, 10 * MS);
      }
      last = t;
    }
  }
}

TEST(ClockThrottle, BackwardsTimeResets)
{
  ClockThrottle c(100.0);
  EXPECT_TRUE(c.accept(5000 * MS));
  EXPECT_FALSE(c.accept(5002 * MS));
  EXPECT_TRUE(c.accept(0));  // dunya sifirlandi
  EXPECT_FALSE(c.accept(2 * MS));
  EXPECT_TRUE(c.accept(10 * MS));
}

TEST(ClockThrottle, NonPositiveRatePassesAll)
{
  ClockThrottle c(0.0);
  for (int i = 0; i < 10; ++i) {
    EXPECT_TRUE(c.accept(i * MS));
  }
}
