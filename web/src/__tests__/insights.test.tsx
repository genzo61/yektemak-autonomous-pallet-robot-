import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AnomalyReport, BatteryReport, DemandForecast, FleetSizing } from "@/api/generated/model";
import { format, type Vars } from "@/app/i18n";
import Insights, { buildRecommendations } from "@/screens/Insights";
import Maintenance from "@/screens/Maintenance";
import { calls, mockFetch, renderUi } from "@/test/helpers";

const t = (k: string, v?: Vars) => format("tr", k, v);
const H = "2027-01-15T08:00:00Z";

const anomalies = {
  day: "2027-01-15", threshold: 3, demo: true,
  robots: [
    { robot: "robot3", score: 7.2, level: "anomaly", day: "2027-01-15",
      findings: [{ feature: "drain_rate", label: "", value: 16.5, baseline: 11.2, z: 7.2, reference: "fleet", text: "" }],
      trend: [{ day: "2027-01-14", exec_ratio: 1.0, failure_rate: 0, drain_rate: 11, tasks: 30 },
              { day: "2027-01-15", exec_ratio: 1.4, failure_rate: 0.2, drain_rate: 16.5, tasks: 20 }] },
    { robot: "robot1", score: 0.8, level: "normal", day: "2027-01-15", findings: [], trend: [] },
  ],
} as unknown as AnomalyReport;
const battery = {
  eol_soh: 80, demo: true,
  robots: [
    { robot: "robot3", cycles: 14, soh: 66, trend_per_day: -1.8, days_to_eol: null, status: "replace",
      history: [{ day: "2027-01-14", soh: 70 }, { day: "2027-01-15", soh: 66 }] },
    { robot: "robot1", cycles: 12, soh: 95, trend_per_day: -0.1, days_to_eol: 150, status: "good", history: [] },
  ],
} as unknown as BatteryReport;
const sizing = {
  rate_per_h: 54, service_s: 89, availability: 0.94, target_wait_s: 120, max_utilization: 0.85, current_robots: 3,
  recommended_robots: 2, rate_source: "forecast_peak", demo: true,
  table: [
    { robots: 1, utilization: 1.42, p_wait: 1, mean_wait_s: null, p_wait_over_target: 1, meets_target: false },
    { robots: 2, utilization: 0.71, p_wait: 0.5, mean_wait_s: 60, p_wait_over_target: 0.2, meets_target: true },
    { robots: 3, utilization: 0.47, p_wait: 0.2, mean_wait_s: 10, p_wait_over_target: 0.02, meets_target: true },
  ],
} as unknown as FleetSizing;
const forecast = {
  history: [{ hour: H, orders: 10 }], horizon_h: 24, method: "profile_regression", status: "ok",
  forecast: [{ hour: "2027-01-15T09:00:00Z", orders: 12, low: 8, high: 16 }], total_next_24h: 300,
  peak: { hour: "2027-01-15T09:00:00Z", orders: 12 }, backtest: { holt_winters: 20, profile_regression: 3, seasonal_naive: 10 },
  demo: true, trained_at: H,
} as unknown as DemandForecast;
const summary = {
  generated_at: H, trained_at: H, train_ms: 150, demo: true, recommendations: [],
  kpis: { orders_next_24h: 300, peak_hour: H, forecast_method: "profile_regression", eta_mae_s: 8.5, eta_improvement: 0.44,
          eta_samples: 1200, anomalies: 1, warnings: 0, battery_attention: 1, maintenance_due: 2, open_work_orders: 3,
          recommended_robots: 2, current_robots: 3, availability: 0.94 },
};
const eta = {
  trained_at: H, demo: true, predictions: [],
  model: { status: "ok", samples: 1200, mae_s: 8.5, baseline_mae_s: 15, improvement: 0.44, r2: 0.66, mean_exec_s: 89,
           mean_wait_s: 1, importance: [{ feature: "distance_m", weight: 0.3 }] },
};
const heat = {
  cell: 1, x0: 0, y0: 0, width: 2, height: 2, occupancy: [0, 5, 2, 9], congestion: [0, 0, 0, 2], max_occupancy: 9,
  max_congestion: 2, samples: 10, stations: [{ name: "ST_1", x: 0.5, y: 0.5, zone: "storage" }],
  hotspots: [{ x: 1.5, y: 1.5, occupancy: 9, congestion: 2, near: "ST_1" }], demo: true,
};

describe("oneriler", () => {
  it("kritikler once, yapisal veriden cevrilir", () => {
    const recs = buildRecommendations({ anomalies, battery, sizing, forecast }, t, "tr", () => "09:00");
    expect(recs.map((r) => r.severity)).toEqual(["critical", "critical", "info", "info"]);
    expect(recs[0]?.title).toBe("Robot 3: davranış anomalisi (skor 7,2)");
    expect(recs[0]?.text).toContain("Batarya normalden hızlı tükeniyor (16,5 %/sa, normal 11,2)");
    expect(recs[1]?.title).toBe("Robot 3: batarya sağlığı %66");
    expect(recs[2]?.title).toBe("Tepe talep için 2 robot önerilir (şu an 3)");
    const en = buildRecommendations({ battery }, (k, v) => format("en", k, v), "en", () => "");
    expect(en[0]?.title).toBe("Robot 3: battery health 66%");
    expect(buildRecommendations({}, t, "tr", () => "")).toEqual([]);
  });
});

