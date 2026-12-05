import React, { lazy, Suspense } from "react";
import { AuthProvider, useAuth } from "./app/auth.jsx";
import { I18nProvider, useT } from "./app/i18n.jsx";
import { FleetLiveProvider } from "./app/live.js";
import { useRoute } from "./app/router.js";
import { useTheme } from "./app/theme.js";
import { ToastProvider } from "./components/Toasts.jsx";
import Shell from "./shell/Shell.jsx";
import Login from "./screens/Login.jsx";
import Overview from "./screens/Overview.jsx";

// Sik kullanilmayan ekranlar ayri parca olarak yuklenir (ilk acilis hizli)
const SCREENS = {
  "/overview": Overview,
  "/orders": lazy(() => import("./screens/Orders.jsx")),
  "/alarms": lazy(() => import("./screens/Alarms.jsx")),
  "/robots": lazy(() => import("./screens/Robots.jsx")),
  "/inventory": lazy(() => import("./screens/Inventory.jsx")),
  "/integration": lazy(() => import("./screens/Integration.jsx")),
  "/analytics": lazy(() => import("./screens/Analytics.jsx")),
};

export function Routed() {
  const route = useRoute();
  const t = useT();
  const Screen = SCREENS[route.path] || Overview;
  return (
    <Shell route={route}>
      <Suspense fallback={<div className="empty">{t("common.loading")}</div>}>
        <Screen params={route.params} />
      </Suspense>
    </Shell>
  );
}

function Gate() {
  const { user } = useAuth();
  const t = useT();
  if (user === undefined) return <div className="empty">{t("common.loading")}</div>;
  if (!user) return <Login />;
  return <FleetLiveProvider><Routed /></FleetLiveProvider>;
}

export default function App() {
  useTheme();
  return (
    <I18nProvider>
      <ToastProvider>
        <AuthProvider>
          <Gate />
        </AuthProvider>
      </ToastProvider>
    </I18nProvider>
  );
}
