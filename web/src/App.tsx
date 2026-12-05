import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { useState } from "react";
import { AuthProvider, useAuth } from "./app/auth";
import { I18nProvider, useT } from "./app/i18n";
import { FleetLiveProvider } from "./app/live";
import { makeQueryClient } from "./app/query";
import { makeRouter } from "./app/router";
import { useTheme } from "./app/theme";
import { Empty } from "./components/ui/card";
import { ToastProvider } from "./components/Toasts";
import Login from "./screens/Login";

function Gate() {
  const { user } = useAuth();
  const t = useT();
  const [router] = useState(() => makeRouter());
  if (user === undefined) return <Empty>{t("common.loading")}</Empty>;
  if (!user) return <Login />;
  return (
    <FleetLiveProvider>
      <RouterProvider router={router} />
    </FleetLiveProvider>
  );
}

export default function App({ queryClient }: { queryClient?: QueryClient }) {
  useTheme();
  const [qc] = useState(() => queryClient || makeQueryClient());
  return (
    <QueryClientProvider client={qc}>
      <I18nProvider>
        <ToastProvider>
          <AuthProvider>
            <Gate />
          </AuthProvider>
        </ToastProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}
