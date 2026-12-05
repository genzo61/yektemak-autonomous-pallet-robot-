import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Analytics as AnalyticsData } from "@/api/generated/model";
import { format, type Vars } from "@/app/i18n";
import { niceMax } from "@/charts/Bars";
import Analytics, { series } from "@/screens/Analytics";
import Integration from "@/screens/Integration";
import { mockFetch, renderUi } from "@/test/helpers";

const t = (k: string, v?: Vars) => format("tr", k, v);

const data = {
  hours: 6, done: 5, failed: 1, cancelled: 1, duration_s: { mean: 150, p50: 140, p90: 200 },
  throughput: [{ hour: "2027-01-15T08:00:00Z", done: 2 }, { hour: "2027-01-15T09:00:00Z", done: 3 }],
  failure_codes: { DROP_FAILED: 1 }, robots: [{ name: "robot1", done: 3, utilization: 0.42 }],
} as unknown as AnalyticsData;

describe("grafik verisi", () => {
  it("niceMax", () => {
    expect([0, 3, 7, 12, 0.4].map(niceMax)).toEqual([1, 5, 10, 20, 0.5]);
  });
  it("seriler cevrilir", () => {
    const s = series(data, t, "tr");
    expect(s.throughput.map((x) => x.value)).toEqual([2, 3]);
    expect(s.utilization).toEqual([{ label: "Robot 1", value: 0.42, text: "%42" }]);
    expect(s.failures).toEqual([{ label: "Palet bırakılamadı", value: 1 }]);
  });
});

it("analitik ekrani ozet ve grafikleri cizer", async () => {
  mockFetch(() => ({ body: data }));
  await renderUi(<Analytics />);
  expect(await screen.findByText("2,5 dk")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Saatlik verim (tamamlanan sipariş)" })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Hata kodu dağılımı" })).toBeInTheDocument();
});

it("entegrasyon ekrani sadece admin", async () => {
  mockFetch(() => ({ body: { subscribers: [], items: [], last_seq: 0, ok: true, db: true, version: "2.0.0" } }));
  const { unmount } = await renderUi(<Integration />, { role: "operator" });
  expect(screen.getByText("Bu işlem için yetkiniz yok.")).toBeInTheDocument();
  unmount();
  await renderUi(<Integration />, { role: "admin" });
  expect(await screen.findByText("2.0.0")).toBeInTheDocument();
  expect(screen.getByText(/Webhook abonesi tanımlı değil/)).toBeInTheDocument();
});
