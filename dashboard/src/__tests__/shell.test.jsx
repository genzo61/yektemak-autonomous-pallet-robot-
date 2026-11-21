import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import Shell from "../shell/Shell.jsx";
import { live, mockFetch, NOW, renderUi } from "./helpers.jsx";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const route = { path: "/overview", params: [] };

describe("GENEL ACIL STOP", () => {
  it("onay ister, varsayilan odak Vazgec, onaylaninca API cagrilir", async () => {
    const fetch = mockFetch(() => ({ body: { estop: {} } }));
    renderUi(<Shell route={route}><p>icerik</p></Shell>);
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText("Bütün filo durdurulsun mu?")).toBeTruthy();
    expect(document.activeElement.textContent).toBe("Vazgeç");
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(within(dlg).getByRole("button", { name: "Evet, filoyu durdur" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    const [url, opts] = fetch.mock.calls[0];
    expect(url).toBe("/api/v2/estop");
    expect(JSON.parse(opts.body)).toEqual({ robot: "all", on: true });
    expect(opts.headers["X-Requested-With"]).toBeTruthy();
  });

  it("Vazgec ve Esc ile hicbir sey gonderilmez", () => {
    const fetch = mockFetch(() => ({}));
    renderUi(<Shell route={route} />);
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    fireEvent.click(screen.getByRole("button", { name: "Vazgeç" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("e-stop aktifken bant gorunur ve kaldirma da onay ister", async () => {
    const fetch = mockFetch(() => ({ body: { estop: {} } }));
    const v = live({ state: { robots: [{ name: "robot1", state: "idle", estop: true, battery: 90 }] } });
    renderUi(<Shell route={route} />, { liveValue: v });
    expect(screen.getByRole("alert").textContent).toContain("ACİL DURDURMA AKTİF: Robot 1");
    fireEvent.click(screen.getAllByRole("button", { name: "Durdurmayı kaldır" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Evet, kaldır" }));
    await waitFor(() => expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ robot: "all", on: false }));
  });
});

describe("rol bazli gorunum", () => {
  it("erp kullanicisi e-stop ve yonetim menusunu gormez", () => {
    renderUi(<Shell route={route} />, { role: "erp" });
    expect(screen.queryByRole("button", { name: "ACİL DURDUR" })).toBeNull();
    expect(screen.queryByRole("link", { name: /Entegrasyon/ })).toBeNull();
    expect(screen.getByRole("link", { name: /Siparişler/ })).toBeTruthy();
  });

  it("operator e-stop gorur ama entegrasyon (admin) ekranini gormez; admin gorur", () => {
    renderUi(<Shell route={route} />, { role: "operator" });
    expect(screen.getByRole("button", { name: "ACİL DURDUR" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Entegrasyon/ })).toBeNull();
    cleanup();
    renderUi(<Shell route={route} />, { role: "admin" });
    expect(screen.getByRole("link", { name: /Entegrasyon/ })).toBeTruthy();
  });

  it("atama duraklatma bandindaki buton sadece operator+ icin", () => {
    const v = live({ state: { dispatch_enabled: false, dispatch_paused_reason: "restore" } });
    renderUi(<Shell route={route} />, { role: "erp", liveValue: v });
    expect(screen.getByText(/Görev atama duraklatıldı: filo yeniden başlatıldı/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Atamayı başlat" })).toBeNull();
    cleanup();
    renderUi(<Shell route={route} />, { role: "operator", liveValue: v });
    expect(screen.getByRole("button", { name: "Atamayı başlat" })).toBeTruthy();
  });
});

describe("bayat veri uyarisi", () => {
  it("baglanti koptugunda son guncelleme zamaniyla bant ve katman gorunur, aksiyon pasif", () => {
    const v = live({ status: "kopuk", stale: true, ageMs: 9000, lastUpdate: NOW - 9000,
                     state: { dispatch_enabled: false, dispatch_paused_reason: "operator" } });
    const { container } = renderUi(<Shell route={route} />, { liveValue: v });
    expect(screen.getByText(/Veri bayat: son güncelleme/)).toBeTruthy();
    expect(screen.getByText("Bağlantı yok")).toBeTruthy();
    expect(container.querySelector(".stale-veil")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Atamayı başlat" }).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "ACİL DURDUR" }).disabled).toBe(false);   // e-stop her zaman
  });

  it("canli veride uyari yok", () => {
    const { container } = renderUi(<Shell route={route} />);
    expect(screen.queryByText(/Veri bayat/)).toBeNull();
    expect(container.querySelector(".stale-veil")).toBeNull();
    expect(screen.getByText("Canlı")).toBeTruthy();
  });
});
