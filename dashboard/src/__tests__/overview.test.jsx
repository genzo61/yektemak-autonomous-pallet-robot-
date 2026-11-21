import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { kpis } from "../app/kpi.js";
import NewOrderForm from "../components/NewOrderForm.jsx";
import RobotCard from "../components/RobotCard.jsx";
import { Kpis } from "../screens/Overview.jsx";
import { live, liveState, mockFetch, NOW, renderUi } from "./helpers.jsx";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const nowS = NOW / 1000;

describe("KPI", () => {
  const state = liveState({
    tasks: [
      { id: "T1", kind: "transport", state: "done", finished_at: nowS - 600 },
      { id: "T2", kind: "transport", state: "done", finished_at: nowS - 4000 },   // 1 saatten eski
      { id: "T3", kind: "transport", state: "running" },
      { id: "T4", kind: "transport", state: "queued" },
      { id: "T5", kind: "goto", state: "running" },                               // siparis degil
    ],
    alarms: [{ id: 1, level: "warn", resolved: null }, { id: 2, level: "error", resolved: null },
             { id: 3, level: "error", resolved: 5 }],
  });
  it("aktif siparis, saatlik palet, kullanim, alarm", () => {
    const k = kpis(state, NOW);
    expect(k).toEqual({ activeOrders: 2, palletsHour: 1, utilization: 0.5, openAlarms: 2, alarmLevel: "error" });
    expect(kpis(null, NOW).utilization).toBe(0);
  });
  it("KPI seridi ekrana yazar", () => {
    renderUi(<Kpis />, { liveValue: live({ state }) });
    expect(screen.getByText("%50")).toBeTruthy();
    expect(screen.getByText("açık alarm").previousSibling.textContent).toBe("2");
  });
});

describe("robot karti", () => {
  const r = liveState().robots[1];
  it("robot bazli e-stop onayli, dogru govdeyle gider", async () => {
    const fetch = mockFetch(() => ({ body: {} }));
    renderUi(<RobotCard r={r} i={1} />);
    expect(screen.getByText("Görevde")).toBeTruthy();
    expect(screen.getByText(/%25/).textContent).toContain("⚠");                // dusuk batarya ikonu
    fireEvent.click(screen.getByRole("button", { name: "Durdur" }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText("Robot 2 durdurulsun mu?")).toBeTruthy();
    fireEvent.click(within(dlg).getByRole("button", { name: "Durdur" }));
    await waitFor(() => expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ robot: "robot2", on: true }));
  });
  it("erp rolu aksiyon butonlarini gormez", () => {
    renderUi(<RobotCard r={r} />, { role: "erp" });
    expect(screen.queryByRole("button", { name: "Durdur" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Şarja gönder" })).toBeNull();
  });
  it("bayat veride sarja gonderme pasif", () => {
    renderUi(<RobotCard r={liveState().robots[0]} />, { liveValue: live({ stale: true, status: "kopuk" }) });
    expect(screen.getByRole("button", { name: "Şarja gönder" }).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Durdur" }).disabled).toBe(false);
  });
});

describe("elle siparis", () => {
  const stations = [{ name: "IN_1", type: "inbound", pallet: "p1" }, { name: "ST_3", type: "storage", pallet: null }];
  it("kodlu ret ilgili alanin altinda gosterilir", async () => {
    mockFetch(() => ({ status: 409, body: { error: { code: "PICK_EMPTY", message: "IN_1 istasyonunda palet yok", field: "pick" } } }));
    renderUi(<NewOrderForm initial={{ pick: "IN_1", drop: "ST_3" }} />, { liveValue: live({ state: { stations } }) });
    fireEvent.click(screen.getByRole("button", { name: "Siparişi oluştur" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("IN_1 istasyonunda palet yok");
    expect(alert.closest("label").textContent).toContain("Alınacak palet");
  });
  it("basarida dogru govde ve geri cagri", async () => {
    const fetch = mockFetch(() => ({ status: 201, body: { id: "T9" } }));
    const done = vi.fn();
    renderUi(<NewOrderForm initial={{ pick: "IN_1", drop: "ST_3" }} onCreated={done} />, { liveValue: live({ state: { stations } }) });
    fireEvent.change(screen.getByLabelText("Öncelik (0–9)"), { target: { value: "8" } });
    fireEvent.click(screen.getByRole("button", { name: "Siparişi oluştur" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith({ id: "T9" }));
    expect(fetch.mock.calls[0][0]).toBe("/api/v2/operator/orders");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ pick: "IN_1", drop: "ST_3", priority: 8 });
  });
});
