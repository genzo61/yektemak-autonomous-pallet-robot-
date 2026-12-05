import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StateAlarm } from "@/api/live";
import Alarms from "@/screens/Alarms";
import { toCsv } from "@/screens/Inventory";
import RecoveryWizard, { freeStations } from "@/screens/RecoveryWizard";
import { calls, live, mockFetch, renderUi } from "@/test/helpers";

const alarm: StateAlarm = { id: 4, kind: "pallet_recovery", level: "error", robot: "robot2", pallet_id: "pallet_2", task_id: "T4",
                            message: "pallet_2 paleti robot2 uzerinde kaldi", resolved: null, created_at: 1_799_999_900 };
const stations = [
  { name: "ST_1", type: "storage", pallet: "pallet_4", reserved_by: null },
  { name: "ST_3", type: "storage", pallet: null, reserved_by: null },
  { name: "ST_4", type: "storage", pallet: null, reserved_by: "T9" },
  { name: "CH_1", type: "charge", pallet: null, reserved_by: null },
];
const world = (loaded: boolean) => live({ state: {
  stations, alarms: [alarm], pallets: [{ id: "pallet_2", location: "robot:robot2" }],
  robots: [{ name: "robot2", state: "idle", estop: false, battery: 80, loaded }] } });

it("bos istasyonlar: dolu, ayrilmis ve sarj haric", () => {
  expect(freeStations(stations).map((s) => s.name)).toEqual(["ST_3"]);
});

describe("kurtarma sihirbazi", () => {
  it("robot hala yukluyse ilerlemez", async () => {
    mockFetch(() => ({ body: {} }));
    await renderUi(<RecoveryWizard alarm={alarm} onClose={() => {}} />, { liveValue: world(true) });
    expect(screen.getByRole("alert").textContent).toContain("hâlâ yüklü");
    expect(screen.getByRole("button", { name: "İleri" })).toBeDisabled();
  });

  it("istasyon sec -> ozet -> relocate cagrisi", async () => {
    const fetch = mockFetch((url) => (url.endsWith("map.json") ? { status: 404 } : { body: { id: "pallet_2" } }));
    const done = vi.fn();
    const close = vi.fn();
    await renderUi(<RecoveryWizard alarm={alarm} erpCodes={{ ST_3: "FAC-ST-03" }} onClose={close} onDone={done} />,
                   { liveValue: world(false) });
    expect(screen.getByText(/boş bildiriyor/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "İleri" }));
    expect(screen.queryByRole("radio", { name: /ST_4/ })).toBeNull(); // ayrilmis istasyon yok
    expect(screen.getByRole("button", { name: "İleri" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "ST_3 · FAC-ST-03" }));
    fireEvent.click(screen.getByRole("button", { name: "İleri" }));
    expect(screen.getByText(/pallet_2 → ST_3 \(FAC-ST-03\)/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Not (isteğe bağlı)"), { target: { value: "forklift" } });
    fireEvent.click(screen.getByRole("button", { name: "Kaydet ve çöz" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    const c = calls(fetch).find(([u]) => u.includes("/relocate"))!;
    expect(c[0]).toBe("/api/v2/pallets/pallet_2/relocate");
    expect(JSON.parse(c[1].body)).toEqual({ station: "ST_3", note: "forklift" });
    expect(done).toHaveBeenCalled();
  });
});

describe("alarm merkezi", () => {
  it("acik alarm gosterilir; operator sihirbaz ve coz butonlarini gorur, erp gormez", async () => {
    mockFetch(() => ({ body: { items: [] } }));
    const { unmount } = await renderUi(<Alarms />, { liveValue: world(false) });
    expect(screen.getByText("Palet robotta kaldı")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Kurtarma sihirbazı" })).toBeInTheDocument();
    unmount();
    await renderUi(<Alarms />, { liveValue: world(false), role: "erp" });
    expect(screen.queryByRole("button", { name: "Kurtarma sihirbazı" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Çöz" })).toBeNull();
  });

  it("coz: aciklamayla API cagrisi", async () => {
    const fetch = mockFetch(() => ({ body: { items: [] } }));
    await renderUi(<Alarms />, { liveValue: world(false) });
    fireEvent.click(screen.getByRole("button", { name: "Çöz" }));
    fireEvent.change(screen.getByLabelText("Açıklama"), { target: { value: "kontrol edildi" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Çöz" }).at(-1)!);
    await waitFor(() => expect(calls(fetch).some(([u]) => u === "/api/v2/alarms/4/resolve")).toBe(true));
  });

  it("cozulmus sekmesi gecmisi API'den yukler", async () => {
    mockFetch((url) => (url.includes("state=resolved")
      ? { body: { items: [{ ...alarm, id: 9, kind: "pallet_unknown", resolved: "2027-01-15T08:00:00Z", resolution: "elle", by: "ops" }] } }
      : { body: { items: [] } }));
    await renderUi(<Alarms />, { liveValue: world(false) });
    fireEvent.click(screen.getByRole("tab", { name: "Çözülmüş" }));
    expect(await screen.findByText(/elle ·/)).toBeInTheDocument();
  });
});

it("CSV: ayirici ve tirnak kacisi", () => {
  expect(toCsv([["a", "b;c"], ['x"y', null]])).toBe('a;"b;c"\n"x""y";');
});
