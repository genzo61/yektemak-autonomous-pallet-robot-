import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router";
import type { ComponentProps } from "react";
import type { ColorValue } from "react-native";
import { useLive } from "@/components/LiveProvider";

type IconName = ComponentProps<typeof Ionicons>["name"];
const icon = (name: IconName) => {
  const TabIcon = ({ color, size }: { color: ColorValue | null; size: number }) => (
    <Ionicons name={name} color={typeof color === "number" ? undefined : (color ?? undefined)} size={size} />
  );
  return TabIcon;
};

export default function TabsLayout() {
  const { state } = useLive();
  const open = (state?.alarms ?? []).filter((a) => !a.resolved).length;
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: "#131c2e" },
        headerTintColor: "#e6edf7",
        tabBarStyle: { backgroundColor: "#131c2e", borderTopColor: "#2a3754" },
        tabBarActiveTintColor: "#3b82f6",
        tabBarInactiveTintColor: "#93a1bb",
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Robotlar", tabBarIcon: icon("hardware-chip-outline") }} />
      <Tabs.Screen name="order" options={{ title: "Yeni sipariş", tabBarIcon: icon("add-circle-outline") }} />
      <Tabs.Screen
        name="alarms"
        options={{ title: "Alarmlar", tabBarIcon: icon("warning-outline"), tabBarBadge: open > 0 ? open : undefined }}
      />
      <Tabs.Screen name="insights" options={{ title: "Öngörüler", tabBarIcon: icon("analytics-outline") }} />
      <Tabs.Screen name="maintenance" options={{ title: "Bakım", tabBarIcon: icon("construct-outline") }} />
      <Tabs.Screen name="settings" options={{ title: "Ayarlar", tabBarIcon: icon("settings-outline") }} />
    </Tabs>
  );
}
