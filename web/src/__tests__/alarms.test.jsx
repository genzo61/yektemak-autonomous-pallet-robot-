import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import Alarms from "../screens/Alarms.jsx";
import { toCsv } from "../screens/Inventory.jsx";
import RecoveryWizard, { freeStations } from "../screens/RecoveryWizard.jsx";
import { live, mockFetch, renderUi } from "./helpers.jsx";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const alarm = { id: 4, kind: "pallet_recovery", level: "error", robot: "robot2", pallet_id: "pallet_2", task_id: "T4",
                message: "pallet_2 paleti robot2 uzerinde kaldi", resolved: null, created_at: 1_799_999_900 };
const stations = [
  { name: "ST_1", type: "storage", pallet: "pallet_4", reserved_by: null },
  { name: "ST_3", type: "storage", pallet: null, reserved_by: null },
  { name: "ST_4", type: "storage", pallet: null, reserved_by: "T9" },
  { name: "CH_1", type: "charge", pallet: null, reserved_by: null },
];
const world = (loaded) => live({ state: {
  stations, alarms: [alarm], pallets: [{ id: "pallet_2", location: "robot:robot2" }],
  robots: [{ name: "robot2", state: "idle", estop: false, battery: 80, loaded }] } });

it("bos istasyonlar: dolu, ayrilmis ve sarj haric", () => {
  expect(freeStations(stations).map((s) => s.name)).toEqual(["ST_3"]);
});

describe("kurtarma sihirbazi", () => {
  it("robot hala yukluyse ilerlemez", () => {
    mockFetch(() => ({ body: {} }));
    renderUi(<RecoveryWizard alarm={alarm} onClose={() => {}} />, { liveValue: world(true) });
    expect(screen.getByRole("alert").textContent).toContain("hâlâ yüklü");
    expect(screen.getByRole("button", { name: "İleri" }).disabled).toBe(true);
  });

  it("istasyon sec -> ozet -> relocate cagrisi", async () => {
    const fetch = mockFetch((url) => (url.endsWith("map.json") ? { status: 404 } : { body: { id: "pallet_2" } }));
    const done = vi.fn();
    const close = vi.fn();
    renderUi(<RecoveryWizard alarm={alarm} erpCodes={{ ST_3: "FAC-ST-03" }} onClose={close} onDone={done} />,
             { liveValue: world(false) });
    expect(screen.getByText(/boş bildiriyor/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "İleri" }));
    expect(screen.queryByRole("radio", { name: /ST_4/ })).toBeNull();          // ayrilmis istasyon yok
    expect(screen.getByRole("button", { name: "İleri" }).disabled).toBe(true);
    fireEvent.click(screen.getByRole("radio", { name: "ST_3 · FAC-ST-03" }));
    fireEvent.click(screen.getByRole("button", { name: "İleri" }));
    expect(screen.getByText(/pallet_2 → ST_3 \(FAC-ST-03\)/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Not (isteğe bağlı)"), { target: { value: "forklift" } });
    fireEvent.click(screen.getByRole("button", { name: "Kaydet ve çöz" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    const call = fetch.mock.calls.find(([u]) => u.includes("/relocate"));
    expect(call[0]).toBe("/api/v2/pallets/pallet_2/relocate");
    expect(JSON.parse(call[1].body)).toEqual({ station: "ST_3", note: "forklift" });
    expect(done).toHaveBeenCalled();
  });
});

describe("alarm merkezi", () => {
  it("acik alarm gosterilir; operator sihirbaz ve coz butonlarini gorur, erp gormez", () => {
    mockFetch(() => ({ body: { items: [] } }));
    renderUi(<Alarms />, { liveValue: world(false) });
    expect(screen.getByText("Palet robotta kaldı")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Kurtarma sihirbazı" })).toBeTruthy();
    cleanup();
    renderUi(<Alarms />, { liveValue: world(false), role: "erp" });
    expect(screen.queryByRole("button", { name: "Kurtarma sihirbazı" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Çöz" })).toBeNull();
  });

  it("coz: aciklamayla API cagrisi", async () => {
    const fetch = mockFetch(() => ({ body: { items: [] } }));
    renderUi(<Alarms />, { liveValue: world(false) });
    fireEvent.click(screen.getByRole("button", { name: "Çöz" }));
    fireEvent.change(screen.getByLabelText("Açıklama"), { target: { value: "kontrol edildi" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Çöz" }).at(-1));
    await waitFor(() => expect(fetch.mock.calls.some(([u]) => u === "/api/v2/alarms/4/resolve")).toBe(true));
  });
});

it("CSV: ayirici ve tirnak kacisi", () => {
  expect(toCsv([["a", "b;c"], ['x"y', null]])).toBe('a;"b;c"\n"x""y";');
});
