import "../global.css";
import { QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect, useState } from "react";
import { ActivityIndicator, View } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { getMe } from "@/api/generated/movera";
import { setUnauthorizedHandler } from "@/api/fetcher";
import { LiveProvider } from "@/components/LiveProvider";
import { makeQueryClient } from "@/lib/query";
import { useSession, type Role } from "@/store/session";
import { useSettings } from "@/store/settings";

function SessionGate() {
  const qc = useQueryClient();
  const { user, checked, setChecked, signOut } = useSession();
  const hydrated = useSettings((s) => s.hydrated);
  const baseUrl = useSettings((s) => s.baseUrl);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      qc.clear();
      signOut();
    });
    return () => setUnauthorizedHandler(null);
  }, [qc, signOut]);

  // Acilista mevcut oturumu (cerez ya da API anahtari) dogrula
  useEffect(() => {
    if (!hydrated || checked) return;
    getMe()
      .then((me) => setChecked({ user: me.user, role: me.role as Role }))
      .catch(() => setChecked(null));
  }, [hydrated, checked, baseUrl, setChecked]);

  if (!checked) {
    return (
      <View className="flex-1 items-center justify-center bg-bg">
        <ActivityIndicator testID="boot" />
      </View>
    );
  }
  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: "#0b1220" } }}>
      <Stack.Protected guard={!!user}>
        <Stack.Screen name="(tabs)" />
      </Stack.Protected>
      <Stack.Protected guard={!user}>
        <Stack.Screen name="login" />
      </Stack.Protected>
      <Stack.Screen name="backend" options={{ presentation: "modal", headerShown: true, title: "Backend adresi" }} />
    </Stack>
  );
}

export default function RootLayout() {
  const [client] = useState(makeQueryClient);
  return (
    <SafeAreaProvider>
      <QueryClientProvider client={client}>
        <LiveProvider>
          <StatusBar style="light" />
          <SessionGate />
        </LiveProvider>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}
