import { fireEvent, screen, waitFor } from "@testing-library/react-native";
import InsightsScreen from "@/screens/InsightsScreen";
import MaintenanceScreen from "@/screens/MaintenanceScreen";
import { BASE, bodyOf, mockFetch, renderUi } from "@/test/utils";

const H = "2027-01-15T09:00:00Z";
const summary = {
  generated_at: H, trained_at: H, train_ms: 120, demo: true,
  kpis: { orders_next_24h: 312, peak_hour: H, forecast_method: "profile_regression", eta_mae_s: 8.5, eta_improvement: 0.44,
          eta_samples: 1200, anomalies: 1, warnings: 0, battery_attention: 1, maintenance_due: 2, open_work_orders: 2,
          recommended_robots: 2, current_robots: 3, availability: 0.94 },
  recommendations: [
    { severity: "critical", kind: "anomaly", robot: "robot3", title: "robot3: davranis anomalisi (skor 7.2)",
      text: "batarya normalden hizli tukeniyor" },
  ],
};
const forecast = {
  history: [], horizon_h: 12, method: "profile_regression", status: "ok", demo: true, trained_at: H,
  forecast: [{ hour: H, orders: 12, low: 8, high: 16 }], peak: { hour: H, orders: 12 }, backtest: null,
};
const anomalies = {
  day: "2027-01-15", threshold: 3, demo: true,
  robots: [{ robot: "robot3", score: 7.2, level: "anomaly", day: "2027-01-15", trend: [],
             findings: [{ feature: "drain_rate", label: "", value: 16, baseline: 11, z: 7, reference: "fleet", text: "batarya hizli tukeniyor" }] }],
};
const battery = {
  eol_soh: 80, demo: true,
  robots: [{ robot: "robot3", cycles: 14, soh: 66, trend_per_day: -1.8, days_to_eol: null, status: "replace", history: [] }],
};

test("ongoruler KPI, oneri, tahmin, anomali ve batarya gosterir", async () => {
  mockFetch((url) => {
    if (url.includes("/insights/summary")) return { body: summary };
    if (url.includes("/insights/forecast")) return { body: forecast };
    if (url.includes("/insights/anomalies")) return { body: anomalies };
    if (url.includes("/insights/battery")) return { body: battery };
  });
  await renderUi(<InsightsScreen />);
  expect(await screen.findByText("robot3: davranis anomalisi (skor 7.2)")).toBeOnTheScreen();
  expect(screen.getByText("312")).toBeOnTheScreen();
  expect(screen.getByText("Demo verisi (sentetik geçmiş)")).toBeOnTheScreen();
  expect(await screen.findByLabelText("Talep tahmini grafiği")).toBeOnTheScreen();
  expect(await screen.findByText("Değiştir")).toBeOnTheScreen();
  expect(screen.getByText("%66")).toBeOnTheScreen();
  expect(screen.getByText("batarya hizli tukeniyor")).toBeOnTheScreen();
});

const maintenance = {
  demo: false,
  plans: [{ id: "inspection", kind: "inspection", title: "Genel muayene", metric: "hours", interval: 250 }],
  robots: [{ robot: "robot1", counters: { hours: 270, km: 12.5, cycles: 8 }, open_orders: 1,
             plans: [{ plan: "inspection", kind: "inspection", title: "Genel muayene", metric: "hours", interval: 250,
                       used: 270, remaining: -20, ratio: 1.08, status: "overdue" }] }],
  work_orders: [
    { id: "WO-2", robot: "robot1", kind: "battery", title: "Batarya sagligi %66", priority: "high", status: "open",
      source: "predictive", note: "", plan: "battery", created_at: 1, created_by: "movera-ml", completed_at: null,
      completed_by: null, resolution: null, meta: {} },
  ],
};

test("bakim: is emri tamamlama ve yeni is emri", async () => {
  const f = mockFetch((url, init) => {
    if (url.endsWith("/maintenance") && !init.method) return { body: maintenance };
    if (url.endsWith("/maintenance") && init.method === "GET") return { body: maintenance };
    if (url.includes("/complete")) return { body: { ...maintenance.work_orders[0], status: "done" } };
    if (url.endsWith("/maintenance/work-orders")) return { status: 201, body: { ...maintenance.work_orders[0], id: "WO-3" } };
  });
  await renderUi(<MaintenanceScreen />);
  expect(await screen.findByText("Batarya sagligi %66")).toBeOnTheScreen();
  expect(screen.getByText("ML")).toBeOnTheScreen();
  expect(screen.getByText("20 sa gecikti")).toBeOnTheScreen();
  expect(screen.getByLabelText("robot1 Muayene")).toBeOnTheScreen();

  await fireEvent.press(screen.getByTestId("wo-complete-WO-2"));
  await waitFor(() => expect(f.mock.calls.some(([u]) => u === `${BASE}/api/v2/maintenance/work-orders/WO-2/complete`)).toBe(true));

  await fireEvent.press(screen.getByTestId("wo-kind-inspection"));
  await fireEvent.changeText(screen.getByLabelText("Başlık"), " Lidar temizliği ");
  await fireEvent.press(screen.getByTestId("wo-create"));
  expect(await screen.findByText("WO-3 açıldı")).toBeOnTheScreen();
  const [, init] = f.mock.calls.find(([u]) => u === `${BASE}/api/v2/maintenance/work-orders`)!;
  expect(bodyOf(init)).toEqual({ robot: "robot1", kind: "inspection", title: "Lidar temizliği", priority: "normal" });
});

test("erp rolu bakimda duzenleme gormez", async () => {
  mockFetch(() => ({ body: maintenance }));
  await renderUi(<MaintenanceScreen />, { user: { user: "erp", role: "erp" } });
  expect(await screen.findByText("Batarya sagligi %66")).toBeOnTheScreen();
  expect(screen.queryByTestId("wo-complete-WO-2")).toBeNull();
  expect(screen.queryByTestId("wo-create")).toBeNull();
});