function insightsApi(url: string) {
  if (url.includes("/insights/summary")) return { body: summary };
  if (url.includes("/insights/forecast")) return { body: forecast };
  if (url.includes("/insights/anomalies")) return { body: anomalies };
  if (url.includes("/insights/battery")) return { body: battery };
  if (url.includes("/insights/eta")) return { body: eta };
  if (url.includes("/insights/heatmap")) return { body: heat };
  if (url.includes("/insights/sizing")) return { body: sizing };
  if (url.includes("/insights/retrain")) return { body: { trained_at: H, train_ms: 1, samples: 1, eta: eta.model, forecast: {} } };
  return { status: 404, body: {} };
}

it("ongoruler ekrani KPI, oneri, grafik ve tablolari cizer", async () => {
  const fn = mockFetch((url) => insightsApi(url));
  await renderUi(<Insights />);
  expect(await screen.findByText("Robot 3: davranış anomalisi (skor 7,2)")).toBeInTheDocument();
  expect(screen.getByText("Demo verisi")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Talep tahmini (saatlik sipariş, %80 aralık)" })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Trafik ısı haritası" })).toBeInTheDocument();
  expect(screen.getByText("En yoğun nokta: ST_1 yakını")).toBeInTheDocument();
  expect(screen.getByText("Değiştir")).toBeInTheDocument();
  expect(screen.getAllByText("önerilen").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: /Yeniden eğit/ }));
  await waitFor(() => expect(calls(fn).some(([u, o]) => u.includes("/insights/retrain") && o.method === "POST")).toBe(true));
});

it("erp rolu yeniden egit dugmesini gormez", async () => {
  mockFetch((url) => insightsApi(url));
  await renderUi(<Insights />, { role: "erp" });
  await screen.findByText("Öneriler");
  expect(screen.queryByRole("button", { name: /Yeniden eğit/ })).toBeNull();
});

const maintenance = {
  demo: false,
  plans: [{ id: "inspection", kind: "inspection", title: "", metric: "hours", interval: 250 }],
  robots: [{ robot: "robot1", counters: { hours: 270, km: 12.5, cycles: 8 }, open_orders: 1,
             plans: [{ plan: "inspection", kind: "inspection", title: "", metric: "hours", interval: 250, used: 270,
                       remaining: -20, ratio: 1.08, status: "overdue" }] }],
  work_orders: [
    { id: "WO-2", robot: "robot1", kind: "battery", title: "Batarya sağlığı %66", priority: "high", status: "open",
      source: "predictive", note: "", plan: "battery", created_at: 1_800_000_000, created_by: "movera-ml",
      completed_at: null, completed_by: null, resolution: null, meta: {} },
    { id: "WO-1", robot: "robot1", kind: "inspection", title: "Genel muayene", priority: "normal", status: "done",
      source: "schedule", note: "", plan: "inspection", created_at: 1_799_000_000, created_by: "demo",
      completed_at: 1_799_005_400, completed_by: "demo", resolution: "Tamam", meta: {} },
  ],
};

it("bakim ekrani planlar, is emri acma ve tamamlama", async () => {
  const fn = mockFetch((url, opts) => {
    if (url.endsWith("/maintenance/work-orders") && opts.method === "POST") {
      return { status: 201, body: { ...maintenance.work_orders[0], id: "WO-3", ...JSON.parse(opts.body ?? "{}") } };
    }
    if (url.includes("/complete")) return { body: { ...maintenance.work_orders[0], status: "done" } };
    return { body: maintenance };
  });
  await renderUi(<Maintenance />);
  expect(await screen.findByText("Batarya sağlığı %66")).toBeInTheDocument();
  expect(screen.getByText("20 sa gecikti")).toBeInTheDocument();
  expect(screen.getByRole("meter", { name: "Robot 1 · Genel muayene" })).toHaveAttribute("aria-valuenow", "100");
  expect(screen.queryByText("Genel muayene", { selector: "td" })).toBeNull(); // tamamlanan gizli
  fireEvent.change(screen.getByRole("combobox", { name: "Durum" }), { target: { value: "all" } });
  expect(screen.getByText("✓ Tamam")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /Tamamla/ }));
  await waitFor(() => expect(calls(fn).some(([u]) => u.includes("/maintenance/work-orders/WO-2/complete"))).toBe(true));

  fireEvent.click(screen.getByRole("button", { name: /Yeni iş emri/ }));
  const form = screen.getByRole("form", { name: "Yeni iş emri" });
  fireEvent.change(screen.getByLabelText("Başlık"), { target: { value: "Lidar temizliği" } });
  fireEvent.change(screen.getByLabelText("Tür"), { target: { value: "repair" } });
  fireEvent.submit(form);
  await waitFor(() => {
    const post = calls(fn).find(([u]) => u.endsWith("/maintenance/work-orders"));
    expect(JSON.parse(post?.[1].body ?? "{}")).toMatchObject({ robot: "robot1", kind: "repair", title: "Lidar temizliği" });
  });
});
