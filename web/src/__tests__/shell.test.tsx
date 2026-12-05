import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Shell from "@/shell/Shell";
import { call, live, mockFetch, NOW, renderUi } from "@/test/helpers";

describe("GENEL ACIL STOP", () => {
  it("onay ister, varsayilan odak Vazgec, onaylaninca API cagrilir", async () => {
    const fetch = mockFetch(() => ({ body: { estop: {} } }));
    await renderUi(<Shell><p>icerik</p></Shell>);
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText("Bütün filo durdurulsun mu?")).toBeInTheDocument();
    expect(document.activeElement?.textContent).toBe("Vazgeç");
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(within(dlg).getByRole("button", { name: "Evet, filoyu durdur" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    const [url, opts] = call(fetch, 0);
    expect(url).toBe("/api/v2/estop");
    expect(JSON.parse(opts.body)).toEqual({ robot: "all", on: true });
    expect(opts.headers["X-Requested-With"]).toBeTruthy();
  });

  it("Vazgec ve Esc ile hicbir sey gonderilmez", async () => {
    const fetch = mockFetch(() => ({}));
    await renderUi(<Shell />);
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    fireEvent.click(screen.getByRole("button", { name: "Vazgeç" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "ACİL DURDUR" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(fetch).not.toHaveBeenCalled();
  });

  it("e-stop aktifken bant gorunur ve kaldirma da onay ister", async () => {
    const fetch = mockFetch(() => ({ body: { estop: {} } }));
    const v = live({ state: { robots: [{ name: "robot1", state: "idle", estop: true, battery: 90 }] } });
    await renderUi(<Shell />, { liveValue: v });
    expect(screen.getByRole("alert").textContent).toContain("ACİL DURDURMA AKTİF: Robot 1");
    fireEvent.click(screen.getAllByRole("button", { name: "Durdurmayı kaldır" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Evet, kaldır" }));
    await waitFor(() => expect(JSON.parse(call(fetch, 0)[1].body)).toEqual({ robot: "all", on: false }));
  });
});

describe("rol bazli gorunum", () => {
  it("erp kullanicisi e-stop ve yonetim menusunu gormez", async () => {
    await renderUi(<Shell />, { role: "erp" });
    expect(screen.queryByRole("button", { name: "ACİL DURDUR" })).toBeNull();
    expect(screen.queryByRole("link", { name: /Entegrasyon/ })).toBeNull();
    expect(screen.getByRole("link", { name: /Siparişler/ })).toHaveAttribute("href", "/orders");
  });

  it("operator e-stop gorur ama entegrasyon (admin) ekranini gormez; admin gorur", async () => {
    const { unmount } = await renderUi(<Shell />, { role: "operator" });
    expect(screen.getByRole("button", { name: "ACİL DURDUR" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Entegrasyon/ })).toBeNull();
    unmount();
    await renderUi(<Shell />, { role: "admin" });
    expect(screen.getByRole("link", { name: /Entegrasyon/ })).toBeInTheDocument();
  });

  it("aktif ekran menude isaretlenir", async () => {
    await renderUi(<Shell />, { path: "/alarms" });
    expect(screen.getByRole("link", { name: /Alarmlar/ })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /Siparişler/ })).not.toHaveAttribute("aria-current");
  });

  it("atama duraklatma bandindaki buton sadece operator+ icin", async () => {
    const v = live({ state: { dispatch_enabled: false, dispatch_paused_reason: "restore" } });
    const { unmount } = await renderUi(<Shell />, { role: "erp", liveValue: v });
    expect(screen.getByText(/Görev atama duraklatıldı: filo yeniden başlatıldı/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Atamayı başlat" })).toBeNull();
    unmount();
    await renderUi(<Shell />, { role: "operator", liveValue: v });
    expect(screen.getByRole("button", { name: "Atamayı başlat" })).toBeInTheDocument();
  });
});

describe("bayat veri uyarisi", () => {
  it("baglanti koptugunda son guncelleme zamaniyla bant ve katman gorunur, aksiyon pasif", async () => {
    const v = live({ status: "kopuk", stale: true, ageMs: 9000, lastUpdate: NOW - 9000,
                     state: { dispatch_enabled: false, dispatch_paused_reason: "operator" } });
    const { container } = await renderUi(<Shell />, { liveValue: v });
    expect(screen.getByText(/Veri bayat: son güncelleme/)).toBeInTheDocument();
    expect(screen.getByText("Bağlantı yok")).toBeInTheDocument();
    expect(container.querySelector(".stale-veil")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Atamayı başlat" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "ACİL DURDUR" })).toBeEnabled(); // e-stop her zaman
  });

  it("canli veride uyari yok", async () => {
    const { container } = await renderUi(<Shell />);
    expect(screen.queryByText(/Veri bayat/)).toBeNull();
    expect(container.querySelector(".stale-veil")).toBeNull();
    expect(screen.getByText("Canlı")).toBeInTheDocument();
  });
});
